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

from dataclasses import dataclass, field

import numpy as np

from .admission import age, serve, split_slots
from .assumptions import (
    AeSelfSourcing,
    Attrition,
    BdrOutput,
    CarryingCeiling,
    DealSize,
    Heads,
    LoadStretch,
    OffersPerMql,
    Ramp,
    RunRate,
    WinProbability,
)
from .inputs import Prepared
from .pipeline import creation_curves, pipeline_curves
from .projection import positions_at, project
from .roster import RampCurve

EPS = 1e-12


def stretch_factor(load, knot, slope, reference_excess):
    """How fast stages move relative to the fitted baseline: exp(-slope x (excess - baseline excess)),
    excess = max(0, load - knot). One at the baseline's own excess; below one when the team is busier."""
    return float(np.exp(-slope * (max(0.0, load - knot) - reference_excess)))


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


def _payload(res, kind, lane):
    a = res.assumptions.get((kind, lane))
    return None if a is None else a.payload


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

    # ---- what each lane's future production needs, lane by lane -------------------------------------
    winp = {}
    for i, lane in enumerate(snap.lanes):
        p = _payload(res, "win_probability", lane)
        winp[lane] = p if isinstance(p, WinProbability) else None
    size = {lane: _payload(res, "deal_size", lane) for lane in snap.lanes}
    ceilings, blocked = (
        {},
        {},
    )  # team -> capacity ceiling (None: unconstrained) / why the team is unavailable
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
            blocked[team] = _why("carrying_ceiling", team, c)
    attrition_of, roles_blind = {}, {}
    for role in ("AE", "BDR"):
        a = _payload(res, "attrition", f"role={role}")
        if isinstance(a, Attrition):
            attrition_of[role] = a.monthly_hazard
        else:
            roles_blind[role] = _why("attrition", f"role={role}", a)
    ramps = {}
    for role in ("AE", "BDR"):
        r = _payload(res, "ramp", f"role={role}")
        ramps[role] = RampCurve(r.weights) if isinstance(r, Ramp) else None
    heads_payload = _payload(res, "heads", "*")
    reqs = heads_payload.requisitions if isinstance(heads_payload, Heads) else ()
    reqs_unknown = (
        None if isinstance(heads_payload, Heads) else _why("heads", "*", heads_payload)
    )
    team_set = set(snap.teams)
    if reqs_unknown and snap.pending_requisitions:
        for r in snap.pending_requisitions:
            if r.team in team_set:
                blocked.setdefault(
                    r.team,
                    f"{reqs_unknown}: pending requisition {r.req_id} has no start distribution",
                )
    for role, why in roles_blind.items():
        if role == "AE":
            for team in snap.teams:
                blocked.setdefault(team, why)

    positions, pflags = positions_at(
        [a for a in prep.people if a.role in attrition_of],
        [r for r in reqs if r.role in attrition_of],
        prep.as_of,
    )
    flags += [("requisition", "*", m) for m in pflags]
    proj = project(
        positions, periods, attrition_of, prep.options.carry_ramp, ramps, rng
    )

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

    # ---- per lane: monthly demand, and why a lane cannot have a future ----------------------------
    demand = {}  # lane -> arrivals per period (before screening)
    screen_share = {}
    lane_why: dict[str, str] = {}
    for i, lane in enumerate(snap.lanes):
        team = snap.lane_team[i]
        shares = np.array([p.share for p in periods])
        override = (opt.arrivals or {}).get(lane)
        if team in blocked:
            lane_why[lane] = blocked[team]
        elif winp[lane] is None or winp[lane].creation is None:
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
                opm = _payload(res, "offers_per_mql", lane)
                if not isinstance(opm, OffersPerMql):
                    lane_why[lane] = _why("offers_per_mql", lane, opm)
                    continue
                level, how = (opt.mql_schedule or {}).get(lane), "given"
                if level is not None:
                    monthly = np.asarray(level, dtype=float)[:P]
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
            elif role == "run_rate":
                rr = _payload(res, "run_rate", lane)
                if not isinstance(rr, RunRate):
                    lane_why[lane] = _why("run_rate", lane, rr)
                    continue
                demand[lane] = np.full(P, rr.per_month) * shares
            else:
                kind = "bdr_output" if role == "bdr" else "ae_self_sourcing"
                rate = _payload(res, kind, lane)
                if not isinstance(rate, BdrOutput | AeSelfSourcing):
                    lane_why[lane] = _why(kind, lane, rate)
                    continue
                person = "BDR" if role == "bdr" else "AE"
                if person in roles_blind:
                    lane_why[lane] = roles_blind[person]
                    continue
                seg = rate.segment
                arrs = [
                    v
                    for (r, s), v in proj.sourcing.items()
                    if r == person and (seg in (None, "*") or s == seg)
                ]
                exposure = np.sum(arrs, axis=0) if arrs else np.zeros(P)
                if np.isnan(exposure).any():
                    lane_why[lane] = (
                        f"the {person} ramp is not estimated and hires still ramping are projected: sourcing exposure is not known"
                    )
                    continue
                demand[lane] = rate.rate * exposure
        if lane in demand and role_of[lane] == "mql":
            share, why = prep.screen[i]
            if share is None:
                lane_why[lane] = f"screening share: {why}"
                demand.pop(lane, None)
            else:
                screen_share[lane] = share
    unavailable.update(lane_why)

    # ---- the loop, team by team ---------------------------------------------------------------------
    book = prep.book
    amount = book.amount.copy()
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
    ccurves = creation_curves(winp, snap.lanes)
    cap_reasons = prep.capacity_reasons or [0]
    wait = opt.queue_max_wait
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
        clock = np.zeros(P + 1)
        mid = np.zeros(P)
        qstate = prep.queue0[:, qlanes].sum(axis=0) if wait else np.zeros(len(qlanes))
        np.zeros((L, P))
        alive = np.zeros((L, P))
        for p, per in enumerate(periods):
            lane_open = np.zeros(L)
            for i in lanes:
                lane_open[i] = mass[book.lane[rows] == i].sum() + alive[i].sum()
            out.open_start[lanes, p] = lane_open[lanes]
            load = lane_open[lanes].sum() / max(ramped[p], 1.0)
            speed = stretch_factor(load, knot, ls.slope, ref) if use_stretch else 1.0
            clock[p + 1] = clock[p] + per.days * speed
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
                ln = book.lane[idx]
                np.add.at(wins_a, ln, d_w)
                np.add.at(losses_a, ln, d_l)
                np.add.at(out.bookings_open[:, p], ln, d_w * amount[idx])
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
            pipeline_wins = np.zeros(L)
            if len(rows):
                np.add.at(pipeline_wins, book.lane[rows[has_curve]], d_w)
            room = (
                np.inf
                if np.isinf(cap[p])
                else max(
                    0.0,
                    cap[p]
                    - lane_open[lanes].sum()
                    + wins_a[lanes].sum()
                    + losses_a[lanes].sum(),
                )
            )
            # -- demand
            arrivals = np.zeros(L)
            for i in live:
                lam = demand[snap.lanes[i]][p]
                arrivals[i] = float(rng.poisson(lam)) if sim else lam
            screened = np.zeros((L, R))
            new = np.zeros(len(qlanes))
            for k, i in enumerate(qlanes):
                share = screen_share.get(snap.lanes[i])
                if share is not None and share.sum() > 0:
                    if sim:
                        total = rng.binomial(int(arrivals[i]), min(share.sum(), 1.0))
                        split = (
                            rng.multinomial(total, share / share.sum())
                            if total
                            else np.zeros(R)
                        )
                        screened[i] = split
                    else:
                        screened[i] = arrivals[i] * share
                new[k] = arrivals[i] - screened[i].sum()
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

            admitted_q, queue_left, new_left = serve(room, queue, new, sim)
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
            expired, queue = age(queue_left, new_left, wait)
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
                out.losses[i, p] = losses_a[i]
                out.open_end[i, p] = mass[book.lane[rows] == i].sum() + alive[i].sum()
        # lanes with no future: their new-production arrays stay NaN; the pipeline's stay as computed
        for i in lanes:
            if snap.lanes[i] not in demand:
                out.bookings_new[i] = np.nan
    out.unavailable = unavailable
    out.flags = flags
    return out
