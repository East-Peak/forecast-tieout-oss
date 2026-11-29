"""Assumption types: what the planning model runs on.

An `Assumption` is one typed statement about a lane (or a team, or a role: the
`lane` field names the node the statement is about), valid over a date range,
with a `basis` (plan, evidence or scenario), an author, when it was recorded and
its provenance. The payload is typed per kind, never a bare number. Where an
estimate cannot honestly be made the payload is `Unestimated`, with a status and
a reason; nothing is guessed.

An `AssumptionSet` is a plan (frozen at a plan version), the evidence (estimated
as of T with knowledge K) or a scenario: a sparse overlay on an evidence set that
may change values but never structure.
"""

from dataclasses import dataclass, field, fields

import numpy as np

KINDS = (
    "win_probability", "timing", "deal_size", "mql_conversion", "offers_per_mql", "mql_lag",
    "spend", "spend_response", "bdr_output", "ae_self_sourcing", "run_rate",
    "carrying_ceiling", "ramp", "heads", "attrition", "load_stretch", "demand_trend", "replacement",
    "reopen",
)  # fmt: skip
BASES = ("plan", "evidence", "scenario")
COMPLETENESS = ("complete", "incomplete")
STATUSES = ("unavailable", "unidentified", "not_estimated")


# ---- payloads ---------------------------------------------------------------


@dataclass(frozen=True)
class Unestimated:
    """The honest payload when no number can be given, and why. `lower_bound` is what the
    evidence does support (for a probability asked beyond its support)."""

    status: str
    reason: str
    lower_bound: float | None = None

    def __post_init__(self):
        if self.status not in STATUSES:
            raise ValueError(f"status must be one of {STATUSES}, not {self.status!r}")


@dataclass(frozen=True)
class TimingDistribution:
    """Days from a start to a win, among the wins the evidence identifies.

    `pmf[d]` is the share of identified wins landing on day d (0..horizon); `tail` the share
    landing after the horizon but inside the support. They sum to 1. `identified_win_mass` is
    the absolute win incidence they were normalized by, and `unidentified_mass` the absolute
    share of deals still unresolved at the support limit: they may yet win or lose and nothing
    here says which. Wins beyond `support_end` are not in this distribution."""

    pmf: tuple[float, ...]
    tail: float
    horizon_days: int
    identified_win_mass: float
    unidentified_mass: float = 0.0
    support_end: int = 0

    def cdf(self, day: int) -> float:
        return float(sum(self.pmf[: max(0, day + 1)]))

    def quantile(self, q: float) -> int | None:
        """First day by which a share `q` of identified wins has landed; None if in the tail."""
        total = 0.0
        for day, share in enumerate(self.pmf):
            total += share
            if total >= q - 1e-12:
                return day
        return None

    def cycle_days(self) -> int | None:
        """The 'cycle' statistic: the median day of an identified win (None if beyond the horizon)."""
        return self.quantile(0.5)


@dataclass(frozen=True)
class CumulativeIncidence:
    """Jointly consistent competing-risk curves by day since the start, 0..support_end:
    win + loss + survival = 1 on every day. Past `support_end` nothing is identified."""

    win: tuple[float, ...]
    loss: tuple[float, ...]
    survival: tuple[float, ...]
    support_end: int
    horizon_days: int

    def _at(self, curve, day: int, bound: bool):
        if day < 0:
            return 0.0 if bound else 1.0
        if day <= self.support_end:
            return curve[day]
        if (
            self.survival[self.support_end] <= 1e-12
        ):  # everything resolved: the curves are flat
            return curve[self.support_end]
        return Unestimated(
            "unidentified",
            f"day {day} is beyond the support (day {self.support_end}); too few deals remain at risk",
            curve[self.support_end] if bound else None,
        )

    def win_by(self, day: int):
        return self._at(self.win, day, True)

    def loss_by(self, day: int):
        return self._at(self.loss, day, True)

    def survival_by(self, day: int):
        return self._at(self.survival, day, False)


@dataclass(frozen=True)
class WinCell:
    stage: str | None  # None for the creation cohort
    age_group: str | None
    p_win: float | None  # win incidence at the support limit (None: nothing supported)
    p_win_horizon: (
        float | None
    )  # ... by the horizon, None when the horizon is beyond the support
    horizon_days: int
    timing: TimingDistribution | None
    wins: int
    losses: int
    censored: int
    n: int  # the cell's own observations (rows)
    effective_n: float  # the cell's own, after censoring and clustering; never inflated by pooling
    weight: float | None = None  # weight on the parent the cell was pooled toward
    p_loss: float | None = None
    survival_at_support: float | None = None
    support_end: int = -1
    incidence: CumulativeIncidence | None = None
    n_deals: int = 0
    ancestors: tuple[
        CumulativeIncidence, ...
    ] = ()  # the same cell's curves one level up the
    # hierarchy and above, nearest first, kept only where they are supported further than the
    # curves below them: where the cell's own evidence runs out the open pipeline continues along
    # these (stage-aware, pooled) before any stage-blind assumption applies


@dataclass(frozen=True)
class WinProbability:
    cells: tuple[WinCell, ...]  # by stage and deal-age group
    creation: WinCell | None  # incidence from creation, for deals not yet created


@dataclass(frozen=True)
class Timing:
    from_creation: TimingDistribution | None
    by_stage: tuple[tuple[str, TimingDistribution], ...] = ()


@dataclass(frozen=True)
class LargeDeals:
    """Large deals are a separate component, counted and reported (never dropped or capped).
    A deal is large above `threshold_dollars`, a declared multiple of its segment's median win;
    the threshold is None where the segment had too few wins to define a median."""

    threshold_dollars: float | None
    count: int
    total_dollars: float
    segment: str = ""


@dataclass(frozen=True)
class DealSize:
    """Expected booked dollars per win = (1 - large_share) x ordinary_mean + large_share x large_mean,
    each part pooled along the lane hierarchy. Applied to a count of wins at the level where it was
    fitted it reproduces the dollars won."""

    expected_dollars: float
    ordinary_mean_dollars: float
    ordinary_sd_dollars: float
    ordinary_se_dollars: float
    large_share: float  # of wins
    large_mean_dollars: float | None  # None when no large deal was seen here or above
    large: LargeDeals
    n_wins: int
    booked_to_recorded: float = (
        1.0  # booked amount over the amount on record at a landmark before the win
    )
    booked_ratio_sd: float = 0.0  # deal to deal
    n_ratio: int = 0  # wins behind it; 0: not measured, the recorded amount stands in


@dataclass(frozen=True)
class MqlConversion:
    """A cohort probability that an MQL becomes demand. Not estimable from monthly totals; the
    estimator returns Unestimated for it (see OffersPerMql for the flow ratio it can measure)."""

    p: float


@dataclass(frozen=True)
class OffersPerMql:
    """Demand episodes offered to sales per MQL: a historical flow ratio over a trailing window
    (arrivals over MQLs of the same months). It assumes stationarity and a short MQL-to-offer
    lag, and counts re-offers of the same lead, so it can exceed 1."""

    per_mql: float


@dataclass(frozen=True)
class MqlLag:
    distribution: TimingDistribution  # days from MQL to offer


@dataclass(frozen=True)
class Spend:
    schedule: tuple[tuple[str, int], ...]  # (month, cents)


@dataclass(frozen=True)
class SpendResponse:
    """Spend to MQLs: an assumption with a fitted default, observational. Not estimated yet."""

    status: str = "not_estimated"
    curve: tuple[tuple[float, float], ...] = ()
    label: str = "observational"


@dataclass(frozen=True)
class BdrOutput:
    """Opportunities per tenured person-month, for the lane: the role x segment aggregate rate
    times the lane's share of that segment's sourced opportunities (lanes sum to the aggregate)."""

    rate: float  # lane rate = aggregate_rate x share
    low95: float
    high95: float
    aggregate_rate: float = 0.0
    share: float = 1.0
    segment: str | None = None


@dataclass(frozen=True)
class AeSelfSourcing:
    """Realized self-sourcing per tenured AE-month under the capacity actually experienced (an AE
    sources when there is room), allocated to lanes like BdrOutput."""

    rate: float
    low95: float
    high95: float
    aggregate_rate: float = 0.0
    share: float = 1.0
    segment: str | None = None


@dataclass(frozen=True)
class LoadStretch:
    """Cycle stretch under load, from stage sojourn times: log(duration) rises by `slope` per unit of
    team load above the team's knot (load = open deals per ramped head at the month a stage was
    entered, excluding the deal itself). One slope is pooled across teams; each team has its knot,
    with how it was set. Exponential accelerated-time model (Poisson on exposure days)."""

    knots: tuple[tuple[str, float, str], ...]  # (team, knot, how it was set)
    slope: float
    slope_low95: float
    slope_high95: float
    n_sojourns: int
    n_above_knot: int
    status: str = "identified"


@dataclass(frozen=True)
class RunRate:
    per_month: float  # opportunities per month, trailing
    low95: float
    high95: float


@dataclass(frozen=True)
class CarryingCeiling:
    """Open deals one ramped AE carries when capacity binds, from admission-constrained months.
    `ceiling_low` is the median stock at month end per ramped head (a lower bound: the cap may
    have bound earlier in the month), `ceiling_high` the median stock after admissions, before the
    month's exits. `ceiling` is the declared upper-middle quantile of the lower bounds, kept
    within that interval."""

    ceiling: float | None  # None unless identified
    status: str = "estimated"  # estimated | unidentified | unavailable
    reason: str = ""
    ceiling_low: float | None = None
    ceiling_high: float | None = None
    quantile: float = 0.75
    months_used: int = 0
    constrained_months: int = 0
    excluded_overhang_months: int = 0
    observed_upper_tail: float | None = (
        None  # what the stock reached, a floor when unidentified
    )


@dataclass(frozen=True)
class Ramp:
    """Sourcing ramp: ratios of a tenure bin's per-day rate to the tenured rate, not clipped
    (a ratio above 1 is noise or a real overshoot). `weights` repeats each bin's ratio over its
    tenure months 1..12 (1 beyond). `ranges` come from a person bootstrap."""

    role: str
    bins: tuple[tuple[int, int], ...]  # (first, last) tenure month of each bin
    ratios: tuple[float, ...]
    ranges: tuple[tuple[float, float], ...]
    weights: tuple[float, ...]
    person_months: tuple[float, ...]  # information behind each bin
    tenured_person_months: float
    source: str  # fitted | entered
    reason: str = ""


@dataclass(frozen=True)
class StartDelay:
    """Time from a requisition's planned start to its hire's start, Kaplan-Meier with
    still-open requisitions censored at their elapsed wait. `survival[i]` is the share of
    requisitions still unfilled just after day `days[i]`; beyond `max_followup` nothing is known."""

    days: tuple[int, ...]
    survival: tuple[float, ...]
    n_completed: int
    n_open: int
    source: str  # the role, or "all roles" when the role had too few completed hires
    max_followup: int

    def survival_at(self, day: int) -> float:
        value = 1.0
        for d, s in zip(self.days, self.survival, strict=True):
            if d > day:
                break
            value = s
        return value


@dataclass(frozen=True, repr=False)
class RequisitionStart:
    req_id: str
    team: str
    role: str
    planned_start: str  # YYYY-MM-DD
    elapsed_days: int  # days past the planned start so far (0 if not yet due)
    delay: StartDelay  # the distribution the start date is drawn from, conditioned on the wait
    segment: str | None = (
        None  # the segment it sources for; None: derived from its team
    )

    def __repr__(self) -> str:
        # a requisition with no segment prints as before, so the fingerprints of existing runs do not move
        parts = [f"{f.name}={getattr(self, f.name)!r}" for f in fields(self)]
        if self.segment is None:
            parts.pop()
        return f"RequisitionStart({', '.join(parts)})"


@dataclass(frozen=True)
class Heads:
    requisitions: tuple[RequisitionStart, ...]


@dataclass(frozen=True)
class Attrition:
    monthly_hazard: float
    low95: float
    high95: float


@dataclass(frozen=True)
class Replacement:
    """What happens after a departure: the chance it is backfilled without a requisition, and the
    days from the last day worked to the replacement's start (a distribution over the replaced:
    `days` with probabilities `weights` summing to 1). From past departures, recent ones censored."""

    probability: float
    days: tuple[int, ...]
    weights: tuple[float, ...]
    n_departures: int
    n_replaced: int
    n_censored: (
        int  # departures still inside the window, followed for less than all of it
    )
    source: str  # the role, or "all roles" when the role had too few departures
    window_days: int

    def __post_init__(self):
        if not 0.0 <= self.probability <= 1.0:
            raise ValueError("replacement probability must lie in [0, 1]")
        if len(self.days) != len(self.weights):
            raise ValueError("days and weights must pair up")


@dataclass(frozen=True)
class DemandTrend:
    """The monthly demand level of a lane: a log-linear trend times month-of-year factors, or the
    trailing level times the same factors (`model`). `level` is the deseasonalized monthly volume at
    the reference month `ref` (a month ordinal, year x 12 + month - 1). Growth is the fitted annual
    log growth: it applies in full until `full_until` (an ordinal) and at `damping` of itself
    after. `shock_sigma` is the log scale of the shared yearly demand shock. The model choice and
    its rolling-origin errors are kept so the run can say why."""

    model: str  # "trend" | "level"
    level: float
    growth: float
    ref: int
    full_until: int
    damping: float
    seasonal: tuple[float, ...]  # 12 factors, January first, mean 1
    shock_sigma: float
    source: str  # the series the trend was fitted on: "lane", "team" or "all lanes"
    choice_source: str  # where the model choice came from: "lane", "team", "all lanes" or "default"
    err_trend: (
        float | None
    )  # mean one-year-ahead absolute percentage error over the origins
    err_level: float | None
    n_origins: int
    exit_share: tuple[float, ...] | None = (
        None  # share of arrivals by exit reason (NaN: masked)
    )
    draw_cov: tuple[float, float, float] = (
        0.0,
        0.0,
        0.0,
    )  # a replicate's level and growth were perturbed with this log covariance (level, cross, growth); the path divides out its mean effect


@dataclass(frozen=True)
class ReopenRate:
    """The chance that a lost deal comes back as a new selling spell, by days since the loss.

    `hazard[k]` is the chance that a deal still lost at the start of the k-th interval of
    `interval_days` reopens within it, pooled toward the parent lane. The curve is geometric inside
    an interval and flat past the last one: nothing is assumed beyond the evidence."""

    hazard: tuple[float, ...]
    interval_days: int
    n_lost: int  # lost spells behind it (this lane's own)
    n_reopened: int

    def _log_survival(self, days) -> np.ndarray:
        days = np.maximum(np.asarray(days, dtype=float), 0.0)
        keep = np.log(
            1.0 - np.minimum(np.asarray(self.hazard, dtype=float), 1.0 - 1e-12)
        )
        edges = np.arange(len(keep) + 1) * float(self.interval_days)
        done = np.concatenate([[0.0], np.cumsum(keep)])
        return np.interp(days, edges, done)

    def cumulative(self, days) -> np.ndarray:
        """Chance of having reopened by `days` after the loss."""
        return 1.0 - np.exp(self._log_survival(days))

    def delay(self, u) -> np.ndarray:
        """Days after the loss at which the cumulative chance reaches `u` (inf: never)."""
        u = np.asarray(u, dtype=float)
        keep = np.log(
            1.0 - np.minimum(np.asarray(self.hazard, dtype=float), 1.0 - 1e-12)
        )
        done = np.concatenate([[0.0], np.cumsum(keep)])
        edges = np.arange(len(done)) * float(self.interval_days)
        target = np.log(np.maximum(1.0 - u, 1e-300))
        out = np.full(u.shape, np.inf)
        reach = target >= done[-1] - 1e-15  # inside the curve's total
        # `done` falls with the days, so interpolate on its negation
        out[reach] = np.interp(-target[reach], -done, edges)
        return out


PAYLOADS: dict[str, type] = {
    "win_probability": WinProbability,
    "timing": Timing,
    "deal_size": DealSize,
    "mql_conversion": MqlConversion,
    "offers_per_mql": OffersPerMql,
    "load_stretch": LoadStretch,
    "mql_lag": MqlLag,
    "spend": Spend,
    "spend_response": SpendResponse,
    "bdr_output": BdrOutput,
    "ae_self_sourcing": AeSelfSourcing,
    "run_rate": RunRate,
    "carrying_ceiling": CarryingCeiling,
    "ramp": Ramp,
    "heads": Heads,
    "attrition": Attrition,
    "demand_trend": DemandTrend,
    "replacement": Replacement,
    "reopen": ReopenRate,
}


# ---- the assumption ---------------------------------------------------------


@dataclass(frozen=True)
class Provenance:
    """What an estimate rests on. Always: event count, exposure, the parent pooled
    toward, the pooling weight on that parent, T (as_of), K (known_at) and
    completeness (incomplete when an input was masked or a lower bound)."""

    count: float  # numerator or event count
    exposure: float  # denominator, exposure or sample size
    parent: str | None  # the node pooled toward; None at the top
    weight: float | None  # weight on the parent, 0 to 1; None when nothing was pooled
    as_of: str  # T, YYYY-MM-DD
    known_at: str  # K, ISO datetime
    completeness: str
    method: str = ""
    note: str = ""

    def __post_init__(self):
        if self.completeness not in COMPLETENESS:
            raise ValueError(f"completeness must be one of {COMPLETENESS}")
        if not self.as_of or not self.known_at:
            raise ValueError("provenance needs as_of (T) and known_at (K)")
        if self.weight is not None and not 0.0 <= self.weight <= 1.0:
            raise ValueError("pooling weight must lie in [0, 1]")


@dataclass(frozen=True)
class Assumption:
    kind: str
    lane: str
    payload: object
    valid_from: str
    valid_to: str | None
    basis: str
    author: str
    recorded_at: str
    provenance: Provenance

    def __post_init__(self):
        if self.kind not in KINDS:
            raise ValueError(f"kind {self.kind!r} is not one of the design's kinds")
        if not isinstance(self.payload, (PAYLOADS[self.kind], Unestimated)):
            raise ValueError(  # noqa: TRY004
                f"{self.kind}: payload must be {PAYLOADS[self.kind].__name__} or Unestimated, "
                f"not {type(self.payload).__name__}"
            )
        if self.basis not in BASES:
            raise ValueError(f"basis must be one of {BASES}, not {self.basis!r}")
        if self.valid_to is not None and self.valid_to < self.valid_from:
            raise ValueError("valid_to is before valid_from")

    @property
    def key(self) -> tuple[str, str]:
        return (self.kind, self.lane)


@dataclass(frozen=True)
class Resolved:
    """A scenario read through its base: every key of the evidence, overlay values where given."""

    assumptions: dict[tuple[str, str], Assumption]

    def get(self, kind: str, lane: str) -> Assumption:
        return self.assumptions[(kind, lane)]

    def keys(self):
        return self.assumptions.keys()


@dataclass(frozen=True)
class AssumptionSet:
    basis: str
    assumptions: tuple[Assumption, ...]
    base: "AssumptionSet | None" = field(default=None)

    def __post_init__(self):
        if self.basis not in BASES:
            raise ValueError(f"basis must be one of {BASES}, not {self.basis!r}")
        keys = [a.key for a in self.assumptions]
        if len(set(keys)) != len(keys):
            raise ValueError("duplicate (kind, lane) in an assumption set")
        for a in self.assumptions:
            if a.basis != self.basis:
                raise ValueError(
                    f"{a.key}: basis {a.basis!r} does not match the {self.basis!r} set"
                )
        if (self.basis == "scenario") != (self.base is not None):
            raise ValueError("a scenario needs a base and nothing else has one")
        if self.base is not None:
            if self.base.basis != "evidence":
                raise ValueError("a scenario overlays an evidence set")
            known = {a.key for a in self.base.assumptions}
            for k in keys:
                if k not in known:
                    raise ValueError(
                        f"overlay {k} is unknown to the base: structure never changes"
                    )
        object.__setattr__(self, "assumptions", tuple(self.assumptions))

    def keys(self):
        return {a.key: a for a in self.assumptions}.keys()

    def get(self, kind: str, lane: str) -> Assumption:
        for a in self.assumptions:
            if a.key == (kind, lane):
                return a
        raise KeyError((kind, lane))

    def kinds(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(a.kind for a in self.assumptions))

    def lanes(self, kind: str) -> tuple[str, ...]:
        return tuple(a.lane for a in self.assumptions if a.kind == kind)

    def overlay(self, changes: tuple[Assumption, ...]) -> "AssumptionSet":
        """A scenario: these values replace the evidence's; anything unknown to it is an error."""
        if self.basis != "evidence":
            raise ValueError("only an evidence set can be overlaid")
        return AssumptionSet("scenario", tuple(changes), base=self)

    def resolve(self) -> Resolved:
        merged = {a.key: a for a in (self.base.assumptions if self.base else ())}
        merged.update({a.key: a for a in self.assumptions})
        if self.base is None:
            merged = {a.key: a for a in self.assumptions}
        return Resolved(merged)
