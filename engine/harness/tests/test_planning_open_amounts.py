"""Open deals carry the amount on record; wins close at a discount. The ratio is estimated and applied.

Measured on the generated companies: the amount booked on a win over the amount on record at a
landmark before it is about 0.94 (most wins close below list). The open pipeline valued each deal at
the amount on record, so it overstated what a win books by about 6% (an error opposite in sign to
the win-incidence shortfall, so it was hidden by it).
"""

import dataclasses

import numpy as np
import pytest

from engine.harness.planning.amounts import booked_to_recorded, ratio_draws
from engine.harness.planning.estimate import EstimateOptions, estimate
from engine.harness.planning.forecast import ForecastOptions, forecast
from engine.harness.planning.pooling import Hierarchy
from engine.harness.tests.forecast_support import (
    AS_OF,
    deal_size,
    with_assumptions,
    world,
)
from engine.harness.tests.planning_support import D, make_deals, make_snapshot

T = "2026-01-31"
K = "2026-01-31T23:00:00Z"
LANE = "segment=SMB;source=Paid"


def amount_history(deals, rows):
    """`deals` with its amount table replaced by (deal, cents, effective, recorded) rows."""
    rows = sorted(rows, key=lambda r: (r[0], r[2]))
    return dataclasses.replace(
        deals,
        amount_deal=np.array([r[0] for r in rows], dtype=np.int64),
        amount_cents=np.array([r[1] for r in rows], dtype=np.int64),
        amount_effective=np.array([r[2] for r in rows], dtype="datetime64[s]"),
        amount_recorded=np.array([r[3] for r in rows], dtype="datetime64[s]"),
    )


def one_win(*history, created="2025-09-01", days=131.0):
    """One deal created 2025-09-01 and won 2026-01-10, with the given amount history."""
    deals = make_deals(
        created=np.array([created], dtype="datetime64[D]"), lane=[0],
        win_t=np.array([days]), loss_t=np.array([9999.0]), world_end=T, lanes=(LANE,),
    )  # fmt: skip
    return amount_history(deals, [(0, *h) for h in history])


def test_the_ratio_is_booked_over_the_amount_on_record_at_the_landmark():
    deals = one_win(
        (10_000_00, "2025-09-01", "2025-09-01"),
        (9_000_00, "2025-12-15", "2025-12-15"),  # known at the 12-31 landmark
        (8_000_00, "2026-01-10", "2026-01-10"),  # the booked amount at the close
    )
    got = booked_to_recorded(deals, T, K, months=24)
    assert got[LANE].tolist() == [pytest.approx(8_000 / 9_000)]


def test_an_amount_recorded_after_the_landmark_is_not_the_amount_on_record_then():
    deals = one_win(
        (10_000_00, "2025-09-01", "2025-09-01"),
        (
            9_500_00,
            "2025-12-20",
            "2026-01-05",
        ),  # effective before the landmark, entered after it
        (8_000_00, "2026-01-10", "2026-01-10"),
    )
    got = booked_to_recorded(deals, T, K, months=24)
    assert got[LANE].tolist() == [pytest.approx(8_000 / 10_000)]


def test_a_win_that_was_never_open_at_a_landmark_has_no_ratio():
    deals = make_deals(
        created=np.array(["2026-01-05"], dtype="datetime64[D]"), lane=[0],
        win_t=np.array([10.0]), loss_t=np.array([9999.0]), world_end=T, lanes=(LANE,),
    )  # fmt: skip
    assert booked_to_recorded(deals, T, K, months=24) == {}


def test_a_win_closed_before_the_window_is_not_counted():
    deals = one_win(  # won 2025-09-30, five months before T
        (10_000_00, "2025-08-01", "2025-08-01"),
        (8_000_00, "2025-09-30", "2025-09-30"),
        created="2025-08-01",
        days=60.0,
    )
    assert booked_to_recorded(deals, T, K, months=1) == {}
    assert booked_to_recorded(deals, T, K, months=24)[LANE].tolist() == [
        pytest.approx(0.8)
    ]


def test_the_estimate_carries_the_ratio_pooled_to_the_parent_and_a_lane_without_wins_gets_the_parents():
    lanes = ("segment=SMB;source=Paid", "segment=SMB;source=Events")
    n = 60
    rng = np.random.default_rng(2)
    created = np.datetime64("2025-03-01") + rng.integers(0, 200, n) * D
    deals = make_deals(
        created=created, lane=np.zeros(n, dtype=int), win_t=np.full(n, 150.0), loss_t=np.full(n, 9999.0),
        world_end=T, lanes=lanes, amount_cents=np.full(n, 10_000_00),
    )  # fmt: skip
    # every win closes at 80% of the amount that was on record before it
    close = np.flatnonzero(deals.spell_outcome == 1)
    rows = [(i, 10_000_00, deals.created[i], deals.created[i]) for i in range(n)]
    rows += [
        (
            int(deals.spell_deal[r]),
            8_000_00,
            deals.spell_close_date[r],
            deals.spell_close_date[r],
        )
        for r in close
    ]
    deals = amount_history(deals, [(a, b, str(c), str(d)) for a, b, c, d in rows])
    snap = make_snapshot(
        tuple(f"{2025 + k // 12}-{k % 12 + 1:02d}" for k in range(14)), [], lanes=lanes
    )
    h = Hierarchy.by_dimensions(lanes, drop_order=("source", "segment"))
    opt = dataclasses.replace(EstimateOptions(), kinds=("deal_size",))
    ev = estimate(snap, deals, snap.roster, h, T, K, opt)
    own = ev.get("deal_size", lanes[0]).payload
    assert own.booked_to_recorded == pytest.approx(0.8, abs=1e-6) and own.n_ratio > 10
    empty = ev.get(
        "deal_size", lanes[1]
    ).payload  # no wins of its own: the parent's, never 1.0
    assert empty.booked_to_recorded == pytest.approx(0.8, abs=1e-6)


# ---- the forecast -------------------------------------------------------------------------------

HORIZON = 12
ZERO = ForecastOptions(arrivals={"Paid": [0.0] * HORIZON, "Partner": [0.0] * HORIZON})


def size_with(ratio, sd=0.0, n=40):
    base = deal_size()
    return dataclasses.replace(
        base, booked_to_recorded=ratio, booked_ratio_sd=sd, n_ratio=n
    )


def open_dollars(ratio, **kw):
    snap, deals, roster, ev = world()
    ev = with_assumptions(
        ev,
        **{
            "deal_size|Paid": size_with(ratio, **kw),
            "deal_size|Partner": size_with(ratio, **kw),
        },
    )
    fc = forecast(snap, deals, roster, ev, AS_OF, HORIZON, ZERO)
    return fc, float(fc.bookings_open.sum())


def test_open_deals_are_valued_at_the_recorded_amount_times_the_ratio():
    _, full = open_dollars(1.0)
    fc, cut = open_dollars(0.9)
    assert full > 0
    assert cut == pytest.approx(0.9 * full, rel=1e-9)
    assert not any(f.code == "amount_ratio_unmeasured" for f in fc.flags)


def test_an_unmeasured_ratio_is_flagged_and_leaves_the_recorded_amount_alone():
    snap, deals, roster, ev = world()
    fc = forecast(
        snap, deals, roster, ev, AS_OF, HORIZON, ZERO
    )  # hand-built sizes: nothing measured
    flags = [f for f in fc.flags if f.code == "amount_ratio_unmeasured"]
    assert flags and "recorded amount" in flags[0].message
    _, full = open_dollars(1.0)
    assert float(fc.bookings_open.sum()) == pytest.approx(full, rel=1e-9)


def test_a_deal_with_no_recorded_amount_keeps_the_lanes_expected_size_unscaled():
    snap, deals, roster, ev = world()
    ev = with_assumptions(
        ev, **{"deal_size|Paid": size_with(0.5), "deal_size|Partner": size_with(0.5)}
    )
    unknown = dataclasses.replace(
        deals,
        amount_recorded=np.full(
            len(deals.amount_recorded),
            np.datetime64("2099-01-01"),
            dtype="datetime64[s]",
        ),
    )  # recorded after K: no amount is known by K
    fc = forecast(snap, unknown, roster, ev, AS_OF, HORIZON, ZERO)
    wins = fc.wins_open.sum()
    assert wins > 0
    assert fc.bookings_open.sum() / wins == pytest.approx(
        10_000.0
    )  # the lane's size, not halved
    assert any(f.code == "open_deal_amount_unknown" for f in fc.flags)


def test_ratio_draws_have_the_mean_and_spread_and_stay_positive():
    rng = np.random.default_rng(3)
    x = ratio_draws(rng, np.full(20_000, 0.94), np.full(20_000, 0.06))
    assert x.mean() == pytest.approx(0.94, abs=0.005) and x.std() == pytest.approx(
        0.06, abs=0.005
    )
    assert x.min() > 0
    flat = ratio_draws(rng, np.full(5, 0.94), np.zeros(5))
    assert np.all(flat == 0.94)


@pytest.mark.parametrize("mean,sd", [(0.60, 0.30), (0.94, 0.10)])
def test_ratio_draws_keep_the_stated_mean_with_no_clip(mean, sd):
    rng = np.random.default_rng(11)
    x = ratio_draws(rng, np.full(200_000, mean), np.full(200_000, sd))
    assert x.mean() == pytest.approx(mean, rel=0.005)
    assert x.min() > 0


def test_in_a_simulation_each_win_draws_its_own_ratio():
    from engine.harness.planning.engine import run
    from engine.harness.planning.forecast import _known_at
    from engine.harness.planning.inputs import prepare
    from engine.harness.planning.projection import make_periods

    snap, deals, roster, ev = world()
    on_grid = {}
    for sd in (0.0, 0.2):
        ev2 = with_assumptions(
            ev,
            **{
                "deal_size|Paid": size_with(0.9, sd),
                "deal_size|Partner": size_with(0.9, sd),
            },
        )
        prep = prepare(
            snap,
            deals,
            roster,
            AS_OF,
            _known_at(ev2, AS_OF, ZERO),
            make_periods(AS_OF, HORIZON),
            ZERO,
        )
        totals = np.array(
            [
                run(prep, ev2, np.random.default_rng(s)).bookings_open.sum()
                for s in range(40)
            ]
        )
        on_grid[sd] = np.allclose(
            totals / 9_000.0, np.round(totals / 9_000.0)
        )  # whole deals at 0.9 of 10,000
    assert on_grid[0.0] and not on_grid[0.2]
