"""estimate(): assemble the evidence AssumptionSet as of T with knowledge K.

For every lane (or team, or role) and kind it has inputs for it returns a typed
payload with provenance: event count, exposure, the parent it was pooled toward,
the pooling weight, T, K and completeness. Where an input is masked the payload is
`Unestimated` with the status and the reason; where an input is a lower bound
(demand arrivals) the estimate is returned but marked incomplete, with the note.
Nothing is guessed. Spend response is a placeholder (`not_estimated`).

Which kind a lane gets is decided by its `source` member (see `EstimateOptions`):
Outbound lanes are BDR-driven, SelfSourced lanes AE-driven, Partner and Unknown
lanes have no driver and get a run rate, the rest are MQL-driven (conversion).
"""

import dataclasses
from dataclasses import dataclass, field

import numpy as np

from engine.harness.contract.keys import parse_lane_key
from engine.harness.contract.snapshot import WON, DealObservations, Snapshot

from .assumptions import (
    AeSelfSourcing,
    Assumption,
    AssumptionSet,
    Attrition,
    BdrOutput,
    DealSize,
    Heads,
    LargeDeals,
    MqlConversion,
    Provenance,
    Ramp,
    RunRate,
    Spend,
    SpendResponse,
    Timing,
    Unestimated,
    WinCell,
    WinProbability,
)
from .clock import add_months, check_clocks, iso_instant
from .incidence import IncidenceOptions, estimate_incidence
from .pooling import (
    Counts,
    Hierarchy,
    LargeDealRule,
    Moments,
    PoolOptions,
    pool_beta_binomial,
    pool_gamma_poisson,
    pool_incidence,
    pool_normal_mean,
    prepare_amounts,
)
from .roster import (
    MaskedSourcing,
    RampOptions,
    fit_attrition,
    fit_ramp,
    fit_slip,
    people_at,
    requisition_starts,
    sourcing_table,
    tenured_rate,
)
from .workload import CeilingOptions, estimate_ceilings

DAY = np.timedelta64(1, "D")
Z95 = 1.959964
ROLE_OF_SOURCE = {
    "Outbound": "bdr",
    "SelfSourced": "ae_self",
    "Partner": "run_rate",
    "Unknown": "run_rate",
}


@dataclass(frozen=True)
class EstimateOptions:
    incidence: IncidenceOptions = field(default_factory=IncidenceOptions)
    pool: PoolOptions = field(default_factory=PoolOptions)
    large_deals: LargeDealRule = field(default_factory=LargeDealRule)
    ceiling: CeilingOptions = field(default_factory=CeilingOptions)
    ramp: RampOptions = field(default_factory=RampOptions)
    recent_months: int = 12  # window of rates and conversion
    mature_months: int = 2  # MQL conversion leaves the newest months out
    size_months: int = 24  # won deals counted for deal size
    attrition_months: int = 24
    author: str = "estimate"
    source_dimension: str = "source"
    segment_dimension: str = "segment"
    lane_roles: dict[str, str] | None = None  # lane -> mql | bdr | ae_self | run_rate


class _Ctx:
    def __init__(self, snapshot, as_of, known_at, hierarchy, options):
        self.snap, self.opt, self.h = snapshot, options, hierarchy
        self.T, self.K = check_clocks(as_of, known_at)
        self.as_of, self.known = str(self.T), iso_instant(self.K)
        ended = [i for i, m in enumerate(snapshot.months) if _month_end(m) <= self.T]
        self.ended = ended
        self.recent = ended[-options.recent_months :]
        self.mature = ended[: max(0, len(ended) - options.mature_months)][
            -options.recent_months :
        ]

    def prov(
        self,
        count,
        exposure,
        parent=None,
        weight=None,
        complete=True,
        method="",
        note="",
    ):
        return Provenance(
            float(count),
            float(exposure),
            parent,
            weight,
            self.as_of,
            self.known,
            "complete" if complete else "incomplete",
            method,
            note,
        )

    def make(self, kind, lane, payload, provenance) -> Assumption:
        return Assumption(
            kind,
            lane,
            payload,
            self.as_of,
            None,
            "evidence",
            self.opt.author,
            self.known,
            provenance,
        )

    def unestimated(self, kind, lane, reason, status="unavailable") -> Assumption:
        return self.make(
            kind,
            lane,
            Unestimated(status, reason),
            self.prov(0, 0, complete=False, note=reason),
        )

    def role(self, lane: str) -> str:
        if self.opt.lane_roles and lane in self.opt.lane_roles:
            return self.opt.lane_roles[lane]
        return ROLE_OF_SOURCE.get(
            parse_lane_key(lane).get(self.opt.source_dimension, ""), "mql"
        )


def _month_end(label: str) -> np.datetime64:
    return add_months(np.datetime64(f"{label}-01"), 1) - DAY


def _pooled(est, lane):
    return est.estimates.get(lane)


def _interval(value: float, sd: float) -> tuple[float, float]:
    return max(0.0, value - Z95 * sd), value + Z95 * sd


# ---- win probability and timing --------------------------------------------------------


def _cell(own, pe, stage, age) -> WinCell:
    est = pe.estimate
    return WinCell(
        stage,
        age,
        est.p_win if est.supported else None,
        est.p_win_horizon,
        est.horizon_days,
        est.timing,
        round(own.wins) if own else 0,
        round(own.losses) if own else 0,
        round(own.censored) if own else 0,
        round(est.n),
        est.effective_n,
        pe.weight,
        est.p_loss if est.supported else None,
        est.survival_at_support if est.supported else None,
        est.support_end,
        est.incidence,
        round(est.n_deals),
    )


def _informative(own, pe) -> bool:
    """A cell with no data of its own and no supported curve above it says nothing, not zero."""
    return own is not None or pe.estimate.supported


def _win_and_timing(ctx: _Ctx, deals: DealObservations | None) -> list[Assumption]:
    lanes = ctx.snap.lanes
    if deals is None:
        why = "no deal observations given"
        return [
            ctx.unestimated(k, lane, why)
            for lane in lanes
            for k in ("win_probability", "timing")
        ]
    if not set(deals.lanes) <= set(lanes):
        raise ValueError(
            f"deal lanes not in the snapshot: {sorted(set(deals.lanes) - set(lanes))}"
        )
    inc = ctx.opt.incidence
    table = estimate_incidence(deals, ctx.T, ctx.K, inc)

    def pool(estimates):
        return pool_incidence(
            {ln: e.sample for ln, e in estimates.items()},
            ctx.h,
            inc.horizon_days,
            inc.min_at_risk,
            ctx.opt.pool,
            {ln: e.n_deals for ln, e in estimates.items()},
        )

    cells = sorted({(st, ag) for _, st, ag in table.cells})
    stages = sorted({st for _, st in table.stages})
    cell_pool = {
        c: pool({ln: e for (ln, st, ag), e in table.cells.items() if (st, ag) == c})
        for c in cells
    }
    stage_pool = {
        s: pool({ln: e for (ln, st), e in table.stages.items() if st == s})
        for s in stages
    }
    creation = pool(table.creation)
    complete = bool(np.all(deals.stage_history_complete))
    note = "" if complete else "some deals have incomplete stage history"
    out = []
    for lane in lanes:
        made = creation.estimates.get(lane)
        if made is None:
            out.append(
                ctx.unestimated(
                    "win_probability",
                    lane,
                    "no deals created in the window, here or above",
                )
            )
            out.append(
                ctx.unestimated(
                    "timing", lane, "no deals created in the window, here or above"
                )
            )
            continue
        own = table.creation.get(lane)
        win_cells = tuple(
            _cell(
                table.cells.get((lane, st, ag)),
                cell_pool[(st, ag)].estimates[lane],
                st,
                ag,
            )
            for st, ag in cells
            if lane in cell_pool[(st, ag)].estimates
            and _informative(
                table.cells.get((lane, st, ag)), cell_pool[(st, ag)].estimates[lane]
            )
        )
        by_stage = tuple(
            (s, stage_pool[s].estimates[lane].estimate.timing)
            for s in stages
            if lane in stage_pool[s].estimates
            and stage_pool[s].estimates[lane].estimate.timing
        )
        prov = ctx.prov(
            own.wins if own else 0,
            own.n if own else 0,
            made.parent,
            made.weight,
            complete,
            "aalen-johansen incidence from creation; stage and age cells pooled along the hierarchy",
            note,
        )
        out.append(
            ctx.make(
                "win_probability",
                lane,
                WinProbability(win_cells, _cell(own, made, None, None)),
                prov,
            )
        )
        out.append(
            ctx.make("timing", lane, Timing(made.estimate.timing, by_stage), prov)
        )
    return out


# ---- deal size -----------------------------------------------------------------------------


def won_amounts(
    deals: DealObservations, as_of, known_at, months: int
) -> dict[str, np.ndarray]:
    """Dollars of each deal won in the trailing window, by the lane it was in at the close, as known at K."""
    T, K = check_clocks(as_of, known_at)
    first = add_months(T, -months)
    spell = np.flatnonzero(
        (deals.spell_outcome == WON)
        & (deals.spell_end > first)
        & (deals.spell_end <= T)
        & (deals.spell_end_recorded_at <= K)
    )
    out: dict[str, list[float]] = {}
    for r in spell:
        d, end = deals.spell_deal[r], deals.spell_end[r]
        a0, a1 = np.searchsorted(deals.amount_deal, [d, d + 1])
        l0, l1 = np.searchsorted(deals.lane_deal, [d, d + 1])
        seen_amount = np.flatnonzero(
            (deals.amount_effective[a0:a1] < (end + DAY).astype("datetime64[s]"))
            & (deals.amount_recorded[a0:a1] <= K)
        )
        seen_lane = np.flatnonzero(
            (deals.lane_valid_from[l0:l1] <= end) & (deals.lane_recorded_at[l0:l1] <= K)
        )
        if len(seen_amount) == 0 or len(seen_lane) == 0:
            continue
        lane = deals.lanes[int(deals.lane_index[l0 + seen_lane[-1]])]
        out.setdefault(lane, []).append(
            deals.amount_cents[a0 + seen_amount[-1]] / 100.0
        )
    return {k: np.array(v) for k, v in out.items()}


def _deal_size(ctx: _Ctx, deals: DealObservations | None) -> list[Assumption]:
    if deals is None:
        return [
            ctx.unestimated("deal_size", lane, "no deal observations given")
            for lane in ctx.snap.lanes
        ]
    values = won_amounts(deals, ctx.T, ctx.K, ctx.opt.size_months)
    if not values:
        return [
            ctx.unestimated("deal_size", lane, "no won deals in the window")
            for lane in ctx.snap.lanes
        ]
    moments, report, uncapped = prepare_amounts(values, ctx.opt.large_deals)
    pooled = pool_normal_mean(moments, ctx.h, ctx.opt.pool)
    rule, threshold = ctx.opt.large_deals, next(iter(report.values())).threshold_dollars
    out = []
    for lane in ctx.snap.lanes:
        pe = _pooled(pooled, lane)
        if pe is None:
            out.append(ctx.unestimated("deal_size", lane, "no won deals here or above"))
            continue
        own = moments.get(lane)
        everyone = sum(moments.values(), Moments(0, 0.0, 0.0))
        spread = own if own and own.var else everyone
        payload = DealSize(
            pe.value,
            float(np.sqrt(spread.var or 0.0)),
            pe.sd,
            uncapped.get(lane, pe.value),
            report.get(lane, LargeDeals(rule.treatment, threshold, 0, 0.0)),
        )
        out.append(
            ctx.make(
                "deal_size",
                lane,
                payload,
                ctx.prov(
                    own.n if own else 0,
                    own.n if own else 0,
                    pe.parent,
                    pe.weight,
                    method="arithmetic mean of won amounts, normal on the mean",
                ),
            )
        )
    return out


# ---- demand: MQL conversion, spend -----------------------------------------------------------


def _mql(ctx: _Ctx) -> list[Assumption]:
    s, idx = ctx.snap, ctx.mature
    lower = [n for n in ("arrivals", "mqls") if getattr(s, n).bound == "lower_bound"]
    data: dict[str, Counts] = {}
    out: list[Assumption] = [
        ctx.unestimated(
            "mql_lag",
            lane,
            "needs linked MQL-to-offer pairs at lead level; the snapshot carries monthly totals only",
        )
        for lane in s.lanes
    ]
    why: dict[str, str] = {}
    for i, lane in enumerate(s.lanes):
        if ctx.role(lane) != "mql":
            why[lane] = f"{lane} is not MQL-driven (its source has no MQL step)"
            continue
        gone = [
            n
            for n in ("arrivals", "mqls")
            if not idx or getattr(s, n).missing[i, idx].any()
        ]
        if gone:
            why[lane] = f"{', '.join(gone)} masked or missing in the window"
            continue
        mqls, arrivals = (
            float(s.mqls.values[i, idx].sum()),
            float(s.arrivals.values[i, idx].sum()),
        )
        if mqls == 0:
            why[lane] = "no MQLs in the window: this lane's demand is not MQL-driven"
            continue
        data[lane] = Counts(arrivals, mqls)
    if data:
        probability = all(c.count <= c.exposure for c in data.values())
        pooled = (pool_beta_binomial if probability else pool_gamma_poisson)(
            data, ctx.h, ctx.opt.pool
        )
        basis = "probability" if probability else "offers_per_mql"
    note = f"{', '.join(lower)} is a lower_bound" if lower else ""
    for lane in s.lanes:
        pe = _pooled(pooled, lane) if data else None
        if lane in why or pe is None:
            out.append(
                ctx.unestimated(
                    "mql_conversion", lane, why.get(lane, "no MQL data here or above")
                )
            )
            continue
        out.append(
            ctx.make(
                "mql_conversion",
                lane,
                MqlConversion(pe.value, basis),
                ctx.prov(
                    pe.count,
                    pe.exposure,
                    pe.parent,
                    pe.weight,
                    not lower,
                    f"{basis}: offered demand episodes over MQLs, mature months only",
                    note,
                ),
            )
        )
    return out


def _spend(ctx: _Ctx) -> list[Assumption]:
    s, idx = ctx.snap, ctx.recent
    out = []
    for i, lane in enumerate(s.lanes):
        if not idx or s.spend_cents.missing[i, idx].any():
            out.append(
                ctx.unestimated(
                    "spend",
                    lane,
                    "spend_cents is masked: lane-level spend is not observable",
                )
            )
        else:
            schedule = tuple(
                (s.months[m], int(s.spend_cents.values[i, m])) for m in idx
            )
            out.append(
                ctx.make(
                    "spend",
                    lane,
                    Spend(schedule),
                    ctx.prov(
                        sum(c for _, c in schedule),
                        len(idx),
                        method="trailing monthly schedule",
                    ),
                )
            )
        out.append(
            ctx.make(
                "spend_response",
                lane,
                SpendResponse(),
                ctx.prov(0, 0, complete=False, note="not estimated in this tranche"),
            )
        )
    return out


# ---- sourcing rates ------------------------------------------------------------------------------


def _rates(ctx: _Ctx) -> list[Assumption]:
    s, idx = ctx.snap, ctx.recent
    segdim = ctx.opt.segment_dimension
    out: list[Assumption] = []
    tables: dict[tuple, object] = {}
    per_kind: dict[str, dict[str, Counts]] = {"bdr": {}, "ae_self": {}, "run_rate": {}}
    problems: dict[tuple[str, str], str] = {}
    for i, lane in enumerate(s.lanes):
        role = ctx.role(lane)
        if role == "mql":
            continue
        if role == "run_rate":
            if not idx or s.opportunities_created.missing[i, idx].any():
                problems[(role, lane)] = "opportunities_created is masked in the window"
            else:
                per_kind[role][lane] = Counts(
                    float(s.opportunities_created.values[i, idx].sum()), float(len(idx))
                )
            continue
        person_role, segment = (
            ("BDR" if role == "bdr" else "AE"),
            parse_lane_key(lane).get(segdim),
        )
        key = (person_role, segment)
        if key not in tables:
            try:
                tables[key] = sourcing_table(
                    s, ctx.T, ctx.K, person_role, segment=segment
                )
            except MaskedSourcing as masked:
                tables[key] = str(masked)
        table = tables[key]
        if isinstance(table, str):
            problems[(role, lane)] = table
            continue
        rows = [m for m in idx if m in {w[0] for w in table.window}]
        count, months = tenured_rate(table, rows)
        if months == 0:
            problems[(role, lane)] = (
                f"no tenured {person_role} person-months in the window to measure a ramped rate"
            )
            continue
        per_kind[role][lane] = Counts(count, months)
    kinds = {
        "bdr": ("bdr_output", BdrOutput),
        "ae_self": ("ae_self_sourcing", AeSelfSourcing),
        "run_rate": ("run_rate", RunRate),
    }
    for role, (kind, payload_type) in kinds.items():
        data = per_kind[role]
        pooled = pool_gamma_poisson(data, ctx.h, ctx.opt.pool) if data else None
        for lane in s.lanes:
            if ctx.role(lane) != role:
                continue
            pe = _pooled(pooled, lane) if pooled else None
            if pe is None or (role, lane) in problems:
                out.append(
                    ctx.unestimated(
                        kind, lane, problems.get((role, lane), "no data here or above")
                    )
                )
                continue
            low, high = _interval(pe.value, pe.sd)
            note = (
                "per tenured person-month (13th tenure month on)"
                if role != "run_rate"
                else "opportunities per month, trailing"
            )
            out.append(
                ctx.make(
                    kind,
                    lane,
                    payload_type(pe.value, low, high),
                    ctx.prov(
                        pe.count,
                        pe.exposure,
                        pe.parent,
                        pe.weight,
                        method="gamma-poisson with exposure",
                        note=note,
                    ),
                )
            )
    return out


# ---- capacity, ramp, heads, attrition -----------------------------------------------------------------


def _capacity(ctx: _Ctx) -> list[Assumption]:
    out = []
    for team, res in estimate_ceilings(ctx.snap, ctx.T, ctx.K, ctx.opt.ceiling).items():
        p = res.payload
        out.append(
            ctx.make(
                "carrying_ceiling",
                team,
                p,
                ctx.prov(
                    p.binding_months,
                    p.months_used,
                    res.parent,
                    res.weight,
                    res.completeness == "complete",
                    f"upper {p.quantile:.0%} tail of open deals per ramped AE",
                    p.reason,
                ),
            )
        )
    return out


def _people(ctx: _Ctx, roster) -> list[Assumption]:
    out = []
    roles = sorted(
        {p.role for p in people_at(roster, ctx.T, ctx.K) if p.role in ("AE", "BDR")}
    )
    since = str(add_months(ctx.T, -ctx.opt.attrition_months))
    for role in roles:
        lane = f"role={role}"
        fit = fit_ramp(
            ctx.snap, ctx.T, ctx.K, dataclasses.replace(ctx.opt.ramp, role=role)
        )
        if fit.weights is None:
            out.append(ctx.unestimated("ramp", lane, fit.reason))
        else:
            out.append(
                ctx.make(
                    "ramp",
                    lane,
                    Ramp(
                        role,
                        fit.weights,
                        fit.ranges,
                        fit.source,
                        fit.reps_observed,
                        fit.reps_tenured,
                        fit.reason,
                    ),
                    ctx.prov(
                        fit.reps_observed,
                        fit.reps_tenured,
                        complete=fit.source == "fitted",
                        method="sourced per tenure month over tenured peers, credited to the sourcing person",
                        note=fit.reason,
                    ),
                )
            )
        try:
            att = fit_attrition(roster, ctx.T, ctx.K, since, role)
        except ValueError as why:
            out.append(ctx.unestimated("attrition", lane, str(why)))
            continue
        out.append(
            ctx.make(
                "attrition",
                lane,
                Attrition(att.hazard, att.low95, att.high95),
                ctx.prov(
                    att.departures,
                    att.person_months,
                    method="departures per person-month, Poisson interval",
                ),
            )
        )
    slip = fit_slip(roster, ctx.T, ctx.K)
    reqs = ctx.snap.pending_requisitions
    note = (
        ""
        if slip
        else "too little planned-versus-actual history for a slip: planned starts shown unslipped"
    )
    out.append(
        ctx.make(
            "heads",
            "*",
            Heads(requisition_starts(reqs, slip, ctx.T), slip),
            ctx.prov(
                len(slip.samples) if slip else 0,
                len(reqs),
                complete=slip is not None,
                method="planned start plus fitted slip",
                note=note,
            ),
        )
    )
    return out


def estimate(
    snapshot: Snapshot,
    deals: DealObservations | None,
    roster,
    hierarchy: Hierarchy | None,
    as_of,
    known_at,
    options: EstimateOptions = EstimateOptions(),
) -> AssumptionSet:
    """The evidence AssumptionSet as of T with knowledge K."""
    h = hierarchy or Hierarchy({lane: "*" for lane in snapshot.lanes} | {"*": None})
    missing = [lane for lane in snapshot.lanes if lane not in h.parent]
    if missing:
        raise ValueError(f"lanes not in the hierarchy: {missing}")
    if roster is not None and roster is not snapshot.roster:
        snapshot = dataclasses.replace(snapshot, roster=roster)
    ctx = _Ctx(snapshot, as_of, known_at, h, options)
    parts = (
        _win_and_timing(ctx, deals),
        _deal_size(ctx, deals),
        _mql(ctx),
        _spend(ctx),
        _rates(ctx),
        _capacity(ctx),
        _people(ctx, snapshot.roster),
    )
    return AssumptionSet("evidence", tuple(a for part in parts for a in part))
