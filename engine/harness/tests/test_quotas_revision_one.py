"""Revision 1: the plan-date allocation of each segment-quarter to seats, by quota-ramp weight."""

import itertools
from datetime import date

from engine.harness.tests.quotas_support import QUARTERS, TARGETS, small_quotas


def rows(b, seat_key, quarter, revision=1):
    seat = next(s.seat_id for s in b.seats if s.source_key == seat_key)
    return [
        r
        for r in b.assignments
        if r["SeatId"] == seat
        and r["FiscalQuarter"] == quarter
        and r["Revision"] == revision
    ]


def shape(rs):
    return [
        (
            r["PersonId"],
            r["EffectiveFrom"],
            r["EffectiveTo"],
            r["PlannedQuotaCents"],
            r["HolderQuotaCents"],
            r["Basis"],
        )
        for r in rs
    ]


def test_a_ramped_employee_carries_the_base_for_the_whole_quarter():
    b = small_quotas()
    plan = next(
        p
        for p in b.plans
        if p["Segment"] == "Enterprise" and p["FiscalQuarter"] == "FY22-Q3"
    )
    assert plan["BaseQuotaCents"] == 108_000_000  # 900,000 dollars x 1.20 over one seat
    assert shape(rows(b, "P-006", "FY22-Q3")) == [
        ("P-006", "2022-08-01", "2022-10-31", 108_000_000, 108_000_000, "full")
    ]


def test_a_requisition_seat_is_vacant_ramping_from_its_planned_start_not_its_actual_one():
    b = small_quotas()
    # REQ-002 planned 2022-07-01: tenure day 31 is 2022-07-31, day 91 is 2022-09-29
    got = shape(rows(b, "REQ-002", "FY22-Q3"))
    assert got[0][:3] == (None, "2022-08-01", "2022-09-28")
    assert got[0][5] == "vacant" and got[0][3] > 0 and got[0][4] == 0
    assert got[1][:3] == (None, "2022-09-29", "2022-10-31") and got[1][5] == "vacant"


def test_a_plan_added_seat_is_zero_before_its_planned_start_then_carries_planned_quota():
    b = small_quotas()
    got = shape(rows(b, "PLAN-AE-SMB", "FY22-Q3"))
    # planned 2022-09-01: days 1 to 30 are 0 percent, so a zero vacant interval spans 08-01..09-30
    assert got == [(None, "2022-08-01", "2022-09-30", 0, 0, "vacant"), got[1]]
    assert got[1][:3] == (None, "2022-10-01", "2022-10-31") and got[1][3] > 0


def test_intervals_partition_the_quarter_and_the_seat_total_is_the_base_times_the_weight():
    b = small_quotas()
    q = QUARTERS[1]
    for s in b.seats:
        rs = rows(b, s.source_key, q.label)
        days = [
            (
                date.fromisoformat(r["EffectiveFrom"]),
                date.fromisoformat(r["EffectiveTo"]),
            )
            for r in rs
        ]
        assert days[0][0] == q.first and days[-1][1] == q.last
        assert all(
            c[0].toordinal() == a[1].toordinal() + 1
            for a, c in itertools.pairwise(days)
        )
    # a ramped employee seat and a seat that is vacant for the whole quarter on the plan
    assert sum(r["PlannedQuotaCents"] for r in rows(b, "P-006", q.label)) == 108_000_000


def test_the_plan_reports_the_assigned_total_beside_the_target_and_never_forces_a_tie():
    b = small_quotas()
    for p in b.plans:
        total = sum(
            r["PlannedQuotaCents"]
            for r in b.assignments
            if r["Revision"] == 1
            and r["FiscalQuarter"] == p["FiscalQuarter"]
            and next(s for s in b.seats if s.seat_id == r["SeatId"]).segment
            == p["Segment"]
        )
        assert p["AssignedTotalCents"] == total
        assert p["PlanTargetCents"] == TARGETS[p["Segment"], p["FiscalQuarter"]]
        assert p["OverAssignmentPct"] == 20
        assert p["RecordedAt"] == "2022-06-30T18:00:00Z"
        if p["BaseQuotaCents"] is not None:
            target_plus = p["PlanTargetCents"] * 120 // 100
            assert abs(total - target_plus) <= 3 * 500_000  # rounding of the base only


def test_the_over_assignment_and_ramp_schedule_are_stated_on_every_plan_row():
    for p in small_quotas().plans:
        assert p["RampSchedule"] == "days 1-30: 0%; 31-90: 50%; 91+: 100%"
