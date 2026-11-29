"""The one-dimension required-demand solve: the demand-scale hook, the search, its three outcomes."""

import itertools

import numpy as np
import pytest

from engine.harness.planning.assumptions import CarryingCeiling, SpendResponse
from engine.harness.planning.forecast import (
    ForecastOptions,
    check_flow,
    fiscal_year_bookings,
    forecast,
)
from engine.harness.planning.solve import (
    Evaluation,
    Scope,
    _Solver,
    solve_required_demand,
)
from engine.harness.tests.forecast_support import (
    AS_OF,
    evidence,
    with_assumptions,
    world,
)
from engine.harness.tests.planning_support import make_deals

HORIZON = 24  # 2026-01 through 2027-12: the fiscal year of 2026 (Feb 2026 to Jan 2027) and a year after


def roomy():
    """The hand-built world with room for ten times the demand: nothing binds near the forecast."""
    snap, deals, roster, _ = world()
    ev = with_assumptions(
        evidence(), **{"carrying_ceiling|AE-X": CarryingCeiling(600.0)}
    )
    return snap, deals, roster, ev


def test_demand_scale_multiplies_a_lanes_demand_and_mqls_and_leaves_the_others():
    snap, deals, roster, ev = roomy()
    base = forecast(snap, deals, roster, ev, AS_OF, HORIZON, ForecastOptions())
    scaled = forecast(
        snap, deals, roster, ev, AS_OF, HORIZON,
        ForecastOptions(demand_scale={"Paid": 2.0}),
    )  # fmt: skip
    assert scaled.arrivals[0] == pytest.approx(2 * base.arrivals[0])
    assert scaled.mqls[0] == pytest.approx(2 * base.mqls[0])
    assert scaled.arrivals[1] == pytest.approx(base.arrivals[1])
    assert scaled.mqls[0].tolist() != base.mqls[0].tolist()


def test_demand_scale_takes_one_factor_per_month():
    snap, deals, roster, ev = roomy()
    base = forecast(snap, deals, roster, ev, AS_OF, HORIZON, ForecastOptions())
    k = np.ones(HORIZON)
    k[3] = 1.5
    got = forecast(
        snap, deals, roster, ev, AS_OF, HORIZON,
        ForecastOptions(demand_scale={"Paid": k}),
    )  # fmt: skip
    assert got.arrivals[0, 3] == pytest.approx(1.5 * base.arrivals[0, 3])
    assert got.arrivals[0, 2] == pytest.approx(base.arrivals[0, 2])


# ---- the search: three outcomes -------------------------------------------------------------------

FISCAL_YEAR = 2026
TOLERANCE = 1.0  # dollars


def fy(fc):
    return fiscal_year_bookings(fc, FISCAL_YEAR).total


def solve(target, world_=None, options=None, scope=None, **kw):
    snap, deals, roster, ev = world_ or roomy()
    kw = {
        "fiscal_year": FISCAL_YEAR,
        "horizon_months": HORIZON,
        "marginal": False,
        **kw,
    }
    got = solve_required_demand(
        snap, deals, roster, ev, AS_OF, round(target * 100), options or ForecastOptions(), scope, **kw
    )  # fmt: skip
    for (
        e
    ) in got.evaluations:  # the bound holds for every s: no evaluation may exceed it
        assert e.bookings <= got.upper_bound * (1 + 1e-9), (e, got.upper_bound)
    return got


def plain(world_=None, **scale):
    snap, deals, roster, ev = world_ or roomy()
    opts = ForecastOptions(demand_scale=scale or None)
    return forecast(snap, deals, roster, ev, AS_OF, HORIZON, opts)


def test_a_target_equal_to_the_forecast_gives_s_equal_to_one():
    got = solve(fy(plain()))
    assert got.status == "feasible"
    assert got.s == pytest.approx(1.0, abs=1e-9)
    assert got.already_met and got.surplus == pytest.approx(0.0, abs=TOLERANCE)


def test_a_higher_feasible_target_needs_more_demand_and_a_rerun_at_that_scale_reproduces_it():
    target = 3_000_000.0
    got = solve(target)
    assert got.status == "feasible" and got.s > 1.0 and not got.already_met
    rerun = plain(Paid=got.s, Partner=got.s)
    assert fy(rerun) == pytest.approx(target, abs=TOLERANCE)
    assert abs(got.bookings - target) <= TOLERANCE
    assert {0.0, 1.0} <= {e.s for e in got.evaluations}  # the floor and the forecast


def test_the_solve_carries_the_base_and_solution_manifests():
    got = solve(3_000_000.0)
    assert got.base.manifest.options == repr(ForecastOptions())
    assert "demand_scale" in got.solution.manifest.options
    assert got.base.manifest.run_id != got.solution.manifest.run_id
    assert got.solution.manifest.as_of == str(AS_OF)


def test_a_target_below_the_floor_is_met_with_no_new_demand_and_a_surplus():
    got = solve(10_000.0)
    assert got.status == "feasible" and got.s == 0.0 and got.already_met
    assert got.bookings == pytest.approx(got.floor)
    assert got.floor == pytest.approx(fy(plain(Paid=0.0, Partner=0.0)))
    assert got.surplus == pytest.approx(fy(plain()) - 10_000.0)


def test_a_target_between_the_floor_and_the_forecast_scales_demand_down():
    target = 1_000_000.0
    got = solve(target)
    assert got.status == "feasible" and 0.0 < got.s < 1.0 and got.already_met
    assert fy(plain(Paid=got.s, Partner=got.s)) == pytest.approx(target, abs=TOLERANCE)


def test_a_target_close_to_the_ceiling_needs_many_times_the_demand_and_is_still_found():
    ceiling = fy(plain(Paid=1e6, Partner=1e6))
    got = solve(0.9 * ceiling)
    assert got.status == "feasible" and got.s > 10
    assert fy(plain(Paid=got.s, Partner=got.s)) == pytest.approx(
        0.9 * ceiling, abs=TOLERANCE
    )


def test_a_target_above_the_capacity_upper_bound_is_infeasible_and_names_the_binding_team():
    bound = solve(fy(plain())).upper_bound
    got = solve(1.01 * bound)
    assert got.status == "infeasible" and got.s is None and got.solution is None
    assert got.upper_bound == pytest.approx(bound) and got.ceiling == pytest.approx(
        bound
    )
    assert got.shortfall == pytest.approx(0.01 * bound)
    assert [b.team for b in got.binding] == ["AE-X"]
    months = got.binding[0].months
    assert months[0] == "2026-01" and "2026-06" in months
    assert got.floor < got.forecast_bookings < got.ceiling < got.target
    assert (
        len(got.evaluations) == 2
    )  # the floor and the forecast: the proof needs no search


def test_a_target_between_the_unlimited_demand_yield_and_the_bound_is_not_found_never_infeasible():
    unlimited = fy(plain(Paid=1e6, Partner=1e6))
    bound = solve(fy(plain())).upper_bound
    assert (
        bound > unlimited
    )  # the bound holds for every s, so it sits above any single run
    got = solve(0.5 * (unlimited + bound))
    assert got.status == "not_found" and "highest bookings seen" in got.reason
    assert got.s is None and got.ceiling is None


def test_in_a_forecast_already_at_capacity_a_target_above_the_bound_is_infeasible():
    tight = world()  # two AEs at six deals each: the forecast already binds
    bound = solve(fy(plain(tight)), world_=tight).upper_bound
    got = solve(1.5 * bound, world_=tight)
    assert got.status == "infeasible" and [b.team for b in got.binding] == ["AE-X"]
    assert fy(plain(tight, Paid=1e6, Partner=1e6)) <= bound


def along(monkeypatch, curve, target):
    """Solve the hand-built world with bookings replaced by `curve(s)`: the search's own logic on a
    curve of known shape (the base run, the bound and the manifests stay real)."""

    def at(self, s, fc=None, step=True):
        self.steps += fc is None and step
        self.forecasts[s], self.value[s] = fc or self.base, curve(s)
        self.evaluations.append(Evaluation(s, self.value[s]))
        return self.value[s]

    monkeypatch.setattr(_Solver, "at", at)
    snap, deals, roster, ev = world()
    return solve_required_demand(
        snap, deals, roster, ev, AS_OF, round(target * 100), ForecastOptions(),
        fiscal_year=FISCAL_YEAR, horizon_months=HORIZON, marginal=False,
    )  # fmt: skip


def test_a_hump_whose_peak_lies_past_a_plateau_is_never_called_infeasible(monkeypatch):
    # The reviewer's counterexample: equal bookings at huge scales say nothing about what an
    # intermediate scale delivers. Bookings are flat to s = 2, peak near s = 3 and fall back.
    curve = lambda s: 100.0 + max(0.0, 50.0 * (1.0 - abs(s - 3.0)))
    got = along(monkeypatch, curve, 120.0)
    assert got.status == "feasible" and 2.0 < got.s < 3.0
    assert curve(got.s) == pytest.approx(120.0, abs=TOLERANCE)


def test_a_forced_non_convergence_is_not_found_with_its_evaluations_never_infeasible():
    got = solve(3_000_000.0, max_iterations=1)
    assert got.status == "not_found" and "cap" in got.reason
    assert got.s is None and got.solution is None and got.ceiling is None
    assert len(got.evaluations) >= 3  # the floor, the forecast and the one allowed step


def test_a_scope_with_no_demand_to_scale_is_not_found():
    got = solve(3_000_000.0, scope=Scope(team="no such team"))
    assert got.status == "not_found" and "no lane" in got.reason
    assert got.scaled_lanes == ()


def test_bookings_that_fall_as_demand_grows_are_not_found_with_the_evidence_never_a_root():
    # Paid deals are worth less per admission than Partner's: filling a full team with Paid demand
    # crowds Partner out, so bookings are not monotone in Paid's scale
    world_ = world()
    got = solve(1.5 * fy(plain(world_)), world_=world_, scope=Scope(lanes=("Paid",)))
    assert got.status == "not_found" and "fell" in got.reason
    pairs = sorted((e.s, e.bookings) for e in got.evaluations)
    assert any(b2 < b1 - TOLERANCE for (_, b1), (_, b2) in itertools.pairwise(pairs))


# ---- what the solution says -----------------------------------------------------------------------


def test_the_solution_run_satisfies_the_flow_identities():
    got = solve(3_000_000.0)
    report = check_flow(got.solution)
    assert (
        report["open"] < 1e-9 and report["queue"] < 1e-9 and report["capacity"] < 1e-9
    )
    assert report["cells"] > 0


def test_required_arrivals_are_the_forecasts_scaled_so_the_source_mix_is_the_forecasts_own():
    got = solve(3_000_000.0)
    need = got.required
    assert need.lanes == ("Paid", "Partner") and need.months[0] == "2026-01"
    assert need.arrivals.forecast == pytest.approx(plain().arrivals)
    assert need.arrivals.required == pytest.approx(got.s * need.arrivals.forecast)
    mix = lambda a: a / a.sum(axis=0)
    assert mix(need.arrivals.required) == pytest.approx(mix(need.arrivals.forecast))
    assert need.arrivals.delta == pytest.approx((got.s - 1) * need.arrivals.forecast)


def test_required_mqls_for_an_mql_lane_come_through_offers_per_mql():
    got = solve(3_000_000.0)
    mqls = got.required.mqls
    assert mqls.required[0] == pytest.approx(
        got.s * 100.0
    )  # 100 MQLs a month in the history
    assert got.required.arrivals.required[0] == pytest.approx(0.6 * mqls.required[0])
    assert (
        np.isnan(mqls.required[1]).all() and np.isnan(mqls.forecast[1]).all()
    )  # a run-rate lane has none
    assert mqls.delta[0] == pytest.approx((got.s - 1) * 100.0)


def test_the_scope_scales_only_its_lanes_and_holds_the_rest_exactly_at_forecast():
    base = plain()
    got = solve(2_500_000.0, scope=Scope(lanes=("Partner",)))
    assert got.status == "feasible" and got.scaled_lanes == ("Partner",)
    assert np.array_equal(got.solution.arrivals[0], base.arrivals[0])  # Paid: untouched
    assert np.array_equal(
        got.required.arrivals.required[0], got.required.arrivals.forecast[0]
    )
    assert got.solution.arrivals[1] == pytest.approx(got.s * base.arrivals[1])
    assert fy(plain(Partner=got.s)) == pytest.approx(2_500_000.0, abs=TOLERANCE)


def test_a_team_scope_matches_all_its_lanes_and_a_segment_scope_the_lanes_of_that_segment():
    assert solve(3_000_000.0, scope=Scope(team="AE-X")).s == pytest.approx(
        solve(3_000_000.0).s
    )
    assert (
        solve(3_000_000.0, scope=Scope(segment="SMB")).status == "not_found"
    )  # these lanes name no segment
    segment = Scope(segment="*")  # a lane that names no segment is "*"
    assert solve(3_000_000.0, scope=segment).scaled_lanes == ("Paid", "Partner")


def test_the_solution_reports_admissions_wins_and_bookings_and_when_the_team_is_full():
    ceiling = fy(plain(Paid=1e6, Partner=1e6))
    near = solve(0.99 * ceiling)
    assert near.status == "feasible" and near.binding[0].team == "AE-X"
    assert near.solution.admissions.sum() > 0 and near.solution.wins.sum() > 0
    assert fy(near.solution) == pytest.approx(0.99 * ceiling, abs=TOLERANCE)
    assert (
        solve(fy(plain())).binding == ()
    )  # at the forecast the team has room to spare


def test_nothing_recorded_after_the_as_of_date_is_read():
    snap, _, roster, ev = roomy()
    n = 15
    created = np.array(["2025-12-01"] * n, dtype="datetime64[D]") + np.arange(n) % 20
    created[12:] = np.datetime64(
        "2026-01-05"
    )  # three deals that did not exist at the as-of date
    win_t = np.full(n, 9999.0)
    win_t[:3] = 40.0  # three open deals that go on to win in February
    later = make_deals(created=created, lane=[i % 2 for i in range(n)], win_t=win_t,
                       loss_t=np.full(n, 9999.0), world_end="2026-06-30", late_t=np.full(n, 5.0),
                       lanes=("Paid", "Partner"), amount_cents=np.full(n, 1_000_000))  # fmt: skip
    first = solve(3_000_000.0)
    again = solve(3_000_000.0, world_=(snap, later, roster, ev))
    assert again.status == first.status and again.s == pytest.approx(first.s)
    assert again.floor == pytest.approx(first.floor)
    assert [e.bookings for e in again.evaluations] == pytest.approx(
        [e.bookings for e in first.evaluations]
    )


# ---- implied spend ---------------------------------------------------------------------------------


def test_spend_is_unavailable_with_its_reason_where_no_spend_response_is_estimated():
    got = solve(3_000_000.0)
    spend = got.required.spend
    assert np.isnan(spend.required).all() and np.isnan(spend.forecast).all()
    assert "spend_response is not estimated" in got.required.spend_unavailable["Paid"]
    assert (
        "no MQLs" in got.required.spend_unavailable["Partner"]
    )  # a run-rate lane is not bought


def test_spend_follows_an_estimated_response_curve_and_is_unavailable_beyond_it():
    # (monthly spend, monthly MQLs): 10,000 buys 100 MQLs, 30,000 buys 200, 60,000 buys 300
    curve = SpendResponse(
        "estimated",
        ((0.0, 0.0), (10_000.0, 100.0), (30_000.0, 200.0), (60_000.0, 300.0)),
    )
    snap, deals, roster, ev = roomy()
    ev = with_assumptions(ev, **{"spend_response|Paid": curve})
    got = solve(3_000_000.0, world_=(snap, deals, roster, ev))
    assert 1.0 < got.s < 3.0
    mqls = got.required.mqls.required[0]
    want = np.interp(mqls, [0, 100, 200, 300], [0, 10_000, 30_000, 60_000])
    assert got.required.spend.required[0] == pytest.approx(want)
    assert got.required.spend.forecast[0] == pytest.approx(10_000.0)
    assert got.required.spend.delta[0] == pytest.approx(want - 10_000.0)
    assert "Paid" not in got.required.spend_unavailable
    far = solve(
        0.9 * fy(plain(Paid=1e6, Partner=1e6)), world_=(snap, deals, roster, ev)
    )
    assert np.isnan(far.required.spend.required[0]).all()
    assert "beyond" in far.required.spend_unavailable["Paid"]


# ---- timing ----------------------------------------------------------------------------------------


def test_marginal_bookings_per_added_arrival_fall_to_zero_for_demand_too_late_to_close_in_the_year():
    got = solve(3_000_000.0, marginal=True)
    marginal = got.required.marginal
    months = got.required.months
    assert marginal.shape == (len(months),) and (marginal >= 0).all()
    in_year = [i for i, m in enumerate(months) if "2026-02" <= m <= "2027-01"]
    assert all(marginal[i] > 0 for i in in_year[:6])
    assert (
        marginal[months.index("2026-03")] > marginal[months.index("2027-01")]
    )  # later demand counts less
    assert all(marginal[i] == 0.0 for i, m in enumerate(months) if m > "2027-01")
    # one added arrival in one month, worked directly
    p = months.index("2026-04")
    k = np.full(len(months), got.s)
    k[p] += 0.01
    bump = plain(Paid=k, Partner=k)
    added = 0.01 * plain().arrivals[:, p].sum()
    assert (fy(bump) - fy(got.solution)) / added == pytest.approx(marginal[p], rel=1e-6)


def humped():
    """Room for 60 deals and Paid scaled on its own: Partner's deals are worth more per admission, so
    bookings rise to about s = 1.5 and then fall as Paid crowds Partner out."""
    snap, deals, roster, _ = world()
    ev = with_assumptions(
        evidence(), **{"carrying_ceiling|AE-X": CarryingCeiling(30.0)}
    )
    return snap, deals, roster, ev


def test_a_root_on_the_rising_side_of_a_hump_is_found_and_a_target_above_the_peak_is_not_found():
    paid = Scope(lanes=("Paid",))
    got = solve(2_250_000.0, world_=humped(), scope=paid)
    assert got.status == "feasible" and 1.0 < got.s < 1.5
    assert fy(plain(humped(), Paid=got.s)) == pytest.approx(2_250_000.0, abs=TOLERANCE)
    above = solve(2_400_000.0, world_=humped(), scope=paid)
    assert above.status == "not_found" and "highest bookings seen" in above.reason
    best = max(above.evaluations, key=lambda e: e.bookings)
    assert best.bookings < 2_400_000.0 and 1.0 < best.s < 2.0


# ---- a solution already evaluated, and a curve that is not monotone -------------------------------


def test_a_forecast_on_target_is_the_solution_even_when_bookings_at_zero_demand_are_higher(
    monkeypatch,
):
    curve = lambda s: (
        100.0 if s == 1.0 else 130.0 - 30.0 * min(s, 1.0)
    )  # floor 130, forecast 100
    got = along(monkeypatch, curve, 100.0)
    assert got.status == "feasible" and got.s == 1.0 and got.already_met
    assert got.floor > got.forecast_bookings == pytest.approx(100.0)


def test_a_root_on_the_rising_side_is_found_though_bookings_fall_after_the_peak():
    # Paid deals are worth little beside Partner's in a full team: bookings peak near s = 0.25 and
    # fall to the forecast. The target sits on the rising side, below the forecast.
    world_ = world()
    got = solve(400_000.0, world_=world_, scope=Scope(lanes=("Paid",)))
    assert got.status == "feasible" and 0.0 < got.s < 0.25
    assert fy(plain(world_, Paid=got.s)) == pytest.approx(400_000.0, abs=TOLERANCE)


def test_the_smaller_root_of_a_hump_is_the_one_returned():
    paid = Scope(lanes=("Paid",))
    got = solve(
        2_310_000.0, world_=humped(), scope=paid
    )  # crossed at about 1.15 and again near 2.5
    assert got.status == "feasible" and 1.0 < got.s < 1.5
    assert fy(plain(humped(), Paid=got.s)) == pytest.approx(2_310_000.0, abs=TOLERANCE)


# ---- the period solved ----------------------------------------------------------------------------


def test_the_horizon_follows_the_requested_fiscal_year_when_the_caller_names_none():
    snap, deals, roster, ev = roomy()
    got = solve_required_demand(
        snap, deals, roster, ev, AS_OF, 400_000_000, ForecastOptions(),
        fiscal_year=2027, marginal=False,
    )  # fmt: skip
    assert (
        got.base.months[-1] >= "2028-01"
    )  # Feb 2027 to Jan 2028 is fully inside the run
    assert got.fiscal_year == 2027


def test_a_horizon_that_stops_short_of_the_fiscal_year_is_an_error_not_a_partial_year():
    with pytest.raises(ValueError, match="does not cover fiscal year 2026"):
        solve(3_000_000.0, horizon_months=6)


def test_a_fiscal_year_that_began_before_the_evidence_is_an_error():
    with pytest.raises(ValueError, match="does not cover fiscal year 1999"):
        solve(3_000_000.0, fiscal_year=1999)


# ---- load beyond the evidence ----------------------------------------------------------------------


def peak_load(fc):
    """Open deals at the start of a month per ramped head (at least one), by team: its highest."""
    out = {}
    for t, team in enumerate(fc.teams):
        mine = [i for i, x in enumerate(fc.lane_team) if x == team]
        out[team] = float((fc.open_start[mine].sum(axis=0) / np.maximum(fc.ramped_heads[t], 1.0)).max())  # fmt: skip
    return out


def test_the_solution_reports_each_teams_highest_load_against_the_forecasts_and_flags_the_excess():
    far = solve(0.9 * fy(plain(Paid=1e6, Partner=1e6)))
    assert far.status == "feasible"
    (team,) = far.load
    assert team.team == "AE-X"
    assert team.base_peak == pytest.approx(peak_load(far.base)["AE-X"])
    assert team.solution_peak == pytest.approx(peak_load(far.solution)["AE-X"])
    assert team.solution_peak > 1.1 * team.base_peak and team.beyond_base_load


def test_a_solution_within_ten_percent_of_the_forecasts_load_is_not_flagged():
    near = solve(fy(plain()))  # the forecast itself
    (team,) = near.load
    assert (
        team.solution_peak == pytest.approx(team.base_peak)
        and not team.beyond_base_load
    )
    below = solve(1_000_000.0)  # less demand than the forecast: less load
    assert below.s < 1.0 and not below.load[0].beyond_base_load


def test_a_solve_with_no_solution_carries_no_load_diagnostic():
    assert solve(3_000_000.0, max_iterations=1).load == ()
