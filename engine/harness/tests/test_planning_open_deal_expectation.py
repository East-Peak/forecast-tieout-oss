"""What the point forecast expects from each open deal, and the reopen expectation, kept beside `bookings_open`."""

import dataclasses

import numpy as np
import pytest

from engine.harness.planning.bridge import _Runs
from engine.harness.planning.engine import run
from engine.harness.planning.forecast import ForecastOptions, forecast
from engine.harness.planning.inputs import prepare
from engine.harness.planning.projection import make_periods
from engine.harness.planning.simulate import simulate
from engine.harness.scripts import report_common as rc
from engine.harness.synth.params import CompanyParams
from engine.harness.tests.forecast_support import AS_OF, K, with_assumptions, world
from engine.harness.tests.generated_support import generated_dir
from engine.harness.tests.test_planning_reopen import reopening, run_world

NONE = {"Paid": [0.0] * 3, "Partner": [0.0] * 3}
REL = 1e-6
# the cached seed-1 demand_limited point run at the mid-year date. Re-pinned twice as the prior strength's search
# changed: on origin/main (golden section, macOS) the values were bookings_open 3046536.1588455103, bookings_new
# 22361929.54579069, bookings 25408465.7046362, wins_open 71.44979720983216, wins_new 827.479492904885,
# losses 2642.293104850664, unidentified 2.4198335122988857, unidentified_dollars 445762.68171004433; with the
# smallest-within-tolerance rule (replaced) bookings_open was 3031454.0097612715 and unidentified 2.238898772878384.
# Now: the largest grid strength within 1e-6 of the best, over the whole grid.
# Then the offers gross-up of a thin BDR lane pooled with other teams' BDR lanes (Enterprise outbound's
# ratio is its peers', not its team's): bookings_new 22391029.486845545, bookings 25449931.793082945,
# wins_new 827.6033869450255, losses 2642.0927753734272.
PINNED_TOTALS = {
    "bookings_open": 3058902.3062374005,
    "bookings_new": 22204507.63567467,
    "bookings": 25263409.94191207,
    "wins_open": 71.48561929928715,
    "wins_new": 826.5596861252222,
    "losses": 2632.14761582796,
    "unidentified": 2.565188083849223,
    "unidentified_dollars": 492124.1439127155,
}
PIN_REL = 1e-9  # the same on macOS and Linux
OPTIONS_FINGERPRINT = "205e10f68903ecb1"


def per_lane(fc, array):
    """Sum an (open deal, period) array into (lane, period)."""
    out = np.zeros((len(fc.lanes), len(fc.months)))
    np.add.at(out, fc.open_deal_expectation.lane, np.nan_to_num(array))
    return out


def assert_identity(fc):
    x = fc.open_deal_expectation
    after = per_lane(fc, x.expected_bookings_after_reopen)
    got = per_lane(fc, x.expected_bookings) + after
    np.testing.assert_allclose(got, fc.bookings_open, rtol=REL, atol=1e-6)
    np.testing.assert_allclose(after, fc.bookings_reopen_of_open, rtol=REL, atol=1e-6)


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
    assert fc.bookings_reopen_of_open.shape == fc.bookings_open.shape
    assert (
        not fc.bookings_reopen_of_open.any() and not fc.bookings_reopen_of_lost.any()
    )  # the hand-built world has no reopen rate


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
        r.open_deal_expectation is None and r.bookings_reopen_of_open is None
        for r in res.runs
    )


def test_a_simulated_run_never_allocates_the_per_deal_arrays():
    snap, deals, roster, ev = world()
    periods = make_periods(AS_OF, 3)
    prep = prepare(snap, deals, roster, AS_OF, K, periods, ForecastOptions())
    out = run(prep, ev, np.random.default_rng(1))
    assert out.open_deals is None
    assert out.bookings_reopen_of_open is None and out.bookings_reopen_of_lost is None
    assert run(prep, ev).open_deals is not None


def wcurve(rw, rl, day):
    return rw / (rw + rl) * (1 - np.exp(-(rw + rl) * day))


def paid_deals(fc):
    return np.flatnonzero(fc.open_deal_expectation.lane == fc.lanes.index("Paid"))


def test_a_deals_win_mass_beyond_the_fiscal_year_end_is_not_in_the_year():
    # as of 2025-12-31 the fiscal year ends with 2026-01; the deal's chance by day 31 is in the year, the rest is not
    snap, deals, roster, ev = world()
    fc = forecast(snap, deals, roster, ev, AS_OF, 3, ForecastOptions(arrivals=NONE))
    x = fc.open_deal_expectation
    j = paid_deals(fc)[0]
    in_year = [i for i, m in enumerate(fc.months) if m <= "2026-01"]
    assert fc.months == ("2026-01", "2026-02", "2026-03")
    assert x.win_prob[j, in_year].sum() == pytest.approx(
        wcurve(0.01, 0.02, 31), rel=1e-3
    )
    assert x.expected_bookings[j, in_year].sum() == pytest.approx(
        10_000 * wcurve(0.01, 0.02, 31), rel=1e-3
    )
    assert x.win_prob[j].sum() == pytest.approx(wcurve(0.01, 0.02, 90), rel=1e-3)
    assert x.win_prob[j].sum() > 1.5 * x.win_prob[j, in_year].sum()


def test_load_stretch_slows_open_deals_so_less_of_their_win_mass_lands_early(
    monkeypatch,
):
    from engine.harness.planning import engine
    from engine.harness.tests.test_planning_forecast_engine import stretch

    snap, deals, roster, ev = world()
    ev = with_assumptions(ev, **{"load_stretch|*": stretch()})
    monkeypatch.setattr(engine, "stretch_factor", lambda *a, **k: 0.5)
    fc = forecast(snap, deals, roster, ev, AS_OF, 3, ForecastOptions(arrivals=NONE))
    j = paid_deals(fc)[0]
    got = fc.open_deal_expectation.win_prob[j]
    days = (
        np.cumsum([0, 31, 28, 31]) * 0.5
    )  # selling days run at half the calendar's pace
    want = np.diff(wcurve(0.01, 0.02, days))
    np.testing.assert_allclose(got, want, rtol=1e-3)
    assert got[0] < wcurve(0.01, 0.02, 31)


def test_a_lost_open_deal_that_reopens_and_wins_is_credited_to_that_deal():
    fc = run_world(reopening())
    x = fc.open_deal_expectation
    for j in paid_deals(fc):
        assert x.win_prob[j].sum() == pytest.approx(
            0.0, abs=1e-9
        )  # no win in the current spell
        # lost in January at once, a half reopen within thirty days and win within days
        assert x.win_prob_after_reopen[j].sum() == pytest.approx(0.5, rel=1e-5)
        assert x.expected_bookings_after_reopen[j].sum() == pytest.approx(
            5_000, rel=1e-5
        )
        # the loss is dated mid January (day 15.5): the chance it reopens by the end of January
        assert x.win_prob_after_reopen[j, 0] == pytest.approx(
            1 - 0.5 ** (15.5 / 30), rel=1e-5
        )
    partner = np.flatnonzero(x.lane == fc.lanes.index("Partner"))
    assert not x.win_prob_after_reopen[partner].any()
    assert_identity(fc)


def test_a_deal_lost_before_the_as_of_date_that_reopens_books_in_new_production_not_in_open_deals():
    fc = run_world(reopening(extra_lost=1))
    paid = fc.lanes.index("Paid")
    f6 = 1 - 0.5**0.2  # lost six days before T
    chance = (0.5 - f6) / (1 - f6)
    assert fc.bookings_reopen_of_lost[paid, 0] == pytest.approx(
        chance * 4_000, rel=1e-5
    )
    assert fc.bookings_reopen_of_lost[paid, 1:].sum() == pytest.approx(0.0, abs=1e-3)
    assert fc.bookings_reopen_of_lost[paid].sum() == pytest.approx(
        np.nansum(fc.bookings_new[paid]), rel=1e-9
    )
    assert fc.bookings_reopen_of_open[paid].sum() == pytest.approx(30_000, rel=1e-6)
    assert not fc.bookings_reopen_of_lost[fc.lanes.index("Partner")].any()
    assert_identity(fc)


def test_seed_one_identity_and_defaults_unchanged():
    root = generated_dir(CompanyParams.for_variant("demand_limited"), 1)
    mid = rc.build_state(root, rc.MID_YEAR)
    fc = _Runs(mid, rc.MID_YEAR, 24, mid.known_at).forecast(
        mid.evidence, ForecastOptions()
    )
    assert_identity(fc)
    assert fc.bookings_reopen_of_open.sum() > 0 and fc.bookings_reopen_of_lost.sum() > 0
    assert fc.bookings_reopen is fc.bookings_reopen_of_open
    for name, want in PINNED_TOTALS.items():
        got = float(np.nansum(getattr(fc, name)))
        assert abs(got - want) <= PIN_REL * abs(want), name
    assert fc.manifest.options_fingerprint == OPTIONS_FINGERPRINT


def test_each_open_deal_says_where_its_curve_came_from():
    x = point().open_deal_expectation
    assert len(x.curve_source) == len(x.deal_id) == 12
    assert set(x.curve_source) <= {"cell", "creation", "none"}
    assert not x.win_prob[
        np.array(x.curve_source) == "none"
    ].any()  # a deal with no curve books nothing
