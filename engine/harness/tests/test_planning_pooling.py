"""Pooling along the hierarchy: beta-binomial, gamma-Poisson, normal mean, censored incidence."""

import numpy as np
import pytest

from engine.harness.planning.incidence import Sample, aalen_johansen
from engine.harness.planning.pooling import (
    Counts,
    Hierarchy,
    LargeDealRule,
    Moments,
    PoolOptions,
    pool_beta_binomial,
    pool_gamma_poisson,
    pool_incidence,
    pool_normal_mean,
    split_large,
)


def flat(lanes, parent="*"):
    return Hierarchy({lane: parent for lane in lanes} | {parent: None})


# ---- the hierarchy ------------------------------------------------------------------


def test_the_hierarchy_is_passed_in_child_to_parent_to_company():
    h = Hierarchy(
        {"a": "seg1", "b": "seg1", "c": "seg2", "seg1": "*", "seg2": "*", "*": None}
    )
    assert h.chain("a") == ("a", "seg1", "*")
    assert h.children("seg1") == ("a", "b")
    assert h.roots() == ("*",)
    assert h.topdown().index("*") < h.topdown().index("seg1") < h.topdown().index("a")


def test_a_cycle_is_rejected():
    with pytest.raises(ValueError, match="cycle"):
        Hierarchy({"a": "b", "b": "a"})


def test_a_hierarchy_can_be_built_from_lane_keys_by_dropping_dimensions():
    lanes = [
        "segment=SMB;source=Paid",
        "segment=SMB;source=Events",
        "segment=MM;source=Paid",
    ]
    h = Hierarchy.by_dimensions(lanes, drop_order=("source", "segment"))
    assert h.chain(lanes[0]) == (lanes[0], "segment=SMB", "*")
    assert h.parent["segment=MM"] == "*"


# ---- beta-binomial -----------------------------------------------------------------


def simulate_probabilities(seed, groups=4, per_group=8, m_true=40.0, root_p=0.3):
    rng = np.random.default_rng(seed)
    parent, data, truth = {"*": None}, {}, {}
    for g in range(groups):
        seg_p = float(rng.beta(100 * root_p, 100 * (1 - root_p)))
        parent[f"seg{g}"] = "*"
        for i in range(per_group):
            name = f"seg{g}-lane{i}"
            p = float(rng.beta(m_true * seg_p, m_true * (1 - seg_p)))
            n = int(rng.integers(40, 400))
            parent[name] = f"seg{g}"
            data[name] = Counts(float(rng.binomial(n, p)), float(n))
            truth[name] = p
    return Hierarchy(parent), data, truth


def test_pooled_probabilities_beat_the_raw_ones_and_return_their_evidence():
    h, data, truth = simulate_probabilities(seed=1)
    pooled = pool_beta_binomial(data, h)
    raw_err = [(data[n].count / data[n].exposure - truth[n]) ** 2 for n in truth]
    pool_err = [(pooled.estimates[n].value - truth[n]) ** 2 for n in truth]
    assert np.mean(pool_err) < np.mean(raw_err)
    e = pooled.estimates["seg0-lane0"]
    assert (e.count, e.exposure) == (
        data["seg0-lane0"].count,
        data["seg0-lane0"].exposure,
    )
    assert e.parent == "seg0" and 0 < e.weight < 1
    assert e.prior_source == "empirical_bayes" and e.prior_strength > 0
    assert pooled.estimates["*"].parent is None and pooled.estimates["*"].weight is None


def test_the_prior_strength_is_estimated_from_the_siblings():
    rng = np.random.default_rng(4)
    m_true, p0, lanes = 30.0, 0.35, 60
    parent = {f"l{i}": "*" for i in range(lanes)} | {"*": None}
    data = {}
    for i in range(lanes):
        p = rng.beta(m_true * p0, m_true * (1 - p0))
        n = 300
        data[f"l{i}"] = Counts(float(rng.binomial(n, p)), float(n))
    pooled = pool_beta_binomial(data, Hierarchy(parent))
    m_hat = pooled.estimates["l0"].prior_strength
    assert (
        m_true / 1.6 < m_hat < m_true * 1.6
    )  # 60 siblings: stated tolerance a factor of 1.6
    print("beta m_true", m_true, "m_hat", round(m_hat, 1))


def test_a_thin_lane_is_pulled_most_of_the_way_to_its_parent_a_thick_lane_barely():
    rng = np.random.default_rng(6)
    parent = {f"l{i}": "*" for i in range(12)} | {"*": None, "thin": "*"}
    data = {f"l{i}": Counts(float(rng.binomial(400, 0.3)), 400.0) for i in range(12)}
    data["l0"] = Counts(200.0, 400.0)  # a thick lane at 50%
    data["thin"] = Counts(6.0, 6.0)  # a thin lane at 100%
    out = pool_beta_binomial(data, Hierarchy(parent), PoolOptions())
    root = out.estimates["*"].value
    thin, thick = out.estimates["thin"], out.estimates["l0"]
    assert thin.weight > 0.7 and abs(thin.value - root) < 0.3 * abs(1.0 - root)
    assert thick.weight < 0.25 and abs(thick.value - 0.5) < 0.05


def test_with_too_few_siblings_a_stated_fallback_strength_is_used():
    parent = {"a": "*", "b": "*", "*": None}
    data = {"a": Counts(3.0, 10.0), "b": Counts(30.0, 100.0)}
    out = pool_beta_binomial(
        data, Hierarchy(parent), PoolOptions(fallback_strength=20.0)
    )
    assert out.estimates["a"].prior_source == "fallback"
    assert out.estimates["a"].prior_strength == 20.0
    assert out.estimates["a"].weight == pytest.approx(20 / 30)
    forced = pool_beta_binomial(data, Hierarchy(parent), PoolOptions(strength=5.0))
    assert forced.estimates["a"].prior_source == "given"


def test_a_lane_with_no_data_takes_its_parent():
    parent = {"a": "*", "b": "*", "c": "*", "*": None}
    data = {"a": Counts(10.0, 100.0), "b": Counts(20.0, 100.0)}
    out = pool_beta_binomial(data, Hierarchy(parent))
    assert out.estimates["c"].value == pytest.approx(out.estimates["*"].value)
    assert out.estimates["c"].weight == 1.0 and out.estimates["c"].exposure == 0.0


def test_sibling_draws_are_positively_correlated_because_the_parent_is_drawn_once():
    rng = np.random.default_rng(8)
    names = [f"l{i}" for i in range(5)]
    data = {n: Counts(float(rng.binomial(8, 0.3)), 8.0) for n in names}  # all thin
    out = pool_beta_binomial(data, flat(names), PoolOptions(strength=30.0))
    draws = out.draw(np.random.default_rng(0), 4000)
    assert draws["l0"].shape == (4000,)
    corr = np.corrcoef(draws["l0"], draws["l1"])[0, 1]
    assert corr > 0.3
    # independent draws of the same posteriors would be uncorrelated
    assert (
        abs(
            np.corrcoef(np.random.default_rng(1).permutation(draws["l0"]), draws["l1"])[
                0, 1
            ]
        )
        < 0.1
    )
    # the same seed gives the same draws
    again = out.draw(np.random.default_rng(0), 4000)
    assert np.array_equal(draws["l0"], again["l0"])


# ---- gamma-Poisson -----------------------------------------------------------------


def test_rates_with_exposure_recover_the_truth_and_pool_thin_lanes():
    rng = np.random.default_rng(2)
    lanes = 30
    parent = {f"l{i}": "*" for i in range(lanes)} | {"*": None}
    rates = rng.gamma(20.0, 0.5 / 20.0, lanes)  # mean 0.5 per person-month, cv 0.22
    expo = rng.uniform(5, 60, lanes)
    data = {
        f"l{i}": Counts(float(rng.poisson(rates[i] * expo[i])), float(expo[i]))
        for i in range(lanes)
    }
    out = pool_gamma_poisson(data, Hierarchy(parent))
    raw = np.array([data[f"l{i}"].count / data[f"l{i}"].exposure for i in range(lanes)])
    pooled = np.array([out.estimates[f"l{i}"].value for i in range(lanes)])
    assert np.mean((pooled - rates) ** 2) < np.mean((raw - rates) ** 2)
    assert out.estimates["*"].value == pytest.approx(rates.mean(), abs=0.08)
    e = out.estimates["l3"]
    assert (e.count, e.exposure, e.parent) == (
        data["l3"].count,
        data["l3"].exposure,
        "*",
    )


def test_rate_draws_share_the_parent_across_siblings():
    parent = {"a": "*", "b": "*", "c": "*", "*": None}
    data = {"a": Counts(2.0, 4.0), "b": Counts(3.0, 5.0), "c": Counts(1.0, 3.0)}
    out = pool_gamma_poisson(data, Hierarchy(parent), PoolOptions(strength=10.0))
    d = out.draw(np.random.default_rng(3), 5000)
    assert np.corrcoef(d["a"], d["b"])[0, 1] > 0.2
    assert d["a"].mean() == pytest.approx(out.estimates["a"].value, rel=0.05)


# ---- normal on the mean (deal size) ------------------------------------------------


def lognormal_lanes(seed, mu=10.0, sigma=0.6, sizes=(400, 400, 25)):
    rng = np.random.default_rng(seed)
    return {f"l{i}": np.exp(rng.normal(mu, sigma, n)) for i, n in enumerate(sizes)}


def test_the_estimate_is_of_dollars_not_exp_of_a_mean_of_logs():
    values = lognormal_lanes(5)
    parts = split_large(values, lambda lane: "all", LargeDealRule())
    moments = {k: v.ordinary for k, v in parts.items()}
    parent = {k: "*" for k in values} | {"*": None}
    out = pool_normal_mean(moments, Hierarchy(parent))
    arithmetic = float(np.exp(10.0 + 0.6**2 / 2))
    geometric = float(np.exp(10.0))
    for lane in ("l0", "l1"):
        e = out.estimates[lane]
        assert e.value == pytest.approx(arithmetic, rel=0.06)
        assert (
            abs(e.value - geometric) / geometric > 0.1
        )  # the log-mean would be 18% low
    assert out.estimates["l2"].value == pytest.approx(arithmetic, rel=0.15)
    assert (
        out.estimates["l2"].weight > out.estimates["l0"].weight
    )  # the thin lane leans on its parent
    assert all(v.large.n == 0 for v in parts.values())


def test_large_deals_are_a_separate_component_defined_by_their_own_segment():
    """100 SMB wins at $10k and five Enterprise wins at $1m: a company-wide cap at 8x the median
    ($80k) would have removed $4.6m of the $6m won. By segment, Enterprise has too few wins to
    define a median, so nothing is called large there and nothing is lost."""
    values = {"smb": np.full(100, 10_000.0), "ent": np.full(5, 1_000_000.0)}
    seg = lambda lane: lane
    parts = split_large(values, seg, LargeDealRule(multiple=8.0, min_count=20))
    assert parts["ent"].threshold is None and parts["ent"].large.n == 0
    total = sum(p.ordinary.total + p.large.total for p in parts.values())
    assert total == 6_000_000.0  # every dollar is in one component or the other


def test_a_whale_in_a_segment_with_a_median_is_counted_and_kept_apart_not_dropped():
    rng = np.random.default_rng(1)
    values = {
        "a": np.append(np.exp(rng.normal(10, 0.4, 120)), 3_000_000.0),
        "b": np.exp(rng.normal(10, 0.4, 120)),
    }
    parts = split_large(
        values, lambda lane: "seg", LargeDealRule(multiple=8.0, min_count=20)
    )
    median = float(np.median(np.concatenate(list(values.values()))))
    assert parts["a"].threshold == pytest.approx(8.0 * median)
    assert parts["a"].large.n == 1 and parts["a"].large.total == 3_000_000.0
    assert parts["b"].large.n == 0
    assert parts["a"].ordinary.n == 120
    assert parts["a"].ordinary.total + parts["a"].large.total == pytest.approx(
        values["a"].sum()
    )


def test_normal_pooling_returns_weight_count_and_correlated_draws():
    moments = {
        "a": Moments.of(np.array([10.0, 12.0, 11.0, 13.0, 9.0, 12.0, 10.0, 11.0])),
        "b": Moments.of(np.array([20.0, 22.0, 18.0, 21.0, 19.0, 20.0, 23.0, 20.0])),
        "c": Moments.of(np.array([15.0, 30.0])),
        "d": Moments.of(np.array([12.0, 25.0])),
    }
    out = pool_normal_mean(moments, flat(["a", "b", "c", "d"]))
    c = out.estimates["c"]
    assert c.count == 2 and c.exposure == 2 and c.parent == "*"
    assert (
        c.weight > out.estimates["a"].weight
    )  # two deals say little: it leans on the company
    d = out.draw(np.random.default_rng(1), 40_000)
    # the parent is well known here, so the shared part is small, but it is there and positive
    assert np.corrcoef(d["c"], d["d"])[0, 1] > 0.01


# ---- censored incidence ------------------------------------------------------------


def lane_sample(rng, n, p_win, rate=1 / 60, censor_after=150):
    """Exponential hazards with a win share of p_win; administrative censoring."""
    t = np.ceil(rng.exponential(1 / rate, n)).astype(int)
    won = rng.random(n) < p_win
    cens = rng.integers(20, censor_after, n)
    event = np.where(t <= cens, np.where(won, 1, 2), 0)
    return Sample(np.minimum(t, cens), event)


def test_a_thin_lane_curve_is_pulled_toward_its_parents_by_combining_risk_sets():
    rng = np.random.default_rng(12)
    shares = [
        0.2,
        0.25,
        0.3,
        0.35,
        0.4,
        0.45,
    ]  # lanes differ, so the siblings justify a finite prior
    samples = {f"l{i}": lane_sample(rng, 800, shares[i]) for i in range(6)}
    samples["thin"] = Sample(
        np.array([10] * 8), np.array([1] * 8)
    )  # eight wins, no losses
    parent = {k: "*" for k in samples} | {"*": None}
    out = pool_incidence(samples, Hierarchy(parent), horizon_days=365, min_at_risk=5)
    thin, thick = out.estimates["thin"], out.estimates["l0"]
    own_thin = aalen_johansen(samples["thin"], 365, 5)
    assert own_thin.p_win == pytest.approx(1.0)
    assert thin.weight > 0.6 and thin.estimate.p_win < 0.7
    assert (
        thick.weight < 0.3
    )  # the weight summarizes the per-interval strengths at the lane's own events
    own_thick = aalen_johansen(samples["l0"], 365, 5)
    assert thick.estimate.p_win == pytest.approx(own_thick.p_win, abs=0.03)
    assert thin.count == 8 and thin.parent == "*"
    assert thin.estimate.timing is not None  # the curve's increments, pooled too


def test_fixed_strength_adds_exactly_that_much_parent_weight_to_the_risk_set():
    rng = np.random.default_rng(13)
    samples = {f"l{i}": lane_sample(rng, 300, 0.4) for i in range(4)}
    parent = {k: "*" for k in samples} | {"*": None}
    out = pool_incidence(samples, Hierarchy(parent), 365, 5, PoolOptions(strength=50.0))
    assert (
        out.estimates["l1"].estimate.n == 300
    )  # but only the node's own is reported as its n
    assert out.estimates["l1"].estimate.variance is None
    assert out.estimates["l1"].weight == pytest.approx(50 / 350, rel=0.05)


# ---- review round: degenerate inputs -------------------------------------------------------------


def test_a_root_estimate_has_a_posterior_spread_not_zero():
    out = pool_beta_binomial(
        {"a": Counts(3.0, 10.0), "b": Counts(5.0, 20.0)}, flat(["a", "b"])
    )
    assert out.estimates["*"].sd > 0.0
    rates = pool_gamma_poisson(
        {"a": Counts(3.0, 10.0), "b": Counts(5.0, 20.0)}, flat(["a", "b"])
    )
    assert rates.estimates["*"].sd > 0.0
    means = pool_normal_mean(
        {
            "a": Moments.of(np.array([10.0, 12.0])),
            "b": Moments.of(np.array([20.0, 21.0])),
        },
        flat(["a", "b"]),
    )
    assert means.estimates["*"].sd > 0.0


def test_a_child_with_no_data_draws_from_its_parent_without_error():
    h = Hierarchy({"a": "*", "b": "*", "empty": "*", "*": None})
    for out in (
        pool_beta_binomial({"a": Counts(3.0, 10.0), "b": Counts(5.0, 20.0)}, h),
        pool_gamma_poisson({"a": Counts(3.0, 10.0), "b": Counts(5.0, 20.0)}, h),
        pool_normal_mean(
            {
                "a": Moments.of(np.array([10.0, 12.0, 11.0])),
                "b": Moments.of(np.array([20.0, 21.0, 19.0])),
            },
            h,
        ),
    ):
        d = out.draw(np.random.default_rng(0), 50)
        assert np.array_equal(d["empty"], d["*"])


def test_one_observation_or_five_identical_amounts_do_not_divide_by_zero():
    h = flat(["one", "same", "many"])
    data = {
        "one": Moments.of(np.array([5000.0])),
        "same": Moments.of(np.array([7000.0] * 5)),
        "many": Moments.of(np.array([4000.0, 6000.0, 5500.0, 6500.0, 5000.0, 7000.0])),
    }
    out = pool_normal_mean(data, h)
    for node in ("one", "same", "many"):
        assert np.isfinite(out.estimates[node].value) and np.isfinite(
            out.estimates[node].sd
        )
    assert np.isfinite(out.draw(np.random.default_rng(0), 20)["same"]).all()
    only = pool_normal_mean({"one": Moments.of(np.array([5000.0]))}, flat(["one"]))
    assert only.estimates["one"].sd > 0.0


# ---- pooling strength is estimated on the quantity it is applied to ----------------------------


def long_lane(rng, n, p_win, rate):
    """Exponential times to a win or a loss, followed long enough that nearly every deal resolves."""
    t = np.ceil(rng.exponential(1 / rate, n)).astype(int)
    won = rng.random(n) < p_win
    cens = rng.integers(300, 400, n)
    event = np.where(t <= cens, np.where(won, 1, 2), 0)
    return Sample(np.minimum(t, cens), event)


def resolved_by(estimate, day):
    inc = estimate.incidence
    d = min(day, len(inc.win) - 1)
    return inc.win[d] + inc.loss[d]


def timing_siblings():
    rng = np.random.default_rng(21)
    rates = [1 / 15, 1 / 25, 1 / 40, 1 / 60, 1 / 90, 1 / 130]
    samples = {f"l{i}": long_lane(rng, 400, 0.4, r) for i, r in enumerate(rates)}
    parent = {k: "*" for k in samples} | {"*": None}
    return samples, pool_incidence(samples, Hierarchy(parent), 365, 5)


def test_siblings_with_one_win_probability_but_different_timing_keep_their_own_timing():
    samples, out = timing_siblings()
    parent_30 = resolved_by(out.estimates["*"].estimate, 30)
    for lane, s in samples.items():
        own_30 = resolved_by(aalen_johansen(s, 365, 5), 30)
        assert resolved_by(out.estimates[lane].estimate, 30) == pytest.approx(
            own_30, abs=0.04
        ), lane
    assert (
        abs(0.885 - parent_30) > 0.3
    )  # the fastest lane is far from the parent's curve


def test_siblings_that_share_one_curve_are_pooled_even_when_the_samples_are_small():
    rng = np.random.default_rng(22)
    samples = {f"l{i}": long_lane(rng, 40, 0.4, 1 / 60) for i in range(5)}
    samples["thin"] = Sample(
        np.array([5] * 6), np.array([1] * 6)
    )  # six wins, all on day 5
    parent = {k: "*" for k in samples} | {"*": None}
    out = pool_incidence(samples, Hierarchy(parent), 365, 5)
    parent_30 = resolved_by(out.estimates["*"].estimate, 30)
    own_30 = resolved_by(aalen_johansen(samples["thin"], 365, 5), 30)
    thin_30 = resolved_by(out.estimates["thin"].estimate, 30)
    assert abs(thin_30 - parent_30) < 0.5 * abs(own_30 - parent_30)


def test_eventual_win_probability_is_not_made_worse_by_pooling_each_interval():
    samples, out = timing_siblings()
    errors = [abs(out.estimates[k].estimate.p_win - 0.4) for k in samples]
    assert (
        np.mean(errors) < 0.03
    )  # today 0.015 (pooled to the parent); a lane's own estimate is 0.03
    # pinned: the values the single win-probability strength gave
    today = {
        "l0": 0.395,
        "l1": 0.388,
        "l2": 0.370,
        "l3": 0.380,
        "l4": 0.395,
        "l5": 0.385,
    }
    for lane, p in today.items():
        assert out.estimates[lane].estimate.p_win == pytest.approx(p, abs=0.045)


def test_pooled_incidence_is_a_valid_curve_and_says_how_each_strength_was_found():
    samples, out = timing_siblings()
    for lane in samples:
        inc = out.estimates[lane].estimate.incidence
        win, loss = np.array(inc.win), np.array(inc.loss)
        assert (np.diff(win) >= -1e-12).all() and (np.diff(loss) >= -1e-12).all()
        assert (win + loss <= 1 + 1e-9).all()
        assert out.estimates[lane].prior_source == "empirical_bayes_by_interval"


def test_an_unfitted_interval_borrows_from_the_nearest_originally_fitted_one(
    monkeypatch,
):
    from engine.harness.planning import pooling

    k = 6
    exposure = np.zeros(k)
    events = np.zeros(k)
    exposure[[0, 5]], events[[0, 5]] = 10.0, 2.0
    monkeypatch.setattr(
        pooling, "_interval_counts", lambda s, size, days: (exposure, events, events)
    )
    fitted = iter([1.0, 5.0, 10.0, 50.0])  # win at 0 and 5, then loss at 0 and 5
    monkeypatch.setattr(
        pooling, "_strength", lambda *a, **kw: (next(fitted), "empirical_bayes")
    )
    sample = Sample([1], [1])
    out, _ = pooling._interval_strengths(
        [sample] * 3, sample, 30 * k, lambda: 20.0, PoolOptions()
    )
    assert out[0].tolist() == [1.0, 1.0, 1.0, 5.0, 5.0, 5.0]
    assert out[1].tolist() == [10.0, 10.0, 10.0, 50.0, 50.0, 50.0]


# ---- the prior strength is the least pooling the likelihood cannot tell from the best ------------


def search(loglik, bounds=(0.5, 1e5)):
    from engine.harness.planning import pooling

    options = PoolOptions(strength_bounds=bounds)
    return pooling._strength(loglik, 9, 20.0, options)[0]


def random_siblings(rng, kind):
    """One sibling set: dispersed, binomially noisy, or near-identical (a likelihood that is nearly flat)."""
    k = int(rng.integers(3, 25))
    n = rng.integers(5, 2000, k).astype(float)
    if kind == "flat":
        p = np.full(k, 0.3) + rng.normal(0, 1e-4, k)
    else:
        m = float(np.exp(rng.uniform(np.log(1), np.log(5000))))
        p = rng.beta(m * 0.3, m * 0.7, k)
    return [Counts(float(rng.binomial(int(x), q)), float(x)) for x, q in zip(n, p)]


def test_noise_far_below_the_tolerance_never_moves_the_estimate():
    from engine.harness.planning import pooling

    rng = np.random.default_rng(2024)
    noise = np.random.default_rng(7)
    moved = []
    for i in range(240):
        sibs = random_siblings(rng, "flat" if i % 6 == 0 else "dispersed")
        if i % 2:
            ll = pooling._Beta.loglik(sibs, 0.3)
        else:
            ll = pooling._Gamma.loglik(sibs, 0.3)
        noisy = lambda m, ll=ll: ll(m) + noise.uniform(-1e-9, 1e-9)
        if search(ll) != search(noisy):
            moved.append(i)
    assert not moved, moved


def test_a_sharply_peaked_likelihood_gives_a_strength_within_one_percent_of_the_maximizer():
    from engine.harness.planning import pooling

    rng = np.random.default_rng(11)
    p = rng.beta(40 * 0.3, 40 * 0.7, 60)
    sibs = [Counts(float(rng.binomial(3000, q)), 3000.0) for q in p]
    ll = pooling._Beta.loglik(sibs, 0.3)
    lo, hi = np.log(0.5), np.log(1e5)
    for _ in range(
        200
    ):  # ternary search: unimodal here, and exact far beyond the grid's 1%
        u, v = lo + (hi - lo) / 3, hi - (hi - lo) / 3
        lo, hi = (u, hi) if ll(float(np.exp(u))) < ll(float(np.exp(v))) else (lo, v)
    exact = float(np.exp((lo + hi) / 2))
    assert search(ll) == pytest.approx(exact, rel=0.01)
    assert 5 < exact < 1e4  # a real interior peak, not a bound


def test_a_flat_likelihood_takes_the_smallest_strength_in_bounds():
    assert search(lambda m: 0.0) == pytest.approx(0.5, rel=1e-12)
    assert search(lambda m: 0.0, bounds=(2.0, 50.0)) == pytest.approx(2.0, rel=1e-12)


def test_a_difference_below_the_tolerance_is_no_reason_to_pool_more():
    peak = 400.0
    ll = lambda m: -1e-7 * ((np.log(m) - np.log(peak)) ** 2)
    assert search(ll) < peak  # within 1e-6 of the best from well below it
    assert search(lambda m: -((np.log(m) - np.log(peak)) ** 2)) == pytest.approx(
        peak, rel=0.01
    )


def test_a_search_costs_a_few_hundred_evaluations_not_a_thousand():
    from engine.harness.planning import pooling

    sibs = random_siblings(np.random.default_rng(3), "dispersed")
    ll = pooling._Beta.loglik(sibs, 0.3)
    calls = []
    search(lambda m: calls.append(m) or ll(m))
    assert len(calls) <= 400


def test_the_log_gamma_rise_is_stable_where_log_gamma_itself_cancels():
    import math

    from engine.harness.planning import pooling

    for x, n in ((0.003, 7.0), (0.4, 120.0), (3.0, 2.5), (35.0, 4000.0)):
        assert pooling._rise(x, n) == pytest.approx(
            math.lgamma(x + n) - math.lgamma(x), rel=1e-11, abs=1e-11
        )
    for x in (25.0, 3e3, 1e5):  # a whole number of steps is a sum of logs
        direct = math.fsum(math.log(x + k) for k in range(5000))
        assert pooling._rise(x, 5000.0) == pytest.approx(direct, rel=1e-13)
    assert pooling._rise(7.0, 0.0) == 0.0
