"""An input the evidence cannot estimate is filled by a declared hierarchy, never dropped (review item 2)."""

import numpy as np
import pytest

from engine.harness.planning.assumptions import CarryingCeiling, Unestimated
from engine.harness.planning.forecast import ForecastOptions, forecast
from engine.harness.tests.forecast_support import (
    AS_OF,
    evidence,
    with_assumptions,
    world,
)


def run(assumptions, horizon=6, options=None):
    snap, deals, roster, _ = world()
    return forecast(
        snap, deals, roster, assumptions, AS_OF, horizon, options or ForecastOptions()
    )


def test_an_unestimated_deal_size_is_filled_from_the_sibling_lane_flagged_and_reported():
    ev = with_assumptions(
        evidence(),
        **{"deal_size|Paid": Unestimated("unavailable", "no wins in the window")},
    )
    fc = run(ev)
    base = run(evidence())
    assert fc.unavailable == {}
    assert np.isfinite(fc.arrivals).all() and fc.bookings_new[0].sum() > 0
    fill = next(f for f in fc.fills if f.kind == "deal_size" and f.lane == "Paid")
    assert fill.source in ("parent", "role") and "no wins" in fill.reason
    assert any(f.code == "fallback_input" and f.scope == "Paid" for f in fc.flags)
    # the evidence-supported subtotal leaves the filled lane's new production out; the completed total keeps it
    assert fc.supported_bookings.sum() < fc.bookings.sum()
    per_win = fc.bookings_new.sum(axis=1) / fc.wins_new.sum(axis=1)
    assert per_win[0] == pytest.approx(
        per_win[1]
    )  # Paid is valued at the sibling's size
    assert base.supported_bookings.sum() == pytest.approx(base.bookings.sum())


def test_an_unavailable_ceiling_falls_back_to_unconstrained_and_says_so():
    gone = CarryingCeiling(None, "unavailable", "the workload stock is masked")
    fc = run(with_assumptions(evidence(), **{"carrying_ceiling|AE-X": gone}), 3)
    assert fc.unavailable == {}
    assert np.isinf(fc.capacity).all()
    assert any(
        f.code == "fallback_input"
        and f.scope == "AE-X"
        and "carrying_ceiling" in f.message
        for f in fc.flags
    )
    assert np.isfinite(fc.bookings_new).all() and fc.bookings_new.sum() > 0


def test_an_unidentified_ceiling_is_unconstrained_by_default_and_the_floor_is_reported():
    free = CarryingCeiling(None, "unidentified", "demand never waited", observed_upper_tail=7.5)
    ev = with_assumptions(evidence(), **{"carrying_ceiling|AE-X": free})
    opts = ForecastOptions(mql_schedule={"Paid": [1000.0] * 6})
    fc = run(ev, 6, opts)
    assert np.isinf(fc.capacity).all()
    assert fc.ceiling_floor == {"AE-X": 7.5}


def test_the_labeled_sensitivity_run_puts_the_ceiling_at_the_observed_floor():
    free = CarryingCeiling(None, "unidentified", "demand never waited", observed_upper_tail=7.5)
    ev = with_assumptions(evidence(), **{"carrying_ceiling|AE-X": free})
    opts = ForecastOptions(mql_schedule={"Paid": [1000.0] * 6}, ceiling_at_floor=True)
    fc = run(ev, 6, opts)
    assert np.isfinite(fc.capacity).all()
    assert fc.capacity[0].tolist() == pytest.approx((7.5 * fc.ramped_heads[0]).tolist())
    assert any(f.code == "ceiling_sensitivity" and "at the observed floor" in f.message for f in fc.flags)
    assert fc.ceiling_floor == {"AE-X": 7.5}
