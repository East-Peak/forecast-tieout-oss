"""The open pipeline: which deals are open at (T, K), what cell each sits in, and the curve it follows."""

from datetime import date

import numpy as np
import pytest

from engine.harness.planning.assumptions import (
    CumulativeIncidence,
    WinCell,
    WinProbability,
)
from engine.harness.planning.incidence import IncidenceOptions
from engine.harness.planning.pipeline import creation_curves, open_book, pipeline_curves
from engine.harness.tests.planning_support import make_deals

T = date(2026, 3, 31)
K = "2026-03-31T23:00:00Z"
LANES = ("A", "B")


def incidence(rate_win, rate_loss, support, horizon=365):
    """Competing exponential risks over days 0..support."""
    t = np.arange(support + 1)
    total = rate_win + rate_loss
    done = 1 - np.exp(-total * t)
    win, loss = rate_win / total * done, rate_loss / total * done
    return CumulativeIncidence(
        tuple(win), tuple(loss), tuple(1 - win - loss), support, horizon
    )


def cell(stage, age, inc):
    return WinCell(stage, age, float(inc.win[-1]), None, 365, None, 0, 0, 0, 10, 10.0,
                   incidence=inc, support_end=inc.support_end)  # fmt: skip


def world():
    created = np.array(
        ["2026-03-01", "2026-02-01", "2025-10-01", "2026-03-20", "2026-01-01"],
        dtype="datetime64[D]",
    )
    far = np.full(5, 9999.0)
    win_t = np.array(
        [far[0], 20.0, far[2], far[3], 10.0]
    )  # deal 1 wins on 2026-02-21; deal 4 on 01-11
    loss_t = np.array([far[0], far[1], far[2], far[3], far[4]])
    return make_deals(created=created, lane=[0, 1, 0, 1, 0], win_t=win_t, loss_t=loss_t,
                      world_end="2026-03-31", late_t=np.array([5.0] * 5), lanes=LANES,
                      amount_cents=[500_000, 700_000, 900_000, 1_100_000, 1_300_000])  # fmt: skip


def test_the_book_holds_the_deals_open_at_t_with_lane_stage_age_group_and_amount():
    book = open_book(world(), T, K, LANES, IncidenceOptions())
    assert book.deal_id == ("d0", "d2", "d3")  # d1 and d4 closed won
    assert book.lane.tolist() == [0, 0, 1]
    assert book.stage == (
        "Late",
        "Late",
        "Late",
    )  # every deal moved Early -> Late five days after creation
    assert book.age_days.tolist() == [30, 181, 11]
    assert book.age_group == ("0-90d", "181d+", "0-90d")
    assert book.amount.tolist() == [5000.0, 9000.0, 11000.0]


def test_a_closing_not_yet_recorded_by_k_leaves_the_deal_open():
    created = np.array(["2026-03-01", "2026-03-10"], dtype="datetime64[D]")
    deals = make_deals(created=created, lane=[0, 0], win_t=np.array([5.0, 15.0]), loss_t=np.array([999.0, 999.0]),
                       world_end="2026-04-20", close_lag=10, lanes=LANES)  # fmt: skip
    # deal 0 closed 03-06, recorded 03-16: known. deal 1 closed 03-25, recorded 04-04: after K, so still open at K
    book = open_book(deals, T, K, LANES, IncidenceOptions())
    assert book.deal_id == ("d1",)


def test_a_deal_in_a_lane_the_snapshot_lacks_is_dropped_and_counted():
    book = open_book(
        world(), T, K, ("A",), IncidenceOptions()
    )  # lane B is unknown to the snapshot
    assert book.deal_id == ("d0", "d2") and book.dropped_lane == 1


def probs():
    return {
        "A": WinProbability(
            cells=(cell("Late", "0-90d", incidence(0.01, 0.02, 120)),),
            creation=cell(None, None, incidence(0.004, 0.006, 300)),
        ),
        "B": None,  # win probability unestimated for lane B
    }


def test_a_deal_follows_its_cells_curve_and_flat_beyond_the_support():
    book = open_book(world(), T, K, LANES, IncidenceOptions())
    curves, source = pipeline_curves(book, probs(), LANES)
    assert source.tolist() == [
        "cell",
        "creation",
        "none",
    ]  # d2's 181d+ cell is absent; lane B has none
    inc = incidence(0.01, 0.02, 120)
    win, _loss = curves.at(np.array([0]), np.array([10.5]))
    assert win[0] == pytest.approx(
        (inc.win[10] + inc.win[11]) / 2
    )  # linear between days
    # past the support (and past the parent's) the root's constant tail hazard resolves the rest
    far_win, far_loss = curves.at(np.array([0]), np.array([900.0]))
    assert far_win[0] > inc.win[120] and far_loss[0] > inc.loss[120]
    assert (
        far_win[0] + far_loss[0] > 0.99
    )  # a 3% daily hazard has resolved nearly all by day 900
    assert far_win[0] / (far_win[0] + far_loss[0]) == pytest.approx(1 / 3, abs=0.01)
    assert curves.survival_end[0] == pytest.approx(inc.survival[120])
    assert curves.support[0] == 120


def test_the_creation_curve_conditioned_on_age_is_the_fallback_and_is_the_same_for_memoryless_risks():
    book = open_book(world(), T, K, LANES, IncidenceOptions())
    curves, _ = pipeline_curves(book, probs(), LANES)
    fresh = incidence(0.004, 0.006, 300)
    win, _ = curves.at(np.array([1]), np.array([50.0]))  # d2 is 181 days old
    assert win[0] == pytest.approx(fresh.win[50], rel=1e-6)
    assert curves.support[1] == 300 - 181  # the evidence reaches that far past its age


def test_a_deal_older_than_the_creation_support_follows_only_the_roots_constant_tail():
    old = {
        "A": WinProbability(
            cells=(), creation=cell(None, None, incidence(0.004, 0.006, 100))
        ),
        "B": None,
    }
    book = open_book(world(), T, K, LANES, IncidenceOptions())
    _curves, source = pipeline_curves(book, old, LANES)
    assert source.tolist()[1] == "creation"  # 181 days old, support ends at day 100
    curves, _ = pipeline_curves(book, old, LANES)
    win, loss = curves.at(np.array([1]), np.array([30.0]))
    h = 0.01  # the root's own constant hazard (4 + 6 per thousand a day)
    assert win[0] + loss[0] == pytest.approx(1 - np.exp(-h * 30), rel=0.01)
    assert win[0] / (win[0] + loss[0]) == pytest.approx(0.4, abs=0.01)


def test_creation_curves_are_one_per_lane_and_none_where_a_lane_has_no_estimate():
    curves = creation_curves(probs(), LANES)
    assert curves.support.tolist() == [300, -1]
    win, _ = curves.at(np.array([0, 1]), np.array([30.0, 30.0]))
    assert win[0] > 0 and win[1] == 0.0
