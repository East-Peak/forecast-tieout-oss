"""Roster exposure, sourcing ramp, attrition and requisition slip, as known at K."""

from datetime import date

import numpy as np
import pytest

from engine.harness.contract.snapshot import PendingRequisition, RosterObservations
from engine.harness.contract.workload import load_workload_b
from engine.harness.planning.roster import (
    RampCurve,
    RampOptions,
    exposure,
    fit_attrition,
    fit_ramp,
    fit_slip,
    people_at,
    requisition_starts,
    tenure_month,
)
from engine.harness.tests.planning_support import make_snapshot, person_rows

HALF = RampCurve((0.5,))
K = "2026-12-31T00:00:00Z"


def roster(*persons):
    rows = []
    for p in persons:
        rows += person_rows(*p[:5], **(p[5] if len(p) > 5 else {}))
    return RosterObservations(tuple(rows))


def test_tenure_months_are_anniversary_months():
    start = date(2026, 1, 31)
    assert tenure_month(start, date(2026, 1, 30)) == 0
    assert tenure_month(start, date(2026, 1, 31)) == 1
    assert (
        tenure_month(start, date(2026, 2, 27)) == 1
    )  # month 1 runs to the clamped 02-28
    assert tenure_month(start, date(2026, 2, 28)) == 2
    assert tenure_month(start, date(2027, 1, 31)) == 13


def test_a_mid_month_start_ramps_by_tenure_not_by_calendar_month():
    # starts 2026-03-16: tenure month 1 is 03-16..04-15 at weight 0.5, then 1
    r = roster(("A", "AE", "AE-X", "2026-03-16", None))
    ex = exposure(
        people_at(r, "2026-04-30", K), HALF, ("AE-X",), ("2026-03", "2026-04")
    )
    assert ex.person_days[0].tolist() == [16, 30]
    assert ex.ramped_days[0].tolist() == pytest.approx(
        [8.0, 7.5 + 15.0]
    )  # 16 x .5; 15 x .5 + 15 x 1
    assert ex.ramped_months()[0].tolist() == pytest.approx([8 / 31, 22.5 / 30])


def test_a_departure_counts_through_its_end_date_and_not_after():
    r = roster(("A", "AE", "AE-X", "2020-01-01", "2026-04-10"))
    ex = exposure(people_at(r, "2026-04-30", K), HALF, ("AE-X",), ("2026-04",))
    assert ex.person_days[0, 0] == 10 and ex.ramped_days[0, 0] == 10


def test_a_hire_counts_from_its_start_date_and_not_before():
    r = roster(("H", "AE", "AE-X", "2026-09-15", None))
    ex = exposure(
        people_at(r, "2026-09-30", K), HALF, ("AE-X",), ("2026-08", "2026-09")
    )
    assert ex.person_days[0].tolist() == [0, 16]
    assert ex.ramped_days[0].tolist() == [0, 8]


def test_the_roster_as_known_hides_later_starts_departures_and_later_recordings():
    persons = (
        ("A", "AE", "AE-X", "2024-01-01", "2025-09-01"),  # leaves after the as-of date
        ("B", "AE", "AE-X", "2025-11-01", None),  # starts after it
        ("C", "AE", "AE-X", "2024-01-01", "2025-05-01", {"learned": "2025-08-01"}),
    )
    r = roster(*persons)
    now = {p.person_id: p for p in people_at(r, "2025-06-30", "2025-06-30T00:00:00Z")}
    assert set(now) == {"A", "C"}
    assert now["A"].end is None  # the departure had not happened by 06-30
    assert now["C"].end is None  # it had, but was only recorded on 08-01, after K
    later = {p.person_id: p for p in people_at(r, "2025-06-30", "2025-09-30T00:00:00Z")}
    assert later["C"].end == date(
        2025, 5, 1
    )  # reconstructed: a late recording is visible


def test_workload_fixture_exposure_reproduces_its_ramp_exposure_and_heads():
    snap, _, _ = load_workload_b()
    people = people_at(snap.roster, "2025-09-30", "2025-09-30T00:00:00Z")
    ex = exposure(people, RampCurve((0.0,)), snap.teams, snap.months, role="AE")
    assert ex.ramped_months()[0].tolist() == pytest.approx(
        snap.ramp_exposure.values[0].tolist()
    )
    assert ex.heads()[0].tolist() == snap.heads.values[0].tolist()


# ---- attrition ----------------------------------------------------------------------


def test_attrition_by_hand_is_departures_over_person_months_with_a_poisson_interval():
    # observed 2025-01-01..2025-12-31: five leave on 2025-06-30 (181 days), five stay (365)
    leavers = [(f"L{i}", "AE", "AE-X", "2024-01-01", "2025-06-30") for i in range(5)]
    stayers = [(f"S{i}", "AE", "AE-X", "2024-01-01", None) for i in range(5)]
    r = roster(*leavers, *stayers)
    fit = fit_attrition(r, "2025-12-31", "2025-12-31T00:00:00Z", since="2025-01-01")
    months = (5 * 181 + 5 * 365) / 30.4375
    assert (fit.departures, fit.person_months) == (5, pytest.approx(months))
    assert fit.hazard == pytest.approx(5 / months)
    assert fit.low95 < fit.hazard < fit.high95
    assert fit.low95 == pytest.approx(
        1.6 / months, rel=0.1
    )  # Poisson 95% low for 5 is about 1.62
    assert fit.high95 == pytest.approx(11.7 / months, rel=0.05)  # and high about 11.67


def test_no_departures_gives_zero_with_an_upper_bound_not_a_guess():
    r = roster(*[(f"S{i}", "AE", "AE-X", "2024-01-01", None) for i in range(4)])
    fit = fit_attrition(r, "2025-12-31", "2025-12-31T00:00:00Z", since="2025-01-01")
    assert fit.hazard == 0.0 and fit.low95 == 0.0
    assert fit.high95 == pytest.approx(3.7 / fit.person_months, rel=0.05)


def test_a_later_departure_is_hidden_from_the_attrition_fit():
    r = roster(
        *[(f"L{i}", "AE", "AE-X", "2024-01-01", "2025-06-30") for i in range(5)],
        ("LATER", "AE", "AE-X", "2024-01-01", "2026-02-10"),
    )
    fit = fit_attrition(r, "2025-12-31", "2025-12-31T00:00:00Z", since="2025-01-01")
    assert fit.departures == 5


def test_attrition_is_by_role():
    r = roster(
        ("A1", "AE", "AE-X", "2024-01-01", "2025-03-01"),
        ("B1", "BDR", "BDR", "2024-01-01", None),
        ("B2", "BDR", "BDR", "2024-01-01", None),
    )
    assert (
        fit_attrition(r, "2025-12-31", K, since="2025-01-01", role="AE").departures == 1
    )
    assert (
        fit_attrition(r, "2025-12-31", K, since="2025-01-01", role="BDR").departures
        == 0
    )


def test_attrition_is_recovered_from_a_simulated_roster_within_its_interval():
    rng = np.random.default_rng(3)
    true_monthly = 0.02
    rows = []
    for i in range(120):
        day = int(
            rng.geometric(true_monthly / 30.4375)
        )  # days until a leaving, memoryless
        start = date(2024, 1, 1)
        end = date.fromordinal(start.toordinal() + day)
        rows.append(
            (
                f"P{i}",
                "AE",
                "AE-X",
                start.isoformat(),
                end.isoformat() if end <= date(2025, 12, 31) else None,
            )
        )
    r = roster(*rows)
    fit = fit_attrition(r, "2025-12-31", "2025-12-31T00:00:00Z", since="2024-01-01")
    assert fit.low95 < true_monthly < fit.high95
    assert fit.hazard == pytest.approx(
        true_monthly, abs=0.01
    )  # about 3.4 standard errors (about 46 departures)
    print(
        "attrition true",
        true_monthly,
        "estimated",
        round(fit.hazard, 4),
        (round(fit.low95, 4), round(fit.high95, 4)),
    )


# ---- requisition slip ---------------------------------------------------------------


def slip_roster():
    # planned vs actual starts: slips of 0, 30, 60 and 90 days; one person without a requisition
    return roster(
        ("A", "AE", "AE-X", "2025-02-01", None, {"planned": "2025-02-01"}),
        ("B", "AE", "AE-X", "2025-04-01", None, {"planned": "2025-03-02"}),
        ("C", "AE", "AE-X", "2025-06-01", None, {"planned": "2025-04-02"}),
        ("D", "AE", "AE-X", "2025-08-01", None, {"planned": "2025-05-03"}),
        ("E", "AE", "AE-X", "2025-01-01", None),
    )


def test_the_slip_is_fitted_from_planned_versus_actual_starts():
    slip = fit_slip(slip_roster(), "2025-12-31", "2025-12-31T00:00:00Z")
    assert slip.samples == (0, 30, 60, 90)
    assert slip.mean_days == pytest.approx(45.0) and slip.sd_days == pytest.approx(
        np.std([0, 30, 60, 90], ddof=1)
    )


def test_too_little_history_yields_no_slip_rather_than_a_guess():
    r = roster(("A", "AE", "AE-X", "2025-02-01", None, {"planned": "2025-01-01"}))
    assert fit_slip(r, "2025-12-31", K) is None


def test_the_slip_fit_cannot_see_starts_after_the_as_of_date():
    r = RosterObservations(
        slip_roster().rows
        + tuple(person_rows("Z", "AE", "AE-X", "2026-03-01", planned="2025-03-01"))
    )
    assert fit_slip(r, "2025-12-31", "2025-12-31T00:00:00Z").samples == (0, 30, 60, 90)


def test_pending_requisitions_start_at_the_planned_date_plus_the_slip_but_not_before_tomorrow():
    slip = fit_slip(slip_roster(), "2025-12-31", "2025-12-31T00:00:00Z")
    reqs = (
        PendingRequisition("R1", "AE-X", "AE", "2026-03-02"),
        PendingRequisition("R2", "AE-X", "AE", "2025-11-03"),  # already overdue
    )
    heads = requisition_starts(reqs, slip, "2025-12-31")
    assert heads[0].expected_start == "2026-04-16"  # + 45 days
    assert heads[1].expected_start == "2026-01-01"  # 2025-12-17 would be in the past
    assert (
        requisition_starts(reqs, None, "2025-12-31")[0].expected_start == "2026-03-02"
    )


# ---- sourcing ramp ------------------------------------------------------------------

MONTHS = tuple(
    f"{y}-{m:02d}"
    for y, m in [(2025, k) for k in range(1, 13)] + [(2026, k) for k in range(1, 4)]
)


def hand_world(new_reps=8, role="AE"):
    """3 tenured reps and `new_reps` hired together on 2025-02-01, so tenure month k is exactly
    calendar month k from February 2025. A tenured rep sources 4 a month; a new rep 2 in tenure
    month 1 and 4 after (the old engine's hand world, with monthly counts)."""
    people = [(f"T{i}", role, "AE-X", "2020-01-01", None) for i in range(3)]
    people += [(f"N{i}", role, "AE-X", "2025-02-01", None) for i in range(new_reps)]
    counts = []
    for pid, *_ in people:
        row = []
        for m in MONTHS:
            if pid.startswith("N") and m < "2025-02":
                row.append(0)
            elif pid.startswith("N") and m == "2025-02":
                row.append(2)
            else:
                row.append(4)
        counts.append(row)
    rows = roster(*people)
    ids = [p[0] for p in people]
    return make_snapshot(MONTHS, rows.rows, ids, counts), rows


def test_ramp_by_hand_tenure_month_one_is_half_a_tenured_rep():
    # February 2025: 8 reps x 28 days at the tenured rate 12/84 a day expect 32; they sourced 16
    snap, _ = hand_world()
    fit = fit_ramp(snap, "2026-03-31", "2026-03-31T00:00:00Z")
    assert fit.reason == "" and fit.source == "fitted"
    assert fit.weights == pytest.approx((0.5,) + (1.0,) * 10)
    assert fit.reps_observed == 8 and fit.reps_tenured == 3
    low, high = fit.ranges[0]
    assert low < 0.5 < high


def test_too_few_reps_from_hire_gives_no_curve_unless_one_is_entered():
    snap, _ = hand_world(new_reps=7)
    fit = fit_ramp(snap, "2026-03-31", K)
    assert fit.weights is None and fit.source == "unavailable"
    assert "7 reps" in fit.reason and "8" in fit.reason
    entered = fit_ramp(snap, "2026-03-31", K, RampOptions(entered=(0.2, 0.6)))
    assert entered.source == "entered" and entered.weights == (0.2, 0.6)


def test_the_ramp_fit_cannot_see_the_future():
    snap, r = hand_world()
    base = fit_ramp(snap, "2026-02-28", "2026-02-28T00:00:00Z")
    changed = make_snapshot(
        MONTHS,
        r.rows + tuple(person_rows("LATE", "AE", "AE-X", "2026-04-15")),
        snap_ids(snap) + ["LATE"],
        np.vstack([snap.sourced_by_person.values, np.full((1, len(MONTHS)), 99)]),
    )
    again = fit_ramp(
        changed, "2026-02-28", "2026-02-28T00:00:00Z"
    )  # March is after the as-of date
    assert again.weights == base.weights and again.reps_observed == base.reps_observed


def snap_ids(snap):
    return list(snap.persons)


def test_creation_is_credited_to_the_sourcing_person_not_whoever_books_it():
    """Only `sourced_by_person` feeds the ramp, and only for the role asked about: BDRs who
    source ramp their own way, whatever the AEs who later own the deals do."""
    ae_snap, ae_rows = hand_world(role="AE")
    people = [
        (f"B{i}", "BDR", "BDR", "2020-01-01" if i < 3 else "2025-02-01", None)
        for i in range(11)
    ]
    bdr_rows = roster(*people)
    counts = []
    for i in range(11):
        row = []
        for m in MONTHS:
            if i >= 3 and m < "2025-02":
                row.append(0)
            elif i >= 3 and m < "2025-04":
                row.append({"2025-02": 1, "2025-03": 2}[m])  # a slower, longer BDR ramp
            else:
                row.append(4)
        counts.append(row)
    snap = make_snapshot(
        MONTHS,
        ae_rows.rows + bdr_rows.rows,
        [*ae_snap.persons, *(f"B{i}" for i in range(11))],
        np.vstack([ae_snap.sourced_by_person.values, np.array(counts)]),
        teams=("AE-X", "BDR"),
    )
    ae = fit_ramp(snap, "2026-03-31", K, RampOptions(role="AE"))
    bdr = fit_ramp(snap, "2026-03-31", K, RampOptions(role="BDR"))
    assert ae.weights[:2] == pytest.approx((0.5, 1.0))
    assert bdr.weights[:3] == pytest.approx((0.25, 0.5, 1.0))
    assert bdr.reps_observed == 8


def test_a_known_ramp_is_recovered_from_simulated_monthly_counts():
    rng = np.random.default_rng(17)
    true = (0.15, 0.4, 0.7, 0.9)  # tenure months 1 to 4; 1 after
    months = tuple(f"{2024 + (k // 12)}-{k % 12 + 1:02d}" for k in range(30))
    people, counts = [], []
    for i in range(10):
        people.append((f"T{i}", "AE", "AE-X", "2020-01-01", None))
    for i in range(60):
        first = 3 + (i % 20)  # hired on the first of month index 3..22
        people.append((f"N{i}", "AE", "AE-X", f"{months[first]}-01", None))
    for (
        pid,
        *_,
    ) in people:
        row = []
        for k, m in enumerate(months):
            if pid.startswith("T"):
                tenure = 99
            else:
                tenure = k - (3 + (int(pid[1:]) % 20)) + 1
            if tenure < 1:
                row.append(0)
                continue
            w = true[tenure - 1] if tenure <= len(true) else 1.0
            row.append(int(rng.poisson(20.0 * w)))
        counts.append(row)
    snap = make_snapshot(months, roster(*people).rows, [p[0] for p in people], counts)
    fit = fit_ramp(snap, "2026-06-30", "2026-06-30T00:00:00Z")
    assert fit.source == "fitted"
    for k, want in enumerate(true):
        assert fit.weights[k] == pytest.approx(want, abs=0.08), (
            k
        )  # about 2.6 standard errors
    inside = sum(lo <= want <= hi for want, (lo, hi) in zip(true, fit.ranges))
    assert inside >= 3  # four 95% ranges: at least three hold the truth
    print("ramp true", true, "estimated", tuple(round(w, 3) for w in fit.weights[:5]))
