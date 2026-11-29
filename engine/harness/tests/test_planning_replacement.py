"""Roster exposure within a period, and the backfill of departures (replacement without a requisition)."""

import dataclasses
from datetime import date, timedelta

import numpy as np
import pytest

from engine.harness.contract.snapshot import RosterObservations
from engine.harness.planning import priors
from engine.harness.planning.assumptions import Assumption, AssumptionSet, Replacement
from engine.harness.planning.forecast import ForecastOptions, forecast
from engine.harness.planning.projection import (
    Position,
    make_periods,
    positions_at,
    project,
)
from engine.harness.planning.roster import (
    RampCurve,
    assignments_at,
    fit_replacement,
    open_vacancies,
)
from engine.harness.planning.workload import CeilingOptions
from engine.harness.tests.forecast_support import AS_OF, K, evidence, prov, world
from engine.harness.tests.planning_support import person_rows

NONE = {"AE": 0.0, "BDR": 0.0}
CARRY = RampCurve((0.0, 0.5))
FULL = {"AE": RampCurve((1.0,))}


class FixedDraws:
    """A generator whose departure comes after a fixed number of days and whose start is certain."""

    def __init__(self, days):
        self.days = days

    def random(self):
        return 0.0

    def exponential(self, scale):
        return float(self.days)


# ---- exposure within a period -------------------------------------------------------------------------


def test_a_productive_rep_leaving_on_january_30_contributes_the_days_worked_not_zero():
    as_of = date(2024, 12, 31)
    rep = Position("AE", "T", None, ((date(2024, 1, 1), 1.0),), as_of)
    out = project(
        [rep], make_periods(as_of, 1), {"AE": 0.02}, CARRY, FULL, FixedDraws(30)
    )
    assert out.sourcing[("AE", None)][0] == pytest.approx(
        30 / 31
    )  # January 1 to 30 of 31 days
    assert out.heads["T"][0] == 0.0  # gone by month end


def test_a_hire_starting_three_days_before_month_end_contributes_those_days_at_the_starting_weight():
    as_of = date(2024, 12, 31)
    hire = Position("AE", "T", None, ((date(2025, 1, 29), 1.0),), None)
    ramp = {"AE": RampCurve((0.5, 1.0))}
    out = project([hire], make_periods(as_of, 2), NONE, CARRY, ramp)
    assert out.sourcing[("AE", None)][0] == pytest.approx(3 / 31 * 0.5)
    # the first tenure month runs to February 27 (the anniversary clips to the 28th), so one day of February is at 1.0
    assert out.sourcing[("AE", None)][1] == pytest.approx((27 * 0.5 + 1.0) / 28)


def test_the_ramp_changes_mid_period_at_the_tenure_anniversary():
    as_of = date(2024, 12, 31)
    hire = Position("AE", "T", None, ((date(2025, 1, 10), 1.0),), None)
    out = project(
        [hire], make_periods(as_of, 2), NONE, CARRY, {"AE": RampCurve((0.5, 1.0))}
    )
    # tenure month 1 runs January 10 to February 9: 22 days of January and 9 of February at 0.5, the rest at 1.0
    assert out.sourcing[("AE", None)][1] == pytest.approx((9 * 0.5 + 19 * 1.0) / 28)


def test_the_carrying_ramp_of_the_ceiling_fit_and_of_the_projection_is_one_declared_convention():
    declared = RampCurve(priors.CARRY_RAMP_WEIGHTS)
    assert CeilingOptions().carry_ramp == declared
    assert ForecastOptions().carry_ramp == declared


# ---- estimating the replacement ------------------------------------------------------------------------

END = date(2025, 12, 31)


def simulated_roster(
    seed, p, lo, hi, teams=20, per_team=3, hazard=0.025, expansion=True
):
    """AEs leaving at a monthly hazard; a departure is backfilled with probability `p` after a uniform
    `lo` to `hi` days with no requisition; some expansion hires start with one (planned_start)."""
    rng = np.random.default_rng(seed)
    rows, n = [], 0
    first = date(2023, 1, 1)

    def person(team, start, planned=None):
        nonlocal n
        n += 1
        gone = start + timedelta(days=int(rng.exponential(30.4375 / hazard)))
        end = gone if gone <= END else None
        rows.extend(
            person_rows(
                f"p{n}", "AE", team, str(start), str(end) if end else None, planned
            )
        )
        if end and rng.random() < p:
            back = end + timedelta(days=int(rng.integers(lo, hi + 1)))
            if back <= END:
                person(team, back)

    for t in range(teams):
        for _ in range(per_team):
            person(f"T{t}", first - timedelta(days=int(rng.integers(30, 900))))
        if expansion:
            for _ in range(
                2
            ):  # an expansion hire, requisition planned a month before it started
                start = first + timedelta(days=int(rng.integers(100, 900)))
                person(f"T{t}", start, str(start - timedelta(days=30)))
    return RosterObservations(tuple(rows))


def test_the_replacement_probability_and_delay_are_recovered_from_simulated_rosters():
    fits = [
        fit_replacement(
            simulated_roster(seed, 0.7, 45, 105), END, K, "2023-01-01", "AE"
        )
        for seed in range(1, 9)
    ]
    p = float(np.mean([f.probability for f in fits]))
    delay = float(np.mean([np.dot(f.days, f.weights) for f in fits]))
    print(
        f"replacement over 8 rosters: p={p:.3f} (true 0.70), mean delay={delay:.1f} days (true 75)"
    )
    assert all(f.source == "AE" and f.n_departures >= 40 for f in fits)
    # nearest-earlier matching can give a start to a later leaver, a little low on both
    assert p == pytest.approx(0.7, abs=0.08)
    assert delay == pytest.approx(75.0, abs=7.0)
    for f in fits:
        assert sum(f.weights) == pytest.approx(1.0)
        assert f.n_replaced == pytest.approx(
            f.probability * f.n_departures, abs=0.35 * f.n_departures
        )


def test_recent_departures_are_censored_not_counted_as_never_replaced():
    rows = [
        *person_rows(
            "a", "AE", "T", "2024-01-01", "2025-12-20"
        ),  # left 11 days before T: still inside the window
        *person_rows("b", "AE", "T", "2024-01-01", "2025-03-01"),
        *person_rows("c", "AE", "T", "2025-04-15"),  # b's backfill, 45 days later
    ]
    fit = fit_replacement(
        RosterObservations(tuple(rows)), END, K, "2024-01-01", "AE", min_departures=2
    )
    assert (fit.n_departures, fit.n_replaced, fit.n_censored) == (2, 1, 1)
    assert fit.probability == pytest.approx(
        1.0
    )  # the censored one is not a failure to replace


def test_an_expansion_requisitions_start_is_not_a_replacement():
    leaver = person_rows("a", "AE", "T", "2024-01-01", "2025-03-10")
    expansion = person_rows("b", "AE", "T", "2025-04-20", planned="2025-04-01")
    backfill = person_rows("b", "AE", "T", "2025-04-20")
    ros = lambda *r: RosterObservations(tuple(x for rs in r for x in rs))
    fit = fit_replacement(
        ros(leaver, expansion), END, K, "2024-01-01", "AE", min_departures=1
    )
    assert (fit.n_departures, fit.n_replaced, fit.probability) == (1, 0, 0.0)
    fit = fit_replacement(
        ros(leaver, backfill), END, K, "2024-01-01", "AE", min_departures=1
    )
    assert (fit.n_replaced, fit.days) == (1, (41,))


def test_a_start_is_matched_to_the_nearest_earlier_unmatched_departure_and_only_once():
    rows = [
        *person_rows("a", "AE", "T", "2024-01-01", "2025-02-01"),
        *person_rows("b", "AE", "T", "2024-01-01", "2025-02-20"),
        *person_rows(
            "c", "AE", "T", "2025-03-25"
        ),  # one backfill for two leavers: b's, the nearer
        *person_rows("d", "AE", "U", "2025-03-26"),  # another team: nobody's
    ]
    fit = fit_replacement(
        RosterObservations(tuple(rows)), END, K, "2024-01-01", "AE", min_departures=2
    )
    assert (fit.n_departures, fit.n_replaced, fit.days) == (2, 1, (33,))


def test_a_role_with_too_few_departures_pools_the_roles():
    rows = [
        *person_rows("a", "AE", "T", "2024-01-01", "2025-02-01"),
        *person_rows("a2", "AE", "T", "2025-03-20"),
        *person_rows("b", "BDR", "T", "2024-01-01", "2025-02-01"),
        *person_rows("b2", "BDR", "T", "2025-03-30"),
    ]
    fit = fit_replacement(
        RosterObservations(tuple(rows)), END, K, "2024-01-01", "AE", min_departures=2
    )
    assert fit.source == "all roles" and fit.n_departures == 2
    with pytest.raises(ValueError, match="departures"):
        fit_replacement(
            RosterObservations(tuple(rows)),
            END,
            K,
            "2024-01-01",
            "AE",
            min_departures=3,
        )


# ---- projecting it ------------------------------------------------------------------------------------

REPLACE = Replacement(0.9, (60,), (1.0,), 20, 18, 0, "AE", 120)
MONTHLY = 0.04


def ten_aes(as_of=date(2024, 12, 31)):
    rows = [
        x for i in range(10) for x in person_rows(f"ae{i}", "AE", "T", "2023-01-01")
    ]
    return assignments_at(
        RosterObservations(tuple(rows)), as_of, "2024-12-31T00:00:00Z"
    )


def test_a_year_of_attrition_with_replacement_holds_headcount_level_where_without_it_decays():
    as_of = date(2024, 12, 31)
    people = ten_aes()
    pos, _ = positions_at(people, [], as_of)
    periods = make_periods(as_of, 12)
    args = (pos, periods, {"AE": MONTHLY}, CARRY, FULL)
    bare = project(*args)
    backfilled = project(*args, replacement={"AE": REPLACE})
    assert bare.heads["T"][-1] == pytest.approx(
        10 * np.exp(-MONTHLY * 365 / 30.4375), rel=0.02
    )
    assert bare.heads["T"][-1] < 6.5  # decays
    assert backfilled.heads["T"][-1] > 8.8  # roughly level
    assert (backfilled.heads["T"] >= bare.heads["T"]).all()


def test_a_simulated_projection_averages_to_the_expected_one():
    as_of = date(2024, 12, 31)
    pos, _ = positions_at(ten_aes(), [], as_of)
    periods = make_periods(as_of, 12)
    args = (pos, periods, {"AE": MONTHLY}, CARRY, FULL)
    expected = project(*args, replacement={"AE": REPLACE})
    rng = np.random.default_rng(1)
    sims = [project(*args, rng=rng, replacement={"AE": REPLACE}) for _ in range(300)]
    heads = np.mean([s.heads["T"] for s in sims], axis=0)
    source = np.mean([s.sourcing[("AE", "SMB")] for s in sims], axis=0)
    assert heads == pytest.approx(expected.heads["T"], abs=0.35)
    assert source == pytest.approx(expected.sourcing[("AE", "SMB")], abs=0.35)


def test_a_vacancy_open_at_the_as_of_date_gets_its_expected_replacement():
    as_of = date(2025, 12, 31)
    rows = [
        *person_rows("stay", "AE", "T", "2024-01-01"),
        *person_rows(
            "gone", "AE", "T", "2024-01-01", "2025-12-01"
        ),  # left 30 days ago, not replaced
        *person_rows(
            "old", "AE", "T", "2024-01-01", "2025-08-01"
        ),  # left 152 days ago: past the window
    ]
    people = assignments_at(RosterObservations(tuple(rows)), as_of, K)
    rep = Replacement(0.8, (75,), (1.0,), 10, 8, 0, "AE", 120)
    vac = open_vacancies(people, as_of, {"AE": rep})
    assert [(v.team, v.role, v.last_day) for v in vac] == [
        ("T", "AE", date(2025, 12, 1))
    ]
    pos, _ = positions_at(people, [], as_of)
    periods = make_periods(as_of, 3)
    bare = project(pos, periods, NONE, CARRY, FULL)
    out = project(
        pos, periods, NONE, CARRY, FULL, replacement={"AE": rep}, vacancies=vac
    )
    assert bare.heads["T"].tolist() == [1, 1, 1]
    # the replacement is due 75 days after December 1, on February 14, with probability 0.8
    assert out.heads["T"].tolist() == pytest.approx([1.0, 1.8, 1.8])


# ---- in the forecast ----------------------------------------------------------------------------------


def with_replacement(base, payload, hazard=0.05):
    items = [
        dataclasses.replace(
            a, payload=dataclasses.replace(a.payload, monthly_hazard=hazard)
        )
        if a.key == ("attrition", "role=AE")
        else a
        for a in base.assumptions
    ]
    extra = Assumption(
        "replacement", "role=AE", payload, str(AS_OF), None, "evidence", "t", K, prov()
    )
    return AssumptionSet("evidence", (*items, extra))


def test_gross_attrition_switches_replacement_off_and_says_so():
    snap, deals, roster, _ = world()
    ev = with_replacement(
        evidence(), Replacement(1.0, (30,), (1.0,), 10, 10, 0, "AE", 120)
    )
    net = forecast(snap, deals, roster, ev, AS_OF, 12)
    gross = forecast(
        snap, deals, roster, ev, AS_OF, 12, ForecastOptions(gross_attrition=True)
    )
    assert gross.heads[0][-1] < net.heads[0][-1]
    assert net.heads[0][-1] == pytest.approx(
        2 * 0.97, abs=0.15
    )  # level, less the month a vacancy takes
    assert [f for f in gross.flags if f.code == "gross_attrition_stress"]
    assert not [f for f in net.flags if f.code == "gross_attrition_stress"]
