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
    free = CarryingCeiling(
        None, "unidentified", "demand never waited", observed_upper_tail=7.5
    )
    ev = with_assumptions(evidence(), **{"carrying_ceiling|AE-X": free})
    opts = ForecastOptions(mql_schedule={"Paid": [1000.0] * 6})
    fc = run(ev, 6, opts)
    assert np.isinf(fc.capacity).all()
    assert fc.ceiling_floor == {"AE-X": 7.5}


def test_the_labeled_sensitivity_run_puts_the_ceiling_at_the_observed_floor():
    free = CarryingCeiling(
        None, "unidentified", "demand never waited", observed_upper_tail=7.5
    )
    ev = with_assumptions(evidence(), **{"carrying_ceiling|AE-X": free})
    opts = ForecastOptions(mql_schedule={"Paid": [1000.0] * 6}, ceiling_at_floor=True)
    fc = run(ev, 6, opts)
    assert np.isfinite(fc.capacity).all()
    assert fc.capacity[0].tolist() == pytest.approx((7.5 * fc.ramped_heads[0]).tolist())
    assert any(
        f.code == "ceiling_sensitivity" and "at the observed floor" in f.message
        for f in fc.flags
    )
    assert fc.ceiling_floor == {"AE-X": 7.5}


def test_rates_measured_on_created_opportunities_are_grossed_up_to_offers():
    """Partner's historical offers: 3 a month, 2 admitted. A run rate measured on opportunities
    (2 a month) must be grossed up by 3/2 so capacity is not applied twice (review item 3)."""
    from engine.harness.contract.snapshot import Measure
    from engine.harness.planning.assumptions import RunRate

    n = len(world()[0].months)
    adm = Measure(("lane", "month"), np.array([[60] * n, [2] * n]))
    snap, deals, roster, _ = world(admissions=adm)
    ev = with_assumptions(evidence(), **{"run_rate|Partner": RunRate(2.0, 1.0, 3.0)})
    opts = ForecastOptions(mql_schedule={"Paid": [0.0] * 6})
    fc = forecast(snap, deals, roster, ev, AS_OF, 6, opts)
    assert fc.arrivals[1][1:5].tolist() == pytest.approx(
        [3.0] * 4, rel=0.01
    )  # whole months
    assert any(f.code == "offers_grossed_up" and f.scope == "Partner" for f in fc.flags)


def test_the_gross_up_reads_each_lane_by_its_role_so_a_thin_lane_can_borrow_from_its_peers(
    monkeypatch,
):
    from engine.harness.planning import engine

    seen = []
    real = engine._offer_ratio
    monkeypatch.setattr(
        engine,
        "_offer_ratio",
        lambda *a, **k: (seen.append(a[3:] or k)) or real(*a, **k),
    )
    run(evidence())
    assert seen and seen[0] == ({0: "mql", 1: "run_rate"},)

