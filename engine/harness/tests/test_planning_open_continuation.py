"""Where a cell's own evidence ends, the open pipeline continues along the same cell one level up.

Measured on the generated companies: within the days a cell's curve is supported the open pipeline's
expected wins match what the deals won; beyond them it had under-forecast by a factor of two or more,
because the continuation was the lane's creation curve (stage-blind) and then a constant hazard whose
win share came from the root's last quarter. A Negotiation deal and a Discovery deal of the same age
were given the same hazards. Here the continuation is the pooled curve of the same (stage, age) cell
at the parent and above, which has more at risk and so reaches further.
"""

import dataclasses

import numpy as np
import pytest

from engine.harness.planning.assumptions import WinProbability
from engine.harness.planning.estimate import EstimateOptions, estimate
from engine.harness.planning.incidence import IncidenceOptions
from engine.harness.planning.pipeline import OpenBook, open_book, pipeline_curves
from engine.harness.planning.pooling import Hierarchy
from engine.harness.tests.forecast_support import cell, incidence
from engine.harness.tests.planning_support import D, make_deals, make_snapshot

LANE = ("A",)


def one_deal(age=30):
    return OpenBook(
        np.array([0]),
        ("Late",),
        np.array([age]),
        ("0-90d",),
        np.array([1000.0]),
        ("x",),
    )


def payload(own, ancestors=(), creation=None):
    """One lane whose every cell is `own`, with `ancestors` above it; the creation curve is stage-blind."""
    creation = creation if creation is not None else incidence(0.01, 0.02, 100)
    cells = tuple(
        dataclasses.replace(cell(s, a, own), ancestors=tuple(ancestors))
        for s in ("Early", "Late")
        for a in ("0-90d", "91-180d", "181d+")
    )
    return WinProbability(cells, cell(None, None, creation))


def exponential(rate_win, rate_loss, days):
    total = rate_win + rate_loss
    done = 1 - np.exp(-total * np.asarray(days, dtype=float))
    return rate_win / total * done, rate_loss / total * done


def test_past_its_own_support_a_cell_continues_along_the_same_cell_above_it():
    own = incidence(
        0.005, 0.005, 10
    )  # the thin lane's cell: evidence for ten days only
    above = incidence(
        0.02, 0.005, 200
    )  # the same cell pooled up: wins dominate, evidence to day 200
    curves, source = pipeline_curves(one_deal(), {"A": payload(own, [above])}, LANE)
    win, loss = curves.at([0], [100.0])
    w10, l10 = exponential(0.005, 0.005, 10)
    surv10 = 1 - w10 - l10
    w90, l90 = exponential(
        0.02, 0.005, 90
    )  # memoryless: ninety days of the cell above's hazards
    assert win[0] == pytest.approx(w10 + surv10 * w90, abs=1e-9)
    assert loss[0] == pytest.approx(l10 + surv10 * l90, abs=1e-9)
    assert source.tolist() == ["cell"]


def test_the_curve_is_supported_as_far_as_the_cell_above_is_not_only_as_far_as_the_cell_itself():
    own = incidence(0.005, 0.005, 10)
    above = incidence(0.02, 0.005, 200)
    curves, _ = pipeline_curves(one_deal(), {"A": payload(own, [above])}, LANE)
    assert (
        curves.support[0] == 200
    )  # the engine reports unidentified mass only past this
    assert curves.survival_end[0] == pytest.approx(
        1 - sum(curves.at([0], [200.0]))[0], abs=1e-9
    )


def test_each_ancestor_continues_where_the_one_below_it_stops():
    own = incidence(0.005, 0.005, 10)
    near = incidence(0.02, 0.005, 60)
    far = incidence(
        0.002, 0.020, 200
    )  # the root's cell: slow, loss-heavy, reaches furthest
    curves, _ = pipeline_curves(one_deal(), {"A": payload(own, [near, far])}, LANE)
    win, _ = curves.at([0], [150.0])
    w10, l10 = exponential(0.005, 0.005, 10)
    w50, l50 = exponential(0.02, 0.005, 50)  # days 11 to 60 follow the near ancestor
    w90, _ = exponential(0.002, 0.02, 90)  # days 61 to 150 follow the far one
    s10 = 1 - w10 - l10
    s60 = s10 * (1 - w50 - l50)
    assert win[0] == pytest.approx(w10 + s10 * w50 + s60 * w90, abs=1e-9)


def test_beyond_every_ancestor_the_constant_tail_comes_from_the_longest_cell_curve_not_the_root():
    own = incidence(0.005, 0.005, 10)
    above = incidence(0.02, 0.005, 200)  # 80% of what resolves is a win
    stage_blind = incidence(0.001, 0.05, 100)  # the creation curve: almost all losses
    curves, _ = pipeline_curves(
        one_deal(), {"A": payload(own, [above], stage_blind)}, LANE
    )
    w200, l200 = curves.at([0], [200.0])
    w400, l400 = curves.at([0], [400.0])
    left = 1 - w200[0] - l200[0]
    resolved = left * (1 - np.exp(-0.025 * 200))
    assert w400[0] - w200[0] == pytest.approx(0.8 * resolved, rel=1e-6)
    assert l400[0] - l200[0] == pytest.approx(0.2 * resolved, rel=1e-6)


def test_a_cell_nothing_reaches_past_behaves_as_before():
    own = incidence(0.005, 0.005, 10)
    before, _ = pipeline_curves(one_deal(), {"A": payload(own)}, LANE)
    shorter = incidence(
        0.02, 0.005, 5
    )  # an ancestor that stops before the cell does adds nothing
    after, _ = pipeline_curves(one_deal(), {"A": payload(own, [shorter])}, LANE)
    for day in (5.0, 10.0, 50.0, 400.0):
        assert after.at([0], [day])[0][0] == pytest.approx(before.at([0], [day])[0][0])
    assert after.support[0] == before.support[0] == 10


# ---- the estimator, on a simulated population with known hazards -----------------------------------

AS_OF = "2026-01-31"
K = "2026-01-31T00:00:00Z"
THIN, THICK = "segment=S;source=Thin", "segment=S;source=Thick"
WIN_SHAPE, WIN_SCALE = 3, 30.0  # Erlang(3): wins take about ninety days
LATE_AFTER = 40.0


def erlang_cdf(x):
    """P(win time <= x) for an Erlang(3, 30 days) win time (closed form)."""
    z = np.asarray(x, dtype=float) / WIN_SCALE
    return 1 - np.exp(-z) * (1 + z + z * z / 2)


def population(n_thin=500, n_thick=3000, seed=11):
    """Two lanes with identical hazards. Losses happen only before the Late stage: a deal that has
    reached Late can only win (slowly), the structure stage-blind continuations get wrong."""
    rng = np.random.default_rng(seed)
    n = n_thin + n_thick
    win = rng.gamma(WIN_SHAPE, WIN_SCALE, n)
    late = np.full(n, LATE_AFTER)
    loss = rng.exponential(25.0, n)
    loss = np.where(loss < late, loss, 1e9)  # a loss is possible only before Late
    created = np.datetime64("2024-01-15") + rng.integers(0, 740, n) * D
    lane = np.concatenate([np.zeros(n_thin, int), np.ones(n_thick, int)])
    deals = make_deals(
        created=created, lane=lane, win_t=win, loss_t=loss, late_t=late,
        world_end=AS_OF, lanes=(THIN, THICK),
    )  # fmt: skip
    return deals


def test_the_thin_lanes_late_stage_deals_win_as_often_as_they_truly_do():
    deals = population()
    snap = make_snapshot(
        tuple(f"{2024 + k // 12}-{k % 12 + 1:02d}" for k in range(26)),
        [],
        lanes=(THIN, THICK),
    )
    h = Hierarchy.by_dimensions(snap.lanes, drop_order=("source", "segment"))
    options = EstimateOptions(
        kinds=("win_probability",),
        incidence=IncidenceOptions(min_at_risk=30, lag_quantile=None),
    )
    ev = estimate(snap, deals, snap.roster, h, AS_OF, K, options)
    win_by_lane = {lane: ev.get("win_probability", lane).payload for lane in snap.lanes}
    book = open_book(deals, AS_OF, K, snap.lanes, options.incidence)
    horizon = 300.0
    pick = [
        i for i in range(len(book))
        if book.lane[i] == 0 and book.stage[i] == "Late"
    ]  # fmt: skip
    assert len(pick) >= 10
    curves, source = pipeline_curves(book, win_by_lane, snap.lanes)
    win, _ = curves.at(np.array(pick), np.full(len(pick), horizon))
    age = book.age_days[pick].astype(float)
    truth = (erlang_cdf(age + horizon) - erlang_cdf(age)) / (1 - erlang_cdf(age))
    assert set(source[pick]) == {"cell"}
    # a Late deal cannot lose, so what it does is win; the continuation must say so
    assert win.mean() == pytest.approx(truth.mean(), abs=0.06)
