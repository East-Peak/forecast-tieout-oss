"""One convention for a backfill's id, shared by the people generator and the quota matcher."""

from dataclasses import replace
from datetime import date

from engine.harness.synth.people import backfill_id, predecessor_id
from engine.harness.synth.quotas import match_hires
from engine.harness.tests.quotas_support import PLAN_DATE, build, people_with


def test_the_helpers_are_inverse_and_leave_other_ids_alone():
    assert backfill_id("P-002") == "P-002-B"
    assert backfill_id("P-002-B") == "P-002-B-B"
    assert predecessor_id("P-002-B-B") == "P-002-B"
    assert predecessor_id("P-002-B") == "P-002"
    assert predecessor_id("P-002") is None


def test_a_chained_backfill_resolves_to_the_original_seat():
    people = people_with(**{"P-002-B": {"end": date(2023, 1, 10).toordinal()}})
    original = next(x for x in people if x.pid == "P-002-B")
    people.append(
        replace(
            original,
            pid=backfill_id("P-002-B"),
            start=date(2023, 1, 20).toordinal(),
            end=None,
        )
    )
    built = build(people)
    assert built.seat_of["P-002-B-B"] == built.seat_of["P-002"]
    seats = list(built.seats)
    chains, _ = match_hires(people, seats, PLAN_DATE, date(2023, 4, 30))
    chain = chains[built.seat_of["P-002"]]
    assert [x.pid for x in chain] == ["P-002", "P-002-B", "P-002-B-B"]
