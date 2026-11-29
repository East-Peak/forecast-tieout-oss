"""The plan as a planning input: stated lines of one frozen plan version.

A line states a value for a metric on a lane in a month, in the metric's unit (cents for money). Its
role says how the plan is read: `input` drives the evaluation, `target` is what was promised, `check` is
stated and compared but never used.
"""

from dataclasses import dataclass
from datetime import date

PLAN_ROLES = ("input", "target", "check")
PLAN_UNITS = ("cents", "count", "ratio", "days")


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
