"""The one-dimension required-demand solve: the demand-scale hook, the search, its three outcomes."""

import numpy as np
import pytest

from engine.harness.planning.assumptions import CarryingCeiling
from engine.harness.planning.forecast import (
    ForecastOptions,
    check_flow,
    fiscal_year_bookings,
    forecast,
)
from engine.harness.planning.solve import Scope, solve_required_demand
from engine.harness.tests.forecast_support import (
    AS_OF,
    evidence,
    with_assumptions,
    world,
)

HORIZON = 24  # 2026-01 through 2027-12: the fiscal year of 2026 (Feb 2026 to Jan 2027) and a year after


def roomy():
    """The hand-built world with room for ten times the demand: nothing binds near the forecast."""
    snap, deals, roster, _ = world()
    ev = with_assumptions(evidence(), **{"carrying_ceiling|AE-X": CarryingCeiling(600.0)})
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
    kw = {"fiscal_year": FISCAL_YEAR, "horizon_months": HORIZON, **kw}
    return solve_required_demand(
        snap, deals, roster, ev, AS_OF, round(target * 100), options or ForecastOptions(), scope, **kw
    )  # fmt: skip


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
