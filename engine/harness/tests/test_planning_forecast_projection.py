"""The projected roster: periods, requisition start distributions, attrition, carrying and sourcing exposure."""

from datetime import date

import numpy as np
import pytest

from engine.harness.contract.workload import load_workload_b
from engine.harness.planning.assumptions import RequisitionStart, StartDelay
from engine.harness.planning.projection import make_periods, positions_at, project
from engine.harness.planning.roster import RampCurve, people_at

STEP = RampCurve((0.0,))  # fixture B's ramp: 0 in the start month, 1 from the next
NO_ATTRITION = {"AE": 0.0, "BDR": 0.0}
K = "2025-12-31T00:00:00Z"


def delay(*days_surv):
    days, surv = zip(*days_surv, strict=True)
    return StartDelay(tuple(days), tuple(surv), 12, 0, "AE", max(days))


def req(planned, d, req_id="R1", elapsed=0):
    return RequisitionStart(req_id, "AE-SMB", "AE", planned, elapsed, d)


def fixture_b_people(as_of):
    snap, _, _ = load_workload_b()
    ae = [r for r in snap.roster.rows if r.role == "AE" and r.person_id != "AE-Three"]
    return people_at(type(snap.roster)(tuple(ae)), as_of, K)


def test_a_mid_month_as_of_gets_a_stub_period_and_a_month_end_does_not():
    mid = make_periods(date(2025, 1, 24), 3)
    assert [p.label for p in mid] == ["2025-01", "2025-02", "2025-03", "2025-04"]
    assert (mid[0].start, mid[0].end, mid[0].days) == (
        date(2025, 1, 25),
        date(2025, 1, 31),
        7,
    )
    assert mid[0].share == pytest.approx(7 / 31)
    end = make_periods(date(2025, 1, 31), 3)
    assert [p.label for p in end] == ["2025-02", "2025-03", "2025-04"]
    assert end[0].days == 28 and end[0].share == 1.0


def test_fixture_b_capacity_follows_from_the_roster_and_a_step_ramp_when_the_hire_slips():
    people = fixture_b_people(date(2025, 1, 31))
    periods = make_periods(date(2025, 1, 31), 8)
    slipped = req("2025-04-01", delay((61, 0.0)))  # planned April, started June 1
    pos, flags = positions_at(people, [slipped], date(2025, 1, 31))
    proj = project(pos, periods, NO_ATTRITION, STEP, {})
    assert (proj.ramped["AE-SMB"] * 4).tolist() == [8, 8, 8, 8, 8, 12, 12, 12]
    assert proj.heads["AE-SMB"].tolist() == [2, 2, 2, 2, 3, 3, 3, 3]
    assert flags == ()


def test_the_unslipped_hire_gives_fixture_bs_counterfactual_capacity():
    people = fixture_b_people(date(2025, 1, 31))
    pos, _ = positions_at(
        people, [req("2025-04-01", delay((0, 0.0)))], date(2025, 1, 31)
    )
    proj = project(pos, make_periods(date(2025, 1, 31), 8), NO_ATTRITION, STEP, {})
    assert (proj.ramped["AE-SMB"] * 4).tolist() == [8, 8, 8, 12, 12, 12, 12, 12]


def test_a_start_delay_distribution_gives_the_expected_ramped_heads():
    people = fixture_b_people(date(2025, 1, 31))
    half = delay((0, 0.5), (61, 0.0))  # starts April 1 or June 1, equally likely
    pos, _ = positions_at(people, [req("2025-04-01", half)], date(2025, 1, 31))
    proj = project(pos, make_periods(date(2025, 1, 31), 8), NO_ATTRITION, STEP, {})
    assert proj.ramped["AE-SMB"].tolist() == pytest.approx([2, 2, 2, 2.5, 2.5, 3, 3, 3])


def test_the_wait_so_far_conditions_the_start_and_a_wait_past_the_evidence_is_flagged():
    as_of = date(2025, 5, 1)
    d = delay((0, 0.5), (30, 0.25), (61, 0.0))
    # planned 2025-04-01, 30 days elapsed: those already started at 0 are gone; the rest start at 61
    pos, flags = positions_at([], [req("2025-04-01", d, elapsed=30)], as_of)
    assert [(a, round(p, 6)) for a, p in pos[0].atoms] == [(date(2025, 6, 1), 1.0)]
    assert flags == ()
    pos, flags = positions_at([], [req("2024-10-01", d, elapsed=210)], as_of)
    assert pos[0].atoms == ()
    assert "beyond every observed delay" in flags[0]


def test_attrition_is_an_expected_hazard_from_t_for_people_and_from_the_start_for_hires():
    people = fixture_b_people(date(2025, 1, 31))
    pos, _ = positions_at(people, [], date(2025, 1, 31))
    hazard = 0.02
    proj = project(
        pos, make_periods(date(2025, 1, 31), 3), {"AE": hazard, "BDR": 0.0}, STEP, {}
    )
    days = np.array([28, 28 + 31, 28 + 31 + 30])
    assert proj.ramped["AE-SMB"].tolist() == pytest.approx(
        2 * np.exp(-hazard / 30.4375 * days)
    )
    hire, _ = positions_at([], [req("2025-04-01", delay((0, 0.0)))], date(2025, 1, 31))
    p2 = project(
        hire, make_periods(date(2025, 1, 31), 6), {"AE": hazard, "BDR": 0.0}, STEP, {}
    )
    # starts Apr 1, ramped from May; one month in the hire has survived May 31 - Apr 1 = 60 days
    assert p2.ramped["AE-SMB"][3] == pytest.approx(np.exp(-hazard / 30.4375 * 60))


def test_simulated_departures_and_starts_are_whole_people_and_average_to_the_expectation():
    people = fixture_b_people(date(2025, 1, 31))
    pos, _ = positions_at(
        people, [req("2025-04-01", delay((0, 0.5), (61, 0.0)))], date(2025, 1, 31)
    )
    periods = make_periods(date(2025, 1, 31), 8)
    rates = {"AE": 0.03, "BDR": 0.0}
    expected = project(pos, periods, rates, STEP, {}).ramped["AE-SMB"]
    rng = np.random.default_rng(3)
    draws = np.array(
        [
            project(pos, periods, rates, STEP, {}, rng).ramped["AE-SMB"]
            for _ in range(600)
        ]
    )
    assert np.all(draws == np.round(draws))
    assert np.abs(draws.mean(axis=0) - expected).max() < 0.12


def test_sourcing_exposure_is_ramp_weighted_by_role_and_segment_and_a_missing_ramp_is_not_guessed():
    from engine.harness.contract.snapshot import RosterObservation, RosterObservations

    rows = RosterObservations(
        tuple(
            RosterObservation(
                pid,
                "BDR",
                "BDR",
                "SMB",
                start,
                None,
                None,
                f"{start}T00:00:00Z",
                f"{start}T00:00:00Z",
            )
            for pid, start in (("old", "2024-01-01"), ("new", "2025-01-15"))
        )
    )
    people = people_at(rows, date(2025, 1, 31), K)
    pos, _ = positions_at(people, [], date(2025, 1, 31))
    periods = make_periods(date(2025, 1, 31), 2)
    ramp = RampCurve((0.5, 0.75))
    got = project(pos, periods, NO_ATTRITION, STEP, {"BDR": ramp}).sourcing[
        ("BDR", "SMB")
    ]
    assert got.tolist() == pytest.approx(
        [1.75, 2.0]
    )  # old: 1; new (Jan 15): tenure month 2 on Feb 28 -> .75, month 3 -> 1
    blind = project(pos, periods, NO_ATTRITION, STEP, {"BDR": None}).sourcing[
        ("BDR", "SMB")
    ]
    assert np.isnan(
        blind
    ).all()  # someone is still in the ramp and the ramp is not estimated
    only_old, _ = positions_at(
        [a for a in people if a.person_id == "old"], [], date(2025, 1, 31)
    )
    tenured = project(only_old, periods, NO_ATTRITION, STEP, {"BDR": None}).sourcing[
        ("BDR", "SMB")
    ]
    assert tenured.tolist() == [1.0, 1.0]  # a fully tenured team needs no ramp
