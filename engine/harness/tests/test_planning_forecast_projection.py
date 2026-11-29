"""The projected roster: periods, requisition start distributions, attrition, carrying and sourcing exposure."""

from datetime import date, timedelta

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


def test_sourcing_exposure_is_ramp_weighted_by_role_and_segment_and_a_missing_ramp_takes_the_stated_prior():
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
    # old: 1; new (Jan 15): tenure month 1 to Feb 14, month 2 to Mar 14, then fully ramped, by the day
    assert got.tolist() == pytest.approx(
        [1 + (14 * 0.5 + 14 * 0.75) / 28, 1 + (14 * 0.75 + 17 * 1.0) / 31]
    )
    blind = project(pos, periods, NO_ATTRITION, STEP, {"BDR": None}).sourcing[
        ("BDR", "SMB")
    ]
    assert blind.tolist() == pytest.approx(
        [1 + (14 / 6 + 14 * 2 / 6) / 28, 1 + (14 * 2 / 6 + 17 * 3 / 6) / 31]
    )  # the new hire is in tenure months 1 to 3 of the prior ramp, marked as filled
    only_old, _ = positions_at(
        [a for a in people if a.person_id == "old"], [], date(2025, 1, 31)
    )
    tenured = project(only_old, periods, NO_ATTRITION, STEP, {"BDR": None}).sourcing[
        ("BDR", "SMB")
    ]
    assert tenured.tolist() == [1.0, 1.0]  # a fully tenured team needs no ramp


def _bdr_people(start, as_of):
    from engine.harness.contract.snapshot import RosterObservation, RosterObservations

    rows = RosterObservations(
        (
            RosterObservation(
                "x", "BDR", "BDR", "SMB", start, None, None,
                f"{start}T00:00:00Z", f"{start}T00:00:00Z",
            ),
        )
    )  # fmt: skip
    return people_at(rows, as_of, K)


def test_an_unknown_ramp_is_filled_by_the_prior_only_in_the_months_it_touches():
    """A BDR in tenure month 11 at T: months with tenure <= 12 use the prior ramp and are marked
    filled; later months are known (weight 1) and unmarked. Nothing becomes NaN (review item 2)."""
    people = _bdr_people("2024-02-01", date(2024, 12, 31))  # tenure month 11 on Dec 31
    pos, _ = positions_at(people, [], date(2024, 12, 31))
    periods = make_periods(
        date(2024, 12, 31), 4
    )  # Jan..Apr 2025: tenure 12, 13, 14, 15
    proj = project(pos, periods, NO_ATTRITION, STEP, {"BDR": None})
    got = proj.sourcing[("BDR", "SMB")]
    assert np.isfinite(got).all()
    assert got.tolist() == pytest.approx([1.0, 1.0, 1.0, 1.0])
    assert proj.filled[("BDR", "SMB")].tolist() == [True, False, False, False]


def test_unresolved_start_delay_mass_continues_on_the_last_supported_hazard_not_never():
    """30% of comparable requisitions still unfilled at 90 days: in a two-year projection the
    start is not lost. The mass continues at the constant hazard of the last supported quarter, flagged."""
    from engine.harness.planning.projection import requisition_atoms

    d = delay((30, 0.6), (60, 0.45), (90, 0.3))
    atoms, note = requisition_atoms(req("2025-02-01", d), date(2025, 2, 1))
    assert sum(p for _, p in atoms) > 0.99
    assert "constant hazard" in note
    late = [a for a, _ in atoms if (a - date(2025, 2, 1)).days > 90]
    assert late and max(late) <= date(2025, 2, 1) + timedelta(days=1100)
    # the observed part is untouched: 40% start by day 30
    early = sum(p for a, p in atoms if (a - date(2025, 2, 1)).days <= 30)
    assert early == pytest.approx(0.4)


def test_a_requisition_without_a_segment_keeps_the_derivation_from_its_team():
    as_of = date(2025, 1, 31)
    people = fixture_b_people(as_of)
    plain, _ = positions_at(
        people,
        [req("2025-04-01", delay((0, 0.0)))],
        as_of,
        {"AE-SMB": "SMB"},
    )
    assert plain[-1].segment == "SMB"  # the team's segment
    assert repr(req("2025-04-01", delay((0, 0.0)))).count("segment") == 0
    other = RequisitionStart("B1", "BDR", "BDR", "2025-04-01", 0, delay((0, 0.0)))
    assert positions_at(people, [other], as_of)[0][-1].segment is None


def test_a_requisition_that_carries_a_segment_uses_it():
    as_of = date(2025, 1, 31)
    people = fixture_b_people(as_of)
    bdr = RequisitionStart(
        "B1", "BDR", "BDR", "2025-04-01", 0, delay((0, 0.0)), segment="SMB"
    )
    pos, _ = positions_at(people, [bdr], as_of)
    assert pos[-1].segment == "SMB" and pos[-1].team == "BDR"
    proj = project(pos, make_periods(as_of, 8), NO_ATTRITION, STEP, {})
    assert ("BDR", "SMB") in proj.sourcing and ("BDR", None) not in proj.sourcing
    assert (
        "AE-SMB" in proj.heads and "BDR" in proj.heads
    )  # its own team, not an AE team
    assert proj.heads["AE-SMB"].tolist() == [2] * 8
