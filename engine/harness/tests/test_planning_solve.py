"""The one-dimension required-demand solve: the demand-scale hook, the search, its three outcomes."""

import numpy as np
import pytest

from engine.harness.planning.assumptions import CarryingCeiling
from engine.harness.planning.forecast import ForecastOptions, forecast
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
