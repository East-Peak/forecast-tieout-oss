"""Reopening: a lost deal that comes back as a new selling spell.

Measured on the generated companies: wins from deals open at the as-of date that were lost and then
reopened were about $115K a seed (demand-limited, mid-year) and $8K to $62K a seed from deals lost
before the as-of date; the forecast carried none of it, because a lost deal left the model for good.
Here the chance that a lost deal reopens, by days since the loss, is estimated from the deals' own
history as known at the as-of date, and reopened deals re-enter the open stock and take a slot.
"""

import dataclasses

import numpy as np
import pytest

from engine.harness.contract.snapshot import LOST, OPEN
from engine.harness.planning.assumptions import ReopenRate
from engine.harness.planning.reopen import lost_book, reopen_counts
from engine.harness.tests.forecast_support import with_assumptions
from engine.harness.tests.planning_support import D, make_deals

T = "2026-01-31"
K = "2026-01-31T23:00:00Z"
LANES = ("segment=SMB;source=Paid", "segment=SMB;source=Events")
NAT = np.datetime64("NaT", "D")


def lost_deals(lost_on, lane=None, lanes=LANES, amount_cents=None):
    """One deal per `lost_on` date (created 30 days before), each lost on that day."""
    lost_on = np.array(lost_on, dtype="datetime64[D]")
    n = len(lost_on)
    return make_deals(
        created=lost_on - 30 * D, lane=lane if lane is not None else [0] * n,
        win_t=np.full(n, 9999.0), loss_t=np.full(n, 30.0), world_end=T, lanes=lanes,
        amount_cents=amount_cents,
    )  # fmt: skip


def reopened(deals, delays):
    """`deals` with a second, open spell for each deal in `delays` (deal -> days after its loss)."""
    rows = []
    for r in range(len(deals.spell_deal)):
        rows.append(
            (
                deals.spell_deal[r],
                deals.spell_seq[r],
                deals.spell_start[r],
                deals.spell_end[r],
                deals.spell_outcome[r],
                deals.spell_close_date[r],
                deals.spell_end_recorded_at[r],
            )
        )
        d = int(deals.spell_deal[r])
        if d in delays:
            start = deals.spell_end[r] + delays[d] * D
            rows.append((d, 2, start, NAT, OPEN, NAT, np.datetime64("NaT", "s")))
    cols = list(zip(*rows, strict=True))
    names = (
        "spell_deal", "spell_seq", "spell_start", "spell_end", "spell_outcome",
        "spell_close_date", "spell_end_recorded_at",
    )  # fmt: skip
    return dataclasses.replace(
        deals,
        **{
            n: np.array(c, dtype=getattr(deals, n).dtype)
            for n, c in zip(names, cols, strict=True)
        },
    )


def counts(deals, months=24, intervals=4):
    return reopen_counts(
        deals, T, K, LANES, months, interval_days=30, intervals=intervals
    )


# ---- what the history says -------------------------------------------------------------------------


def test_a_reopening_is_an_event_in_the_interval_of_its_delay_and_the_spell_is_at_risk_until_then():
    # five deals lost 200 days ago: one reopens after 10 days, one after 45, three never
    deals = reopened(lost_deals(["2025-07-15"] * 5), {0: 10, 1: 45})
    got = counts(deals)[LANES[0]]
    assert got.events.tolist() == [1, 1, 0, 0]
    assert got.at_risk.tolist() == [5, 4, 3, 3]


def test_a_lost_deal_not_observed_for_the_whole_interval_is_not_at_risk_in_it():
    # lost 45 days ago and not reopened: observed through interval 0 (days 0 to 29) only
    deals = lost_deals(["2025-12-17"])
    got = counts(deals)[LANES[0]]
    assert got.at_risk.tolist() == [1, 0, 0, 0]
    assert got.events.tolist() == [0, 0, 0, 0]


def test_a_reopening_in_an_interval_the_spell_was_not_fully_observed_for_is_left_out_with_its_censored_peers():
    # lost 45 days ago, reopened after 40: the reopening is inside interval 1, observed only 15 days
    deals = reopened(lost_deals(["2025-12-17"]), {0: 40})
    got = counts(deals)[LANES[0]]
    assert got.at_risk.tolist() == [1, 0, 0, 0]
    assert got.events.tolist() == [0, 0, 0, 0]


def test_only_losses_recorded_by_k_and_inside_the_window_count():
    deals = lost_deals(
        ["2025-11-01", "2024-01-01"]
    )  # the second is beyond a 12-month window
    got = counts(deals, months=12)[LANES[0]]
    assert got.at_risk.tolist() == [
        1,
        1,
        1,
        0,
    ]  # lost 91 days ago: three whole intervals


def test_a_deal_counts_in_the_lane_it_was_in_when_lost():
    deals = lost_deals(["2025-07-15", "2025-07-15"], lane=[0, 1])
    got = counts(deals)
    assert got[LANES[0]].at_risk[0] == 1 and got[LANES[1]].at_risk[0] == 1


# ---- the curve ------------------------------------------------------------------------------------


def test_cumulative_reopening_compounds_the_interval_hazards_and_is_geometric_inside_an_interval():
    rate = ReopenRate((0.1, 0.2), 30, 100, 25)
    got = rate.cumulative(np.array([0.0, 15.0, 30.0, 60.0, 90.0, 400.0]))
    assert got[0] == 0.0
    assert got[1] == pytest.approx(1 - 0.9**0.5)
    assert got[2] == pytest.approx(0.1)
    assert got[3] == pytest.approx(1 - 0.9 * 0.8)
    assert (
        got[4] == got[5] == pytest.approx(1 - 0.9 * 0.8)
    )  # nothing is assumed past the evidence


def test_the_delay_of_a_reopening_inverts_the_curve_and_is_infinite_past_its_total():
    rate = ReopenRate((0.1, 0.2), 30, 100, 25)
    assert rate.delay(np.array([0.1])).tolist() == [pytest.approx(30.0)]
    inside = 30 + 30 * np.log(0.81 / 0.9) / np.log(
        0.8
    )  # 19% reopened: 0.81 left of the 0.9 at day 30
    assert rate.delay(np.array([0.19])).tolist() == [pytest.approx(inside)]
    assert np.isinf(rate.delay(np.array([0.5])))[0]


# ---- the lost deals still to reopen -----------------------------------------------------------------


def test_the_lost_book_lists_deals_lost_inside_the_window_that_have_not_come_back():
    deals = reopened(
        lost_deals(
            ["2026-01-21", "2026-01-11", "2025-06-01", "2026-01-26"],
            amount_cents=[5_000_00, 7_000_00, 9_000_00, 1_000_00],
        ),
        {1: 5},
    )
    book = lost_book(deals, T, K, LANES, days=90)
    assert sorted(book.since.tolist()) == [
        5,
        10,
    ]  # the reopened one and the June loss are not in it
    by_since = dict(zip(book.since.tolist(), book.amount.tolist(), strict=True))
    assert by_since == {10: 5_000.0, 5: 1_000.0}
    assert book.lane.tolist() == [0, 0]


def test_a_loss_recorded_after_k_is_not_in_the_lost_book():
    deals = make_deals(
        created=np.array(["2025-12-01"], dtype="datetime64[D]"), lane=[0],
        win_t=np.array([9999.0]), loss_t=np.array([40.0]), world_end="2026-03-31",
        lanes=LANES, close_lag=30,
    )  # fmt: skip
    # lost 2026-01-10, recorded 2026-02-09: after a K of 2026-01-31
    assert len(lost_book(deals, T, K, LANES, days=90).since) == 0


def test_a_lost_deal_is_dated_by_its_effective_close():
    deals = lost_deals(["2026-01-11"])
    book = lost_book(deals, T, K, LANES, days=90)
    assert book.since.tolist() == [20]
    assert deals.spell_outcome[0] == LOST


# ---- the estimate ---------------------------------------------------------------------------------

MONTHS = tuple(f"{2025 + k // 12}-{k % 12 + 1:02d}" for k in range(14))  # to 2026-02


def estimate_reopen(deals, lanes=LANES):
    from engine.harness.planning.estimate import EstimateOptions, estimate
    from engine.harness.planning.pooling import Hierarchy
    from engine.harness.tests.planning_support import make_snapshot

    snap = make_snapshot(MONTHS, [], lanes=lanes)
    h = Hierarchy.by_dimensions(lanes, drop_order=("source", "segment"))
    return estimate(snap, deals, None, h, T, K, EstimateOptions(kinds=("reopen",)))


def history(n_paid=200, n_events=4, every=5, delay=10):
    """Paid: `n_paid` deals lost over eight months, every `every`th reopening after `delay` days.
    Events: `n_events` lost, none reopening."""
    paid = np.datetime64("2025-04-01") + (np.arange(n_paid) % 200) * D
    events = np.datetime64("2025-04-01") + np.arange(n_events) * 20 * D
    lost_on = np.concatenate([paid, events])
    lane = [0] * n_paid + [1] * n_events
    deals = lost_deals(lost_on, lane=lane)
    return reopened(deals, {i: delay for i in range(0, n_paid, every)})


def test_the_estimate_is_each_lanes_interval_hazards_pooled_toward_the_parent():
    got = estimate_reopen(history()).get("reopen", LANES[0]).payload
    assert isinstance(got, ReopenRate)
    assert got.hazard[0] == pytest.approx(
        0.2, abs=0.02
    )  # a fifth reopen inside the first month
    assert max(got.hazard[1:]) < 0.01  # and nothing later
    assert (got.n_lost, got.n_reopened) == (200, 40)


def test_a_lane_with_few_losses_borrows_the_parents_rate_and_one_with_none_gets_it_outright():
    ev = estimate_reopen(history())
    thin = ev.get("reopen", LANES[1]).payload
    assert (
        0.1 < thin.hazard[0] < 0.25
    )  # 4 deals, none reopened, shrunk to the parent's fifth
    assert thin.n_lost == 4
    deals = lost_deals(["2025-07-15"] * 30)
    deals = reopened(deals, {i: 10 for i in range(0, 30, 3)})
    got = estimate_reopen(deals).get("reopen", LANES[1])
    assert got.payload.hazard[0] == pytest.approx(1 / 3, abs=0.05)
    assert got.payload.n_lost == 0


def test_no_lost_deals_in_the_window_is_an_unestimated_reopen_not_a_zero():
    from engine.harness.planning.assumptions import Unestimated

    deals = make_deals(
        created=np.array(["2025-12-01"], dtype="datetime64[D]"), lane=[0],
        win_t=np.array([9999.0]), loss_t=np.array([9999.0]), world_end=T, lanes=LANES,
    )  # fmt: skip
    got = estimate_reopen(deals).get("reopen", LANES[0]).payload
    assert isinstance(got, Unestimated)


# ---- the forecast ---------------------------------------------------------------------------------

HALF = ReopenRate(
    (0.5,) + (0.0,) * 11, 30, 100, 50
)  # half of all lost deals reopen, within a month


def reopening(extra_lost=0):
    """The forecast world with no new demand, in which every open Paid deal is lost within days (and
    can never win), a lost Paid deal reopens with half the chance, and a reopened deal wins within
    days. Returns (snapshot, deals, roster, evidence, options)."""
    from engine.harness.planning.assumptions import (
        Assumption,
        AssumptionSet,
        WinProbability,
    )
    from engine.harness.planning.forecast import ForecastOptions
    from engine.harness.tests.forecast_support import (
        AS_OF,
        cell,
        incidence,
        prov,
        win_probability,
        world,
    )
    from engine.harness.tests.forecast_support import (
        K as FK,
    )

    snap, deals, roster, ev = world()
    if extra_lost:
        n = len(deals.deal_ids)
        created = np.concatenate(
            [deals.created, np.array(["2025-12-05"], dtype="datetime64[D]")]
        )
        deals = make_deals(
            created=created, lane=[i % 2 for i in range(n)] + [0],
            win_t=np.full(n + 1, 9999.0), loss_t=np.append(np.full(n, 9999.0), 20.0),
            world_end="2025-12-31", late_t=np.full(n + 1, 5.0), lanes=("Paid", "Partner"),
            amount_cents=np.append(np.full(n, 1_000_000), 4_000_00),
        )  # fmt: skip
    cells = win_probability(0.0, 0.5)  # a Paid deal in the pipeline loses, at once
    quick = WinProbability(cells.cells, cell(None, None, incidence(2.0, 0.0, 400)))
    swap = {("win_probability", "Paid"): quick}
    made = tuple(
        dataclasses.replace(a, payload=swap[a.key]) if a.key in swap else a
        for a in ev.assumptions
    )
    made += (
        Assumption(
            "reopen", "Paid", HALF, str(AS_OF), None, "evidence", "test", FK, prov()
        ),
    )
    options = ForecastOptions(arrivals={"Paid": [0.0] * 6, "Partner": [0.0] * 6})
    return snap, deals, roster, AssumptionSet("evidence", made), options


def run_world(w, rng=None, horizon=6):
    from engine.harness.planning.forecast import forecast
    from engine.harness.tests.forecast_support import AS_OF

    snap, deals, roster, ev, options = w
    return forecast(snap, deals, roster, ev, AS_OF, horizon, options)


def test_deals_the_forecast_loses_reopen_and_the_reopened_win_at_the_recorded_amount():
    fc = run_world(reopening())
    paid = fc.lanes.index("Paid")
    # six open Paid deals at $10,000, all lost; half reopen (the mass is 6 x 0.5) and win
    assert fc.bookings_open[paid].sum() == pytest.approx(6 * 0.5 * 10_000, rel=1e-6)
    assert fc.wins_open[paid].sum() == pytest.approx(6 * 0.5, rel=1e-6)


def test_a_lane_without_a_reopen_rate_loses_for_good():
    fc = run_world(reopening())
    partner = fc.lanes.index("Partner")
    from engine.harness.tests.forecast_support import AS_OF

    w = reopening()
    base = run_world((*w[:3], w[3], w[4]))
    assert fc.bookings_open[partner].tolist() == pytest.approx(
        base.bookings_open[partner].tolist()
    )
    assert AS_OF  # the same forecast, with the reopen assumption dropped, gives the partner the same
    without = tuple(a for a in w[3].assumptions if a.kind != "reopen")
    from engine.harness.planning.assumptions import AssumptionSet

    plain = run_world((*w[:3], AssumptionSet("evidence", without), w[4]))
    assert plain.bookings_open[plain.lanes.index("Paid")].sum() == pytest.approx(
        0.0, abs=1e-6
    )
    assert fc.bookings_open[partner].tolist() == pytest.approx(
        plain.bookings_open[partner].tolist()
    )


def test_deals_lost_before_the_as_of_date_and_not_back_can_still_reopen_and_are_future_production():
    fc = run_world(reopening(extra_lost=1))
    paid = fc.lanes.index("Paid")
    # lost six days before T: F(6) = 1 - 0.5**0.2 have gone, (0.5 - F(6)) / (1 - F(6)) of the rest reopen
    f6 = 1 - 0.5**0.2
    chance = (0.5 - f6) / (1 - f6)
    assert np.nansum(fc.bookings_new[paid]) == pytest.approx(chance * 4_000, rel=1e-6)
    assert fc.bookings_open[paid].sum() == pytest.approx(6 * 0.5 * 10_000, rel=1e-6)


def test_the_booked_to_recorded_ratio_scales_a_lost_deals_recorded_amount_but_not_the_lane_size_that_stands_in():
    from engine.harness.tests.forecast_support import deal_size

    w = reopening(extra_lost=1)
    snap, deals, roster, ev, options = w
    ratio = dataclasses.replace(deal_size(10_000.0), booked_to_recorded=0.8, n_ratio=50)
    ev = with_assumptions(ev, **{"deal_size|Paid": ratio})
    f6 = 1 - 0.5**0.2
    chance = (0.5 - f6) / (1 - f6)
    paid = 0

    def lost_deal_bookings(recorded):
        d = deals
        if recorded is None:  # the amount was first recorded after the loss
            late = d.amount_effective.copy()
            late[-1] = np.datetime64("2026-06-01", "s")
            d = dataclasses.replace(d, amount_effective=late)
        else:
            cents = d.amount_cents.copy()
            cents[-1] = recorded * 100
            d = dataclasses.replace(d, amount_cents=cents)
        fc = run_world((snap, d, roster, ev, options))
        return np.nansum(fc.bookings_new[paid])

    assert lost_deal_bookings(None) == pytest.approx(chance * 10_000, rel=1e-6)
    assert lost_deal_bookings(10_000) == pytest.approx(chance * 8_000, rel=1e-6)


def test_reopening_runs_on_calendar_days_since_the_loss_whatever_the_selling_speed(
    monkeypatch,
):
    from engine.harness.planning import engine
    from engine.harness.tests.test_planning_forecast_engine import stretch

    snap, deals, roster, ev, options = reopening(extra_lost=1)
    ev = with_assumptions(ev, **{"load_stretch|*": stretch()})
    monkeypatch.setattr(
        engine, "stretch_factor", lambda *a, **k: 0.5
    )  # twice as slow as fitted
    first = []

    class Recording(engine.Reopenings):
        def entering(self, start, end):
            n, dollars = super().entering(start, end)
            first.append((start, end, n[1, 0]))
            return n, dollars

    monkeypatch.setattr(engine, "Reopenings", Recording)
    run_world((snap, deals, roster, ev, options), horizon=1)
    start, end, lost_book_entering = first[0]
    assert (start, end) == (
        0.0,
        31.0,
    )  # the first period's days, not its days at selling speed
    # lost six days before T: half of all losses reopen within 30 days, none after
    f6 = 1 - 0.5**0.2
    assert lost_book_entering == pytest.approx((0.5 - f6) / (1 - f6), rel=1e-6)


def test_reopened_deals_take_a_slot_and_both_flow_identities_still_hold():
    from engine.harness.planning.forecast import check_flow

    fc = run_world(reopening())
    paid = fc.lanes.index("Paid")
    assert fc.open_end[paid].max() > 0  # reopened deals stood in the stock
    flow = check_flow(fc)
    assert flow["open"] < 1e-9 and flow["queue"] < 1e-9 and flow["continuity"] < 1e-9
    assert flow["capacity"] <= 1e-9


def test_in_a_simulation_each_lost_deal_reopens_or_not_and_the_range_centers_on_the_expectation():
    from engine.harness.planning.forecast import check_flow
    from engine.harness.planning.simulate import simulate
    from engine.harness.tests.forecast_support import AS_OF

    snap, deals, roster, ev, options = reopening(extra_lost=1)
    dist = simulate(
        snap,
        deals,
        roster,
        [ev] * 400,
        AS_OF,
        6,
        np.random.default_rng(3),
        options,
        2025,
        True,
    )
    paid = dist.lanes.index("Paid")
    open_total = np.array([r.bookings_open[paid].sum() for r in dist.runs])
    assert set(np.unique(open_total % 10_000)) == {0.0}  # whole deals at $10,000 each
    assert open_total.mean() == pytest.approx(6 * 0.5 * 10_000, abs=4 * 12_250 / 20)
    new_total = np.array([np.nansum(r.bookings_new[paid]) for r in dist.runs])
    f6 = 1 - 0.5**0.2
    assert set(np.unique(new_total)) <= {0.0, 4_000.0}
    assert new_total.mean() == pytest.approx(
        (0.5 - f6) / (1 - f6) * 4_000, abs=4 * 2_000 / 20
    )
    for fc in dist.runs[:20]:
        flow = check_flow(fc)
        assert flow["open"] < 1e-9 and flow["queue"] < 1e-9 and flow["capacity"] <= 1e-9
