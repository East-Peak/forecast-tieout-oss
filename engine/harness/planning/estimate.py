"""estimate(): assemble the evidence AssumptionSet as of T with knowledge K.

For every lane (or team, or role) and kind it has inputs for it returns a typed
payload with provenance: event count, exposure, the parent it was pooled toward,
the pooling weight, T, K and completeness. Where an input is masked the payload is
`Unestimated` with the status and the reason; where an input is a lower bound the
estimate is returned but marked incomplete, with the note. Nothing is guessed.

`estimate` gives the point estimates. `estimate_draws` gives replicate evidence sets from
a clustered bootstrap: whole deals are resampled with replacement within lane, persons are
resampled for roster-based quantities, months are resampled in blocks for monthly-flow
quantities, and everything is refitted per replicate, pooling included, except that the deal-size
shrinkage weights and large-deal thresholds are held at the point estimate's values, so the
ranges are conditional on them. Replicates keep
deal identity, shared parents and the dependence between kinds; they are an uncertainty
device, not a coherent posterior.

The kind a lane gets comes from its `source` member through `EstimateOptions.source_roles`
(an unlisted source is an error naming the lane, not a default).
"""

import dataclasses
from dataclasses import dataclass, field
from datetime import date

import numpy as np

from engine.harness.contract.keys import parse_lane_key
from engine.harness.contract.snapshot import (
    WON,
    DealObservations,
    Measure,
    RosterObservation,
    RosterObservations,
    Snapshot,
)

from .amounts import booked_to_recorded
from .assumptions import (
    AeSelfSourcing,
    Assumption,
    AssumptionSet,
    Attrition,
    BdrOutput,
    DealSize,
    Heads,
    LargeDeals,
    LoadStretch,
    OffersPerMql,
    Provenance,
    Ramp,
    ReopenRate,
    RunRate,
    Spend,
    SpendResponse,
    Timing,
    Unestimated,
    WinCell,
    WinProbability,
)
from .clock import add_months, check_clocks, iso_instant
from .demand import exit_shares, fit_demand
from .incidence import IncidenceOptions, estimate_incidence
from .pooling import (
    STRENGTH_CHOICES,
    Counts,
    Hierarchy,
    LargeDealRule,
    Moments,
    PooledSet,
    PoolOptions,
    large_thresholds,
    pool_beta_binomial,
    pool_gamma_poisson,
    pool_incidence,
    pool_normal_mean,
    split_large,
)
from .priors import INCIDENCE_INTERVAL_DAYS, REOPEN_INTERVALS
from .reopen import reopen_counts
from .roster import (
    MaskedSourcing,
    RampOptions,
    assignments_at,
    fit_attrition,
    fit_ramp,
    fit_replacement,
    person_months,
    requisition_starts,
    tenured_rate,
    to_day,
)
from .stretch import LoadOptions, estimate_load_stretch
from .workload import CeilingOptions, CeilingResult, estimate_ceilings

DAY = np.timedelta64(1, "D")
Z95 = 1.959964
SOURCE_ROLES = {
    "Paid": "mql",
    "Events": "mql",
    "Inbound": "mql",
    "ABM": "mql",
    "Outbound": "bdr",
    "SelfSourced": "ae_self",
    "Partner": "run_rate",
    "Unknown": "run_rate",
}
ALL_KINDS = None

# The pooling families, named by the assumption kind each estimates: each is one place that calls a pool
# with its own prior strengths, so a choice of strength can move one at a time.
#   win_probability   win and timing (pool_incidence over cells, stages and creation)  -> win_rate, sales_cycle_median
#   deal_size         the large-deal share (beta-binomial); the size means are normal means by moments,
#                     which have no strength to vary                                    -> average_deal
#   reopen            reopening of lost deals, by interval since the loss (beta-binomial)  -> no plan metric
#   offers_per_mql    the same-month offers-per-MQL flow ratio (gamma-Poisson)           -> mql_to_opportunity
#   bdr_output        BDR opportunities per tenured person-month (gamma-Poisson)         -> provisional_bdr_opps_per_ramped_month
#   ae_self_sourcing  AE self-sourcing per tenured person-month (gamma-Poisson)          -> provisional_ae_self_sourced_per_ramped_month
#   run_rate          opportunities per month of a run-rate lane (gamma-Poisson)         -> no plan metric
FAMILIES = (
    "win_probability",
    "deal_size",
    "reopen",
    "offers_per_mql",
    "bdr_output",
    "ae_self_sourcing",
    "run_rate",
)


@dataclass(frozen=True, repr=False)
class EstimateOptions:
    incidence: IncidenceOptions = field(default_factory=IncidenceOptions)
    pool: PoolOptions = field(default_factory=PoolOptions)
    large_deals: LargeDealRule = field(default_factory=LargeDealRule)
    ceiling: CeilingOptions = field(default_factory=CeilingOptions)
    load: LoadOptions = field(default_factory=LoadOptions)
    ramp: RampOptions = field(default_factory=RampOptions)
    recent_months: int = 12  # window of rates and flow ratios
    mature_months: int = 2  # the offers-per-MQL ratio leaves the newest months out
    size_months: int = 24  # won deals counted for deal size
    attrition_months: int = 24
    min_completed_hires: int = 5  # for a start-delay distribution
    share_smoothing: float = (
        1.0  # pseudo-opportunities per lane in the lane shares of a rate
    )
    block_months: int = 3  # block length when months are resampled
    author: str = "estimate"
    source_dimension: str = "source"
    segment_dimension: str = "segment"
    source_roles: dict[str, str] = field(default_factory=lambda: dict(SOURCE_ROLES))
    lane_roles: dict[str, str] | None = (
        None  # lane -> mql | bdr | ae_self | run_rate, overriding the source
    )
    kinds: tuple[str, ...] | None = None  # estimate only these kinds (None: all)
    strength_choices: dict[str, str] = field(
        default_factory=dict
    )  # pooling family -> best | interval_low | interval_high (absent: `pool.strength_choice`)

    def __post_init__(self):
        for family, choice in self.strength_choices.items():
            if family not in FAMILIES:
                raise ValueError(f"unknown pooling family {family!r}: {FAMILIES}")
            if choice not in STRENGTH_CHOICES:
                raise ValueError(
                    f"strength_choice for {family} must be one of {STRENGTH_CHOICES}, not {choice!r}"
                )

    def __repr__(self) -> str:
        """The default dataclass text, less `strength_choices` while empty: the text of an option set that
        moves no strength is what it was before the choices existed."""
        shown = [
            f"{f.name}={getattr(self, f.name)!r}"
            for f in dataclasses.fields(self)
            if f.name != "strength_choices" or self.strength_choices
        ]
        return f"EstimateOptions({', '.join(shown)})"


def _blocks(idx: list[int], rng: np.random.Generator, length: int) -> list[int]:
    """A circular block bootstrap of month indices: runs of `length` consecutive entries, to the same
    size. A run may start anywhere and wrap past the end, so every position is drawn equally often;
    starts limited to `0..n-length` would draw the window's edge months less, and bias anything that
    differs at the edges (a share whose newest months are still arriving, a seasonal factor)."""
    n = len(idx)
    if n == 0:
        return []
    length = max(1, min(length, n))
    out: list[int] = []
    while len(out) < n:
        start = int(rng.integers(0, n))
        out.extend(idx[(start + j) % n] for j in range(length))
    return out[:n]


@dataclass(frozen=True)
class PointFrame:
    """What a replicate holds at the point estimate's values, so that its spread measures resampling
    noise and not the instability of quantities the data cannot pin down:

    - `cuts`: each segment's large-deal cut (whether a segment has a large-deal component is a
      structural fact of the evidence, not something a resample may switch on);
    - `shrinkage`: the shrinkage of each pooled deal-size mean (see `pool_normal_mean`);
    - `strengths`: the prior strength of every count pool (beta-binomial and gamma-Poisson), by pool
      key then node. Refitting a strength from three or so siblings is nearly unidentified and, on
      resampled counts, biased upward in the rare-event share and the thin-segment rates. A node the
      point did not pool (no exposure there, or no parent value) is fitted in the replicate;
    - `roster`: the point's roster, before persons are resampled, from which the capacity fits (the
      carrying ceiling and the load stretch) read heads and load. Heads built from resampled persons
      carry bootstrap noise, load = stock / heads is then noisy in its regressor, and the stretch
      slope is attenuated and the ceiling raised; the deals and months of those fits stay resampled;
    - `ceilings`: the point's carrying-ceiling result for every team. Whether a team is capped is the
      point's answer in every replicate, and only the level varies: where the point did not estimate
      a ceiling the replicate keeps the point's result, reason included (a month drawn twice counts
      as two constrained months, so a replicate could otherwise identify a ceiling the point's
      evidence could not); where the point did, the replicate refits it from its resampled months
      and, if that refit is not estimated (too few constrained months among the months drawn),
      keeps the point's. An unidentified ceiling is read as no cap, so losing it would forecast
      those replicates with unlimited capacity.

    The ranges drawn from replicates are therefore conditional on these."""

    cuts: dict[str, float | None] | None = None
    shrinkage: dict[str, dict[str, tuple[float, float | None]]] = field(
        default_factory=dict
    )
    strengths: dict[str, dict[str, float]] = field(default_factory=dict)
    roster: RosterObservations | None = None
    ceilings: dict[str, CeilingResult] = field(default_factory=dict)  # by team


class _Ctx:
    def __init__(
        self, snapshot, as_of, known_at, hierarchy, options, rng=None, frame=None
    ):
        self.snap, self.opt, self.h = snapshot, options, hierarchy
        self.fit_log: dict[str, list] | None = None  # family -> the fits its pools made
        self.frame = frame  # a replicate's: what the point estimate fixed
        self.size_made: PointFrame | None = None  # what deal size fixed here
        self.strengths_made: dict[
            str, dict[str, float]
        ] = {}  # count pools' strengths here
        self.T, self.K = check_clocks(as_of, known_at)
        self.as_of, self.known = str(self.T), iso_instant(self.K)
        self.ended = [
            i for i, m in enumerate(snapshot.months) if _month_end(m) <= self.T
        ]
        recent = self.ended[-options.recent_months :]
        mature = self.ended[: max(0, len(self.ended) - options.mature_months)][
            -options.recent_months :
        ]
        self.recent_fixed = recent
        self.recent, self.mature, self.ceiling_months = recent, mature, None
        self.rng = rng
        # the months of a demand history: every closed month but the newest, whose counts still arrive
        self.history = self.ended[: max(0, len(self.ended) - options.mature_months)]
        self.history_draw = self.history
        if (
            rng is not None
        ):  # a replicate: monthly-flow quantities see a block resample of their months
            self.recent = _blocks(recent, rng, options.block_months)
            self.mature = _blocks(mature, rng, options.block_months)
            self.ceiling_months = np.array(
                _blocks(self.ended, rng, options.block_months), dtype=int
            )
            self.history_draw = _blocks(self.history, rng, options.block_months)

    @property
    def capacity_snap(self) -> Snapshot:
        """The snapshot the capacity fits read: in a replicate, with the point's roster (see `PointFrame`)."""
        roster = self.frame.roster if self.frame is not None else None
        return (
            self.snap
            if roster is None
            else dataclasses.replace(self.snap, roster=roster)
        )

    def want(self, *kinds: str) -> bool:
        return self.opt.kinds is None or any(k in self.opt.kinds for k in kinds)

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

    def pool(self, family: str, **over) -> PoolOptions:
        """The pool options of one family: the family's strength choice, and a log of its fits."""
        log = None if self.fit_log is None else self.fit_log.setdefault(family, [])
        choice = self.opt.strength_choices.get(family, self.opt.pool.strength_choice)
        return dataclasses.replace(
            self.opt.pool, strength_choice=choice, fit_log=log, **over
        )

    def count_pool(self, pool_fn, key: str, data, hierarchy, options) -> PooledSet:
        """A count pool (`pool_beta_binomial` or `pool_gamma_poisson`) under `key`, which no other pool
        shares: a replicate takes the strengths the point fitted under that key, and a point records them."""
        frame = self.frame
        held = frame.strengths.get(key) if frame else None
        pooled = pool_fn(data, hierarchy, options, held)
        self.strengths_made[key] = {
            node: e.prior_strength
            for node, e in pooled.estimates.items()
            if e.prior_strength is not None
        }
        return pooled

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
        source = parse_lane_key(lane).get(self.opt.source_dimension)
        if source not in self.opt.source_roles:
            raise ValueError(
                f"lane {lane!r}: source {source!r} has no declared role; add it to source_roles or lane_roles"
            )
        return self.opt.source_roles[source]

    def segment(self, lane: str) -> str:
        return parse_lane_key(lane).get(self.opt.segment_dimension, "*")


def _month_end(label: str) -> np.datetime64:
    return add_months(np.datetime64(f"{label}-01"), 1) - DAY


def _pooled(est, lane):
    return est.estimates.get(lane)


def _interval(value: float, sd: float) -> tuple[float, float]:
    return max(0.0, value - Z95 * sd), value + Z95 * sd


# ---- win probability and timing --------------------------------------------------------


def _ancestor_curves(pooled, node, own_end: int, h) -> tuple:
    """The same cell's curves above `node` in the hierarchy, nearest first, each kept only where it
    is supported further than every curve below it: the cell's own evidence ends where too few
    remain at risk, and the cell one level up is the same stage and age pooled over more deals."""
    out, reach = [], own_end
    for up in h.chain(node)[1:]:
        est = pooled.estimates.get(up)
        inc = est.estimate.incidence if est is not None else None
        if inc is not None and inc.support_end > reach:
            out.append(inc)
            reach = inc.support_end
    return tuple(out)


def _cell(own, pe, stage, age, ancestors=()) -> WinCell:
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
        ancestors,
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
            ctx.pool("win_probability"),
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
                _ancestor_curves(
                    cell_pool[(st, ag)],
                    lane,
                    cell_pool[(st, ag)].estimates[lane].estimate.support_end,
                    ctx.h,
                ),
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
            "aalen-johansen incidence from creation; stage and age cells pooled along the hierarchy; pooling strength fitted per cause and 30-day interval",
            "; ".join(x for x in (note, *made.notes) if x),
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
    deals: DealObservations, as_of, known_at, months: int, upto=None
) -> dict[str, np.ndarray]:
    """Dollars of each deal won in the trailing window of `months`, by the lane it was in at the
    close, as known at K. A win counts at its effective close date and only if recorded by K."""
    T, K = check_clocks(as_of, known_at)
    last = T if upto is None else min(T, upto)
    spell = np.flatnonzero(
        (deals.spell_outcome == WON)
        & (deals.spell_close_date > add_months(T, -months))
        & (deals.spell_close_date <= last)
        & (deals.spell_end_recorded_at <= K)
    )
    out: dict[str, list[float]] = {}
    for r in spell:
        d, end = deals.spell_deal[r], deals.spell_close_date[r]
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


def _deal_size(ctx: _Ctx, deals: DealObservations | None, upto) -> list[Assumption]:
    lanes = ctx.snap.lanes
    if deals is None:
        return [
            ctx.unestimated("deal_size", lane, "no deal observations given")
            for lane in lanes
        ]
    values = won_amounts(deals, ctx.T, ctx.K, ctx.opt.size_months, upto)
    ratios = booked_to_recorded(deals, ctx.T, ctx.K, ctx.opt.size_months, upto=upto)
    if not values:
        return [
            ctx.unestimated("deal_size", lane, "no won deals in the window")
            for lane in lanes
        ]
    frame = ctx.frame
    cuts = (
        frame.cuts
        if frame and frame.cuts is not None
        else large_thresholds(values, ctx.segment, ctx.opt.large_deals)
    )
    fixed = (lambda name: frame.shrinkage.get(name)) if frame else (lambda name: None)
    parts = split_large(values, ctx.segment, ctx.opt.large_deals, cuts)
    ordinary = {k: v.ordinary for k, v in parts.items() if v.ordinary.n}
    big = {k: v.large for k, v in parts.items() if v.large.n}
    pool = ctx.pool("deal_size")
    mean = pool_normal_mean(ordinary, ctx.h, pool, fixed("ordinary"))
    share = ctx.count_pool(
        pool_beta_binomial,
        "deal_size/share",
        {
            k: Counts(float(v.large.n), float(v.ordinary.n + v.large.n))
            for k, v in parts.items()
        },
        ctx.h,
        dataclasses.replace(pool, jeffreys_root=False),
    )
    large = pool_normal_mean(big, ctx.h, pool, fixed("large")) if big else None
    ratio = (
        pool_normal_mean(
            {k: Moments.of(v) for k, v in ratios.items()}, ctx.h, pool, fixed("ratio")
        )
        if ratios
        else None
    )
    ctx.size_made = PointFrame(
        cuts,
        {
            "ordinary": mean.shrinkage,
            "large": large.shrinkage if large else {},
            "ratio": ratio.shrinkage if ratio else {},
        },
    )
    out = []
    for lane in lanes:
        eo, es = _pooled(mean, lane), _pooled(share, lane)
        if eo is None or es is None:
            out.append(ctx.unestimated("deal_size", lane, "no won deals here or above"))
            continue
        el = _pooled(large, lane) if large else None
        own = parts.get(lane)
        n_own = own.ordinary.n + own.large.n if own else 0
        p_large = es.value
        large_mean = el.value if el else None
        expected = (1 - p_large) * eo.value + (
            p_large * large_mean if large_mean is not None else 0.0
        )
        spread = (own.ordinary if own and own.ordinary.var else None) or max(
            ordinary.values(), key=lambda m: m.n
        )
        report = LargeDeals(
            own.threshold if own else None,
            own.large.n if own else 0,
            own.large.total if own else 0.0,
            own.segment if own else ctx.segment(lane),
        )
        er = _pooled(ratio, lane) if ratio else None
        r_own = ratios.get(lane)
        r_spread = (
            Moments.of(r_own)
            if r_own is not None and len(r_own) > 1
            else max(
                (Moments.of(v) for v in ratios.values()),
                key=lambda m: m.n,
                default=None,
            )
        )
        payload = DealSize(
            expected,
            eo.value,
            float(np.sqrt(spread.var or 0.0)),
            eo.sd,
            p_large,
            large_mean,
            report,
            n_own,
            er.value if er else 1.0,
            float(np.sqrt(r_spread.var or 0.0)) if r_spread else 0.0,
            len(r_own) if r_own is not None else 0,
        )
        note = (
            f"large deals (above {report.threshold_dollars:,.0f}) are {report.count} of {n_own} wins here, "
            f"carried as a separate component"
            if report.threshold_dollars is not None
            else "no large-deal threshold: the segment has too few wins to define a median"
        )
        out.append(
            ctx.make(
                "deal_size",
                lane,
                payload,
                ctx.prov(
                    n_own,
                    n_own,
                    eo.parent,
                    eo.weight,
                    method="ordinary mean plus large-deal share and mean",
                    note=note,
                ),
            )
        )
    return out


# ---- reopening of lost deals -----------------------------------------------------------------------


def _reopen(ctx: _Ctx, deals: DealObservations | None) -> list[Assumption]:
    """The chance a lost deal reopens, by interval since the loss, pooled toward the parent lane
    in each interval (the root is the raw ratio, so an interval with no reopening anywhere is 0)."""
    lanes = ctx.snap.lanes
    if deals is None:
        return [
            ctx.unestimated("reopen", lane, "no deal observations given")
            for lane in lanes
        ]
    counts = reopen_counts(
        deals,
        ctx.T,
        ctx.K,
        lanes,
        ctx.opt.size_months,
        INCIDENCE_INTERVAL_DAYS,
        REOPEN_INTERVALS,
    )
    if not any(c.at_risk.any() for c in counts.values()):
        return [
            ctx.unestimated("reopen", lane, "no lost deals in the window")
            for lane in lanes
        ]
    pool = ctx.pool("reopen", jeffreys_root=False)
    pooled = []
    for k in range(REOPEN_INTERVALS):
        data = {
            lane: Counts(float(c.events[k]), float(c.at_risk[k]))
            for lane, c in counts.items()
            if c.at_risk[k] > 0
        }
        pooled.append(
            ctx.count_pool(pool_beta_binomial, f"reopen/{k}", data, ctx.h, pool)
            if data
            else None
        )
    out = []
    for lane in lanes:
        own = counts[lane]
        hazard = tuple(
            float(est.value) if p is not None and (est := _pooled(p, lane)) else 0.0
            for p in pooled
        )
        first = pooled[0] and _pooled(pooled[0], lane)
        out.append(
            ctx.make(
                "reopen",
                lane,
                ReopenRate(
                    hazard,
                    INCIDENCE_INTERVAL_DAYS,
                    int(own.at_risk[0]),
                    int(own.events.sum()),
                ),
                ctx.prov(
                    own.events.sum(),
                    own.at_risk.sum(),
                    first.parent if first else None,
                    first.weight if first else None,
                    method="reopening hazard per interval since the loss, pooled to the parent",
                ),
            )
        )
    return out


# ---- demand: offers per MQL, spend -----------------------------------------------------------

NO_PAIRS = "no linked lead-level pairs in the contract"


def _mql(ctx: _Ctx) -> list[Assumption]:
    s, idx = ctx.snap, ctx.mature
    out: list[Assumption] = []
    for lane in s.lanes:
        if ctx.want("mql_conversion"):
            out.append(ctx.unestimated("mql_conversion", lane, NO_PAIRS))
        if ctx.want("mql_lag"):
            out.append(ctx.unestimated("mql_lag", lane, NO_PAIRS))
    if not ctx.want("offers_per_mql"):
        return out
    lower = [n for n in ("arrivals", "mqls") if getattr(s, n).bound == "lower_bound"]
    data: dict[str, Counts] = {}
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
    pooled = (
        ctx.count_pool(
            pool_gamma_poisson,
            "offers_per_mql",
            data,
            ctx.h,
            ctx.pool("offers_per_mql"),
        )
        if data
        else None
    )
    note = (
        "a trailing flow ratio (arrivals over MQLs of the same months, newest months left out): assumes "
        "stationarity and a short MQL-to-offer lag, and counts re-offers of one lead"
        + (f"; {', '.join(lower)} is a lower_bound" if lower else "")
    )
    for lane in s.lanes:
        pe = _pooled(pooled, lane) if pooled else None
        if lane in why or pe is None:
            out.append(
                ctx.unestimated(
                    "offers_per_mql", lane, why.get(lane, "no MQL data here or above")
                )
            )
            continue
        out.append(
            ctx.make(
                "offers_per_mql",
                lane,
                OffersPerMql(pe.value),
                ctx.prov(
                    pe.count,
                    pe.exposure,
                    pe.parent,
                    pe.weight,
                    not lower,
                    "gamma-poisson on a flow ratio",
                    note,
                ),
            )
        )
    return out


def _demand(ctx: _Ctx) -> list[Assumption]:
    """Each MQL-driven lane's future volume: a damped trend or the trailing level, times month-of-year
    factors (see `demand`). A replicate refits the factors on block-resampled months."""
    s = ctx.snap
    mql = [i for i, lane in enumerate(s.lanes) if ctx.role(lane) == "mql"]
    out: list[Assumption] = []
    for i, lane in enumerate(s.lanes):
        if i not in mql:
            out.append(
                ctx.unestimated(
                    "demand_trend",
                    lane,
                    f"{lane} is not MQL-driven (its source has no MQL step)",
                )
            )
    if not mql:
        return out
    if not ctx.history:
        return out + [
            ctx.unestimated(
                "demand_trend", s.lanes[i], "no closed month in the history"
            )
            for i in mql
        ]
    teams = {t: k for k, t in enumerate(s.teams)}
    fits = fit_demand(
        s.mqls.values[mql].astype(float),
        ~s.mqls.missing[mql],
        s.months,
        [teams[s.lane_team[i]] for i in mql],
        ctx.history,
        s.months[ctx.ended[-1]],
        ctx.history_draw if ctx.rng is not None else None,
        ctx.rng,
    )
    lower = s.mqls.bound == "lower_bound"
    for i, fit in zip(mql, fits, strict=True):
        lane = s.lanes[i]
        if isinstance(fit, str):
            out.append(ctx.unestimated("demand_trend", lane, fit))
            continue
        fit = dataclasses.replace(fit, exit_share=exit_shares(s, i, ctx.recent))
        usable = [j for j in ctx.history if not s.mqls.missing[i, j]]
        pooled = {"lane": None, "team": s.lane_team[i], "all lanes": "*"}[fit.source]
        errors = (
            f"rolling-origin error of the trend {fit.err_trend:.1%} against {fit.err_level:.1%} for the "
            f"trailing level over {fit.n_origins} origins ({fit.choice_source})"
            if fit.err_trend is not None
            else "too few rolling origins on any series: the trailing level"
        )
        out.append(
            ctx.make(
                "demand_trend",
                lane,
                fit,
                ctx.prov(
                    s.mqls.values[i, usable].sum(),
                    len(usable),
                    pooled,
                    1.0
                    if pooled
                    else None,  # the slope and the factors are the pool's, the level the lane's
                    not lower,
                    "poisson log-linear trend times month-of-year factors, or the trailing level",
                    f"{fit.model} model, annual growth {np.expm1(fit.growth):+.1%}; {errors}"
                    + (f"; {fit.source} series carries the slope" if pooled else ""),
                ),
            )
        )
    return out


def _spend(ctx: _Ctx) -> list[Assumption]:
    s, idx = ctx.snap, ctx.recent_fixed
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
    """BDR output and AE self-sourcing are estimated at the observable aggregate (role x segment),
    per tenured person-month, then allocated to that segment's lanes by their shares of the role's
    sourced opportunities over the window, so the lanes sum to the aggregate. A run rate is per lane."""
    s, idx = ctx.snap, ctx.recent
    out: list[Assumption] = []
    covered = s.sourced_by_person.bound == "exact"
    plans = (
        ("bdr", "BDR", "bdr_output", BdrOutput, "opportunities per tenured BDR-month"),
        (
            "ae_self",
            "AE",
            "ae_self_sourcing",
            AeSelfSourcing,
            "realized self-sourcing per tenured AE-month under the capacity actually experienced",
        ),
    )
    for role, person_role, kind, payload_type, what in plans:
        lanes = [lane for lane in s.lanes if ctx.role(lane) == role]
        if not lanes or not ctx.want(kind):
            continue
        agg: dict[str, Counts] = {}
        problem: dict[str, str] = {}
        for seg in sorted({ctx.segment(lane) for lane in lanes}):
            try:
                pm = person_months(
                    s, ctx.T, ctx.K, person_role, segment=None if seg == "*" else seg
                )
            except MaskedSourcing as masked:
                problem[seg] = str(masked)
                continue
            count, months = tenured_rate(pm, ctx.recent)
            if months == 0:
                problem[seg] = (
                    f"no tenured {person_role} person-months in the window to measure a rate"
                )
            else:
                agg[seg] = Counts(count, months)
        pooled = (
            ctx.count_pool(
                pool_gamma_poisson,
                f"rates/{kind}",
                agg,
                Hierarchy({k: "*" for k in agg} | {"*": None}),
                ctx.pool(kind, jeffreys_root=False),
            )
            if agg
            else None
        )
        for seg in sorted({ctx.segment(lane) for lane in lanes}):
            group = [lane for lane in lanes if ctx.segment(lane) == seg]
            pe = _pooled(pooled, seg) if pooled else None
            opp = s.opportunities_created
            index = [s.lanes.index(lane) for lane in group]
            shares_known = len(group) == 1 or (
                bool(idx) and not opp.missing[np.ix_(index, idx)].any()
            )
            if pe is None or not shares_known:
                why = (
                    problem.get(seg)
                    or "opportunities_created is masked: cannot allocate the aggregate to lanes"
                )
                out += [ctx.unestimated(kind, lane, why) for lane in group]
                continue
            counts = (
                np.array([float(opp.values[i, idx].sum()) for i in index])
                if len(group) > 1
                else np.ones(1)
            )
            share = (counts + ctx.opt.share_smoothing) / (
                counts.sum() + ctx.opt.share_smoothing * len(group)
            )
            low, high = _interval(pe.value, pe.sd)
            for lane, sh in zip(group, share, strict=True):
                note = f"{what}; aggregate for segment {seg} {pe.value:.3f} x lane share {sh:.3f}"
                if not covered:
                    note += "; sourced_by_person is a lower_bound"
                out.append(
                    ctx.make(
                        kind,
                        lane,
                        payload_type(
                            pe.value * sh, low * sh, high * sh, pe.value, float(sh), seg
                        ),
                        ctx.prov(
                            pe.count,
                            pe.exposure,
                            pe.parent,
                            pe.weight,
                            covered,
                            "gamma-poisson with exposure, aggregate then allocated",
                            note,
                        ),
                    )
                )
    if ctx.want("run_rate"):
        data, problems = {}, {}
        lanes = [lane for lane in s.lanes if ctx.role(lane) == "run_rate"]
        for lane in lanes:
            i = s.lanes.index(lane)
            if not idx or s.opportunities_created.missing[i, idx].any():
                problems[lane] = "opportunities_created is masked in the window"
            else:
                data[lane] = Counts(
                    float(s.opportunities_created.values[i, idx].sum()), float(len(idx))
                )
        pooled = (
            ctx.count_pool(
                pool_gamma_poisson, "run_rate", data, ctx.h, ctx.pool("run_rate")
            )
            if data
            else None
        )
        for lane in lanes:
            pe = _pooled(pooled, lane) if pooled else None
            if pe is None or lane in problems:
                out.append(
                    ctx.unestimated(
                        "run_rate", lane, problems.get(lane, "no data here or above")
                    )
                )
                continue
            low, high = _interval(pe.value, pe.sd)
            out.append(
                ctx.make(
                    "run_rate",
                    lane,
                    RunRate(pe.value, low, high),
                    ctx.prov(
                        pe.count,
                        pe.exposure,
                        pe.parent,
                        pe.weight,
                        method="gamma-poisson, trailing months",
                        note="opportunities per month",
                    ),
                )
            )
    return out


# ---- capacity, ramp, heads, attrition -----------------------------------------------------------------


def _capacity(ctx: _Ctx) -> list[Assumption]:
    out = []
    point_made = ctx.frame.ceilings if ctx.frame is not None else {}
    for team, res in estimate_ceilings(
        ctx.capacity_snap, ctx.T, ctx.K, ctx.opt.ceiling, ctx.ceiling_months
    ).items():
        held = point_made.get(team)
        if held is not None and (
            held.payload.status != "estimated" or res.payload.status != "estimated"
        ):
            res = held  # whether a team is capped is the point's answer; only the level varies
        p = res.payload
        out.append(
            ctx.make(
                "carrying_ceiling",
                team,
                p,
                ctx.prov(
                    p.constrained_months,
                    p.months_used,
                    None,
                    None,
                    res.completeness == "complete",
                    "stock after admissions in admission-constrained months, per ramped head",
                    p.reason,
                ),
            )
        )
    return out


def _people(ctx: _Ctx) -> list[Assumption]:
    out = []
    roster = ctx.snap.roster
    roles = sorted(
        {
            a.role
            for a in assignments_at(roster, ctx.T, ctx.K)
            if a.role in ("AE", "BDR")
        }
    )
    since = str(add_months(ctx.T, -ctx.opt.attrition_months))
    for role in roles:
        lane = f"role={role}"
        if ctx.want("ramp"):
            fit = fit_ramp(
                ctx.snap, ctx.T, ctx.K, dataclasses.replace(ctx.opt.ramp, role=role)
            )
            if fit.ratios is None and fit.source != "entered":
                out.append(ctx.unestimated("ramp", lane, fit.reason))
            else:
                ratios = fit.ratios or ()
                payload = Ramp(
                    role,
                    fit.bins,
                    ratios,
                    fit.ranges,
                    fit.weights,
                    fit.person_months,
                    fit.tenured_person_months,
                    fit.source,
                    fit.reason,
                )
                out.append(
                    ctx.make(
                        "ramp",
                        lane,
                        payload,
                        ctx.prov(
                            sum(fit.person_months),
                            fit.tenured_person_months,
                            complete=fit.source == "fitted",
                            method="poisson person-months by tenure bin, segment effect, ridge",
                            note=fit.reason,
                        ),
                    )
                )
        if ctx.want("replacement"):
            try:
                rep = fit_replacement(roster, ctx.T, ctx.K, since, role)
            except ValueError as why:
                out.append(ctx.unestimated("replacement", lane, str(why)))
            else:
                pooled = rep.source != role
                out.append(
                    ctx.make(
                        "replacement",
                        lane,
                        rep,
                        ctx.prov(
                            rep.n_replaced,
                            rep.n_departures,
                            "all roles" if pooled else None,
                            1.0 if pooled else None,
                            method="Kaplan-Meier time to a no-requisition start in the same team and role, recent departures censored",
                            note=f"{rep.n_departures} departures, {rep.n_replaced} replaced within {rep.window_days} days, {rep.n_censored} still inside the window",
                        ),
                    )
                )
        if ctx.want("attrition"):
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
                        note="future departure probability over an exposure e is 1 - exp(-hazard x e)",
                    ),
                )
            )
    if ctx.want("heads"):
        reqs = ctx.snap.pending_requisitions
        starts = (
            requisition_starts(reqs, roster, ctx.T, ctx.K, ctx.opt.min_completed_hires)
            if reqs
            else ()
        )
        if starts is None:
            out.append(
                ctx.unestimated(
                    "heads",
                    "*",
                    f"fewer than {ctx.opt.min_completed_hires} completed hires with a planned start: a plan or scenario supplies start dates",
                )
            )
        else:
            done = starts[0].delay.n_completed if starts else 0
            out.append(
                ctx.make(
                    "heads",
                    "*",
                    Heads(starts),
                    ctx.prov(
                        done,
                        len(reqs),
                        method="Kaplan-Meier time to start from the planned start, open requisitions censored",
                    ),
                )
            )
    return out


def _stretch(ctx: _Ctx, deals) -> list[Assumption]:
    fit = estimate_load_stretch(ctx.capacity_snap, deals, ctx.T, ctx.K, ctx.opt.load)
    if fit.status != "identified":
        return [ctx.unestimated("load_stretch", "*", fit.reason, fit.status)]
    payload = LoadStretch(
        fit.knots,
        fit.slope,
        fit.slope_low95,
        fit.slope_high95,
        fit.n_sojourns,
        fit.n_above_knot,
    )
    how = "; ".join(f"{t}: {k:.1f} ({why})" for t, k, why in fit.knots)
    return [
        ctx.make(
            "load_stretch",
            "*",
            payload,
            ctx.prov(
                fit.n_above_knot,
                fit.n_sojourns,
                method="exponential accelerated-time model, Poisson on exposure days",
                note=f"knots {how}; team stands in for the owner",
            ),
        )
    ]


# ---- assembly --------------------------------------------------------------------------------------


def _context(
    snapshot: Snapshot, hierarchy, as_of, known_at, options, rng=None, frame=None
) -> _Ctx:
    h = hierarchy or Hierarchy({lane: "*" for lane in snapshot.lanes} | {"*": None})
    missing = [lane for lane in snapshot.lanes if lane not in h.parent]
    if missing:
        raise ValueError(f"lanes not in the hierarchy: {missing}")
    return _Ctx(snapshot, as_of, known_at, h, options, rng, frame)


def _size_upto(ctx: _Ctx, deals):
    """The last day whose wins are fully recorded by K (None: no recording-lag cut)."""
    if (
        deals is None
        or ctx.opt.incidence.lag_quantile is None
        or not ctx.want("deal_size", "load_stretch")
    ):
        return None
    from .incidence import recording_lag_days

    lag = int(recording_lag_days(deals, ctx.K, ctx.opt.incidence.lag_quantile))
    return min(ctx.T, ctx.K.astype("datetime64[D]") - lag * DAY)


def _point_frame(
    snapshot: Snapshot, deals, hierarchy, as_of, known_at, options
) -> PointFrame:
    """What the point estimate fixes for its replicates: the deal-size cuts and shrinkage and the
    strength of every count pool, each as the point actually used it (a forced or interval-end
    strength, or a fallback, included), its roster, and its carrying ceiling for every team."""
    ctx = _context(snapshot, hierarchy, as_of, known_at, options)
    if deals is not None:
        _deal_size(ctx, deals, _size_upto(ctx, deals))
    if ctx.want("reopen"):
        _reopen(ctx, deals)
    if ctx.want("mql_conversion", "offers_per_mql", "mql_lag"):
        _mql(ctx)
    if ctx.want("bdr_output", "ae_self_sourcing", "run_rate"):
        _rates(ctx)
    sized = ctx.size_made or PointFrame()
    ceilings = (
        estimate_ceilings(snapshot, ctx.T, ctx.K, options.ceiling)
        if ctx.want("carrying_ceiling")
        else {}
    )
    return PointFrame(
        sized.cuts, sized.shrinkage, ctx.strengths_made, snapshot.roster, ceilings
    )


def _assemble(
    snapshot: Snapshot,
    deals,
    hierarchy,
    as_of,
    known_at,
    options,
    rng=None,
    frame=None,
    fit_log: dict[str, list] | None = None,
) -> AssumptionSet:
    ctx = _context(snapshot, hierarchy, as_of, known_at, options, rng, frame)
    ctx.fit_log = fit_log
    upto = _size_upto(ctx, deals)
    parts: list[list[Assumption]] = []
    if ctx.want("win_probability", "timing"):
        parts.append(_win_and_timing(ctx, deals))
    if ctx.want("deal_size"):
        parts.append(_deal_size(ctx, deals, upto))
    if ctx.want("reopen"):
        parts.append(_reopen(ctx, deals))
    if ctx.want("mql_conversion", "offers_per_mql", "mql_lag"):
        parts.append(_mql(ctx))
    if ctx.want("spend", "spend_response"):
        parts.append(_spend(ctx))
    if ctx.want("bdr_output", "ae_self_sourcing", "run_rate"):
        parts.append(_rates(ctx))
    if ctx.want("carrying_ceiling"):
        parts.append(_capacity(ctx))
    if ctx.want("ramp", "attrition", "heads"):
        parts.append(_people(ctx))
    if ctx.want("load_stretch"):
        parts.append(_stretch(ctx, deals))
    if ctx.want("demand_trend"):
        parts.append(_demand(ctx))
    return AssumptionSet("evidence", tuple(a for part in parts for a in part))


def estimate(
    snapshot: Snapshot,
    deals: DealObservations | None,
    roster,
    hierarchy: Hierarchy | None,
    as_of,
    known_at,
    options: EstimateOptions = EstimateOptions(),
    fit_log: dict[str, list] | None = None,
) -> AssumptionSet:
    """The evidence AssumptionSet as of T with knowledge K (point estimates). `fit_log`, when given, is
    filled with every strength fit each pooling family made (`StrengthFit`s, by family)."""
    if roster is not None and roster is not snapshot.roster:
        snapshot = dataclasses.replace(snapshot, roster=roster)
    return _assemble(
        snapshot, deals, hierarchy, as_of, known_at, options, fit_log=fit_log
    )


# ---- the clustered bootstrap -----------------------------------------------------------------------


def _gather(column: np.ndarray, starts: np.ndarray, counts: np.ndarray):
    """Rows of a table (sorted by deal) belonging to the chosen deals, and each row's new deal index."""
    total = int(counts.sum())
    offset = np.repeat(np.cumsum(counts) - counts, counts)
    rows = np.arange(total) - offset + np.repeat(starts, counts)
    return rows, np.repeat(np.arange(len(starts)), counts)


def resample_deals(
    deals: DealObservations, rng: np.random.Generator
) -> DealObservations:
    """Whole deals, with all their spells, transitions, amounts and lane history, drawn with
    replacement within the lane each was created in."""
    n = deals.n_deals
    first = np.searchsorted(deals.lane_deal, np.arange(n))
    lane0 = deals.lane_index[first]
    sel = np.concatenate(
        [
            rng.choice(np.flatnonzero(lane0 == k), int((lane0 == k).sum()))
            for k in np.unique(lane0)
        ]
    )
    new = {
        "deal_ids": np.array([f"{deals.deal_ids[d]}#{i}" for i, d in enumerate(sel)]),
        "created": deals.created[sel],
        "observed_from": deals.observed_from[sel],
        "observed_to": deals.observed_to[sel],
        "stage_history_complete": deals.stage_history_complete[sel],
    }
    tables = {
        "lane_deal": ("lane_index", "lane_valid_from", "lane_recorded_at"),
        "transition_deal": (
            "transition_stage",
            "transition_effective",
            "transition_recorded",
        ),
        "amount_deal": ("amount_cents", "amount_effective", "amount_recorded"),
        "spell_deal": (
            "spell_seq",
            "spell_start",
            "spell_end",
            "spell_outcome",
            "spell_close_date",
            "spell_end_recorded_at",
        ),
    }
    for key, cols in tables.items():
        column = getattr(deals, key)
        starts = np.searchsorted(column, sel)
        counts = np.searchsorted(column, sel + 1) - starts
        rows, owner = _gather(column, starts, counts)
        new[key] = owner
        for c in cols:
            new[c] = getattr(deals, c)[rows]
    return dataclasses.replace(deals, **new)


def resample_persons(
    snapshot: Snapshot,
    rng: np.random.Generator,
    since: str | None = None,
    as_of=None,
    known_at=None,
) -> Snapshot:
    """Persons drawn with replacement (each copy a separate person), with their roster rows and
    sourcing. Each is drawn within the role, team and segment of its latest assignment, and within
    those present since `since` (an ISO date; assignments ended before it count as absent), so a
    stratum keeps its number of persons (as deals keep their lane): a segment with one sourcer
    would otherwise lose it from a third of the replicates, and with it the rate the window
    measured, and fall back to its siblings' rate.

    With `as_of` and `known_at`, only observations effective by T and recorded by K are used, to
    build the strata and in the copies: what the point estimate could not see cannot shape a
    replicate."""
    T = to_day(as_of) if as_of is not None else None
    K = iso_instant(known_at) if known_at is not None else None
    rows_of: dict[str, list[RosterObservation]] = {}
    for r in snapshot.roster.rows:
        if T is not None and date.fromisoformat(r.effective_at[:10]) > T:
            continue
        if K is not None and r.recorded_at > K:
            continue
        rows_of.setdefault(r.person_id, []).append(r)
    strata: dict[tuple, list[str]] = {}
    for pid, rows in rows_of.items():
        last = max(rows, key=lambda r: (r.start_date, r.recorded_at))
        ends = [
            r.end_date for r in rows if r.start_date == last.start_date and r.end_date
        ]
        here = (
            since is None or not ends or max(ends) >= since
        )  # an end, once seen, stands
        strata.setdefault((last.role, last.team, last.segment, here), []).append(pid)
    where = {p: i for i, p in enumerate(snapshot.persons)}
    rows, persons, source = [], [], []
    k = 0
    for ids in strata.values():
        for j in rng.integers(0, len(ids), len(ids)):
            pid = ids[j]
            new = f"{pid}#{k}"
            k += 1
            rows += [dataclasses.replace(r, person_id=new) for r in rows_of[pid]]
            if pid in where:
                persons.append(new)
                source.append(where[pid])
    sb = snapshot.sourced_by_person
    sourced = Measure(sb.axes, sb.values[source], sb.missing[source], sb.bound)
    return dataclasses.replace(
        snapshot,
        roster=RosterObservations(tuple(rows)),
        persons=tuple(persons),
        sourced_by_person=sourced,
    )


def estimate_draws(
    snapshot: Snapshot,
    deals: DealObservations | None,
    roster,
    hierarchy: Hierarchy | None,
    as_of,
    known_at,
    options: EstimateOptions,
    rng: np.random.Generator,
    n: int,
) -> list[AssumptionSet]:
    """`n` replicate evidence sets from a clustered bootstrap, each refitted end to end (pooling
    included). Deals are resampled whole within lane, persons whole, months in blocks.

    A replicate holds five things at the point estimate's values (see `PointFrame`): the large-deal
    cuts, the shrinkage of the deal-size means, the prior strength of every count pool (the
    large-deal share, reopening, offers per MQL, the BDR and AE rates, the run rate), each as the
    point used it, the roster the capacity fits read heads and load from (the stretch slope and the
    carrying ceiling), and the carrying ceiling of every team, which a replicate keeps wherever its
    own refit is not estimated, so whether a team is capped is the point's answer and only the
    level varies. The ranges are therefore conditional on the point's pooling strengths, cuts,
    roster and capped teams: they carry the resampling noise of the counts, deals and months, not the uncertainty
    about how much to pool. Pools that do not go through `_pool_counts` (win probability, timing)
    still refit in every replicate."""
    if roster is not None and roster is not snapshot.roster:
        snapshot = dataclasses.replace(snapshot, roster=roster)
    inner = dataclasses.replace(options, ramp=dataclasses.replace(options.ramp, boot=0))
    frame = _point_frame(snapshot, deals, hierarchy, as_of, known_at, inner)
    T = check_clocks(as_of, known_at)[0]
    since = str(add_months(T, -max(inner.attrition_months, inner.recent_months)))
    out = []
    for _ in range(n):
        d = resample_deals(deals, rng) if deals is not None else None
        out.append(
            _assemble(
                resample_persons(snapshot, rng, since, as_of, known_at),
                d,
                hierarchy,
                as_of,
                known_at,
                inner,
                rng,
                frame,
            )
        )
    return out
