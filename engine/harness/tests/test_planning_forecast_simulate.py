"""The range: parameter uncertainty (replicate assumption sets) plus outcome chance in whole counts."""

import numpy as np
import pytest

from engine.harness.planning.assumptions import DealSize, LargeDeals
from engine.harness.planning.engine import _draw_dollars
from engine.harness.planning.forecast import (
    ForecastOptions,
    check_flow,
    fiscal_year_bookings,
    forecast,
)
from engine.harness.planning.simulate import simulate
from engine.harness.tests.forecast_support import (
    AS_OF,
    win_probability,
    with_assumptions,
    world,
)

HORIZON = 6
OPTS = ForecastOptions(mql_schedule={"Paid": [300.0] * HORIZON})


def sim(draws, seed=1, keep=False, options=OPTS, w=None, fy=2025):
    snap, deals, roster, _ = w or world()
    return simulate(
        snap,
        deals,
        roster,
        draws,
        AS_OF,
        HORIZON,
        np.random.default_rng(seed),
        options,
        fy,
        keep,
    )


def test_the_range_is_ordered_and_brackets_the_expectation_of_the_same_assumptions():
    w = world()
    expected = forecast(*w, AS_OF, HORIZON, OPTS)
    target = fiscal_year_bookings(expected, 2025).total
    dist = sim([w[3]] * 150, keep=True)
    q = dist.quantiles
    assert q[0.1] <= q[0.5] <= q[0.9] and q[0.1] < dist.mean < q[0.9]
    assert dist.fy_bookings.shape == (150,)
    assert q[0.1] < target < q[0.9]
    assert dist.mean == pytest.approx(
        target, rel=0.08
    )  # the expectation is what the chance averages to
    assert len(dist.runs) == 150


def test_the_same_rng_gives_the_same_range_and_another_gives_another():
    w = world()
    a, b = sim([w[3]] * 20, seed=5), sim([w[3]] * 20, seed=5)
    assert (
        a.fy_bookings.tobytes() == b.fy_bookings.tobytes()
        and a.quantiles == b.quantiles
    )
    assert sim([w[3]] * 20, seed=6).fy_bookings.tobytes() != a.fy_bookings.tobytes()


def test_every_simulated_future_is_whole_deals_and_respects_capacity_and_both_identities():
    w = world()
    dist = sim([w[3]] * 30, keep=True)
    for fc in dist.runs:
        for name in (
            "arrivals",
            "admissions",
            "queue_end",
            "wins",
            "losses",
            "open_end",
            "exits",
        ):
            arr = getattr(fc, name)
            assert np.allclose(
                arr[np.isfinite(arr)], np.round(arr[np.isfinite(arr)])
            ), name
        report = check_flow(fc)
        assert (
            report["open"] < 1e-9
            and report["queue"] < 1e-9
            and report["capacity"] < 1e-9
        )
        assert (
            fc.open_end.sum(axis=0) <= fc.capacity[0] + 1e-9
        ).all()  # a team that starts full stays within its room


def test_parameter_uncertainty_widens_the_range():
    w = world()
    slow, fast = win_probability(0.004, 0.02), win_probability(0.02, 0.02)
    same = [w[3]] * 120
    varied = [
        with_assumptions(
            w[3],
            **{
                "win_probability|Paid": slow if i % 2 else fast,
                "win_probability|Partner": slow if i % 2 else fast,
            },
        )
        for i in range(120)
    ]
    spread = lambda d: d.quantiles[0.9] - d.quantiles[0.1]
    assert spread(sim(varied)) > 1.25 * spread(sim(same))


def test_the_manifest_names_the_simulation():
    w = world()
    dist = sim([w[3]] * 8, seed=3)
    m = dist.manifest
    assert (m.kind, m.n_draws, m.horizon_months, m.as_of) == (
        "simulation",
        8,
        HORIZON,
        "2025-12-31",
    )
    again = sim([w[3]] * 8, seed=3).manifest
    assert m == again
    assert sim([w[3]] * 9, seed=3).manifest.run_id != m.run_id
    other = sim(
        [
            with_assumptions(
                w[3], **{"win_probability|Paid": win_probability(0.02, 0.01)}
            )
        ]
        * 8,
        seed=3,
    ).manifest
    assert other.assumption_fingerprint != m.assumption_fingerprint


def test_sampled_deal_sizes_include_the_large_component_and_average_to_the_expected_dollars():
    size = DealSize(
        10_000 * 0.9 + 100_000 * 0.1,
        10_000.0,
        3_000.0,
        100.0,
        0.1,
        100_000.0,
        LargeDeals(None, 1, 1.0),
        50,
    )
    rng = np.random.default_rng(0)
    one = np.array([_draw_dollars(1, size, rng) for _ in range(6000)])
    assert one.mean() == pytest.approx(size.expected_dollars, rel=0.05)
    assert (one == 100_000.0).mean() == pytest.approx(
        0.1, abs=0.02
    )  # the large component is drawn, not folded in
    assert one[one != 100_000.0].std() == pytest.approx(3_000.0, rel=0.1)
    assert _draw_dollars(0, size, rng) == 0.0


def test_a_lane_with_no_fallback_stays_unavailable_and_is_reported():
    from engine.harness.planning.assumptions import Unestimated

    w = world()
    gone = Unestimated("unavailable", "no wins")
    ev = with_assumptions(w[3], **{"deal_size|Paid": gone, "deal_size|Partner": gone})
    dist = sim([ev] * 6, keep=True)
    assert "Paid" in dist.unavailable and np.isnan(dist.runs[0].arrivals[0]).all()
    assert any(f.code == "future_unavailable" for f in dist.flags)
    assert not dist.complete


def test_flags_and_fills_are_collected_over_every_replicate_not_the_last():
    from engine.harness.planning.assumptions import Unestimated

    w = world()
    odd = with_assumptions(
        w[3], **{"deal_size|Paid": Unestimated("unavailable", "no wins")}
    )
    dist = sim([odd, w[3], w[3], w[3]], keep=True)
    assert any(f.code == "fallback_input" and f.scope == "Paid" for f in dist.flags)
    assert any(x.kind == "deal_size" for x in dist.fills)
    assert dist.fy_supported.shape == dist.fy_bookings.shape
    assert dist.fy_supported[0] < dist.fy_bookings[0]  # replicate 0 leans on the fill
