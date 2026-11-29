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


def cutoff(date_: date) -> str:
    """The knowledge cutoff of a state as of `date_`: the end of that day."""
    return f"{date_}T23:59:59Z"


def stamped(ev: AssumptionSet, date_: date) -> AssumptionSet:
    """`ev` as if estimated as of `date_` and known by the end of it."""
    return dataclasses.replace(
        ev,
        assumptions=tuple(
            dataclasses.replace(
                a,
                recorded_at=cutoff(date_),
                provenance=dataclasses.replace(
                    a.provenance, as_of=str(date_), known_at=cutoff(date_)
                ),
            )
            for a in ev.assumptions
        ),
    )


def corrected(deals):
    """`deals` with a correction to a deal that already exists: its amount (deal 0), effective five
    days before TODAY and recorded after it."""
    when = np.datetime64(TODAY, "D") - np.timedelta64(5, "D")
    when_s = when.astype("datetime64[s]")
    recorded = np.datetime64("2025-10-20T00:00:00")
    deal = np.concatenate([deals.amount_deal, [0]])
    effective = np.concatenate([deals.amount_effective, [when_s]])
    order = np.lexsort((effective, deal))  # sorted by deal, then time
    return dataclasses.replace(
        deals,
        amount_deal=deal[order],
        amount_cents=np.concatenate([deals.amount_cents, [9_000_000]])[order],
        amount_effective=effective[order],
        amount_recorded=np.concatenate([deals.amount_recorded, [recorded]])[order],
    )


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
    date_: date,
    evidence_set: AssumptionSet | None = None,
    extra_late=4,
    corrections=False,
    rows=None,
) -> State:
    """The state as of `date_`: the evidence estimated, and known, as of that date; `rows` replace
    the world's roster (AEs by default)."""
    snap, _, _, _ = base_world(rows=rows)
    months = {FREEZE: 6, TODAY: 9}[date_]
    cut = _cut(snap, months)
    deals = deals_of(extra_late)
    return State(
        cut,
        corrected(deals) if corrections else deals,
        cut.roster,
        stamped(evidence_set or evidence_at(), date_),
        date_,
        cutoff(date_),
    )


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


# ---- a roster with more than one role and segment, and requisitions in the evidence ----


def hiring_rows():
    """AEs in both segments and a BDR, all on the one team."""
    from engine.harness.tests.planning_support import person_rows

    return [
        *person_rows("ae1", "AE", "AE-X", "2024-01-01", segment="SMB"),
        *person_rows("ae2", "AE", "AE-X", "2024-06-01", segment="SMB"),
        *person_rows("ae3", "AE", "AE-X", "2024-03-01", segment="Mid-Market"),
        *person_rows("bdr1", "BDR", "AE-X", "2024-03-01", segment="SMB"),
    ]


def requisitions(*roles, delay_days=10):
    """Evidence heads: one open requisition per role, planned for the months after TODAY."""
    from engine.harness.planning.assumptions import (
        Heads,
        RequisitionStart,
        StartDelay,
    )

    delay = StartDelay((delay_days,), (0.0,), 12, 0, "test", delay_days)
    return Heads(
        tuple(
            RequisitionStart(f"REQ-{i}", "AE-X", role, f"2025-1{i}-01", 0, delay, None)
            for i, role in enumerate(roles)
        )
    )


def hiring_states(heads=None):
    """(freeze, today) states on the hiring roster, the evidence holding `heads`."""
    ev = evidence_at(**{"heads|*": heads}) if heads else evidence_at()
    rows = hiring_rows()
    return state(FREEZE, ev, rows=rows), state(TODAY, ev, rows=rows)


def stepped(metric, lane, unit, first, steps):
    """A series that holds `first`, then takes each value of `steps` ({"2025-11-01": 4}) from its month."""
    out, current = [], first
    for m in FISCAL_MONTHS:
        current = steps.get(m, current)
        out.append(line(metric, lane, m, current, unit, "input"))
    return out
