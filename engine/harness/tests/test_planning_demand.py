"""Demand has a trend: damped growth times seasonality, chosen against the trailing level, with a shared shock."""

import dataclasses
from datetime import date

import numpy as np
import pytest

from engine.harness.contract.snapshot import Measure
from engine.harness.planning import priors
from engine.harness.planning.assumptions import (
    Assumption,
    AssumptionSet,
    OffersPerMql,
    Unestimated,
)
from engine.harness.planning.demand import demand_path, draw_shocks, fit_demand
from engine.harness.planning.estimate import EstimateOptions, _blocks, estimate
from engine.harness.planning.forecast import ForecastOptions, forecast
from engine.harness.planning.simulate import simulate
from engine.harness.tests.forecast_support import K, evidence, prov
from engine.harness.tests.planning_support import make_deals, make_snapshot, person_rows

SEASON = np.array([0.8, 0.85, 0.95, 1.0, 1.05, 1.1, 1.1, 1.05, 1.0, 1.0, 0.95, 1.15])
SEASON = SEASON / SEASON.mean()
G = float(np.log(1.25))  # 25% a year


def labels(n, start=2022):
    return [f"{start + k // 12}-{k % 12 + 1:02d}" for k in range(n)]


def truth(n, base, growth, season=SEASON, start=2022):
    """Expected monthly volume for months 0..n-1 of a log-linear trend times seasonality."""
    t = np.arange(n)
    return base * np.exp(growth * t / 12) * season[(t + (start * 12)) % 12]


def history(seed, n=48, base=200.0, growth=G, season=SEASON, shock_sd=0.0):
    """Poisson volumes for n months (with one shock per calendar year), and the expected volumes 12 beyond."""
    rng = np.random.default_rng(seed)
    mean = truth(n + 12, base, growth, season)
    year = np.arange(n + 12) // 12
    shock = (
        rng.normal(-(shock_sd**2) / 2, shock_sd, year.max() + 1)[year]
        if shock_sd
        else 0.0
    )
    return rng.poisson(mean * np.exp(shock)), mean


def fit_one(y, lane_team=(0,), **kw):
    y = np.atleast_2d(y).astype(float)
    n = y.shape[1]
    lab = labels(n)
    out = fit_demand(
        y, np.ones(y.shape, dtype=bool), lab, lane_team, list(range(n)), lab[-1], **kw
    )
    return out, lab


def test_a_lane_growing_a_quarter_a_year_is_forecast_near_its_next_year_where_the_trailing_level_is_low():
    y, mean = history(1)
    (fit,), _ = fit_one(y[:48])
    expected = mean[48:60].sum()
    got = demand_path(fit, labels(60)[48:]).sum()
    trailing = 12 * y[36:48].mean()  # what a trailing level forecasts
    assert trailing < 0.85 * expected  # the old forecast: about 20% low
    assert fit.model == "trend"
    assert got == pytest.approx(expected, rel=0.06)


def test_a_flat_seasonal_lane_keeps_the_trailing_level():
    chosen = []
    for seed in range(1, 21):
        y, _ = history(seed, growth=0.0)
        (fit,), _ = fit_one(y[:48])
        chosen.append(fit.model)
    assert (
        chosen.count("level") >= 17
    )  # a plain comparison flips a flat lane about one time in ten


def test_the_choice_and_both_errors_are_recorded_with_the_number_of_origins():
    y, _ = history(2)
    (fit,), _ = fit_one(y[:48])
    assert fit.choice_source == "lane"
    assert fit.n_origins >= priors.DEMAND_MIN_ORIGINS
    assert fit.err_trend < fit.err_level


def test_a_history_too_short_to_check_the_models_follows_the_pooled_trend_not_the_trailing_level():
    y, mean = history(4, n=33)  # 4 origins: under the 6 the check needs
    (fit,), _ = fit_one(y[:33])
    assert fit.n_origins == 0 and fit.choice_source == "default"
    assert fit.model == "trend" and fit.source == "all lanes"
    expected = mean[33:45].sum()
    got = demand_path(fit, labels(45)[33:]).sum()
    assert got == pytest.approx(expected, rel=0.1)


def test_a_thin_lane_takes_the_pooled_trend_of_its_team_and_keeps_its_own_level():
    rng = np.random.default_rng(3)
    big = [history(10 + k, base=300.0)[0][:48] for k in range(2)]
    thin = rng.poisson(truth(48, 1.5, G))  # about 90 events in four years
    assert thin.sum() < priors.DEMAND_MIN_LANE_EVENTS
    (a, _, c), _ = fit_one(np.vstack([*big, thin]), lane_team=(0, 0, 0))
    assert (a.source, c.source) == ("lane", "team")
    assert c.model == "trend" and c.growth == pytest.approx(G, abs=0.06)
    assert c.seasonal == pytest.approx(a.seasonal, abs=0.12)
    assert c.level < 0.02 * a.level  # its own level, not the team's
    # a thin lane alone in its team falls to all lanes
    (_, _, d), _ = fit_one(np.vstack([*big, thin]), lane_team=(0, 0, 1))
    assert d.source == "all lanes"


def test_under_three_years_the_shock_scale_is_the_stated_prior_and_longer_history_estimates_it():
    short, _ = history(4, n=30)
    (fit,), _ = fit_one(short[:30])
    assert fit.shock_sigma == priors.DEMAND_SHOCK_SIGMA_PRIOR
    sigmas = []
    for seed in range(1, 21):
        y, _ = history(seed, n=96, shock_sd=0.05)
        (f,), _ = fit_one(y[:96])
        sigmas.append(f.shock_sigma)
    # the history's own scatter (0.05), pulled toward the prior (0.10) by two pseudo-years of eight
    assert priors.DEMAND_SHOCK_SIGMA_PRIOR > float(np.mean(sigmas)) > 0.05


def test_after_the_first_year_the_fitted_growth_is_damped():
    y, _ = history(5)
    (fit,), _ = fit_one(y[:48])
    path = demand_path(fit, labels(84)[48:])
    months = [(48 + k) % 12 for k in range(len(path))]
    log = np.log(path / np.array(fit.seasonal)[months])
    assert (log[11] - log[0]) / 11 * 12 == pytest.approx(fit.growth, rel=0.02)
    assert (log[23] - log[12]) / 11 * 12 == pytest.approx(
        fit.growth * priors.DEMAND_DAMPING, rel=0.02
    )


# ---- the range: calibration against a known generator ---------------------------------------------


def replicate_volumes(y, n_rep, rng):
    """Next-year volume of block-bootstrap refits, each with the shared shock and Poisson noise."""
    n = y.shape[0]
    lab, base, nxt = labels(n), list(range(n)), labels(n + 12)[n:]
    tot = np.empty(n_rep)
    for r in range(n_rep):
        draw = _blocks(base, rng, 3)
        (fit,) = fit_demand(
            y[None, :].astype(float), np.ones((1, n), bool), lab, (0,), base, lab[-1], draw, rng
        )  # fmt: skip
        shock = draw_shocks(fit.shock_sigma, [2026], rng)[2026]
        tot[r] = rng.poisson(demand_path(fit, nxt) * shock).sum()
    return tot


def test_the_range_of_next_year_volume_covers_the_truth_between_70_and_90_percent_of_the_time():
    sd, rng, hit = 0.08, np.random.default_rng(7), 0
    for k in range(200):
        y, mean = history(1000 + k, n=48, shock_sd=sd)
        own = np.random.default_rng(
            5000 + k
        )  # the true next year: its own shock and noise
        outcome = own.poisson(mean[48:60] * np.exp(own.normal(-(sd**2) / 2, sd))).sum()
        lo, hi = np.quantile(replicate_volumes(y[:48], 60, rng), [0.1, 0.9])
        hit += lo <= outcome <= hi
    print(f"10th-90th coverage of next-year volume: {hit / 200:.3f}")
    assert 0.70 <= hit / 200 <= 0.90


# ---- in the forecast ------------------------------------------------------------------------------

LANES = ("Paid", "Social")
AS_OF = date(2025, 12, 31)
BASES = (200.0, 120.0)


def grown_world(n=48, seed=1):
    """Two MQL lanes of one AE team: `n` months ending 2025-12, volumes growing 25% a year."""
    first = 2026 - n // 12
    rng = np.random.default_rng(seed)
    mqls = np.vstack([rng.poisson(truth(n, b, G, start=first)) for b in BASES])
    masked = Measure(
        ("team", "month"), np.zeros((1, n), np.int64), np.ones((1, n), bool)
    )
    snap = make_snapshot(
        labels(n, first), person_rows("ae1", "AE", "AE-X", "2020-01-01"), lanes=LANES,
        mqls=Measure(("lane", "month"), mqls),
        arrivals=Measure(("lane", "month"), (mqls * 0.6).astype(np.int64)),
        heads=masked, ramped_heads=masked,
    )  # fmt: skip
    snap = dataclasses.replace(
        snap,
        exit_reasons=("rejected_fit", "expired_no_capacity"),
        exits=Measure(("lane", "month", "reason"), np.zeros((2, n, 2), np.int64)),
    )
    deals = make_deals(created=np.array(["2025-12-01"], dtype="datetime64[D]"), lane=[0],
                       win_t=np.array([9999.0]), loss_t=np.array([9999.0]),
                       world_end="2025-12-31", lanes=LANES)  # fmt: skip
    return snap, deals, snap.roster


def two_mql_lanes():
    """The hand-built evidence with Partner turned into a second MQL lane called Social."""
    base = evidence()
    keep = [
        dataclasses.replace(a, lane="Social") if a.lane == "Partner" else a
        for a in base.assumptions
        if a.key != ("run_rate", "Partner")
    ]
    mpq = Assumption("offers_per_mql", "Social", OffersPerMql(0.6), str(AS_OF), None, "evidence", "t", K, prov())  # fmt: skip
    return AssumptionSet("evidence", (*keep, mpq))


def with_trend(snap, deals, roster, ev):
    est = estimate(
        snap, deals, roster, None, AS_OF, K,
        EstimateOptions(kinds=("demand_trend",), lane_roles={"Paid": "mql", "Social": "mql"}),
    )  # fmt: skip
    assert est.kinds() == ("demand_trend",)
    return AssumptionSet("evidence", (*ev.assumptions, *est.assumptions))


def arrivals_by_lane(fc):
    return np.nansum(fc.arrivals, axis=1)


def test_the_forecast_follows_the_trend_where_the_trailing_level_runs_low():
    snap, deals, roster = grown_world()
    ev = two_mql_lanes()
    old = forecast(snap, deals, roster, ev, AS_OF, 12)
    new = forecast(snap, deals, roster, with_trend(snap, deals, roster, ev), AS_OF, 12)
    expected = np.array([truth(60, b, G, start=2022)[48:60].sum() for b in BASES]) * 0.6
    assert (
        arrivals_by_lane(old) < 0.88 * expected
    ).all()  # the trailing level: about 20% low
    assert arrivals_by_lane(new) == pytest.approx(expected, rel=0.07)
    assert {f.scope for f in new.flags if f.code == "demand_model"} == set(LANES)
    assert not [f for f in new.flags if f.code == "mql_schedule_default"]


def test_an_explicit_schedule_still_overrides_the_trend():
    snap, deals, roster = grown_world()
    ev = with_trend(snap, deals, roster, two_mql_lanes())
    given = ForecastOptions(
        mql_schedule={"Paid": [1000.0] * 12, "Social": [500.0] * 12}
    )
    fc = forecast(snap, deals, roster, ev, AS_OF, 12, given)
    assert arrivals_by_lane(fc) == pytest.approx([12 * 1000 * 0.6, 12 * 500 * 0.6])
    assert not [f for f in fc.flags if f.code == "demand_model"]


def simulated_demand(sigma):
    snap, deals, roster = grown_world()
    ev = with_trend(snap, deals, roster, two_mql_lanes())
    ev = AssumptionSet(
        "evidence",
        tuple(
            dataclasses.replace(
                a, payload=dataclasses.replace(a.payload, shock_sigma=sigma)
            )
            if a.kind == "demand_trend" and not isinstance(a.payload, Unestimated)
            else a
            for a in ev.assumptions
        ),
    )
    dist = simulate(snap, deals, roster, [ev] * 120, AS_OF, 12, np.random.default_rng(3), ForecastOptions(), 2025, True)  # fmt: skip
    return np.array([arrivals_by_lane(r) for r in dist.runs])


def test_the_shared_shock_moves_every_lane_together_and_widens_the_range_of_total_demand():
    shocked, plain = simulated_demand(0.15), simulated_demand(0.0)
    assert (
        np.corrcoef(shocked[:, 0], shocked[:, 1])[0, 1] > 0.5
    )  # one draw a year, every lane
    assert abs(np.corrcoef(plain[:, 0], plain[:, 1])[0, 1]) < 0.3
    spread = lambda a: np.subtract(*np.quantile(a.sum(axis=1), [0.9, 0.1]))
    assert spread(shocked) > 2 * spread(plain)


def test_replicate_demand_draws_keep_the_point_path_on_average():
    n = 33
    y = np.full(n, 100.0)
    lab = labels(n + 12)
    (point,), _ = fit_one(y)
    base = demand_path(point, lab)[n:]
    rng = np.random.default_rng(5)
    paths = np.mean(
        [demand_path(fit_one(y, rng=rng)[0][0], lab)[n:] for _ in range(6000)],
        axis=0,
    )
    for m in (1, 6, 12):
        assert paths[m - 1] == pytest.approx(base[m - 1], rel=0.015)


def test_lanes_borrowing_one_pooled_trend_share_its_draw_and_a_lane_with_its_own_does_not():
    n = 36
    grow = np.exp(G * np.arange(n) / 12)
    y = np.vstack([2.0 * grow, 2.0 * grow, 200.0 * grow])  # two thin lanes, one thick
    lab = labels(n)
    team = (0, 1, 2)  # no team pool is big enough: the thin lanes take all lanes
    rng = np.random.default_rng(9)
    growth = []
    for _ in range(400):
        fits = fit_demand(
            y, np.ones(y.shape, bool), lab, team, list(range(n)), lab[-1], rng=rng
        )
        growth.append([f.growth for f in fits])
    assert [f.source for f in fits] == ["all lanes", "all lanes", "lane"]
    growth = np.array(growth)
    assert np.corrcoef(growth[:, 0], growth[:, 1])[0, 1] > 0.95
    assert abs(np.corrcoef(growth[:, 0], growth[:, 2])[0, 1]) < 0.5
