"""One forward run: the expectation (no rng) or one simulated future (an rng).

A team is a pool of carrying capacity shared by its lanes. Each period, in this order:
  1. the load on the team sets how fast stages move (stretch, relative to the baseline's load);
  2. deals already open (the pipeline at T and the cohorts admitted earlier) win or lose by their
     incidence curves, which releases room;
  3. demand arrives, a share leaves for fit, and the queue plus the new demand is admitted oldest
     first within room = capacity - open + exits (the contract's rules, `admission.step_queue`);
     AE self-sourced creation takes what room is left;
  4. the cohort admitted this period, created mid-period, may also resolve within it.
In expectation every count is a float and each step uses probabilities; with an rng every count is
a whole number drawn from the same probabilities (Poisson arrivals, binomial screening, a
categorical outcome for each open deal and each admitted cohort, largest-remainder admission).
"""

import dataclasses
from dataclasses import dataclass, field

import numpy as np

from .admission import age, serve, split_slots, step_room, steps_in
from .amounts import open_ratios, ratio_draws
from .assumptions import (
    AeSelfSourcing,
    Attrition,
    BdrOutput,
    CarryingCeiling,
    DealSize,
    DemandTrend,
    Heads,
    LoadStretch,
    OffersPerMql,
    Ramp,
    ReopenRate,
    Replacement,
    RequisitionStart,
    RunRate,
    StartDelay,
    WinProbability,
)
from .demand import demand_path, draw_shocks
from .inputs import Prepared, _ended, _offer_ratio
from .pipeline import creation_curves, pipeline_curves
from .priors import (
    ATTRITION_PRIOR_MONTHLY,
    FALLBACK_SIGMA,
    REPLACEMENT_PRIOR_DAYS,
    REPLACEMENT_PRIOR_PROBABILITY,
    REPLACEMENT_WINDOW_DAYS,
    REQUISITION_DELAY_PRIOR_DAYS,
)
from .projection import positions_at, project
from .reopen import KINDS as REOPEN_KINDS
from .reopen import Reopenings
from .roster import RampCurve, open_vacancies

EPS = 1e-12


def stretch_factor(load, knot, slope, reference_excess):
    """How fast stages move relative to the fitted baseline: exp(-slope x (excess - baseline excess)),
    excess = max(0, load - knot). One at the baseline's own excess; below one when the team is busier."""
    return float(np.exp(-slope * (max(0.0, load - knot) - reference_excess)))


@dataclass(frozen=True)
class Fill:
    """An input the evidence could not estimate and what stood in for it: where it came from
    (`parent`: sibling lanes of the team, `role`: every lane or team, `prior`: priors.py) and why."""

    kind: str
    lane: str  # a lane, a team, or role=...
    source: str
    reason: str


@dataclass(frozen=True, eq=False)
class OpenDealExpectation:
    """What the expectation run books from each deal open at T, in the book's order: the chance it
    wins in each period and the dollars that books (the terms `bookings_open` sums by lane).

    `win_prob` and `expected_bookings` are on the deal's current spell, before any reopening;
    `*_after_reopen` are the deal being lost in the run, reopening and then winning. The two parts
    add to `bookings_open` by lane and period. A deal with no recorded amount books the lane's
    expected deal size (`amount_imputed`); a deal with no incidence curve is carried unresolved and
    books nothing. `curve_source` says where each deal's curve came from: `cell` (its stage and age
    cell), `creation` (the lane's creation curve conditioned on its age) or `none`."""

    deal_id: tuple[str, ...]
    lane: np.ndarray  # index into the snapshot's lanes
    win_prob: np.ndarray  # (deal, period), current spell
    expected_bookings: np.ndarray  # (deal, period), dollars, current spell
    amount_imputed: np.ndarray  # (deal,) bool
    win_prob_after_reopen: np.ndarray  # (deal, period): lost, reopened, won
    expected_bookings_after_reopen: np.ndarray  # (deal, period), dollars
    curve_source: tuple[str, ...] = ()  # (deal,): cell, creation or none


@dataclass
class Run:
    """Arrays by (lane, period) unless noted; NaN where a lane's future production is unavailable."""

    arrivals: np.ndarray
    admissions: np.ndarray
    queue_start: np.ndarray
    queue_end: np.ndarray
    exits: np.ndarray  # (lane, period, reason)
    open_start: np.ndarray
    open_end: np.ndarray
    wins_open: np.ndarray
    wins_new: np.ndarray
    losses: np.ndarray
    bookings_open: np.ndarray
    bookings_new: np.ndarray
    unidentified: np.ndarray
    unidentified_dollars: np.ndarray
    capacity: np.ndarray  # (team, period)
    ramped: np.ndarray
    heads: np.ndarray
    unavailable: dict[str, str] = field(default_factory=dict)
    flags: list = field(default_factory=list)
    floors: dict = field(default_factory=dict)
    fills: list = field(default_factory=list)
    filled_new: np.ndarray | None = (
        None  # (lane, period): new production rests on a fallback
    )
    filled_open: np.ndarray | None = (
        None  # (lane,): the open pipeline's curves or sizes do
    )
    mqls: np.ndarray | None = None  # (lane, period): the MQLs driving an MQL lane
    demand: np.ndarray | None = (
        None  # (lane, period): demand offered before screening and capacity (NaN: no future)
    )
    open_deals: OpenDealExpectation | None = None  # the expectation run only
    bookings_reopen_of_open: np.ndarray | None = (
        None  # (lane, period): the part of bookings_open from open deals lost in the run that reopen and win
    )
    bookings_reopen_of_lost: np.ndarray | None = (
        None  # (lane, period): the part of bookings_new from deals lost before T that reopen and win
    )


def _entry_shares(rate, lane: int, calendar) -> np.ndarray:
    """(loss period, entry period): the chance a deal lost mid period reopens in each period, by the
    same `Reopenings.entering` the run books from."""
    P = len(calendar) - 1
    mid = (calendar[:-1] + calendar[1:]) / 2
    out = np.zeros((P, P))
    for lost in range(P):
        one = Reopenings({lane: rate}, lane + 1)
        one.lose(lane, 0, mid[lost], 1.0, 1.0)
        for entry in range(lost, P):
            out[lost, entry] = one.entering(calendar[entry], calendar[entry + 1])[0][
                0, lane
            ]
    return out


def _payload(res, kind, lane):
    a = res.assumptions.get((kind, lane))
    return None if a is None else a.payload


AVERAGED = {"deal_size", "offers_per_mql", "run_rate", "bdr_output", "ae_self_sourcing"}


def _combine(kind, found):
    """The stand-in for several peers' payloads: the mean of their numeric fields for rates and
    sizes, the first peer's whole payload for curves (a mean of cells is not a cell)."""
    if len(found) == 1 or kind not in AVERAGED:
        return found[0]
    changes = {}
    for f in dataclasses.fields(found[0]):
        vals = [getattr(x, f.name) for x in found]
        if all(isinstance(v, int | float) and not isinstance(v, bool) for v in vals):
            changes[f.name] = (
                type(vals[0])(np.mean(vals)) if isinstance(vals[0], float) else vals[0]
            )
    return dataclasses.replace(found[0], **changes)


def _why(kind, lane, payload):
    if payload is None:
        return f"{kind} for {lane} is not in the assumption set"
    return f"{kind} for {lane} is {payload.status}: {payload.reason}"


def _draw_dollars(n, size: DealSize, rng) -> float:
    """Dollars of `n` wins: ordinary wins gamma with the fitted mean and spread, large wins at the large mean."""
    if n <= 0:
        return 0.0
    big = int(rng.binomial(n, size.large_share)) if size.large_mean_dollars else 0
    small = n - big
    total = big * (size.large_mean_dollars or 0.0)
    if small:
        sd = max(size.ordinary_sd_dollars, 1e-9)
        shape = (size.ordinary_mean_dollars / sd) ** 2
        total += float(rng.gamma(shape * small, size.ordinary_mean_dollars / shape))
    return total


def hazards(w0, l0, w1, l1):
    """Chance of a win and of a loss over a step for deals unresolved at its start, from the
    incidence curves at both ends. A dip in a fitted curve is no event; together they cannot pass 1."""
    w0, l0, w1, l1 = (np.asarray(x, dtype=float) for x in (w0, l0, w1, l1))
    surv = 1.0 - w0 - l0
    live = surv > EPS
    hw = np.where(live, np.maximum(w1 - w0, 0.0) / np.maximum(surv, EPS), 0.0)
    hl = np.where(live, np.maximum(l1 - l0, 0.0) / np.maximum(surv, EPS), 0.0)
    total = hw + hl
    scale = np.where(total > 1.0, 1.0 / np.maximum(total, EPS), 1.0)
    return hw * scale, hl * scale


def _role(res, lane: str) -> str:
    """What drives a lane's demand, from the kinds the assumption set holds for it."""
    for kind, role in (
        ("bdr_output", "bdr"),
        ("ae_self_sourcing", "ae_self"),
        ("run_rate", "run_rate"),
    ):
        if (kind, lane) in res.assumptions:
            return role
    return "mql"


_SOURCING_KIND = {"bdr": "bdr_output", "ae_self": "ae_self_sourcing"}


def _demand_message(t: DemandTrend) -> str:
    if t.err_trend is None:
        how = "no rolling-origin check was possible on any series"
    else:
        how = (
            f"rolling-origin one-year error {t.err_trend:.1%} for the trend against {t.err_level:.1%} "
            f"for the trailing level over {t.n_origins} origins ({t.choice_source})"
        )
    return (
        f"MQLs follow the {t.model} model ({t.source} series, annual growth {np.expm1(t.growth):+.1%}"
        f", damped to {t.damping:.0%} after the first year): {how}"
    )


def _resolve_in_period(counts, hz, cohort_w, cohort_l, rng) -> float:
    """Wins and losses within the period of freshly admitted deals (added to the cohort's totals);
    returns the room they free."""
    freed = 0.0
    for i, c in counts.items():
        if c <= 0:
            continue
        hw, hl = hz[i]
        if rng is not None:
            w = float(rng.binomial(int(c), min(hw, 1.0)))
            lo = float(rng.binomial(int(c - w), min(hl / max(1 - hw, EPS), 1.0)))
        else:
            w, lo = c * hw, c * hl
        cohort_w[i] += w
        cohort_l[i] += lo
        freed += w + lo
    return freed


def run(prep: Prepared, assumptions, rng: np.random.Generator | None = None) -> Run:
    snap, opt, periods = prep.snapshot, prep.options, prep.periods
    res = assumptions.resolve()
    L, P, R, T_n = (
        len(snap.lanes),
        len(periods),
        len(snap.exit_reasons),
        len(snap.teams),
    )
    sim = rng is not None
    flags = list(prep.flags)
    unavailable: dict[str, str] = {}
    nan = lambda *shape: np.full(shape, np.nan)
    out = Run(
        nan(L, P), nan(L, P), nan(L, P), nan(L, P), nan(L, P, R), np.zeros((L, P)), np.zeros((L, P)),
        np.zeros((L, P)), nan(L, P), np.zeros((L, P)), np.zeros((L, P)), np.zeros((L, P)), np.zeros((L, P)),
        np.zeros((L, P)), np.zeros((T_n, P)), np.zeros((T_n, P)), np.zeros((T_n, P)),
    )  # fmt: skip
    out.mqls = nan(L, P)
    out.demand = nan(L, P)

    # ---- what each lane's future production needs, lane by lane: estimated, else filled ------------
    fills: list[Fill] = []
    team_of = dict(zip(snap.lanes, snap.lane_team, strict=True))

    SOURCE_TEXT = {"creation": "lane's own opportunities created a month"}

    def fill(kind, lane, source, reason):
        fills.append(Fill(kind, lane, source, reason))
        flags.append(
            (
                "fallback_input",
                lane,
                f"{kind} for {lane} was not estimated ({reason}); filled from the {SOURCE_TEXT.get(source, source)}"
                + (
                    " (priors.py)"
                    if source == "prior"
                    else " and carries wider uncertainty"
                ),
            )
        )

    def resolved(kind, lane, accept):
        """The payload for a lane: its own, else the sibling lanes' of its team (the parent), else
        every lane's (the role across teams). Returns (payload, source, why the lane's own failed)."""
        own = _payload(res, kind, lane)
        if accept(own):
            return own, "lane", None
        why = _why(kind, lane, own)
        for source, group in (
            ("parent", [x for x in snap.lanes if team_of[x] == team_of[lane]]),
            ("role", list(snap.lanes)),
        ):
            found = [
                q for x in group if x != lane and accept(q := _payload(res, kind, x))
            ]
            if found:
                return _combine(kind, found), source, why
        return None, None, why

    def _offers_from_created(i, lane):
        """Opportunities created were what survived admission: scale to offers so capacity is not applied twice."""
        ratio, how = offer_ratio.get(i, (None, "not computed"))
        if ratio is None:
            flags.append(
                (
                    "offers_not_grossed_up",
                    lane,
                    f"rate measured on created opportunities is used as offers: {how}",
                )
            )
            return 1.0
        flags.append(
            (
                "offers_grossed_up",
                lane,
                f"rate measured on created opportunities was multiplied by {ratio:.2f} to offers ({how})",
            )
        )
        return ratio

    winp, size, lane_fill = {}, {}, {lane: [] for lane in snap.lanes}
    filled_open = np.zeros(L, dtype=bool)
    for i, lane in enumerate(snap.lanes):
        p, src, why = resolved(
            "win_probability",
            lane,
            lambda q: isinstance(q, WinProbability) and q.creation is not None,
        )
        winp[lane] = p
        if p is not None and src != "lane":
            fill("win_probability", lane, src, why)
            lane_fill[lane].append(src)
            filled_open[i] = True
        d, src, why = resolved("deal_size", lane, lambda q: isinstance(q, DealSize))
        size[lane] = d if d is not None else _payload(res, "deal_size", lane)
        if d is not None and src != "lane":
            fill("deal_size", lane, src, why)
            lane_fill[lane].append(src)
            filled_open[i] = True
    ceilings, blocked = (
        {},
        {},
    )  # team -> capacity ceiling (None: unconstrained) / why the team is unavailable
    team_fill: dict[str, str] = {}
    floors: dict[str, float] = {}
    for team in snap.teams:
        c = _payload(res, "carrying_ceiling", team)
        if (
            isinstance(c, CarryingCeiling)
            and c.status == "estimated"
            and c.ceiling is not None
        ):
            ceilings[team] = c.ceiling
        elif isinstance(c, CarryingCeiling) and c.status == "unidentified":
            ceilings[team] = None
            if c.observed_upper_tail is not None:
                floors[team] = float(c.observed_upper_tail)
                if opt.ceiling_at_floor:
                    ceilings[team] = floors[team]
                    flags.append(
                        (
                            "ceiling_sensitivity",
                            team,
                            f"sensitivity run: the ceiling for {team} is set at the observed floor of {floors[team]:.2f} per ramped AE, not estimated",
                        )
                    )
            floor = (
                f"; the stock reached {c.observed_upper_tail:.2f} per ramped AE (a floor)"
                if c.observed_upper_tail is not None
                else ""
            )
            flags.append(
                (
                    "ceiling_unidentified",
                    team,
                    f"no admission constraint was observed for {team} ({c.reason}): forecast unconstrained{floor}",
                )
            )
        else:
            others = [
                q.ceiling
                for t2 in snap.teams
                if t2 != team
                and isinstance(
                    q := _payload(res, "carrying_ceiling", t2), CarryingCeiling
                )
                and q.status == "estimated"
                and q.ceiling is not None
            ]
            why = _why("carrying_ceiling", team, c)
            if others:
                ceilings[team] = float(np.mean(others))
                team_fill[team] = "role"
            else:
                ceilings[team] = None
                team_fill[team] = "prior"
            fill("carrying_ceiling", team, team_fill[team], why)
    attrition_of, role_fill = {}, {}
    for role in ("AE", "BDR"):
        a = _payload(res, "attrition", f"role={role}")
        if isinstance(a, Attrition):
            attrition_of[role] = a.monthly_hazard
    has_bdr = any(("bdr_output", lane) in res.assumptions for lane in snap.lanes)
    for role in ("AE", "BDR"):
        if role not in attrition_of and (role == "AE" or has_bdr):
            why = _why(
                "attrition", f"role={role}", _payload(res, "attrition", f"role={role}")
            )
            if attrition_of:
                attrition_of[role], src = (
                    float(np.mean(list(attrition_of.values()))),
                    "role",
                )
            else:
                attrition_of[role], src = ATTRITION_PRIOR_MONTHLY, "prior"
            role_fill[role] = src
            fill("attrition", f"role={role}", src, why)
    ramps, ramp_fill = {}, set()
    for role in ("AE", "BDR"):
        r = _payload(res, "ramp", f"role={role}")
        ramps[role] = RampCurve(r.weights) if isinstance(r, Ramp) else None
        if ramps[role] is None and (role == "AE" or has_bdr):
            ramp_fill.add(role)
            fill("ramp", f"role={role}", "prior", _why("ramp", f"role={role}", r))
    heads_payload = _payload(res, "heads", "*")
    if isinstance(heads_payload, Heads):
        reqs = heads_payload.requisitions
    else:
        why = _why("heads", "*", heads_payload)
        reqs = ()
        if snap.pending_requisitions:
            prior = StartDelay(
                (REQUISITION_DELAY_PRIOR_DAYS,),
                (0.0,),
                0,
                0,
                "prior",
                REQUISITION_DELAY_PRIOR_DAYS,
            )
            reqs = tuple(
                RequisitionStart(r.req_id, r.team, r.role, r.planned_start, 0, prior)
                for r in snap.pending_requisitions
                if r.team in set(snap.teams)
            )
            fill("heads", "*", "prior", why)
            for r in reqs:
                team_fill.setdefault(r.team, "prior")

    replacement_of: dict[str, Replacement] = {}
    if opt.gross_attrition:
        flags.append(
            (
                "gross_attrition_stress",
                "*",
                "stress run: departures are not replaced (gross attrition); the baseline replaces them as history shows",
            )
        )
    else:
        for role in attrition_of:
            r = _payload(res, "replacement", f"role={role}")
            if isinstance(r, Replacement):
                replacement_of[role] = r
            elif (
                r is not None
            ):  # the evidence could not estimate it: the other role's, else the prior
                why = _why("replacement", f"role={role}", r)
                others = [
                    q
                    for x in attrition_of
                    if isinstance(
                        q := _payload(res, "replacement", f"role={x}"), Replacement
                    )
                ]
                if others:
                    replacement_of[role] = others[0]
                    fill("replacement", f"role={role}", "role", why)
                else:
                    replacement_of[role] = Replacement(
                        REPLACEMENT_PRIOR_PROBABILITY, (REPLACEMENT_PRIOR_DAYS,), (1.0,),
                        0, 0, 0, "prior", REPLACEMENT_WINDOW_DAYS,
                    )  # fmt: skip
                    fill("replacement", f"role={role}", "prior", why)
    vacancies = [
        v
        for v in open_vacancies(prep.people, prep.as_of, replacement_of)
        if v.team in set(snap.teams)
    ]
    positions, pflags = positions_at(
        [a for a in prep.people if a.role in attrition_of],
        [r for r in reqs if r.role in attrition_of],
        prep.as_of,
    )
    flags += [("requisition", "*", m) for m in pflags]
    proj = project(
        positions, periods, attrition_of, prep.options.carry_ramp, ramps, rng,
        replacement_of, vacancies,
    )  # fmt: skip

    # ---- stretch ------------------------------------------------------------------------------------
    ls = _payload(res, "load_stretch", "*")
    knots = {t: k for t, k, _ in ls.knots} if isinstance(ls, LoadStretch) else {}
    if not isinstance(ls, LoadStretch):
        flags.append(
            (
                "load_stretch_not_identified",
                "*",
                _why("load_stretch", "*", ls)
                + ": cycle times follow the fitted baseline whatever the load",
            )
        )

    role_of = {lane: _role(res, lane) for lane in snap.lanes}
    offer_ratio = _offer_ratio(
        snap,
        _ended(snap, prep.as_of),
        prep.options.recent_months,
        {i: role_of[lane] for i, lane in enumerate(snap.lanes)},
    )  # a thin lane borrows from its role's lanes in other teams before its team

    # ---- per lane: monthly demand, and why a lane cannot have a future ----------------------------
    demand = {}  # lane -> arrivals per period (before screening)
    screen_share = {}
    lane_why: dict[str, str] = {}
    filled_new = np.zeros((L, P), dtype=bool)
    shares = np.array([p.share for p in periods])
    shares_known = {
        j: prep.screen[j][0] for j in range(L) if prep.screen[j][0] is not None
    }
    # one demand shock per future fiscal year, drawn once and shared by every lane that has a trend
    trends = {
        lane: q
        for lane in snap.lanes
        if isinstance(q := _payload(res, "demand_trend", lane), DemandTrend)
    }
    shock = np.ones(P)
    if sim and trends:
        first_month = opt.fiscal_year_start_month
        fy = [int(x.label[:4]) - (int(x.label[5:7]) < first_month) for x in periods]
        drawn = draw_shocks(
            next(iter(trends.values())).shock_sigma, sorted(set(fy)), rng
        )
        shock = np.array([drawn[y] for y in fy])
    labels = [x.label for x in periods]
    for i, lane in enumerate(snap.lanes):
        team = snap.lane_team[i]
        override = (opt.arrivals or {}).get(lane)
        if winp[lane] is None:
            lane_why[lane] = _why(
                "win_probability", lane, _payload(res, "win_probability", lane)
            )
        elif not isinstance(size[lane], DealSize):
            lane_why[lane] = _why("deal_size", lane, size[lane])
        elif override is not None:
            demand[lane] = np.asarray(override, dtype=float)[:P] * shares
        else:
            role = role_of[lane]
            if role == "mql":
                opm, src, why = resolved(
                    "offers_per_mql", lane, lambda q: isinstance(q, OffersPerMql)
                )
                if opm is None:
                    lane_why[lane] = why
                    continue
                if src != "lane":
                    fill("offers_per_mql", lane, src, why)
                    lane_fill[lane].append(src)
                level, how = (opt.mql_schedule or {}).get(lane), "given"
                if level is not None:
                    monthly = np.asarray(level, dtype=float)[:P]
                elif lane in trends:
                    monthly = demand_path(trends[lane], labels, shock)
                    flags.append(("demand_model", lane, _demand_message(trends[lane])))
                else:
                    monthly, how = prep.mql_level[i]
                    if monthly is None:
                        lane_why[lane] = f"MQL schedule: {how}"
                        continue
                    flags.append(
                        (
                            "mql_schedule_default",
                            lane,
                            f"MQLs follow the trailing seasonal level ({how}): spend response is not estimated",
                        )
                    )
                demand[lane] = monthly * opm.per_mql * shares
                out.mqls[i] = monthly * shares
            elif role == "run_rate":
                rr, src, why = resolved(
                    "run_rate", lane, lambda q: isinstance(q, RunRate)
                )
                if rr is None:
                    lane_why[lane] = why
                    continue
                if src != "lane":
                    fill("run_rate", lane, src, why)
                    lane_fill[lane].append(src)
                demand[lane] = (
                    np.full(P, rr.per_month) * _offers_from_created(i, lane) * shares
                )
            elif (
                role in ("bdr", "ae_self")
                and not isinstance(
                    own := _payload(res, _SOURCING_KIND[role], lane),
                    BdrOutput | AeSelfSourcing,
                )
                and prep.created_level.get(i) is not None
            ):
                # no rate per person, but the lane's own created opportunities: that level, which does
                # not move with headcount (the flag says so)
                level = prep.created_level[i]
                fill(
                    _SOURCING_KIND[role],
                    lane,
                    "creation",
                    _why(_SOURCING_KIND[role], lane, own),
                )
                lane_fill[lane].append("creation")
                flags.append(
                    (
                        "creation_run_rate",
                        lane,
                        f"{lane} follows its own trailing {level:.1f} opportunities created a month, not a rate per person: its output will not respond to hiring in this forecast",
                    )
                )
                demand[lane] = (
                    np.full(P, level)
                    * (_offers_from_created(i, lane) if role == "bdr" else 1.0)
                    * shares
                )
            else:
                kind = _SOURCING_KIND[role]
                rate, src, why = resolved(
                    kind, lane, lambda q: isinstance(q, BdrOutput | AeSelfSourcing)
                )
                if rate is None:
                    lane_why[lane] = why
                    continue
                if src != "lane":
                    fill(kind, lane, src, why)
                    lane_fill[lane].append(src)
                person = "BDR" if role == "bdr" else "AE"
                seg = rate.segment
                keys = [
                    k
                    for k in proj.sourcing
                    if k[0] == person and (seg in (None, "*") or k[1] == seg)
                ]
                exposure = (
                    np.sum([proj.sourcing[k] for k in keys], axis=0)
                    if keys
                    else np.zeros(P)
                )
                for k in keys:
                    if k in proj.filled:
                        filled_new[i] |= proj.filled[k]
                demand[lane] = (
                    rate.rate
                    * exposure
                    * (_offers_from_created(i, lane) if role == "bdr" else 1.0)
                )
                if role == "ae_self":
                    flags.append(
                        (
                            "self_sourcing_creation",
                            lane,
                            "AE self-sourcing is creation when there is room: its rate was observed under historical load and is held flat (no load response is identified)",
                        )
                    )
        if lane in demand and role_of[lane] != "ae_self":
            # every lane whose offers queue for admission is screened: a rate measured on created
            # opportunities was grossed up to offers (arrivals over admissions), a ratio that
            # includes the fit rejections, so the offers must lose them again on the way in
            share = prep.screen[i][0]
            if lane in trends and trends[lane].exit_share is not None:
                drawn_share = np.array(trends[lane].exit_share)
                keep = np.zeros(R, dtype=bool)
                keep[prep.other_reasons] = True
                if not np.isnan(
                    drawn_share[keep]
                ).any():  # the replicate's own screening share
                    share = np.where(keep, drawn_share, 0.0)
            if share is None:
                if shares_known:
                    share, src = np.mean(list(shares_known.values()), axis=0), "role"
                else:
                    share, src = np.zeros(R), "prior"
                fill("screening_share", lane, src, prep.screen[i][1] or "masked")
                lane_fill[lane].append(src)
            screen_share[lane] = share
        if lane in demand:
            person = {"bdr": "BDR", "ae_self": "AE"}.get(role_of[lane])
            if (
                lane_fill[lane]
                or team in team_fill
                or "AE" in role_fill
                or person in role_fill
            ):
                filled_new[i] = True
            # one shared lognormal factor per lane on its new production when a simulation draws
            sig2 = sum(FALLBACK_SIGMA[x] ** 2 for x in lane_fill[lane])
            if team in team_fill:
                sig2 += FALLBACK_SIGMA[team_fill[team]] ** 2
            if sim and sig2 > 0:
                sd = float(np.sqrt(sig2))
                demand[lane] = demand[lane] * float(
                    np.exp(sd * rng.standard_normal() - sig2 / 2)
                )
    for lane, k in (opt.demand_scale or {}).items():
        if lane in demand:
            i = snap.lanes.index(lane)
            k = np.asarray(k, dtype=float)
            k = k[:P] if k.ndim else k
            demand[lane] = demand[lane] * k
            out.mqls[i] = out.mqls[i] * k  # NaN stays NaN on a lane no MQLs drive
    for lane, monthly in demand.items():
        out.demand[snap.lanes.index(lane)] = monthly
    unavailable.update(lane_why)

    # ---- the loop, team by team ---------------------------------------------------------------------
    book = prep.book
    amount = book.amount.copy()
    imputed = np.isnan(amount)
    r_mean, r_sd, r_known = open_ratios(book.lane, size, snap.lanes)
    amount *= r_mean  # a win books at the recorded amount times the lane's booked-to-recorded ratio
    r_draw = (
        np.where(
            np.isnan(book.amount),
            1.0,
            ratio_draws(rng, r_mean, r_sd) / np.maximum(r_mean, EPS),
        )
        if sim
        else None
    )  # each win's own ratio, relative to the mean already in `amount`
    if len(book) and not r_known.all():
        flags.append(
            (
                "amount_ratio_unmeasured",
                "*",
                f"{int((~r_known).sum())} open deals sit in lanes with no measured booked-to-recorded ratio: they book at the recorded amount",
            )
        )
    curves, source = pipeline_curves(book, winp, snap.lanes)
    fallback = np.flatnonzero(source == "creation")
    if len(fallback):
        names = sorted({snap.lanes[book.lane[j]] for j in fallback})
        flags.append(
            (
                "creation_curve_fallback",
                "*",
                f"{len(fallback)} open deals sit in no supported stage and age cell and follow the creation curve conditioned on their age ({', '.join(names)})",
            )
        )
    nocurve = np.flatnonzero(source == "none")
    if len(nocurve):
        flags.append(
            (
                "open_deals_without_curve",
                "*",
                f"{len(nocurve)} open deals have no incidence curve (none reaches their age or lane): carried as unresolved, not as wins or losses",
            )
        )
    for j in range(len(book)):
        if np.isnan(amount[j]):
            sz = size[snap.lanes[book.lane[j]]]
            amount[j] = sz.expected_dollars if isinstance(sz, DealSize) else 0.0
            flags.append(
                (
                    "open_deal_amount_unknown",
                    snap.lanes[book.lane[j]],
                    "an open deal has no recorded amount; the lane's expected deal size stands in"
                    if isinstance(sz, DealSize)
                    else "an open deal has no recorded amount and the lane has no deal size: counted as $0",
                )
            )
    deal_win = deal_dollars = deal_lose = reopen_entry = reopen_win = None
    if not sim:
        deal_win, deal_dollars, deal_lose = (np.zeros((len(book), P)) for _ in range(3))
        reopen_entry = np.zeros((L, P))  # reopened open deals entering, by entry period
        reopen_win = np.zeros(
            (L, P, P)
        )  # share of an entry cohort that wins, by period
        out.open_deals = OpenDealExpectation(
            book.deal_id, book.lane, deal_win, deal_dollars, imputed,
            np.zeros((len(book), P)), np.zeros((len(book), P)), tuple(source.tolist()),
        )  # fmt: skip
        out.bookings_reopen_of_open = np.zeros((L, P))
        out.bookings_reopen_of_lost = np.zeros((L, P))
    ccurves = creation_curves(winp, snap.lanes)
    # lost deals reopen (a new selling spell, taking a slot) in lanes that have a rate for it and a
    # creation curve for the reopened deal to follow
    rates = {
        i: p
        for i, lane in enumerate(snap.lanes)
        if isinstance(p := _payload(res, "reopen", lane), ReopenRate)
        and ccurves.support[i] >= 0
    }
    for i, lane in enumerate(snap.lanes):
        p = _payload(res, "reopen", lane)
        if p is not None and not isinstance(p, ReopenRate):
            flags.append(
                (
                    "reopen_not_estimated",
                    lane,
                    f"lost deals in {lane} do not reopen: {p.reason}",
                )
            )
    lost = prep.lost if prep.lost is not None and len(prep.lost) else None
    lost_dollars = np.zeros(0)
    if lost is not None:
        # the amount on record at the loss, at the lane's booked-to-recorded ratio; where none was
        # recorded the lane's expected booked dollars stand in, already booked, so unscaled
        fill_amount = np.array(
            [
                size[snap.lanes[i]].expected_dollars
                if isinstance(size[snap.lanes[i]], DealSize)
                else 0.0
                for i in lost.lane
            ]
        )
        recorded = ~np.isnan(lost.amount)
        ratio = open_ratios(lost.lane, size, snap.lanes)[0]
        lost_dollars = np.where(recorded, lost.amount * ratio, fill_amount)
    cap_reasons = prep.capacity_reasons or [0]
    wait = prep.wait_steps
    team_index = {t: i for i, t in enumerate(snap.teams)}

    for team in snap.teams:
        t = team_index[team]
        lanes = [i for i in range(L) if snap.lane_team[i] == team]
        rows = np.flatnonzero(np.isin(book.lane, lanes))
        has_curve = source[rows] != "none"
        mass = np.ones(len(rows))
        qlanes = [
            i
            for i in lanes
            if snap.lanes[i] in demand and role_of[snap.lanes[i]] != "ae_self"
        ]
        slanes = [
            i
            for i in lanes
            if snap.lanes[i] in demand and role_of[snap.lanes[i]] == "ae_self"
        ]
        live = qlanes + slanes
        queue = prep.queue0[:, qlanes].copy() if wait else np.zeros((0, len(qlanes)))
        if sim:
            queue = np.rint(queue)
        ramped = proj.ramped.get(team, np.zeros(P))
        heads = proj.heads.get(team, np.zeros(P))
        out.ramped[t], out.heads[t] = ramped, heads
        ceiling = ceilings.get(team, 0.0) if team not in blocked else None
        cap = np.full(P, np.inf) if ceiling is None else ceiling * ramped
        out.capacity[t] = np.nan if team in blocked else cap
        knot = knots.get(team)
        hist = prep.hist_load.get(team)
        use_stretch = knot is not None and hist is not None and len(hist) > 0
        ref = float(np.mean(np.maximum(0.0, hist - knot))) if use_stretch else 0.0
        if isinstance(ls, LoadStretch) and not use_stretch:
            flags.append(
                (
                    "load_stretch_not_applied",
                    team,
                    f"{team} has no knot or no historical load: its cycles follow the fitted baseline",
                )
            )
        clock = np.zeros(P + 1)  # selling days from T: cycles run on it
        calendar = np.zeros(P + 1)  # calendar days from T: reopening is dated on it
        mid = np.zeros(P)
        qstate = prep.queue0[:, qlanes].sum(axis=0) if wait else np.zeros(len(qlanes))
        np.zeros((L, P))
        alive = np.zeros((L, P))
        reo = Reopenings({i: r for i, r in rates.items() if i in lanes}, L, rng)
        if lost is not None:
            there = np.isin(lost.lane, [i for i in live if i in reo.rates])
            reo.lose(lost.lane[there], 1, -lost.since[there], 1.0, lost_dollars[there])
        ralive = np.zeros(
            (len(REOPEN_KINDS), L, P)
        )  # reopened deals still open, by entry period
        rdol = np.zeros((len(REOPEN_KINDS), L, P))  # dollars a win books, each
        rmid = np.zeros(P)
        for p, per in enumerate(periods):
            lane_open = np.zeros(L)
            for i in lanes:
                lane_open[i] = (
                    mass[book.lane[rows] == i].sum()
                    + alive[i].sum()
                    + ralive[:, i].sum()
                )
            out.open_start[lanes, p] = lane_open[lanes]
            load = lane_open[lanes].sum() / max(ramped[p], 1.0)
            speed = stretch_factor(load, knot, ls.slope, ref) if use_stretch else 1.0
            clock[p + 1] = clock[p] + per.days * speed
            calendar[p + 1] = calendar[p] + per.days
            cs, ce = clock[p], clock[p + 1]
            wins_a = np.zeros(L)
            losses_a = np.zeros(L)
            # -- the pipeline at T
            if len(rows):
                idx = rows[has_curve]
                w0, l0 = curves.at(idx, np.full(len(idx), cs))
                w1, l1 = curves.at(idx, np.full(len(idx), ce))
                hw, hl = hazards(w0, l0, w1, l1)
                m = mass[has_curve]
                if sim:
                    u = rng.random(len(idx))
                    win = (m > 0) & (u < hw)
                    lose = (m > 0) & ~win & (u < hw + hl)
                    d_w, d_l = win.astype(float), lose.astype(float)
                else:
                    d_w, d_l = m * hw, m * hl
                mass[has_curve] = m - d_w - d_l
                if not sim:
                    deal_win[idx, p] = d_w
                    deal_dollars[idx, p] = d_w * amount[idx]
                    deal_lose[idx, p] = d_l
                ln = book.lane[idx]
                np.add.at(wins_a, ln, d_w)
                np.add.at(losses_a, ln, d_l)
                np.add.at(
                    out.bookings_open[:, p],
                    ln,
                    d_w * amount[idx] * (r_draw[idx] if sim else 1.0),
                )
                gone = d_l > 0
                if gone.any():
                    reo.lose(
                        ln[gone], 0, (calendar[p] + calendar[p + 1]) / 2, d_l[gone],
                        (d_l * amount[idx] * (r_draw[idx] if sim else 1.0))[gone],
                    )  # fmt: skip
                stuck = (
                    (mass[has_curve] > 0)
                    & (ce >= curves.support[idx])
                    & (curves.survival_end[idx] > 1e-9)
                )
                np.add.at(
                    out.unidentified[:, p], ln, np.where(stuck, mass[has_curve], 0.0)
                )
                np.add.at(
                    out.unidentified_dollars[:, p],
                    ln,
                    np.where(stuck, mass[has_curve] * amount[idx], 0.0),
                )
            if len(nocurve):
                stuck = np.isin(rows, nocurve)
                np.add.at(out.unidentified[:, p], book.lane[rows[stuck]], mass[stuck])
                np.add.at(
                    out.unidentified_dollars[:, p],
                    book.lane[rows[stuck]],
                    mass[stuck] * amount[rows[stuck]],
                )
            # -- cohorts admitted earlier
            for i in live:
                lane = snap.lanes[i]
                cohorts = np.flatnonzero(alive[i, :p] > 0)
                if len(cohorts) == 0:
                    continue
                row = np.full(len(cohorts), i)
                age0 = clock[p] - mid[cohorts]
                age1 = clock[p + 1] - mid[cohorts]
                w0, l0 = ccurves.at(row, age0)
                w1, l1 = ccurves.at(row, age1)
                hw, hl = hazards(w0, l0, w1, l1)
                n = alive[i, cohorts]
                if sim:
                    dw = np.array(
                        [
                            rng.binomial(int(x), min(h, 1.0))
                            for x, h in zip(n, hw, strict=True)
                        ],
                        dtype=float,
                    )
                    dl = np.array(
                        [
                            rng.binomial(int(x - w), min(hl_ / max(1 - hw_, EPS), 1.0))
                            for x, w, hw_, hl_ in zip(n, dw, hw, hl, strict=True)
                        ],
                        dtype=float,
                    )
                else:
                    dw, dl = n * hw, n * hl
                alive[i, cohorts] = n - dw - dl
                wins_a[i] += dw.sum()
                losses_a[i] += dl.sum()
                out.bookings_new[i, p] = (
                    _draw_dollars(int(dw.sum()), size[lane], rng)
                    if sim
                    else dw.sum() * size[lane].expected_dollars
                )
                stuck = (
                    (alive[i, cohorts] > 0)
                    & (age1 >= ccurves.support[row])
                    & (ccurves.survival_end[row] > 1e-9)
                )
                out.unidentified[i, p] += float(
                    np.where(stuck, alive[i, cohorts], 0.0).sum()
                )
                out.unidentified_dollars[i, p] += (
                    float(np.where(stuck, alive[i, cohorts], 0.0).sum())
                    * size[lane].expected_dollars
                )
            # -- reopened deals resolve like a cohort created when they came back
            reopened_wins = np.zeros(L)
            for k in range(len(REOPEN_KINDS)):
                for i in reo.rates:
                    cohorts = np.flatnonzero(ralive[k, i, :p] > 0)
                    if len(cohorts) == 0:
                        continue
                    row = np.full(len(cohorts), i)
                    w0, l0 = ccurves.at(row, clock[p] - rmid[cohorts])
                    w1, l1 = ccurves.at(row, clock[p + 1] - rmid[cohorts])
                    hw, hl = hazards(w0, l0, w1, l1)
                    n = ralive[k, i, cohorts]
                    if sim:
                        dw = np.array(
                            [
                                rng.binomial(int(x), min(h, 1.0))
                                for x, h in zip(n, hw, strict=True)
                            ],
                            dtype=float,
                        )
                        dl = np.array(
                            [
                                rng.binomial(
                                    int(x - w), min(hl_ / max(1 - hw_, EPS), 1.0)
                                )
                                for x, w, hw_, hl_ in zip(n, dw, hw, hl, strict=True)
                            ],
                            dtype=float,
                        )
                    else:
                        dw, dl = n * hw, n * hl
                    ralive[k, i, cohorts] = n - dw - dl
                    wins_a[i] += dw.sum()
                    losses_a[i] += dl.sum()
                    won = float((dw * rdol[k, i, cohorts]).sum())
                    if k == 0:
                        out.bookings_open[i, p] += won
                        if not sim:
                            out.bookings_reopen_of_open[i, p] += won
                            reopen_win[i, cohorts, p] = dw / np.maximum(
                                reopen_entry[i, cohorts], EPS
                            )
                        reopened_wins[i] += dw.sum()
                    else:
                        out.bookings_new[i, p] += won
                        if not sim:
                            out.bookings_reopen_of_lost[i, p] += won
            entering, entering_dollars = reo.entering(calendar[p], calendar[p + 1])
            entries = entering.sum(axis=0)
            rmid[p] = (cs + ce) / 2
            rdol[:, :, p] = entering_dollars / np.maximum(entering, EPS)
            ralive[:, :, p] = entering
            if not sim:
                reopen_entry[:, p] = entering[0]
            for i in (
                reo.rates
            ):  # those back by the middle of the period may resolve within it
                w0, l0 = ccurves.at(np.array([i]), np.array([0.0]))
                w1, l1 = ccurves.at(np.array([i]), np.array([ce - rmid[p]]))
                hw, hl = (float(x[0]) for x in hazards(w0, l0, w1, l1))
                for k in range(len(REOPEN_KINDS)):
                    n = entering[k, i]
                    if n <= 0:
                        continue
                    if sim:
                        dw = float(rng.binomial(int(n), min(hw, 1.0)))
                        dl = float(
                            rng.binomial(int(n - dw), min(hl / max(1 - hw, EPS), 1.0))
                        )
                    else:
                        dw, dl = n * hw, n * hl
                    ralive[k, i, p] = n - dw - dl
                    wins_a[i] += dw
                    losses_a[i] += dl
                    won = dw * rdol[k, i, p]
                    if k == 0:
                        out.bookings_open[i, p] += won
                        if not sim:
                            out.bookings_reopen_of_open[i, p] += won
                            reopen_win[i, p, p] = dw / n
                        reopened_wins[i] += dw
                    else:
                        out.bookings_new[i, p] += won
                        if not sim:
                            out.bookings_reopen_of_lost[i, p] += won
            pipeline_wins = np.zeros(L)
            if len(rows):
                np.add.at(pipeline_wins, book.lane[rows[has_curve]], d_w)
            pipeline_wins += reopened_wins
            room = (
                np.inf
                if np.isinf(cap[p])
                else max(
                    0.0,
                    cap[p]
                    - lane_open[lanes].sum()
                    + wins_a[lanes].sum()
                    + losses_a[lanes].sum()
                    - entries[lanes].sum(),
                )
            )
            # -- demand
            arrivals = np.zeros(L)
            for i in live:
                lam = demand[snap.lanes[i]][p]
                arrivals[i] = float(rng.poisson(lam)) if sim else lam
            screened = np.zeros((L, R))
            nsub = steps_in(per.days, prep.step_days)
            new_s = np.zeros((nsub, len(qlanes)))  # per step, net of fit
            for k, i in enumerate(qlanes):
                share = screen_share.get(snap.lanes[i])
                if nsub == 1:
                    parts = np.array([arrivals[i]])
                elif sim:
                    parts = rng.multinomial(int(arrivals[i]), np.full(nsub, 1 / nsub))
                else:
                    parts = np.full(nsub, arrivals[i] / nsub)
                for s_ in range(nsub):
                    taken = np.zeros(R)
                    if share is not None and share.sum() > 0:
                        if sim:
                            total = rng.binomial(int(parts[s_]), min(share.sum(), 1.0))
                            taken = (
                                rng.multinomial(total, share / share.sum())
                                if total
                                else np.zeros(R)
                            )
                        else:
                            taken = parts[s_] * share
                    screened[i] += taken
                    new_s[s_, k] = parts[s_] - taken.sum()
            # -- admission, in rounds: deals admitted now may resolve within the period, which frees
            #    room for more (the contract counts every win and loss of the month as released room)
            mid[p] = cs + 0.5 * per.days * speed
            hz = {}
            for k, i in enumerate(qlanes + slanes):
                w0, l0 = ccurves.at(np.array([i]), np.array([0.0]))
                w1, l1 = ccurves.at(np.array([i]), np.array([ce - mid[p]]))
                hw, hl = hazards(w0, l0, w1, l1)
                hz[i] = (float(hw[0]), float(hl[0]))
            admitted = np.zeros(L)
            cohort_w, cohort_l = np.zeros(L), np.zeros(L)

            # the steps before the last: each serves its room, then ages, so demand can expire
            # inside the month (a monthly run has one step and none of this)
            pre = np.zeros(len(qlanes))
            expired = np.zeros(len(qlanes))
            carry = 0.0
            # room free at the start of the month is all open to the first step; the room that wins
            # and losses release during it arrives spread over the steps
            free0 = (
                0.0
                if np.isinf(room)
                else min(room, max(0.0, cap[p] - lane_open[lanes].sum()))
            )

            for s_ in range(nsub - 1):
                room_s = step_room(room, free0, nsub, s_, carry)
                got, left_s, new_left = serve(room_s, queue, new_s[s_], sim)
                carry = 0.0 if np.isinf(room) else room_s - got.sum()
                pre += got
                gone, queue = age(left_s, new_left, wait)
                expired += gone
            room_s = step_room(room, free0, nsub, nsub - 1, carry)
            admitted_q, queue_left, new_left = serve(room_s, queue, new_s[-1], sim)
            admitted_q = admitted_q + pre
            for _ in range(60 if not sim else 10_000):
                for k, i in enumerate(qlanes):
                    admitted[i] += admitted_q[k]
                freed = _resolve_in_period(
                    {i: admitted_q[k] for k, i in enumerate(qlanes)},
                    hz,
                    cohort_w,
                    cohort_l,
                    rng,
                )
                if freed <= (1e-9 if not sim else 0) or np.isinf(room):
                    break
                admitted_q, queue_left, new_left = serve(
                    freed, queue_left, new_left, sim
                )
                if admitted_q.sum() <= 0:
                    break
            gone, queue = age(queue_left, new_left, wait)
            expired += gone
            qs_start = qstate
            for k, i in enumerate(qlanes):
                out.queue_start[i, p] = qs_start[k]
                out.queue_end[i, p] = queue[:, k].sum()
                out.arrivals[i, p] = arrivals[i]
                out.exits[i, p] = screened[i]
                out.exits[i, p, cap_reasons[0]] += expired[k]
            qstate = queue.sum(axis=0) if len(queue) else np.zeros(len(qlanes))
            if slanes:
                left = (
                    (
                        room
                        - admitted[qlanes].sum()
                        + cohort_w[qlanes].sum()
                        + cohort_l[qlanes].sum()
                    )
                    if not np.isinf(room)
                    else np.inf
                )
                want = np.array([arrivals[i] for i in slanes])
                got = split_slots(left, want, sim)
                for i, g in zip(slanes, got, strict=True):
                    admitted[i] = g
                    out.arrivals[i, p] = g
                    out.queue_start[i, p] = out.queue_end[i, p] = 0.0
                    out.exits[i, p] = 0.0
                _resolve_in_period(
                    {i: g for i, g in zip(slanes, got, strict=True)},
                    hz,
                    cohort_w,
                    cohort_l,
                    rng,
                )
            for i in live:
                lane = snap.lanes[i]
                out.admissions[i, p] = admitted[i]
                alive[i, p] = admitted[i] - cohort_w[i] - cohort_l[i]
                wins_a[i] += cohort_w[i]
                losses_a[i] += cohort_l[i]
                out.bookings_new[i, p] += (
                    _draw_dollars(int(cohort_w[i]), size[lane], rng)
                    if sim
                    else cohort_w[i] * size[lane].expected_dollars
                )
            for i in lanes:
                out.wins_new[i, p] = (
                    wins_a[i] - pipeline_wins[i] if snap.lanes[i] in demand else np.nan
                )
                out.wins_open[i, p] = pipeline_wins[i]
                out.losses[i, p] = (
                    losses_a[i] - entries[i]
                )  # net of the deals that came back
                out.open_end[i, p] = (
                    mass[book.lane[rows] == i].sum()
                    + alive[i].sum()
                    + ralive[:, i].sum()
                )
        if not sim:
            for i, rate in reo.rates.items():
                mine = np.flatnonzero(book.lane == i)
                share = _entry_shares(rate, i, calendar)  # (loss period, entry period)
                after = deal_lose[mine] @ share @ reopen_win[i]
                out.open_deals.win_prob_after_reopen[mine] = after
                out.open_deals.expected_bookings_after_reopen[mine] = (
                    after * amount[mine, None]
                )
        # lanes with no future: their new-production arrays stay NaN; the pipeline's stay as computed
        for i in lanes:
            if snap.lanes[i] not in demand:
                out.bookings_new[i] = np.nan
    if out.unidentified.sum() > 0:
        flags.append(
            (
                "assumed_tail",
                "*",
                f"{out.unidentified.sum():.1f} deal-months were past the evidence: they followed the same cell's pooled curves above them, then the lane's creation curve's conditional hazards, then a constant hazard equal to the mean over the last supported quarter of the longest curve (assumed, not estimated)",
            )
        )
    out.unavailable = unavailable
    out.flags = flags
    out.fills = fills
    out.floors = floors
    out.filled_new = filled_new
    out.filled_open = filled_open
    return out
