"""Gate 3b: quota stays on the seat. The plan-date allocation of each seat-quarter is frozen per
day; later revisions only repartition the days by holder."""

from datetime import date

from engine.harness.synth.params import SalesOrgParams
from engine.harness.synth.quotas import (
    Quarter,
    Stay,
    frozen_allocation,
    holder_labels,
    planned_pcts,
    schedule,
)
from engine.harness.tests.quotas_support import small_quotas

RAMP = SalesOrgParams().quota_ramp
Q = Quarter("FY22-Q4", date(2022, 11, 1), date(2023, 1, 31))  # 92 days
FIRST = Q.first.toordinal()


def identity_holds(r):
    return (
        r["PlannedQuotaCents"]
        == r["HolderQuotaCents"]
        + r["UnstaffedQuotaCents"]
        + r["RampGapCents"]
        - r["ExcessAssignedCents"]
    )


def test_the_frozen_allocation_is_exact_per_day_and_follows_the_planned_ramp():
    pct = planned_pcts(date(2022, 12, 1).toordinal(), [], Q, RAMP)
    assert pct[:30] == [0] * 30 and pct[30] == 0 and pct[-1] == 50  # day 62 of the ramp
    cents = frozen_allocation(pct, 10_000_001)
    assert sum(cents) == 10_000_001 and cents[:30] == [0] * 30
    assert all(c >= 0 for c in cents)


def test_a_holder_at_the_planned_ramp_is_planned_equals_holder_with_no_gap():
    stays = [Stay("P-1", FIRST - 400, None)]
    ppct = planned_pcts(FIRST, stays, Q, RAMP)
    planned = frozen_allocation(ppct, 108_000_000)
    rows = schedule(planned, ppct, holder_labels(stays, Q, RAMP), Q, 108_000_000)
    assert len(rows) == 1 and rows[0]["Basis"] == "full"
    r = rows[0]
    assert r["PlannedQuotaCents"] == r["HolderQuotaCents"] == 108_000_000
    assert (r["UnstaffedQuotaCents"], r["RampGapCents"], r["ExcessAssignedCents"]) == (
        0,
        0,
        0,
    )
    assert (r["PlannedRampPct"], r["HolderRampPct"]) == (100, 100)


def test_a_departure_leaves_the_planned_cents_unstaffed_and_the_total_unmoved():
    stays0 = [Stay("P-1", FIRST - 400, None)]
    ppct = planned_pcts(FIRST, stays0, Q, RAMP)
    planned = frozen_allocation(ppct, 108_000_001)
    stays1 = [Stay("P-1", FIRST - 400, FIRST + 30)]
    rows = schedule(planned, ppct, holder_labels(stays1, Q, RAMP), Q, 108_000_001)
    assert [r["PersonId"] for r in rows] == ["P-1", None]
    assert [r["Basis"] for r in rows] == ["prorated", "vacant"]
    assert (
        sum(r["PlannedQuotaCents"] for r in rows) == 108_000_001
    )  # exact, rounding too
    assert rows[1]["HolderQuotaCents"] == 0
    assert rows[1]["UnstaffedQuotaCents"] == rows[1]["PlannedQuotaCents"] > 0
    assert all(identity_holds(r) for r in rows)


def test_a_backfill_in_ramp_leaves_a_ramp_gap_and_an_early_start_an_excess():
    stays = [Stay("P-1", FIRST - 400, FIRST + 9), Stay("P-1-B", FIRST + 20, None)]
    ppct = planned_pcts(FIRST, [Stay("P-1", FIRST - 400, None)], Q, RAMP)
    planned = frozen_allocation(ppct, 90_000_000)
    rows = schedule(planned, ppct, holder_labels(stays, Q, RAMP), Q, 90_000_000)
    gap = [r for r in rows if r["RampGapCents"] > 0]
    assert gap and all(r["PersonId"] == "P-1-B" for r in gap)
    assert all(r["HolderRampPct"] < r["PlannedRampPct"] for r in gap)
    assert all(identity_holds(r) for r in rows)
    assert sum(r["PlannedQuotaCents"] for r in rows) == 90_000_000
    # a seat planned to start 11-15 whose holder starts 11-01 earns more than planned: excess
    early = [Stay("P-2", FIRST, None)]
    ppct = planned_pcts(FIRST + 14, [], Q, RAMP)
    planned = frozen_allocation(ppct, 90_000_000)
    rows = schedule(planned, ppct, holder_labels(early, Q, RAMP), Q, 90_000_000)
    assert any(r["ExcessAssignedCents"] > 0 for r in rows)
    assert all(identity_holds(r) and r["UnstaffedQuotaCents"] == 0 for r in rows)
    assert sum(r["PlannedQuotaCents"] for r in rows) == 90_000_000


def test_every_seat_quarter_keeps_revision_ones_planned_total_in_every_revision():
    b = small_quotas()
    totals: dict[tuple[str, str, int], int] = {}
    for r in b.assignments:
        key = (r["SeatId"], r["FiscalQuarter"], r["Revision"])
        totals[key] = totals.get(key, 0) + r["PlannedQuotaCents"]
    assert any(k[2] > 1 for k in totals)
    for (seat, q, _), total in totals.items():
        assert total == totals[seat, q, 1]
    assert all(identity_holds(r) for r in b.assignments)
    assert all(
        min(
            r[k]
            for k in (
                "PlannedQuotaCents",
                "HolderQuotaCents",
                "UnstaffedQuotaCents",
                "RampGapCents",
                "ExcessAssignedCents",
            )
        )
        >= 0
        for r in b.assignments
    )


def test_the_team_obligation_is_constant_and_unstaffed_appears_after_a_departure():
    b = small_quotas()
    from engine.harness.synth.quotas import (
        holder_quota_cents,
        planned_quota_cents,
    )

    base = planned_quota_cents(b.assignments, "2022-06-30T23:00:00Z")
    for cutoff in (
        "2022-10-20T00:00:00Z",
        "2022-12-20T00:00:00Z",
        "2023-04-01T00:00:00Z",
    ):
        assert planned_quota_cents(b.assignments, cutoff) == base
    after = [r for r in b.assignments if r["RecordedAt"] == "2022-10-14T17:00:00Z"]
    assert any(r["UnstaffedQuotaCents"] > 0 for r in after)
    assert holder_quota_cents(b.assignments, "2022-12-20T00:00:00Z") < base
