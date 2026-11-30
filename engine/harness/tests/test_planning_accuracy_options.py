"""Opt-in accuracy options: thin-lane deal size and the stretch held beyond the observed load."""

import dataclasses
import itertools

import numpy as np
import pytest

from engine.harness.planning.assumptions import CarryingCeiling, LoadStretch
from engine.harness.planning.estimate import (
    SOURCE_ROLES,
    EstimateOptions,
    estimate,
    estimate_draws,
)
from engine.harness.planning.forecast import (
    ForecastOptions,
    default_horizon_months,
    fiscal_year_bookings,
    forecast,
)
from engine.harness.planning.pooling import Hierarchy
from engine.harness.planning.simulate import simulate
from engine.harness.tests.bridge_generated_support import SOURCES, state
from engine.harness.tests.forecast_support import AS_OF, with_assumptions, world
from engine.harness.tests.test_planning_estimate import AS_OF as EST_AS_OF
from engine.harness.tests.test_planning_estimate import K as EST_K
from engine.harness.tests.test_planning_estimate import make_snapshot, single_lane_wins
from engine.harness.tests.test_synth_plan import PLAN_DATE

# ---- the defaults are unchanged ------------------------------------------------------------------

# Captured on origin/main (64caa6f) before any change: demand_limited, seed 1, at the plan date.
MAIN_POINT_FISCAL_YEAR = 12023105.386991367
MAIN_POINT_ALL_BOOKINGS = 26414177.577223055
MAIN_SIMULATED_MEAN = 10345715.509237098


def test_the_default_forecast_of_a_generated_company_equals_the_forecast_before_the_options():
    s = state("demand_limited", PLAN_DATE, 1)
    horizon = default_horizon_months(s.as_of)
    fc = forecast(
        s.snapshot, s.deals, s.roster, s.evidence, s.as_of, horizon, ForecastOptions()
    )
    assert fiscal_year_bookings(fc, 2025).total == pytest.approx(
        MAIN_POINT_FISCAL_YEAR, rel=1e-12
    )
    assert float(fc.bookings.sum()) == pytest.approx(MAIN_POINT_ALL_BOOKINGS, rel=1e-12)
    hierarchy = Hierarchy.by_dimensions(
        s.snapshot.lanes, drop_order=("source", "segment")
    )
    options = EstimateOptions(source_roles=dict(SOURCE_ROLES, **SOURCES))
    replicates = estimate_draws(
        s.snapshot, s.deals, s.roster, hierarchy, s.as_of, s.known_at, options,
        np.random.default_rng(1), 3,
    )  # fmt: skip
    dist = simulate(
        s.snapshot, s.deals, s.roster, replicates, s.as_of, horizon,
        np.random.default_rng(1001), ForecastOptions(), fiscal_year=2025,
    )  # fmt: skip
    assert float(dist.mean) == pytest.approx(MAIN_SIMULATED_MEAN, rel=1e-12)


# ---- thin-lane deal size -------------------------------------------------------------------------

LANE = "segment=SMB;source=Paid"


def size_of(n_ordinary, n_large, **options):
    deals, total = single_lane_wins(n_ordinary=n_ordinary, n_large=n_large)
    snap = make_snapshot(
        tuple(f"{2024 + k // 12}-{k % 12 + 1:02d}" for k in range(26)),
        [],
        lanes=(LANE,),
    )
    opt = dataclasses.replace(
        EstimateOptions(), size_months=36, kinds=("deal_size",), **options
    )
    h = Hierarchy({LANE: "*", "*": None})
    got = estimate(snap, deals, snap.roster, h, EST_AS_OF, EST_K, opt).get(
        "deal_size", LANE
    )
    return got.payload, total


def test_a_thin_lane_keeps_its_whale_in_the_ordinary_mean_by_default():
    p, _ = size_of(n_ordinary=11, n_large=1)
    assert p.large.count == 0 and p.ordinary_mean_dollars > 50_000


def test_the_robust_option_sets_a_thin_lanes_whale_apart_from_the_ordinary_mean():
    p, total = size_of(n_ordinary=11, n_large=1, thin_lane_amount="robust")
    assert p.large.count == 1
    assert p.ordinary_mean_dollars == pytest.approx(10_000, rel=0.25)
    assert p.large_mean_dollars == pytest.approx(600_000.0)
    assert p.n_wins * p.expected_dollars == pytest.approx(total, rel=1e-9)


def test_with_plenty_of_wins_the_robust_option_changes_nothing():
    default, _ = size_of(n_ordinary=80, n_large=4)
    robust, _ = size_of(n_ordinary=80, n_large=4, thin_lane_amount="robust")
    assert robust == default


def test_the_thin_lane_option_is_named_and_refuses_other_values():
    assert EstimateOptions().thin_lane_amount == "mean"
    with pytest.raises(ValueError, match="thin_lane_amount"):
        size_of(n_ordinary=11, n_large=1, thin_lane_amount="median")


# ---- the stretch held beyond the observed load ---------------------------------------------------


def stretched_world(slope=0.05):
    snap, deals, roster, ev = world()
    stretch = LoadStretch((("AE-X", 4.0, "test"),), slope, slope, slope, 100, 50)
    ev = with_assumptions(
        ev,
        **{"load_stretch|*": stretch, "carrying_ceiling|AE-X": CarryingCeiling(1000.0)},
    )
    return snap, deals, roster, ev


def bookings_at(scale, **options):
    snap, deals, roster, ev = stretched_world()
    opts = ForecastOptions(
        demand_scale={"Paid": scale}, mql_schedule={"Paid": [20.0] * 12}, **options
    )
    return forecast(snap, deals, roster, ev, AS_OF, 12, opts)


def test_by_default_scaling_demand_up_can_lower_bookings_because_the_stretch_is_extrapolated():
    totals = [bookings_at(s).bookings.sum() for s in (1, 2, 4, 8)]
    assert totals[2] < totals[1]


def test_holding_the_stretch_at_the_observed_load_makes_bookings_non_decreasing_in_demand():
    totals = [
        bookings_at(s, stretch_beyond_observed="hold").bookings.sum()
        for s in (1, 2, 4, 8, 16)
    ]
    assert all(b >= a for a, b in itertools.pairwise(totals))


def test_within_the_observed_load_the_hold_changes_nothing():
    base, held = bookings_at(0.5), bookings_at(0.5, stretch_beyond_observed="hold")
    assert np.array_equal(base.bookings, held.bookings)
    assert np.array_equal(base.wins, held.wins)


def test_the_stretch_option_is_named_and_refuses_other_values():
    assert ForecastOptions().stretch_beyond_observed == "extrapolate"
    with pytest.raises(ValueError, match="stretch_beyond_observed"):
        bookings_at(1, stretch_beyond_observed="cap")
