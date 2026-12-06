"""The checks on quotas: counterfactual pairs (nothing recorded before an event depends on it),
interval sanity, employment as known at each revision's date."""

from dataclasses import replace
from datetime import date

from engine.harness.synth.quotas import quota_problems
from engine.harness.tests.quotas_support import (
    QUARTERS,
    build,
    people_with,
    small_company,
    small_quotas,
)

DEPARTURE = "2022-10-14T17:00:00Z"  # P-002's last day, as recorded
BACKFILL = "2022-12-15T09:00:00Z"  # P-002-B's start


def recorded_before(b, moment):
    return [r for r in b.assignments if r["RecordedAt"] < moment]


def test_removing_a_later_departure_leaves_every_earlier_revision_identical():
    without = [x for x in people_with(**{"P-002": {"end": None}}) if x.pid != "P-002-B"]
    other = build(without)
    assert (
        other.assignments != small_quotas().assignments
    )  # the departure did matter later
    assert recorded_before(other, DEPARTURE) == recorded_before(
        small_quotas(), DEPARTURE
    )
    assert other.plans == small_quotas().plans and other.seats == small_quotas().seats


def test_moving_a_later_departure_leaves_every_revision_before_both_dates_identical():
    moved = build(people_with(**{"P-002": {"end": date(2022, 11, 20).toordinal()}}))
    assert recorded_before(moved, DEPARTURE) == recorded_before(
        small_quotas(), DEPARTURE
    )
    assert recorded_before(moved, DEPARTURE) != moved.assignments


def test_moving_a_backfill_start_later_changes_nothing_recorded_before_the_original_start():
    moved = build(people_with(**{"P-002-B": {"start": date(2022, 12, 30).toordinal()}}))
    assert recorded_before(moved, BACKFILL) == recorded_before(small_quotas(), BACKFILL)
    assert moved.assignments != small_quotas().assignments


def test_the_finished_roster_passes_every_check():
    people = small_company().sim.people
    assert quota_problems(small_quotas(), people, QUARTERS) == []


def test_the_checks_catch_overlap_a_gap_a_leak_and_a_person_outside_employment():
    people = small_company().sim.people
    good = small_quotas()

    def broken(change):
        rows = [dict(r) for r in good.assignments]
        change(rows)
        return quota_problems(replace(good, assignments=tuple(rows)), people, QUARTERS)

    def first(rows, **where):
        return next(r for r in rows if all(r[k] == v for k, v in where.items()))

    def overlap(rows):
        r = first(rows, PersonId="P-002", Revision=2, FiscalQuarter="FY22-Q3")
        r["EffectiveTo"] = "2022-10-20"  # runs into the vacant interval that follows

    def outside(rows):
        first(rows, PersonId="P-006", FiscalQuarter="FY22-Q3")["EffectiveTo"] = (
            "2022-11-05"
        )

    def after_the_end(
        rows,
    ):  # a person interval past the last day, in a revision recorded after it
        first(
            rows, PersonId=None, SeatId="QS-002", Revision=2, FiscalQuarter="FY22-Q3"
        ).update(PersonId="P-002")

    def before_the_start(rows):
        first(rows, PersonId="P-014", Revision=2, FiscalQuarter="FY22-Q3")[
            "PersonId"
        ] = "P-015"

    def future_end_in_revision_one(
        rows,
    ):  # P-002's end, known only on 10-14, in a plan-date row
        first(rows, PersonId="P-002", Revision=1, FiscalQuarter="FY22-Q3")[
            "EffectiveTo"
        ] = "2022-10-14"

    def identity(rows):
        first(rows, PersonId="P-006", FiscalQuarter="FY22-Q3")["RampGapCents"] += 1

    def moved_total(rows):
        first(
            rows, PersonId=None, SeatId="QS-002", Revision=2, FiscalQuarter="FY22-Q3"
        )["PlannedQuotaCents"] += 1

    assert any("holder + unstaffed" in m for m in broken(identity))
    assert any("planned total moves" in m for m in broken(moved_total))
    assert any("overlap" in m for m in broken(overlap))
    assert any("quarter" in m for m in broken(outside))
    assert any("employment" in m for m in broken(after_the_end))
    assert any("employment" in m for m in broken(before_the_start))
    assert any("leak" in m for m in broken(future_end_in_revision_one))
    assert any("gap" in m for m in broken(future_end_in_revision_one))


def test_a_person_interval_never_goes_past_an_end_known_at_the_revisions_date():
    people = {x.pid: x for x in small_company().sim.people}
    for r in small_quotas().assignments:
        who = people.get(r["PersonId"])
        if who is None or who.end is None:
            continue
        known = r["RecordedAt"][:10] >= date.fromordinal(who.end).isoformat()
        if known:
            assert r["EffectiveTo"] <= date.fromordinal(who.end).isoformat()
