"""The seat ledger: only plan-date employees, plan-date open requisitions and the plan's added hires."""

from datetime import date

from engine.harness.tests.quotas_support import (
    PLAN_DATE,
    build,
    people_with,
    small_quotas,
)


def seats_by_key(b):
    return {s.source_key: s for s in b.seats}


def test_the_ledger_is_employees_open_requisitions_and_added_hires_with_exact_planned_starts():
    seats = seats_by_key(small_quotas())
    assert {
        k: (s.source, s.segment, s.team, s.planned_start) for k, s in seats.items()
    } == {
        "P-001": ("employee", "SMB", "AE-SMB", PLAN_DATE),
        "P-002": ("employee", "SMB", "AE-SMB", PLAN_DATE),
        "P-003": ("employee", "SMB", "AE-SMB", PLAN_DATE),
        "P-005": ("employee", "Mid-Market", "AE-MidMarket", PLAN_DATE),
        "P-006": ("employee", "Enterprise", "AE-Enterprise", PLAN_DATE),
        "REQ-002": ("requisition", "SMB", "AE-SMB", date(2022, 7, 1)),
        "PLAN-AE-SMB": ("plan_added", "SMB", "AE-SMB", date(2022, 9, 1)),
    }
    assert [s.seat_id for s in small_quotas().seats] == [
        f"QS-{i:03d}" for i in range(1, 8)
    ]


def test_nobody_who_left_before_the_plan_date_or_was_unknown_to_it_has_a_seat():
    keys = set(seats_by_key(small_quotas()))
    assert "P-004" not in keys  # left 2022-06-07
    assert "REQ-003" not in keys  # opened 2022-07-20, after the plan date


def test_a_future_end_date_cannot_change_who_is_on_the_ledger():
    base = small_quotas().seats
    for change in (
        {"P-002": {"end": None}},
        {"P-002": {"end": date(2022, 7, 15).toordinal()}},
    ):
        assert build(people_with(**change)).seats == base


def test_hires_are_matched_by_requisition_and_backfills_to_their_predecessors_seat():
    b = small_quotas()
    seats = seats_by_key(b)
    assert b.seat_of["P-014"] == seats["REQ-002"].seat_id  # REQ-002's hire
    assert b.seat_of["P-002-B"] == seats["P-002"].seat_id  # the backfill of an employee
    assert b.seat_of["P-001"] == seats["P-001"].seat_id


def test_plan_added_seats_stay_unmatched_by_any_hire():
    b = small_quotas()
    added = seats_by_key(b)["PLAN-AE-SMB"].seat_id
    assert added not in set(b.seat_of.values())


def test_a_hire_that_matches_no_seat_gets_no_quota_and_is_counted():
    b = small_quotas()
    # P-015 (REQ-003, unknown at the plan date), P-004-B (backfill of someone gone before the
    # plan date), P-017 (REQ-005, opened later still): none is placed in a convenient vacancy
    assert b.unmatched == ("P-004-B", "P-015", "P-017")
    assert not {"P-004-B", "P-015", "P-017"} & {r["PersonId"] for r in b.assignments}
