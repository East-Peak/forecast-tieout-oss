"""Pooling along the hierarchy: beta-binomial, gamma-Poisson, normal mean, censored incidence."""

from dataclasses import replace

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


# ---- the prior strength: the largest the likelihood cannot tell from the best ------------------------


def search(loglik, bounds=(0.5, 1e5)):
    from engine.harness.planning import pooling

    options = PoolOptions(strength_bounds=bounds)
    return pooling._strength(loglik, 9, 20.0, options)[0]


def fit(loglik, bounds=(0.5, 1e5)):
    from engine.harness.planning import pooling

    return pooling._strength_fit(loglik, 9, 20.0, PoolOptions(strength_bounds=bounds))


def beta_siblings(rng, kind):
    """dispersed: a real spread; flat: near-identical rates; monotone: exactly one rate (no excess spread at all)."""
    k = int(rng.integers(3, 25))
    n = rng.integers(5, 2000, k).astype(float)
    if kind == "monotone":
        n = np.maximum(10.0, np.round(n, -1))
        return [Counts(0.3 * float(x), float(x)) for x in n]
    if kind == "flat":
        p = np.full(k, 0.3) + rng.normal(0, 1e-4, k)
    else:
        m = float(np.exp(rng.uniform(np.log(1), np.log(5000))))
        p = rng.beta(m * 0.3, m * 0.7, k)
    return [Counts(float(rng.binomial(int(x), q)), float(x)) for x, q in zip(n, p)]


def gamma_siblings(rng, kind):
    k = int(rng.integers(3, 25))
    expo = rng.uniform(5, 500, k)
    if kind == "monotone":
        return [Counts(0.3 * float(round(x)), float(round(x))) for x in expo]
    if kind == "flat":
        rate = np.full(k, 0.3) + rng.normal(0, 1e-4, k)
    else:
        m = float(np.exp(rng.uniform(np.log(1), np.log(500))))
        rate = rng.gamma(m * 0.3, 1 / m, k)
    return [Counts(float(rng.poisson(q * x)), float(x)) for x, q in zip(expo, rate)]


def configurations(seed, reps):
    """Every family and kind, `reps` times each: (family, kind, siblings, loglik)."""
    from engine.harness.planning import pooling

    rng = np.random.default_rng(seed)
    for family, make in (
        (pooling._Beta, beta_siblings),
        (pooling._Gamma, gamma_siblings),
    ):
        for kind in ("dispersed", "flat", "monotone"):
            for _ in range(reps):
                sibs = make(rng, kind)
                yield family, kind, sibs, family.loglik(sibs, 0.3)


def naive_loglik(family, sibs, mu, m):
    """The textbook form, one strength at a time with math.lgamma, as an oracle."""
    import math

    from engine.harness.planning import pooling

    a, b = m * mu, m * (1 - mu)
    if family is pooling._Beta:
        return math.fsum(
            math.lgamma(c.count + a) + math.lgamma(c.exposure - c.count + b)
            - math.lgamma(c.exposure + m) - math.lgamma(a) - math.lgamma(b) + math.lgamma(m)
            for c in sibs
        )  # fmt: skip
    return math.fsum(
        math.lgamma(c.count + a) - math.lgamma(a)
        + a * math.log(m / (m + c.exposure)) + c.count * math.log(c.exposure / (m + c.exposure))
        for c in sibs
    )  # fmt: skip


def exhaustive_grid(lo=0.5, hi=1e5):
    import math

    from engine.harness.planning import pooling

    steps = max(1, math.ceil(math.log(hi / lo) / math.log1p(pooling.STRENGTH_STEP)))
    grid = [lo * (hi / lo) ** (i / steps) for i in range(steps + 1)]
    grid[0], grid[-1] = lo, hi
    return grid


def test_noise_far_below_the_tolerance_does_not_move_the_estimate_in_both_families():
    noise = np.random.default_rng(7)
    moved = []
    for i, (family, kind, sibs, ll) in enumerate(configurations(2024, 40)):
        noisy = lambda m, ll=ll: ll(m) + noise.uniform(-1e-9, 1e-9, np.shape(m))
        if search(ll) != search(noisy):
            moved.append((i, family.name, kind))
    assert not moved, moved


def test_the_estimate_is_the_largest_grid_strength_within_the_tolerance_of_an_exhaustive_oracle():
    from engine.harness.planning import pooling

    grid, checked = np.array(exhaustive_grid()), 0
    tol, slack = pooling.STRENGTH_TOLERANCE, 1e-7  # slack: the oracle's own rounding
    for family, kind, sibs, ll in configurations(99, 20):
        values = np.array([naive_loglik(family, sibs, 0.3, m) for m in grid])
        chosen = int(np.argmin(np.abs(grid - search(ll))))
        assert values[chosen] >= values.max() - tol - slack, (family.name, kind)
        assert not (values[chosen + 1 :] >= values.max() - tol + slack).any(), (
            family.name,
            kind,
        )
        checked += 1
    assert checked >= 100


def test_a_non_unimodal_likelihood_is_searched_over_the_whole_grid():
    from engine.harness.planning import pooling

    sibs = [Counts(31.0, 48.0), Counts(13.0, 30.0), Counts(1265.0, 1777.0)]
    mu = 0.7036049954470806
    ll = pooling._Beta.loglik(sibs, mu)
    grid = exhaustive_grid()
    values = np.array([naive_loglik(pooling._Beta, sibs, mu, m) for m in grid])
    got = search(ll)
    assert values[np.argmin(np.abs(np.array(grid) - got))] >= values.max() - 1e-6 - 1e-7
    assert (
        got < 1e4
    )  # the coarse-then-fine search ended near the bound and lost 4e-5 of log-likelihood


def test_a_monotone_likelihood_ends_exactly_at_the_upper_bound_in_both_families():
    seen = 0
    for family, kind, sibs, ll in configurations(5, 15):
        if kind != "monotone":
            continue
        f = fit(ll)
        assert (
            f.strength == 1e5 and f.at_bound is True and f.interval_open[1] is True
        ), family.name
        seen += 1
    assert seen == 30


def test_a_sharply_peaked_likelihood_gives_a_strength_within_one_percent_of_the_maximizer():
    from engine.harness.planning import pooling

    rng = np.random.default_rng(11)
    p = rng.beta(40 * 0.3, 40 * 0.7, 60)
    sibs = [Counts(float(rng.binomial(3000, q)), 3000.0) for q in p]
    ll = pooling._Beta.loglik(sibs, 0.3)
    lo, hi = np.log(0.5), np.log(1e5)
    for _ in range(200):
        u, v = lo + (hi - lo) / 3, hi - (hi - lo) / 3
        lo, hi = (u, hi) if ll(float(np.exp(u))) < ll(float(np.exp(v))) else (lo, v)
    exact = float(np.exp((lo + hi) / 2))
    assert search(ll) == pytest.approx(exact, rel=0.01)
    assert 5 < exact < 1e4


def test_a_flat_likelihood_takes_the_upper_bound_whatever_the_bounds():
    assert search(lambda m: np.zeros_like(m)) == 1e5
    assert search(lambda m: np.zeros_like(m), bounds=(2.0, 50.0)) == 50.0
    f = fit(lambda m: np.zeros_like(m))
    assert f.plateau == (0.5, 1e5) and f.at_bound and f.interval_open == (True, True)


def test_a_difference_below_the_tolerance_is_not_a_reason_to_stop_short():
    peak = 400.0
    ll = lambda m: -1e-7 * (np.log(m) - np.log(peak)) ** 2
    assert search(ll) > peak  # within 1e-6 of the best, so the largest such strength
    sharp = lambda m: -((np.log(m) - np.log(peak)) ** 2)
    assert search(sharp) == pytest.approx(peak, rel=0.01)


def test_a_grid_point_at_the_edge_of_the_band_can_flip_the_estimate():
    """Documented, not hidden: a value within evaluation error of the band's edge decides the answer."""

    def edge(delta):
        return lambda m: np.where(m <= 2.0, 0.0, -1e-6 + delta)

    below, above = search(edge(-1e-10)), search(edge(1e-10))
    assert below <= 2.0 < above == 1e5


def test_the_likelihood_does_not_depend_on_the_order_the_siblings_come_in():
    from engine.harness.planning import pooling

    rng = np.random.default_rng(8)
    sibs = beta_siblings(rng, "dispersed")
    m = np.array(exhaustive_grid())
    base = pooling._Beta.loglik(sibs, 0.3)(m)
    for _ in range(5):
        shuffled = list(sibs)
        rng.shuffle(shuffled)
        assert np.array_equal(pooling._Beta.loglik(shuffled, 0.3)(m), base)


def test_the_diagnostics_say_where_the_likelihood_is_flat():
    from engine.harness.planning import pooling

    rng = np.random.default_rng(3)
    f = fit(pooling._Beta.loglik(beta_siblings(rng, "dispersed"), 0.3))
    assert f.plateau[0] <= f.strength == f.plateau[1] or f.strength <= f.plateau[1]
    assert f.interval[0] <= f.plateau[0] <= f.plateau[1] <= f.interval[1]
    assert f.at_bound is False and f.interval_open == (False, False)
    given = pooling._strength_fit(None, 9, 20.0, PoolOptions(strength=5.0))
    assert (given.strength, given.source, given.plateau, given.at_bound) == (
        5.0,
        "given",
        None,
        None,
    )
    few = pooling._strength_fit(None, 1, 20.0, PoolOptions())
    assert (few.source, few.interval) == ("fallback", None)


def test_pooled_nodes_carry_the_strength_diagnostics_and_the_weight_range_they_imply():
    parent = {f"l{i}": "*" for i in range(8)} | {"*": None}
    rng = np.random.default_rng(2)
    data = {f"l{i}": Counts(float(rng.binomial(300, 0.3)), 300.0) for i in range(8)}
    e = pool_beta_binomial(data, Hierarchy(parent)).estimates["l0"]
    assert e.strength_plateau[0] <= e.prior_strength <= e.strength_plateau[1]
    assert e.strength_interval[0] <= e.strength_plateau[0]
    lo, hi = e.weight_plateau
    assert lo <= e.weight <= hi + 1e-12 and 0 < lo <= hi < 1
    assert e.weight_interval[0] <= lo and hi <= e.weight_interval[1]
    forced = pool_beta_binomial(data, Hierarchy(parent), PoolOptions(strength=5.0))
    assert forced.estimates["l0"].strength_plateau is None
    inc = timing_siblings()[1].estimates["l0"]
    assert (
        inc.strength_plateau[0]
        <= inc.prior_strength
        <= inc.strength_plateau[1] * (1 + 1e-9)
    )
    assert (
        inc.weight_interval[0]
        <= inc.weight_plateau[0]
        <= inc.weight_plateau[1]
        <= inc.weight_interval[1]
    )
    assert isinstance(inc.strength_at_bound, bool)


# ---- how much a thin lane borrows: the strength taken at either end of its interval ----------------


def spread_counts(seed=2, lanes=8):
    parent = {f"l{i}": "*" for i in range(lanes)} | {"*": None}
    rng = np.random.default_rng(seed)
    data = {f"l{i}": Counts(float(rng.binomial(300, 0.3)), 300.0) for i in range(lanes)}
    return data, Hierarchy(parent)


def test_the_default_choice_leaves_the_options_text_and_so_every_fingerprint_unchanged():
    assert "strength_choice" not in repr(PoolOptions())
    assert "strength_choice='interval_low'" in repr(
        PoolOptions(strength_choice="interval_low")
    )
    with pytest.raises(ValueError, match="strength_choice"):
        PoolOptions(strength_choice="widest")


@pytest.mark.parametrize("choice, end", [("interval_low", 0), ("interval_high", 1)])
@pytest.mark.parametrize("family", [pool_beta_binomial, pool_gamma_poisson])
def test_a_fitted_strength_is_replaced_by_its_own_interval_end_and_the_diagnostics_stay(
    family, choice, end
):
    data, h = spread_counts()
    best = family(data, h).estimates["l0"]
    alt = family(data, h, PoolOptions(strength_choice=choice)).estimates["l0"]
    assert best.prior_choice == "best" and alt.prior_choice == choice
    assert alt.prior_strength == best.strength_interval[end]
    assert alt.prior_source == "empirical_bayes"
    assert (alt.strength_plateau, alt.strength_interval, alt.strength_at_bound) == (
        best.strength_plateau,
        best.strength_interval,
        best.strength_at_bound,
    )
    assert alt.weight_interval == best.weight_interval


def test_a_given_or_fallback_strength_is_not_moved_by_the_choice():
    data, h = spread_counts(lanes=2)  # too few siblings to fit: the fallback
    for options in (PoolOptions(), PoolOptions(strength=5.0)):
        base = pool_beta_binomial(data, h, options).estimates["l0"]
        alt = pool_beta_binomial(
            data, h, replace(options, strength_choice="interval_high")
        ).estimates["l0"]
        assert alt.prior_strength == base.prior_strength
        assert alt.prior_source == base.prior_source
        assert alt.value == base.value


def test_the_pooled_value_follows_the_chosen_strength():
    data, h = spread_counts()
    low, best, high = (
        pool_beta_binomial(data, h, PoolOptions(strength_choice=c)).estimates["l0"]
        for c in ("interval_low", "best", "interval_high")
    )
    assert low.prior_strength < best.prior_strength <= high.prior_strength
    assert low.weight < best.weight <= high.weight


def test_the_incidence_strengths_are_taken_at_the_interval_ends_and_recorded():
    samples, best_set = timing_siblings()
    parent = {k: "*" for k in samples} | {"*": None}
    runs = {
        c: pool_incidence(
            samples, Hierarchy(parent), 365, 5, PoolOptions(strength_choice=c)
        ).estimates["l0"]
        for c in ("interval_low", "interval_high")
    }
    best = best_set.estimates["l0"]
    assert best.prior_choice == "best"
    low, high = runs["interval_low"], runs["interval_high"]
    assert (low.prior_choice, high.prior_choice) == ("interval_low", "interval_high")
    assert low.prior_strength == pytest.approx(best.strength_interval[0])
    assert high.prior_strength == pytest.approx(best.strength_interval[1])
    assert low.strength_interval == best.strength_interval


def test_the_win_probability_fallback_carries_its_fit_into_every_node_that_uses_it():
    """Three siblings of ten deals, none resolved: no interval has events to fit, so every strength is the
    win-probability fit, and that fit's choice and interval are the node's."""
    samples = {f"l{i}": Sample(np.full(10, 365), np.zeros(10)) for i in range(3)}
    h = Hierarchy({k: "*" for k in samples} | {"*": None})
    best = pool_incidence(samples, h, 365, 5).estimates["l0"]
    assert best.strength_interval is not None and best.prior_choice == "best"
    for choice, end in (("interval_low", 0), ("interval_high", 1)):
        alt = pool_incidence(
            samples, h, 365, 5, PoolOptions(strength_choice=choice)
        ).estimates["l0"]
        assert alt.prior_choice == choice
        assert alt.prior_strength == pytest.approx(best.strength_interval[end])
        assert alt.strength_interval == best.strength_interval
        assert alt.strength_at_bound == best.strength_at_bound


def test_a_descendant_is_refitted_around_its_already_moved_parent():
    """The choice is applied top down: a child's interval is the one fitted given the moved parent's value,
    which is not the interval its best run recorded."""
    from engine.harness.planning import pooling

    rng = np.random.default_rng(4)
    parent = {"*": None, "a": "*", "b": "*", "c": "*"}
    data = {}
    for g in "abc":
        for i in range(5):
            parent[f"{g}{i}"] = g
            data[f"{g}{i}"] = Counts(
                float(rng.binomial(200, 0.2 + 0.25 * "abc".index(g))), 200.0
            )
    h = Hierarchy(parent)
    best = pool_beta_binomial(data, h).estimates
    low = pool_beta_binomial(
        data, h, PoolOptions(strength_choice="interval_low")
    ).estimates
    assert low["a"].parent_value == best["a"].parent_value  # the root is not pooled
    assert low["a"].value != best["a"].value  # the middle level moved
    sibs = [Counts(*(data[f"a{i}"].count, data[f"a{i}"].exposure)) for i in range(5)]
    refit = pooling._fit_grid(pooling._Beta.loglik(sibs, low["a"].value), 0.5, 1e5)
    assert low["a0"].prior_strength == refit.interval[0]
    assert (
        low["a0"].strength_interval == refit.interval
    )  # fitted given the moved parent
    assert refit.interval != best["a0"].strength_interval
    assert low["a0"].prior_strength != best["a0"].strength_interval[0]


def test_the_normal_mean_has_no_profile_interval_so_the_choice_leaves_it_at_best():
    parent = {f"l{i}": "*" for i in range(6)} | {"*": None}
    rng = np.random.default_rng(5)
    data = {f"l{i}": Moments.of(rng.normal(100 + 10 * i, 20, 30)) for i in range(6)}
    h = Hierarchy(parent)
    base = pool_normal_mean(data, h).estimates["l0"]
    alt = pool_normal_mean(
        data, h, PoolOptions(strength_choice="interval_high")
    ).estimates["l0"]
    assert (alt.value, alt.prior_strength, alt.prior_source) == (
        base.value,
        base.prior_strength,
        base.prior_source,
    )
    assert alt.prior_choice == "best" and alt.strength_interval is None


# ---- the log-gamma rise is accurate across what the likelihood can be asked for --------------------


def decimal_lgamma(z):
    """lgamma to 60 digits, independently: shift to 400 and use many Stirling terms (Bernoulli numbers by recursion)."""
    from decimal import Decimal, getcontext
    from fractions import Fraction

    getcontext().prec = 70
    z = Decimal(z)
    shift, prod = 0, Decimal(1)
    while z + shift < 400:
        prod *= z + shift
        shift += 1
    y = z + shift
    bern = [Fraction(1)]
    for m in range(1, 25):
        bern.append(
            -sum(Fraction(_comb(m + 1, k)) * bern[k] for k in range(m)) / (m + 1)
        )
    total = (
        (y - Decimal("0.5")) * y.ln()
        - y
        + (
            2
            * Decimal(
                "3.14159265358979323846264338327950288419716939937510582097494459"
            )
        ).ln()
        / 2
    )
    for k in range(1, 13):
        b = bern[2 * k]
        total += (
            Decimal(b.numerator)
            / Decimal(b.denominator)
            / (Decimal(2 * k * (2 * k - 1)) * y ** (2 * k - 1))
        )
    return total - prod.ln()


def _comb(n, k):
    from math import comb

    return comb(n, k)


def test_the_log_gamma_rise_is_accurate_to_a_billionth_over_the_supported_range():
    from engine.harness.planning import pooling

    xs = [1e-3, 0.4, 3.0, 19.999, 20.0, 20.001, 150.0, 5e3, 1e5, 1e6]
    ns = [0.0, 1e-3, 1.0, 2.5, 80.0, 1234.5, 5e4, 1e5]
    worst = 0.0
    for x in xs:
        for n in ns:
            ref = decimal_lgamma(x + n) - decimal_lgamma(x)
            got = float(pooling._rise(x, n))
            worst = max(worst, abs(got - float(ref)))
    assert worst < 1e-9, worst


def test_beyond_the_supported_range_the_likelihood_is_exact_not_wrong():
    from engine.harness.planning import pooling

    sibs = [Counts(3e8, 9e8), Counts(1e8, 5e8), Counts(2e8, 4e8)]
    ll = pooling._Gamma.loglik(sibs, 0.3)
    got = ll(np.array([5.0, 50.0]))
    assert np.isfinite(got).all()
    assert (
        pooling._Gamma.loglik(list(reversed(sibs)), 0.3)(np.array([5.0, 50.0])).tolist()
        == got.tolist()
    )
    ref = []
    for m in (5.0, 50.0):
        from decimal import Decimal

        a, b = Decimal(m) * Decimal.from_float(0.3), Decimal(m)
        ref.append(
            sum(
                decimal_lgamma(Decimal(c.count) + a)
                - decimal_lgamma(a)
                - a * (1 + Decimal(c.exposure) / b).ln()
                - Decimal(c.count) * (b + Decimal(c.exposure)).ln()
                for c in sibs
            )
        )
    assert got[1] - got[0] == pytest.approx(float(ref[1] - ref[0]), rel=1e-12, abs=1e-9)


# ---- strengths held fixed (replicates of the point estimate) ---------------------------


SIBLINGS = ("a", "b", "c")


def bias_lanes():
    return Hierarchy({k: "*" for k in SIBLINGS} | {"*": None})


def resampled_mean(pool, point, strengths, keep, reps=400, seed=11):
    """Mean of the first sibling's pooled value over binomial/Poisson-resampled counts."""
    rng = np.random.default_rng(seed)
    out = []
    for _ in range(reps):
        data = {k: keep(rng, v) for k, v in point.items()}
        out.append(
            pool(data, bias_lanes(), PoolOptions(jeffreys_root=False), strengths)
        )
    return float(np.mean([o.estimates["a"].value for o in out]))


def test_a_given_strength_is_used_exactly_and_marked_frozen_for_both_families():
    data = {"a": Counts(2.0, 20.0), "b": Counts(0.0, 60.0), "c": Counts(1.0, 40.0)}
    for pool, mu in (
        (pool_beta_binomial, 3.0 / 120.0),
        (pool_gamma_poisson, 3.0 / 120.0),
    ):
        out = pool(data, bias_lanes(), PoolOptions(jeffreys_root=False), {"a": 7.0})
        a = out.estimates["a"]
        assert a.value == pytest.approx((2.0 + 7.0 * mu) / (20.0 + 7.0))
        assert (a.prior_source, a.prior_strength) == ("frozen", 7.0)
        assert a.strength_plateau is None and a.strength_interval is None
        assert (
            out.estimates["b"].prior_source == "empirical_bayes"
        )  # absent: fitted as ever


def test_a_frozen_strength_is_the_one_the_point_used_and_changes_nothing_else():
    data = {"a": Counts(2.0, 20.0), "b": Counts(0.0, 60.0), "c": Counts(1.0, 40.0)}
    point = pool_beta_binomial(data, bias_lanes(), PoolOptions(jeffreys_root=False))
    held = {k: e.prior_strength for k, e in point.estimates.items() if e.prior_strength}
    again = pool_beta_binomial(
        data, bias_lanes(), PoolOptions(jeffreys_root=False), held
    )
    for k in SIBLINGS:
        assert again.estimates[k].value == point.estimates[k].value
    d = again.draw(np.random.default_rng(1), 5)
    assert set(d) == set(point.estimates)


def test_refitting_the_share_strength_on_resampled_counts_inflates_it_and_freezing_does_not():
    # one child with 1 large in 20, the rest with none in more: the point shares are small, but a
    # resample that drops the single large deal pushes the fitted strength to its ceiling and back,
    # so the refit is convex in the resampled count
    point = {"a": Counts(1.0, 20.0), "b": Counts(0.0, 60.0), "c": Counts(0.0, 60.0)}
    opts = PoolOptions(jeffreys_root=False)
    base = pool_beta_binomial(point, bias_lanes(), opts)
    held = {k: e.prior_strength for k, e in base.estimates.items() if e.prior_strength}

    def keep(rng, v):
        return Counts(
            float(rng.binomial(int(v.exposure), v.count / v.exposure)), v.exposure
        )

    target = base.estimates["a"].value
    frozen = resampled_mean(pool_beta_binomial, point, held, keep)
    refit = resampled_mean(pool_beta_binomial, point, None, keep)
    assert frozen == pytest.approx(target, rel=0.1)
    assert refit > 1.3 * target


def test_refitting_a_rate_strength_on_resampled_counts_inflates_it_and_freezing_does_not():
    # a small low-rate child beside a large high-rate sibling
    point = {
        "a": Counts(1.0, 12.0),
        "b": Counts(240.0, 240.0),
        "c": Counts(200.0, 200.0),
    }
    opts = PoolOptions(jeffreys_root=False)
    base = pool_gamma_poisson(point, bias_lanes(), opts)
    held = {k: e.prior_strength for k, e in base.estimates.items() if e.prior_strength}

    def keep(rng, v):
        return Counts(float(rng.poisson(v.count)), v.exposure)

    target = base.estimates["a"].value
    frozen = resampled_mean(pool_gamma_poisson, point, held, keep)
    refit = resampled_mean(pool_gamma_poisson, point, None, keep)
    assert frozen == pytest.approx(target, rel=0.1)
    assert refit > 1.3 * target
