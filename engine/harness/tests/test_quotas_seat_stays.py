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
    seat_quota_cents,
    split_exact,
    weighted_pct_days,
)
from engine.harness.tests.quotas_support import QUARTERS, small_quotas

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


def test_a_backfill_ramping_against_a_fully_ramped_plan_has_exact_gap_cents():
    # base 92,000,000 over 92 days: 1,000,000 a day at 100 percent, 10,000 per percent-day / 100
    base = 92_000_000
    plan_stays = [Stay("P-1", FIRST - 400, None)]
    ppct = planned_pcts(FIRST, plan_stays, Q, RAMP)
    total = seat_quota_cents(base, weighted_pct_days(ppct), Q.days)
    assert total == base
    planned = frozen_allocation(ppct, total)
    stays = [Stay("P-1", FIRST - 400, FIRST + 19), Stay("P-1-B", FIRST + 20, None)]
    rows = schedule(planned, ppct, holder_labels(stays, Q, RAMP), Q, base)
    got = [
        (
            r["PersonId"],
            r["HolderRampPct"],
            r["PlannedQuotaCents"],
            r["HolderQuotaCents"],
            r["RampGapCents"],
            r["ExcessAssignedCents"],
            r["Basis"],
        )
        for r in rows
    ]
    assert got == [
        ("P-1", 100, 20_000_000, 20_000_000, 0, 0, "prorated"),
        ("P-1-B", 0, 30_000_000, 0, 30_000_000, 0, "ramping"),  # 30 days at 0 percent
        ("P-1-B", 50, 42_000_000, 21_000_000, 21_000_000, 0, "ramping"),  # 42 at 50
    ]
    assert all(identity_holds(r) for r in rows)


def test_a_hire_starting_earlier_than_planned_has_exact_excess_cents():
    base = 92_000_000
    ppct = planned_pcts(FIRST + 14, [], Q, RAMP)  # planned: 30 days at 0, then 48 at 50
    total = seat_quota_cents(base, weighted_pct_days(ppct), Q.days)
    assert total == 24_000_000
    planned = frozen_allocation(ppct, total)
    labels = holder_labels([Stay("P-2", FIRST, None)], Q, RAMP)
    rows = schedule(planned, ppct, labels, Q, base)
    got = [
        (
            r["EffectiveFrom"],
            r["PlannedQuotaCents"],
            r["HolderQuotaCents"],
            r["RampGapCents"],
            r["ExcessAssignedCents"],
            r["UnstaffedQuotaCents"],
        )
        for r in rows
    ]
    assert got == [
        ("2022-11-01", 0, 0, 0, 0, 0),
        ("2022-12-01", 0, 7_000_000, 0, 7_000_000, 0),  # 14 days at 50 vs planned 0
        ("2022-12-15", 23_000_000, 23_000_000, 0, 0, 0),
        ("2023-01-30", 1_000_000 * 1, 2_000_000, 0, 1_000_000, 0),  # 100 vs planned 50
    ]
    assert all(identity_holds(r) for r in rows)


def test_a_full_quarter_holder_is_full_even_where_the_planned_percent_changes():
    ppct = planned_pcts(FIRST + 14, [], Q, RAMP)  # the plan ramps through the quarter
    planned = frozen_allocation(ppct, 10_000_000)
    labels = holder_labels([Stay("P-1", FIRST - 400, None)], Q, RAMP)
    rows = schedule(planned, ppct, labels, Q, 92_000_000)
    assert len(rows) > 1 and {r["PlannedRampPct"] for r in rows} == {0, 50}
    assert {r["Basis"] for r in rows} == {"full"}


def test_a_holder_who_does_not_hold_every_day_is_prorated_at_100_percent():
    ppct = planned_pcts(FIRST, [Stay("P-1", FIRST - 400, None)], Q, RAMP)
    planned = frozen_allocation(ppct, 92_000_000)
    labels = holder_labels([Stay("P-1", FIRST - 400, FIRST + 9)], Q, RAMP)
    rows = schedule(planned, ppct, labels, Q, 92_000_000)
    assert [r["Basis"] for r in rows] == ["prorated", "vacant"]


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


def test_every_later_revision_sums_the_frozen_daily_allocation_over_its_own_dates():
    b = small_quotas()
    quarters = {q.label: q for q in QUARTERS}
    by_rev: dict[tuple[str, str, int], list[dict]] = {}
    for r in b.assignments:
        by_rev.setdefault((r["SeatId"], r["FiscalQuarter"], r["Revision"]), []).append(
            r
        )
    checked = 0
    for (seat, label, rev), rows in by_rev.items():
        if rev != 1:
            continue
        q = quarters[label]
        # the frozen daily allocation, rebuilt from revision 1 alone
        pct = [0] * q.days
        for r in rows:
            a = date.fromisoformat(r["EffectiveFrom"]).toordinal() - q.first.toordinal()
            z = date.fromisoformat(r["EffectiveTo"]).toordinal() - q.first.toordinal()
            pct[a : z + 1] = [r["PlannedRampPct"]] * (z - a + 1)
        daily = split_exact(sum(r["PlannedQuotaCents"] for r in rows), pct)
        for later in range(2, 20):
            for r in by_rev.get((seat, label, later), []):
                a = (
                    date.fromisoformat(r["EffectiveFrom"]).toordinal()
                    - q.first.toordinal()
                )
                z = (
                    date.fromisoformat(r["EffectiveTo"]).toordinal()
                    - q.first.toordinal()
                )
                assert r["PlannedQuotaCents"] == sum(daily[a : z + 1])
                assert set(pct[a : z + 1]) == {r["PlannedRampPct"]}
                checked += 1
    assert checked > 0
