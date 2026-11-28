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

from dataclasses import dataclass, field

KINDS = (
    "win_probability", "timing", "deal_size", "mql_conversion", "mql_lag",
    "spend", "spend_response", "bdr_output", "ae_self_sourcing", "run_rate",
    "carrying_ceiling", "ramp", "heads", "attrition",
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
    """How large deals were treated, never silently: counted and reported."""

    treatment: str  # include | cap | exclude
    threshold_dollars: float
    count: int
    total_dollars: float


@dataclass(frozen=True)
class DealSize:
    mean_dollars: float  # arithmetic mean, in dollars
    sd_dollars: float  # spread of the deal sizes
    se_dollars: float  # uncertainty of the mean
    mean_uncapped_dollars: float  # the same mean with every large deal included
    large: LargeDeals


@dataclass(frozen=True)
class MqlConversion:
    p: float  # demand episodes offered to sales per MQL
    basis: str = (
        "probability"  # probability (arrivals never exceed MQLs) or offers_per_mql
    )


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
    rate: float  # opportunities per ramped person-month
    low95: float
    high95: float


@dataclass(frozen=True)
class AeSelfSourcing:
    rate: float
    low95: float
    high95: float


@dataclass(frozen=True)
class RunRate:
    per_month: float  # opportunities per month, trailing
    low95: float
    high95: float


@dataclass(frozen=True)
class CarryingCeiling:
    ceiling: float | None  # open deals per ramped AE; None unless identified
    status: str = "estimated"  # estimated | unidentified | unavailable
    reason: str = ""
    quantile: float = 0.9
    months_used: int = 0
    months_at_ceiling: int = 0  # months within `near` of the estimate
    binding_months: int = 0  # months in which capacity turned demand away
    observed_upper_tail: float | None = (
        None  # what the stock reached, whether or not it is a ceiling
    )


@dataclass(frozen=True)
class Ramp:
    role: str
    weights: tuple[
        float, ...
    ]  # share of a tenured person's output, tenure month 1, 2, ...
    ranges: tuple[tuple[float, float], ...]
    source: str  # fitted | fallback
    reps_observed: int
    reps_tenured: int
    reason: str = ""


@dataclass(frozen=True)
class RequisitionStart:
    req_id: str
    team: str
    role: str
    planned_start: str  # YYYY-MM-DD
    expected_start: str  # planned start plus the mean fitted slip


@dataclass(frozen=True)
class SlipFit:
    """Historical start minus planned start, in days, as known at K."""

    samples: tuple[int, ...]  # sorted
    mean_days: float
    sd_days: float


@dataclass(frozen=True)
class Heads:
    requisitions: tuple[RequisitionStart, ...]
    slip: SlipFit | None  # None when there is too little history to fit one


@dataclass(frozen=True)
class Attrition:
    monthly_hazard: float
    low95: float
    high95: float


PAYLOADS: dict[str, type] = {
    "win_probability": WinProbability,
    "timing": Timing,
    "deal_size": DealSize,
    "mql_conversion": MqlConversion,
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
