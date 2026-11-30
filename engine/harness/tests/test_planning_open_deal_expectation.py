"""What the point forecast expects from each open deal, and the reopen expectation, kept beside `bookings_open`."""

import dataclasses

import numpy as np

from engine.harness.planning.bridge import _Runs
from engine.harness.planning.forecast import ForecastOptions, forecast
from engine.harness.planning.simulate import simulate
from engine.harness.scripts import report_common as rc
from engine.harness.synth.params import CompanyParams
from engine.harness.tests.forecast_support import AS_OF, world
from engine.harness.tests.generated_support import generated_dir

REL = 1e-6
# the cached seed-1 demand_limited point run at the mid-year date, captured from origin/main before this change
PINNED_TOTALS = {
    "bookings_open": 3046536.1588455103,
    "bookings_new": 22361929.54579069,
    "bookings": 25408465.7046362,
    "wins_open": 71.44979720983216,
    "wins_new": 827.479492904885,
    "losses": 2642.293104850664,
    "unidentified": 2.4198335122988857,
    "unidentified_dollars": 445762.68171004433,
}
OPTIONS_FINGERPRINT = "205e10f68903ecb1"


def per_lane(fc, array):
    """Sum an (open deal, period) array into (lane, period)."""
    out = np.zeros((len(fc.lanes), len(fc.months)))
    np.add.at(out, fc.open_deal_expectation.lane, np.nan_to_num(array))
    return out


def assert_identity(fc):
    got = per_lane(fc, fc.open_deal_expectation.expected_bookings) + fc.bookings_reopen
    np.testing.assert_allclose(got, fc.bookings_open, rtol=REL, atol=1e-6)


def point(**kw):
    snap, deals, roster, ev = world(**kw)
    return forecast(snap, deals, roster, ev, AS_OF, 12, ForecastOptions())


def test_each_open_deals_expected_bookings_and_the_reopen_expectation_make_up_bookings_open():
    fc = point()
    x = fc.open_deal_expectation
    assert len(x.deal_id) == fc.open_book_deals == 12
    assert x.win_prob.shape == x.expected_bookings.shape == (12, len(fc.months))
    assert (
        (x.win_prob >= 0) & (x.win_prob.sum(axis=1, keepdims=True) <= 1 + 1e-9)
    ).all()
    assert (x.win_prob.sum(axis=1) > 0).all()
    assert_identity(fc)
    assert fc.bookings_reopen.shape == fc.bookings_open.shape
    assert not fc.bookings_reopen.any()  # the hand-built world has no reopen rate


def test_expected_bookings_are_the_win_probability_times_the_amount_the_engine_books():
    fc = point()
    x = fc.open_deal_expectation
    assert (x.expected_bookings[x.win_prob > 0] > 0).all()
    # every recorded amount is $10,000 and the lane's booked-to-recorded ratio is one here
    np.testing.assert_allclose(x.expected_bookings, x.win_prob * 10_000.0, rtol=1e-12)


def test_a_deal_without_a_recorded_amount_books_the_lanes_expected_size_and_is_marked():
    snap, deals, roster, ev = world()
    later = deals.amount_effective.copy()
    later[0] = np.datetime64("2100-01-01", "s")
    deals = dataclasses.replace(deals, amount_effective=later)
    fc = forecast(snap, deals, roster, ev, AS_OF, 12, ForecastOptions())
    x = fc.open_deal_expectation
    assert x.amount_imputed.tolist() == [True] + [False] * 11
    assert x.win_prob[0].sum() > 0
    assert np.isfinite(x.expected_bookings).all()
    assert_identity(fc)


def test_replicates_carry_no_per_deal_expectation():
    snap, deals, roster, ev = world()
    res = simulate(
        snap,
        deals,
        roster,
        [ev, ev],
        AS_OF,
        12,
        np.random.default_rng(1),
        keep_runs=True,
    )
    assert len(res.runs) == 2
    assert all(
        r.open_deal_expectation is None and r.bookings_reopen is None for r in res.runs
    )


def test_seed_one_identity_and_defaults_unchanged():
    root = generated_dir(CompanyParams.for_variant("demand_limited"), 1)
    mid = rc.build_state(root, rc.MID_YEAR)
    fc = _Runs(mid, rc.MID_YEAR, 24, mid.known_at).forecast(
        mid.evidence, ForecastOptions()
    )
    assert_identity(fc)
    assert fc.bookings_reopen.sum() > 0
    for name, want in PINNED_TOTALS.items():
        got = float(np.nansum(getattr(fc, name)))
        assert abs(got - want) <= 1e-12 * abs(want), name
    assert fc.manifest.options_fingerprint == OPTIONS_FINGERPRINT
