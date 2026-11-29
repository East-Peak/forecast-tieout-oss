"""The plan as a planning input: stated lines of one frozen plan version.

A line states a value for a metric on a lane in a month, in the metric's unit (cents for money). Its
role says how the plan is read: `input` drives the evaluation, `target` is what was promised, `check` is
stated and compared but never used.
"""

import math
from dataclasses import dataclass
from datetime import date

PLAN_ROLES = ("input", "target", "check")
PLAN_UNITS = ("cents", "count", "ratio", "days")

# The unit each known metric is stated in, and the bounds of its value. Ratios lie in [0, 1], days and
# counts are not negative, cents are non-negative whole numbers. Every value is finite. A metric not
# listed is accepted in any allowed unit (it is listed as unused downstream), but its value must be
# finite.
METRIC_UNITS = {
    "average_deal": "cents",
    "bookings": "cents",
    "mql_to_opportunity": "ratio",
    "mql_to_opportunity_lag": "days",
    "mqls": "count",
    "opportunities_created": "count",
    "provisional_ae_self_sourced_per_ramped_month": "count",
    "provisional_bdr_opps_per_ramped_month": "count",
    "provisional_carrying_capacity_per_ae": "count",
    "provisional_cost_per_mql": "cents",
    "provisional_hire_slip_days": "days",
    "provisional_planned_heads": "count",
    "provisional_planned_ramped_heads": "count",
    "provisional_ramp_days": "days",
    "provisional_required_heads": "count",
    "provisional_source_mix": "ratio",
    "provisional_spend": "cents",
    "sales_cycle_median": "days",
    "win_rate": "ratio",
    "won_deals": "count",
}


def _check_value(x: "PlanLine") -> None:
    where = f"plan line {x.metric} on {x.lane} in {x.period} ({x.role})"
    if not math.isfinite(x.value):
        raise ValueError(f"{where}: value {x.value} is not finite")
    expected = METRIC_UNITS.get(x.metric)
    if expected is None:
        return
    if x.unit != expected:
        raise ValueError(f"{where}: {x.metric} is stated in {expected}, not {x.unit}")
    if x.value < 0 or (x.unit == "ratio" and x.value > 1):
        bound = "[0, 1]" if x.unit == "ratio" else "not negative"
        raise ValueError(f"{where}: value {x.value} is out of bounds ({bound})")
    if x.unit == "cents" and x.value != int(x.value):
        raise ValueError(f"{where}: value {x.value} is not a whole number of cents")


@dataclass(frozen=True)
class PlanLine:
    plan_version: str
    metric: str
    lane: str  # lane key (`dimension=member` pairs), or * for all
    period: str  # YYYY-MM-DD, the first day of the month
    value: float
    unit: str
    role: str
    author: str
    recorded_at: str  # ISO datetime

    def __post_init__(self):
        if self.role not in PLAN_ROLES:
            raise ValueError(f"role must be one of {PLAN_ROLES}, not {self.role!r}")
        if self.unit not in PLAN_UNITS:
            raise ValueError(f"unit must be one of {PLAN_UNITS}, not {self.unit!r}")
        object.__setattr__(self, "value", float(self.value))
        _check_value(self)

    @property
    def key(self) -> tuple[str, str, str, str]:
        return (self.metric, self.lane, self.period, self.role)


@dataclass(frozen=True)
class PlanLines:
    """The lines of one plan version as known by `known_at` (an ISO datetime)."""

    plan_version: str
    known_at: str
    lines: tuple[PlanLine, ...]

    def __post_init__(self):
        object.__setattr__(self, "lines", tuple(self.lines))
        for x in self.lines:
            if x.plan_version != self.plan_version:
                raise ValueError(
                    f"line of version {x.plan_version!r} in plan version {self.plan_version!r}"
                )

    def by_role(self, role: str) -> tuple[PlanLine, ...]:
        return tuple(x for x in self.lines if x.role == role)

    @property
    def frozen_on(self) -> date:
        """The day the plan was frozen: the day of its latest line."""
        if not self.lines:
            raise ValueError("an empty plan has no freeze date")
        return date.fromisoformat(max(x.recorded_at for x in self.lines)[:10])
