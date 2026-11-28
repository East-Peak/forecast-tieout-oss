"""Roster exposure, sourcing ramp, attrition and requisition slip, as known at K."""

import dataclasses
from datetime import date, timedelta

import numpy as np
import pytest

from engine.harness.contract.snapshot import PendingRequisition, RosterObservations
from engine.harness.contract.workload import load_workload_b
from engine.harness.planning.roster import (
    RampCurve,
    RampOptions,
    departure_probability,
    draw_starts,
    exposure,
    fit_attrition,
    fit_ramp,
    fit_start_delay,
    month_bounds,
    people_at,
    person_months,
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


# ---- sourcing ramp ------------------------------------------------------------------

MONTHS = tuple(
    f"{y}-{m:02d}"
    for y, m in [(2025, k) for k in range(1, 13)] + [(2026, k) for k in range(1, 4)]
)


def hand_world(new_reps=8, role="AE", new_rate=4):
    """3 tenured reps and `new_reps` hired together on 2025-02-01, so tenure month k is exactly
    calendar month k from February 2025. A tenured rep sources 4 a month; a new rep 2 in tenure
    month 1 and `new_rate` after (the old engine's hand world, with monthly counts)."""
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
                row.append(new_rate if pid.startswith("N") else 4)
        counts.append(row)
    rows = roster(*people)
    ids = [p[0] for p in people]
    return make_snapshot(MONTHS, rows.rows, ids, counts), rows


def test_ramp_by_hand_tenure_month_one_is_half_a_tenured_rep():
    snap, _ = hand_world()
    fit = fit_ramp(snap, "2026-03-31", "2026-03-31T00:00:00Z", RampOptions(boot=0))
    assert fit.reason == "" and fit.source == "fitted"
    assert fit.ratios == pytest.approx((0.5, 1.0, 1.0, 1.0), abs=0.06)
    assert fit.weights[0] == pytest.approx(0.5, abs=0.06) and fit.weights[
        11
    ] == pytest.approx(1.0, abs=0.06)


def test_too_few_person_months_in_a_bin_gives_no_curve_unless_one_is_entered():
    snap, _ = hand_world(new_reps=3)
    fit = fit_ramp(snap, "2026-03-31", K, RampOptions(boot=0))
    assert fit.ratios is None and fit.source == "unavailable"
    assert "person-months" in fit.reason and "months 1-1" in fit.reason
    entered = fit_ramp(snap, "2026-03-31", K, RampOptions(boot=0, entered=(0.2, 0.6)))
    assert entered.source == "entered" and entered.weights == (0.2, 0.6)


def test_the_ramp_fit_cannot_see_the_future():
    snap, r = hand_world()
    base = fit_ramp(snap, "2026-02-28", "2026-02-28T00:00:00Z", RampOptions(boot=0))
    changed = make_snapshot(
        MONTHS,
        r.rows + tuple(person_rows("LATE", "AE", "AE-X", "2026-04-15")),
        [*snap.persons, "LATE"],
        np.vstack([snap.sourced_by_person.values, np.full((1, len(MONTHS)), 99)]),
    )
    again = fit_ramp(changed, "2026-02-28", "2026-02-28T00:00:00Z", RampOptions(boot=0))
    assert again.ratios == base.ratios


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
    ae = fit_ramp(snap, "2026-03-31", K, RampOptions(role="AE", boot=0))
    bdr = fit_ramp(snap, "2026-03-31", K, RampOptions(role="BDR", boot=0))
    assert ae.ratios[0] == pytest.approx(0.5, abs=0.06)
    assert bdr.ratios[0] == pytest.approx(
        0.25, abs=0.06
    )  # a quarter in the first month
    assert bdr.ratios[1] == pytest.approx(
        0.75, abs=0.08
    )  # (0.5 + 1) / 2 over months 2 and 3


def test_a_known_ramp_is_recovered_from_simulated_monthly_counts():
    rng = np.random.default_rng(17)
    true = (0.15, 0.5, 0.85, 1.0)  # by the default bins: month 1, months 2-3, 4-6, 7-12
    months = tuple(f"{2024 + (k // 12)}-{k % 12 + 1:02d}" for k in range(30))
    people = [(f"T{i}", "AE", "AE-X", "2020-01-01", None) for i in range(10)]
    people += [
        (f"N{i}", "AE", "AE-X", f"{months[3 + (i % 20)]}-01", None) for i in range(60)
    ]
    counts = []
    for pid, *_ in people:
        row = []
        for k, _m in enumerate(months):
            tenure = 99 if pid.startswith("T") else k - (3 + int(pid[1:]) % 20) + 1
            if tenure < 1:
                row.append(0)
                continue
            w = (
                true[0]
                if tenure == 1
                else true[1]
                if tenure <= 3
                else true[2]
                if tenure <= 6
                else 1.0
            )
            row.append(int(rng.poisson(20.0 * w)))
        counts.append(row)
    snap = make_snapshot(months, roster(*people).rows, [p[0] for p in people], counts)
    fit = fit_ramp(
        snap, "2026-06-30", "2026-06-30T00:00:00Z", RampOptions(boot=100, seed=1)
    )
    assert fit.source == "fitted"
    for k, want in enumerate(true):
        assert fit.ratios[k] == pytest.approx(want, abs=0.08), (
            k
        )  # about 2.5 standard errors
    inside = sum(
        lo <= want <= hi for want, (lo, hi) in zip(true, fit.ranges, strict=True)
    )
    assert inside >= 3  # four 95% ranges: at least three hold the truth
    print("ramp true", true, "estimated", tuple(round(w, 3) for w in fit.ratios))


# ---- review round: assignment history, direct ramp fit, start delay --------------------------


def promoted_roster():
    """P1 is a BDR until 2025-01-01, then an AE; one row per assignment, same employment start."""
    bdr = person_rows("P1", "BDR", "BDR", "2024-01-01", segment="SMB")
    ae = person_rows("P1", "AE", "AE-X", "2024-01-01", segment="SMB")
    ae = [
        dataclasses.replace(
            r, effective_at="2025-01-01T00:00:00Z", recorded_at="2025-01-01T00:00:00Z"
        )
        for r in ae
    ]
    return RosterObservations(tuple(bdr + ae))


def test_a_promotion_splits_a_person_into_two_assignments_not_their_latest_role():
    r = promoted_roster()
    got = sorted(
        people_at(r, "2025-06-30", "2025-06-30T00:00:00Z"), key=lambda a: a.start
    )
    assert [(a.role, a.start, a.end) for a in got] == [
        ("BDR", date(2024, 1, 1), date(2024, 12, 31)),
        ("AE", date(2025, 1, 1), None),
    ]
    ex = exposure(
        people_at(r, "2025-06-30", "2025-06-30T00:00:00Z"),
        RampCurve(()),
        ("BDR", "AE-X"),
        ("2024-06", "2025-02"),
        role="BDR",
    )
    assert ex.person_days[0].tolist() == [
        30,
        0,
    ]  # BDR exposure only before the promotion
    ex_ae = exposure(
        people_at(r, "2025-06-30", "2025-06-30T00:00:00Z"),
        RampCurve(()),
        ("BDR", "AE-X"),
        ("2024-06", "2025-02"),
        role="AE",
    )
    assert ex_ae.person_days[1].tolist() == [0, 28]


def test_a_departure_counts_against_the_assignment_held_at_departure():
    r = promoted_roster()
    r = RosterObservations(
        r.rows + tuple(person_rows("P1", "AE", "AE-X", "2024-01-01", "2025-08-01")[1:])
    )
    as_of = "2025-12-31"
    ae = fit_attrition(r, as_of, "2025-12-31T00:00:00Z", since="2025-01-01", role="AE")
    bdr = fit_attrition(
        r, as_of, "2025-12-31T00:00:00Z", since="2024-01-01", role="BDR"
    )
    assert (ae.departures, bdr.departures) == (
        1,
        0,
    )  # the promotion is not a BDR departure


def test_future_departure_probability_over_an_exposure_is_one_minus_exp_of_hazard_times_exposure():
    assert departure_probability(0.02, 12.0) == pytest.approx(1 - np.exp(-0.24))
    assert departure_probability(0.02, 0.0) == 0.0


def test_a_promoted_persons_sourcing_is_split_by_the_role_held_in_each_full_month():
    months = tuple(f"2024-{m:02d}" for m in range(1, 13)) + tuple(
        f"2025-{m:02d}" for m in range(1, 7)
    )
    counts = [[3] * 12 + [1] * 6]  # 3 a month as a BDR, then 1 a month as an AE
    snap = make_snapshot(
        months, promoted_roster().rows, ["P1"], counts, teams=("AE-X", "BDR")
    )
    bdr = person_months(snap, "2025-06-30", "2025-06-30T00:00:00Z", "BDR")
    ae = person_months(snap, "2025-06-30", "2025-06-30T00:00:00Z", "AE")
    assert bdr.y.sum() == 36 and ae.y.sum() == 6


def test_a_rep_who_starts_mid_month_at_zero_then_full_rate_is_recovered():
    """Half the first month at rate 0 (tenure month 1 is the training month), then full rate:
    reps start on the 16th, so each straddles two tenure bins in a calendar month."""
    rng = np.random.default_rng(8)
    months = tuple(f"{2024 + k // 12}-{k % 12 + 1:02d}" for k in range(30))
    people = [(f"T{i}", "AE", "AE-X", "2020-01-01", None) for i in range(10)]
    people += [
        (f"N{i}", "AE", "AE-X", f"{months[3 + i % 15]}-16", None) for i in range(60)
    ]
    rows = roster(*people)
    counts = []
    for (
        pid,
        *_,
    ) in people:
        row = []
        for k, m in enumerate(months):
            first, last = month_span(m)
            if pid.startswith("T"):
                days_full = (last - first).days + 1
            else:
                start = date.fromisoformat(f"{months[3 + int(pid[1:]) % 15]}-16")
                zero_end = start + timedelta(days=30)  # tenure month 1 is about 30 days
                a = max(first, start)
                days_full = (
                    max(0, (last - max(a, zero_end + timedelta(days=1))).days + 1)
                    if a <= last
                    else 0
                )
            row.append(int(rng.poisson(0.5 * days_full)))
        counts.append(row)
    snap = make_snapshot(months, rows.rows, [p[0] for p in people], counts)
    fit = fit_ramp(snap, "2026-06-30", "2026-06-30T00:00:00Z", RampOptions(boot=0))
    assert fit.source == "fitted"
    assert (
        fit.ratios[0] < 0.1
    )  # the zero-rate month, though each rep straddles two calendar months
    assert fit.ratios[-1] == pytest.approx(1.0, abs=0.1)


def month_span(label):
    return month_bounds(label)


def test_a_ratio_may_exceed_one_and_is_not_clipped():
    snap, _ = hand_world(
        new_rate=6
    )  # new reps out-source the tenured ones after the first month
    table = person_months(snap, "2026-03-31", "2026-03-31T00:00:00Z", "AE")
    assert table.mixed_months == 0
    fit = fit_ramp(snap, "2026-03-31", "2026-03-31T00:00:00Z", RampOptions(boot=0))
    assert (
        fit.ratios[1] > 1.1 and max(fit.ratios) > 1.0
    )  # unclipped, and above the tenured rate


def test_a_bin_without_enough_person_months_makes_the_curve_unestimated():
    snap, _ = hand_world(
        new_reps=3
    )  # 3 reps x 1 month in the first bin: 3 person-months
    fit = fit_ramp(snap, "2026-03-31", "2026-03-31T00:00:00Z", RampOptions(boot=0))
    assert fit.ratios is None and fit.source == "unavailable"
    assert "person-months" in fit.reason and "1" in fit.reason


def test_the_ramp_ranges_come_from_a_person_bootstrap_and_are_reproducible():
    snap, _ = hand_world()
    a = fit_ramp(
        snap, "2026-03-31", "2026-03-31T00:00:00Z", RampOptions(boot=60, seed=3)
    )
    b = fit_ramp(
        snap, "2026-03-31", "2026-03-31T00:00:00Z", RampOptions(boot=60, seed=3)
    )
    assert a.ranges == b.ranges and a.ranges[0][0] < a.ratios[0] < a.ranges[0][1]


def test_requisition_delay_uses_open_requisitions_as_censored_not_ignored():
    # six hires start 0 to 15 days after plan
    people = []
    for i, d in enumerate((10, 12, 15, 11, 9, 14)):
        start = date(2025, 3, 1) + timedelta(days=i * 20)
        planned = start - timedelta(days=d)
        people.append(
            (
                f"H{i}",
                "AE",
                "AE-X",
                start.isoformat(),
                None,
                {"planned": planned.isoformat()},
            )
        )
    r = roster(*people)
    open_req = PendingRequisition(
        "R9", "AE-X", "AE", "2024-12-31"
    )  # a year late and still open
    with_open = fit_start_delay(
        r, (open_req,), "2025-12-31", "2025-12-31T00:00:00Z", min_completed=5
    )
    without = fit_start_delay(
        r, (), "2025-12-31", "2025-12-31T00:00:00Z", min_completed=5
    )
    assert (
        without.survival_at(100) == 0.0
    )  # completed hires only: everyone starts within 15 days
    assert with_open.survival_at(100) == pytest.approx(
        1 / 7
    )  # one in seven is still unfilled after a year
    assert with_open.n_open == 1 and with_open.n_completed == 6


def test_an_overdue_requisition_conditions_on_the_wait_and_few_completed_hires_gives_nothing():
    people = []
    for i, d in enumerate((10, 20, 30, 40, 50, 60)):
        start = date(2025, 3, 1) + timedelta(days=i * 20)
        people.append(
            (
                f"H{i}",
                "AE",
                "AE-X",
                start.isoformat(),
                None,
                {"planned": (start - timedelta(days=d)).isoformat()},
            )
        )
    r = roster(*people)
    req = PendingRequisition(
        "R1", "AE-X", "AE", "2025-12-01"
    )  # 30 days overdue on 2025-12-31
    starts = requisition_starts(
        (req,), r, "2025-12-31", "2025-12-31T00:00:00Z", min_completed=5
    )
    assert starts is not None and starts[0].elapsed_days == 30
    got = draw_starts(starts[0], np.random.default_rng(1), 500, "2025-12-31")
    assert (
        got[~np.isnat(got)] > np.datetime64("2025-12-31")
    ).all()  # never in the past
    assert (
        got[~np.isnat(got)] >= np.datetime64("2025-12-01") + 31
    ).all()  # only delays beyond 30 days
    assert (
        requisition_starts(
            (req,), r, "2025-12-31", "2025-12-31T00:00:00Z", min_completed=8
        )
        is None
    )
    assert fit_start_delay(r, (), "2025-12-31", K, min_completed=8) is None
