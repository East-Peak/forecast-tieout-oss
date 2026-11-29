"""A small hand-built world for the gap bridge tests (not a test module).

The forecast tests' two-lane world, renamed to lanes the plan can address (an SMB lane and a
Mid-Market lane, one team), cut at a freeze date and at a later date. A world's snapshot stops at its
own date (the snapshot is "as of"); the deals and the roster carry later records, which a run as of a
date must not read. The plan states a bookings target by segment and a few inputs; the evidence is
the forecast tests' own.
"""

import dataclasses
from datetime import date

import numpy as np

from engine.harness.contract.plan import PlanLine, PlanLines
from engine.harness.contract.snapshot import Measure
from engine.harness.planning.assumptions import AssumptionSet
from engine.harness.planning.bridge import State
from engine.harness.tests.forecast_support import (
    evidence,
    with_assumptions,
)
from engine.harness.tests.forecast_support import world as base_world
from engine.harness.tests.planning_support import make_deals

SMB = "segment=SMB;source=Paid"
MID = "segment=Mid-Market;source=Partner"
RENAMED = {"Paid": SMB, "Partner": MID}
FREEZE = date(2025, 6, 30)
TODAY = date(2025, 9, 30)
FISCAL_MONTHS = tuple(
    f"{2025 + (m > 12)}-{(m - 1) % 12 + 1:02d}-01" for m in range(2, 14)
)  # FY2025: February 2025 through January 2026
OPTIONS_STEP = 7


def _cut(snap, months: int):
    """The snapshot as it stood after `months` months of the year."""
    cut = {}
    for f in dataclasses.fields(snap):
        value = getattr(snap, f.name)
        if isinstance(value, Measure) and "month" in value.axes:
            ax = value.axes.index("month")
            cut[f.name] = Measure(
                value.axes,
                np.take(value.values, range(months), axis=ax),
                np.take(value.missing, range(months), axis=ax),
                value.bound,
            )
    return dataclasses.replace(
        snap, months=snap.months[:months], lanes=(SMB, MID), **cut
    )


def evidence_at(**over) -> AssumptionSet:
    """The forecast tests' evidence on the renamed lanes; keys of `over` are 'kind|lane'."""
    ev = evidence()
    renamed = AssumptionSet(
        "evidence",
        tuple(
            dataclasses.replace(a, lane=RENAMED.get(a.lane, a.lane))
            for a in ev.assumptions
        ),
    )
    return with_assumptions(renamed, **over) if over else renamed


def deals_of(extra_late: int = 4):
    """Open deals created before the freeze, deals created before today, and `extra_late` created
    after today (which a run as of today must not read)."""
    created = np.array(
        ["2025-06-02"] * 8 + ["2025-08-04"] * 6 + ["2025-10-15"] * extra_late,
        dtype="datetime64[D]",
    )
    n = len(created)
    created = created + (np.arange(n) % 9).astype("timedelta64[D]")
    return make_deals(
        created=created,
        lane=[i % 2 for i in range(n)],
        win_t=np.full(n, 9999.0),
        loss_t=np.full(n, 9999.0),
        world_end="2025-12-31",
        late_t=np.full(n, 5.0),
        lanes=(SMB, MID),
        amount_cents=np.full(n, 1_000_000),
    )


def state(
    date_: date, evidence_set: AssumptionSet | None = None, extra_late=4
) -> State:
    snap, _, _, _ = base_world()
    months = {FREEZE: 6, TODAY: 9}[date_]
    cut = _cut(snap, months)
    return State(cut, deals_of(extra_late), cut.roster, evidence_set or evidence_at())


def line(
    metric,
    lane,
    period,
    value,
    unit,
    role,
    author="Plan author",
    at="2025-06-30T12:00:00Z",
):
    return PlanLine("FY25-v1", metric, lane, period, value, unit, role, author, at)


def series(metric, lane, value, unit, role="input", **kw):
    return [line(metric, lane, m, value, unit, role, **kw) for m in FISCAL_MONTHS]


def plan(
    smb_target=60_000_000,
    mid_target=40_000_000,
    inputs=(),
    extra=(),
) -> PlanLines:
    """A plan frozen on FREEZE: a bookings target a month by segment, and `inputs` (lines)."""
    lines = [
        *series("bookings", "segment=SMB", smb_target // 12, "cents", "target"),
        *series("bookings", "segment=Mid-Market", mid_target // 12, "cents", "target"),
        *inputs,
        *extra,
    ]
    return PlanLines("FY25-v1", "2025-06-30T23:59:59Z", tuple(lines))


def win_rate(lane, value, **kw):
    return series("win_rate", lane, value, "ratio", **kw)


def average_deal(lane, value_cents, **kw):
    return series("average_deal", lane, value_cents, "cents", **kw)
