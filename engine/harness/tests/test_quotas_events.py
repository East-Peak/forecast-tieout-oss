"""Revisions: a requisition hire, a departure and a backfill each append whole interval schedules
on the day they are known; earlier revisions are never altered."""

from engine.harness.tests.quotas_support import small_quotas


def revisions(b, seat_key, quarter):
    seat = next(s.seat_id for s in b.seats if s.source_key == seat_key)
    out = {}
    for r in b.assignments:
        if r["SeatId"] == seat and r["FiscalQuarter"] == quarter:
            out.setdefault(r["Revision"], []).append(r)
    return out


def shape(rs):
    return [
        (r["PersonId"], r["EffectiveFrom"], r["EffectiveTo"], r["Basis"]) for r in rs
    ]


def test_a_requisition_hire_adds_a_revision_on_its_start_day_ramping_from_its_actual_start():
    revs = revisions(small_quotas(), "REQ-002", "FY22-Q3")
    assert sorted(revs) == [1, 2]
    assert {r["RecordedAt"] for r in revs[2]} == {"2022-07-01T09:00:00Z"}
    # P-014 starts 2022-07-01: 50 percent on 08-01 (tenure day 32), 100 from 09-29 (day 91)
    assert shape(revs[2]) == [
        ("P-014", "2022-08-01", "2022-09-28", "ramping"),
        ("P-014", "2022-09-29", "2022-10-31", "prorated"),
    ]
    assert {r["RecordedAt"] for r in revs[1]} == {"2022-06-30T18:00:00Z"}


def test_a_departure_is_recorded_on_the_last_day_and_the_rest_of_the_quarter_is_unstaffed():
    revs = revisions(small_quotas(), "P-002", "FY22-Q3")
    assert sorted(revs) == [1, 2]
    assert {r["RecordedAt"] for r in revs[2]} == {
        "2022-10-14T17:00:00Z"
    }  # P-002's last day
    assert shape(revs[2]) == [
        ("P-002", "2022-08-01", "2022-10-14", "prorated"),
        (None, "2022-10-15", "2022-10-31", "vacant"),
    ]
    vacant = revs[2][1]
    assert vacant["HolderQuotaCents"] == 0
    assert vacant["UnstaffedQuotaCents"] == vacant["PlannedQuotaCents"] > 0
    # revision 1 still has the person to the end of the quarter, as planned
    assert shape(revs[1]) == [("P-002", "2022-08-01", "2022-10-31", "full")]


def test_a_departure_leaves_later_quarters_unstaffed_at_the_planned_amount_until_a_backfill_is_known():
    revs = revisions(small_quotas(), "P-002", "FY22-Q4")
    assert sorted(revs) == [1, 2, 3]
    assert shape(revs[1]) == [("P-002", "2022-11-01", "2023-01-31", "full")]
    assert shape(revs[2]) == [(None, "2022-11-01", "2023-01-31", "vacant")]
    assert revs[2][0]["HolderQuotaCents"] == 0
    assert revs[2][0]["PlannedQuotaCents"] == revs[1][0]["PlannedQuotaCents"]
    assert revs[2][0]["UnstaffedQuotaCents"] == revs[2][0]["PlannedQuotaCents"]


def test_a_backfill_takes_its_predecessors_seat_on_its_start_day_and_its_ramp_restarts():
    revs = revisions(small_quotas(), "P-002", "FY22-Q4")
    assert {r["RecordedAt"] for r in revs[3]} == {"2022-12-15T09:00:00Z"}
    # P-002-B starts 2022-12-15: 0 percent through 2023-01-13 (tenure day 30), then 50
    assert shape(revs[3]) == [
        (None, "2022-11-01", "2022-12-14", "vacant"),
        ("P-002-B", "2022-12-15", "2023-01-13", "ramping"),
        ("P-002-B", "2023-01-14", "2023-01-31", "ramping"),
    ]
    # the planned cents never move: the backfill's ramp costs a gap, the vacancy an unstaffed amount
    assert (
        sum(r["PlannedQuotaCents"] for r in revs[3]) == revs[1][0]["PlannedQuotaCents"]
    )
    assert revs[3][0]["UnstaffedQuotaCents"] == revs[3][0]["PlannedQuotaCents"] > 0
    assert revs[3][1]["HolderQuotaCents"] == 0 and revs[3][1]["RampGapCents"] > 0
    assert revs[3][2]["HolderQuotaCents"] > 0 and revs[3][2]["RampGapCents"] > 0


def test_an_unfilled_plan_seat_keeps_its_planned_quota_and_gains_no_revision():
    revs = revisions(small_quotas(), "PLAN-AE-SMB", "FY22-Q4")
    assert sorted(revs) == [1]
    # planned 2022-09-01: 50 percent through 2022-11-29 (tenure day 90), then 100 to quarter end
    assert shape(revs[1]) == [
        (None, "2022-11-01", "2022-11-29", "vacant"),
        (None, "2022-11-30", "2023-01-31", "vacant"),
    ]
    assert all(r["PlannedQuotaCents"] > 0 for r in revs[1])
    assert all(
        r["UnstaffedQuotaCents"] == r["PlannedQuotaCents"] for r in revs[1]
    )  # planned quota, unattained: the honest reading


def test_unmatched_hires_appear_in_no_assignment():
    b = small_quotas()
    persons = {r["PersonId"] for r in b.assignments} - {None}
    assert not persons & {"P-004-B", "P-015", "P-017"}
