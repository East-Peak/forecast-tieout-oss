"""Partial pooling along a declared hierarchy, with the likelihood that fits each kind.

The hierarchy is passed in: child lane -> parent -> ... -> company. Data sits on
the leaves (a node's own evidence is its subtree's total). Pooling runs top-down:
a node is shrunk toward its parent's pooled value with a prior strength `m`,

- probabilities: beta-binomial, posterior mean (k + m p0) / (n + m);
- rates with exposure: gamma-Poisson, posterior mean (y + m r0) / (e + m);
- a mean in dollars: normal on the arithmetic mean, weight on the parent
  tau^-2 / (tau^-2 + se^-2);
- censored incidence: the parent's risk set, scaled to total weight `m`, is added
  to the child's, and the Aalen-Johansen curve is taken on the combination.

`m` is estimated from the sibling group by marginal likelihood (empirical Bayes);
with fewer than `min_siblings` siblings that carry data, a stated fallback is used
and the estimate says so. Every estimate returns its count, exposure, parent and
weight. `draw(rng, n)` draws each parent once per draw and shares it across its
children, so siblings are correlated (a thin lane is not independent of its
sisters).

The parent's value includes the child's own data (a subtree total); for a thin
child that is negligible and for a thick one the weight on the parent is small.
"""

import math
from dataclasses import dataclass, field, replace

import numpy as np

from .incidence import IncidenceEstimate, Sample, aalen_johansen

ROOT_PRIOR = 0.5  # Jeffreys prior at a root, which has no parent above it


# ---- hierarchy -----------------------------------------------------------------------


@dataclass(frozen=True)
class Hierarchy:
    """`parent[node]` is the node's parent, None for a root. A parent need not be listed itself."""

    parent: dict[str, str | None]

    def __post_init__(self):
        full = dict(self.parent)
        for p in list(full.values()):
            if p is not None:
                full.setdefault(p, None)
        for node, first in full.items():
            seen, cur = {node}, first
            while cur is not None:
                if cur in seen:
                    raise ValueError(f"cycle in the hierarchy at {node!r}")
                seen.add(cur)
                cur = full[cur]
        object.__setattr__(self, "parent", full)

    @classmethod
    def by_dimensions(
        cls, lanes, drop_order: tuple[str, ...], root: str = "*"
    ) -> "Hierarchy":
        """Parents from lane keys: drop one dimension at a time, in `drop_order`, up to the root."""
        from engine.harness.contract.keys import lane_key, parse_lane_key

        parent: dict[str, str | None] = {root: None}
        for lane in lanes:
            members = parse_lane_key(lane)
            node = lane
            for dim in drop_order:
                members = {d: m for d, m in members.items() if d != dim}
                up = lane_key(members) if members else root
                if node != up:
                    parent.setdefault(node, up)
                node = up
            parent.setdefault(node, root if node != root else None)
        return cls(parent)

    def nodes(self) -> tuple[str, ...]:
        return tuple(self.parent)

    def roots(self) -> tuple[str, ...]:
        return tuple(n for n, p in self.parent.items() if p is None)

    def children(self, node: str) -> tuple[str, ...]:
        return tuple(n for n, p in self.parent.items() if p == node)

    def chain(self, node: str) -> tuple[str, ...]:
        out = [node]
        while self.parent[out[-1]] is not None:
            out.append(self.parent[out[-1]])
        return tuple(out)

    def topdown(self) -> tuple[str, ...]:
        order = list(self.roots())
        for node in order:
            order.extend(self.children(node))
        return tuple(order)


@dataclass(frozen=True)
class PoolOptions:
    min_siblings: int = 3  # siblings with data needed to estimate the prior strength
    fallback_strength: float = (
        20.0  # beta and incidence: pseudo-observations (the old smoothing)
    )
    fallback_exposure: float = 12.0  # gamma: pseudo-exposure
    fallback_cv: float = (
        0.3  # normal: relative spread of node means around the parent's
    )
    strength: float | None = None  # force the prior strength
    strength_bounds: tuple[float, float] = (0.5, 1e5)
    min_n_variance: int = 5  # a node needs this many deals for its own variance
    min_cv: float = (
        0.05  # floor on a mean's relative spread: identical amounts are not exact
    )
    jeffreys_root: bool = (
        True  # False: the root is the raw ratio (so totals reproduce exactly)
    )


@dataclass(frozen=True)
class Counts:
    """Successes (or events) over trials (or exposure)."""

    count: float
    exposure: float

    def __add__(self, other: "Counts") -> "Counts":
        return Counts(self.count + other.count, self.exposure + other.exposure)


@dataclass(frozen=True)
class Moments:
    n: int
    total: float
    total_sq: float

    @classmethod
    def of(cls, values) -> "Moments":
        v = np.asarray(values, dtype=float)
        return cls(len(v), float(v.sum()), float((v * v).sum()))

    def __add__(self, other: "Moments") -> "Moments":
        return Moments(
            self.n + other.n, self.total + other.total, self.total_sq + other.total_sq
        )

    @property
    def mean(self) -> float:
        return self.total / self.n

    @property
    def var(self) -> float | None:
        if self.n < 2:
            return None
        return max(0.0, (self.total_sq - self.total**2 / self.n) / (self.n - 1))


@dataclass(frozen=True)
class Pooled:
    node: str
    value: float
    count: float
    exposure: float
    parent: str | None
    parent_value: float | None
    weight: float | None  # weight on the parent; None at a root
    prior_strength: float | None
    prior_source: str  # empirical_bayes | fallback | given | none
    sd: float  # posterior sd of the value, given the parent's value
    n_siblings: int = 0


@dataclass(frozen=True)
class PooledSet:
    likelihood: str
    hierarchy: Hierarchy
    estimates: dict[str, Pooled]
    _draw: object = field(repr=False, compare=False, default=None)

    def draw(self, rng: np.random.Generator, n: int) -> dict[str, np.ndarray]:
        """Joint posterior draws: each parent once per draw, shared by its children."""
        return self._draw(rng, n)


# ---- empirical Bayes ---------------------------------------------------------------------


def _golden_max(f, lo: float, hi: float, iters: int = 80) -> float:
    """Maximize a unimodal f on [lo, hi] by golden section."""
    g = (math.sqrt(5) - 1) / 2
    a, b = lo, hi
    c, d = b - g * (b - a), a + g * (b - a)
    fc, fd = f(c), f(d)
    for _ in range(iters):
        if fc > fd:
            b, d, fd = d, c, fc
            c = b - g * (b - a)
            fc = f(c)
        else:
            a, c, fc = c, d, fd
            d = a + g * (b - a)
            fd = f(d)
    return (a + b) / 2


def _strength(
    loglik, siblings: int, fallback: float, options: PoolOptions
) -> tuple[float, str]:
    if options.strength is not None:
        return options.strength, "given"
    if siblings < options.min_siblings:
        return fallback, "fallback"
    lo, hi = options.strength_bounds
    return math.exp(
        _golden_max(lambda x: loglik(math.exp(x)), math.log(lo), math.log(hi))
    ), "empirical_bayes"


def _totals(data: dict, h: Hierarchy, zero) -> dict:
    unknown = set(data) - set(h.nodes())
    if unknown:
        raise ValueError(f"data for nodes outside the hierarchy: {sorted(unknown)}")
    total = {n: data.get(n, zero) for n in h.nodes()}
    for node in reversed(h.topdown()):
        p = h.parent[node]
        if p is not None:
            total[p] = total[p] + total[node]
    return total


# ---- the two count likelihoods -----------------------------------------------------------


class _Beta:
    name = "beta_binomial"

    @staticmethod
    def root_value(c: Counts, jeffreys: bool = True) -> float:
        if not jeffreys:
            return c.count / c.exposure
        return (c.count + ROOT_PRIOR) / (c.exposure + 2 * ROOT_PRIOR)

    @staticmethod
    def root_sd(c: Counts) -> float:
        a, b = c.count + ROOT_PRIOR, c.exposure - c.count + ROOT_PRIOR
        return math.sqrt(a * b / ((a + b) ** 2 * (a + b + 1)))

    @staticmethod
    def loglik(sibs: list[Counts], mu: float):
        mu = min(max(mu, 1e-6), 1 - 1e-6)

        def ll(m: float) -> float:
            a, b = m * mu, m * (1 - mu)
            return sum(
                math.lgamma(c.count + a) + math.lgamma(c.exposure - c.count + b)
                - math.lgamma(c.exposure + m) - math.lgamma(a) - math.lgamma(b) + math.lgamma(m)
                for c in sibs
            )  # fmt: skip

        return ll

    @staticmethod
    def child(c: Counts, mu: float, m: float) -> tuple[float, float, float]:
        a, b = c.count + m * mu, c.exposure - c.count + m * (1 - mu)
        return (
            a / (a + b),
            m / (c.exposure + m),
            math.sqrt(a * b / ((a + b) ** 2 * (a + b + 1))),
        )

    @staticmethod
    def draw_root(rng, c: Counts, size: int):
        return rng.beta(c.count + ROOT_PRIOR, c.exposure - c.count + ROOT_PRIOR, size)

    @staticmethod
    def draw_child(rng, c: Counts, m: float, theta: np.ndarray):
        a = c.count + m * theta
        b = np.maximum(c.exposure - c.count + m * (1 - theta), 1e-9)
        return rng.beta(np.maximum(a, 1e-9), b)

    fallback = staticmethod(lambda o: o.fallback_strength)


class _Gamma:
    name = "gamma_poisson"

    @staticmethod
    def root_value(c: Counts, jeffreys: bool = True) -> float:
        return ((c.count + ROOT_PRIOR) if jeffreys else c.count) / c.exposure

    @staticmethod
    def root_sd(c: Counts) -> float:
        return math.sqrt(c.count + ROOT_PRIOR) / c.exposure

    @staticmethod
    def loglik(sibs: list[Counts], mu: float):
        mu = max(mu, 1e-9)

        def ll(m: float) -> float:
            a, b = m * mu, m
            return sum(
                math.lgamma(c.count + a) - math.lgamma(a)
                + a * math.log(b / (b + c.exposure)) + c.count * math.log(c.exposure / (b + c.exposure))
                for c in sibs
            )  # fmt: skip

        return ll

    @staticmethod
    def child(c: Counts, mu: float, m: float) -> tuple[float, float, float]:
        shape, rate = c.count + m * mu, c.exposure + m
        return shape / rate, m / rate, math.sqrt(shape) / rate

    @staticmethod
    def draw_root(rng, c: Counts, size: int):
        return rng.gamma(c.count + ROOT_PRIOR, 1.0 / c.exposure, size)

    @staticmethod
    def draw_child(rng, c: Counts, m: float, theta: np.ndarray):
        return rng.gamma(np.maximum(c.count + m * theta, 1e-9), 1.0 / (c.exposure + m))

    fallback = staticmethod(lambda o: o.fallback_exposure)


def _pool_counts(
    model, data: dict[str, Counts], h: Hierarchy, options: PoolOptions
) -> PooledSet:
    total = _totals(data, h, Counts(0.0, 0.0))
    est: dict[str, Pooled] = {}
    strength: dict[str, float] = {}
    for node in h.topdown():
        c, p = total[node], h.parent[node]
        if c.exposure <= 0 and p is None:
            continue
        if p is None:
            v = model.root_value(c, options.jeffreys_root)
            est[node] = Pooled(
                node,
                v,
                c.count,
                c.exposure,
                None,
                None,
                None,
                None,
                "none",
                model.root_sd(c),
            )
            continue
        if p not in est:
            continue
        mu = est[p].value
        if c.exposure <= 0:
            est[node] = Pooled(node, mu, 0.0, 0.0, p, mu, 1.0, None, "none", est[p].sd)
            continue
        sibs = [total[s] for s in h.children(p) if total[s].exposure > 0]
        m, source = _strength(
            model.loglik(sibs, mu), len(sibs), model.fallback(options), options
        )
        value, weight, sd = model.child(c, mu, m)
        strength[node] = m
        est[node] = Pooled(
            node, value, c.count, c.exposure, p, mu, weight, m, source, sd, len(sibs)
        )

    def draw(rng: np.random.Generator, size: int) -> dict[str, np.ndarray]:
        out: dict[str, np.ndarray] = {}
        for node in h.topdown():
            if node not in est:
                continue
            p = h.parent[node]
            if p is None:
                out[node] = model.draw_root(rng, total[node], size)
            elif total[node].exposure <= 0:
                out[node] = out[p]
            else:
                out[node] = model.draw_child(rng, total[node], strength[node], out[p])
        return out

    return PooledSet(model.name, h, est, draw)


def pool_beta_binomial(
    data: dict[str, Counts], hierarchy: Hierarchy, options: PoolOptions = PoolOptions()
) -> PooledSet:
    """Probabilities: `Counts(successes, trials)` per node."""
    return _pool_counts(_Beta, data, hierarchy, options)


def pool_gamma_poisson(
    data: dict[str, Counts], hierarchy: Hierarchy, options: PoolOptions = PoolOptions()
) -> PooledSet:
    """Rates with exposure: `Counts(events, exposure)` per node."""
    return _pool_counts(_Gamma, data, hierarchy, options)


# ---- normal on the arithmetic mean -------------------------------------------------------


@dataclass(frozen=True)
class LargeDealRule:
    """A deal is large above `multiple` times the median win of its own segment, when that segment
    has at least `min_count` wins to define a median; otherwise nothing there is called large."""

    multiple: float = 8.0
    min_count: int = 20


@dataclass(frozen=True)
class SizeParts:
    ordinary: Moments
    large: Moments
    threshold: float | None
    segment: str


def split_large(
    values: dict[str, np.ndarray], segment_of, rule: LargeDealRule = LargeDealRule()
) -> dict[str, SizeParts]:
    """Split each lane's won amounts (dollars) into ordinary and large, by its segment's median.
    Together the parts hold every win: nothing is dropped or capped."""
    by_segment: dict[str, list[np.ndarray]] = {}
    for lane, v in values.items():
        by_segment.setdefault(segment_of(lane), []).append(np.asarray(v, float))
    threshold = {}
    for seg, parts in by_segment.items():
        everything = np.concatenate(parts) if parts else np.zeros(0)
        threshold[seg] = (
            rule.multiple * float(np.median(everything))
            if len(everything) >= rule.min_count
            else None
        )
    out = {}
    for lane, raw in values.items():
        v, seg = np.asarray(raw, float), segment_of(lane)
        cut = threshold[seg]
        big = v > cut if cut is not None else np.zeros(len(v), dtype=bool)
        out[lane] = SizeParts(Moments.of(v[~big]), Moments.of(v[big]), cut, seg)
    return out


def pool_normal_mean(
    data: dict[str, Moments], hierarchy: Hierarchy, options: PoolOptions = PoolOptions()
) -> PooledSet:
    """A mean in dollars: node means are normal around the parent's mean with spread tau, which
    is estimated from the siblings (fallback: `fallback_cv` of the parent's mean)."""
    h = hierarchy
    total = _totals(data, h, Moments(0, 0.0, 0.0))
    pairs = [
        (m.mean, m.var)
        for m in total.values()
        if m.n >= options.min_n_variance and m.var
    ]
    cv2 = float(np.mean([v / mean**2 for mean, v in pairs if mean])) if pairs else 0.0

    def se2(m: Moments) -> float:
        own = m.var if m.n >= options.min_n_variance else None
        var = own if own is not None else cv2 * m.mean**2
        return max(var, (options.min_cv * m.mean) ** 2) / m.n

    est: dict[str, Pooled] = {}
    post: dict[str, tuple] = {}  # node -> (data precision, mean, tau2)
    for node in h.topdown():
        m, p = total[node], h.parent[node]
        if m.n == 0 and p is None:
            continue
        if p is None:
            est[node] = Pooled(
                node,
                m.mean,
                m.n,
                m.n,
                None,
                None,
                None,
                None,
                "none",
                math.sqrt(se2(m)),
            )
            post[node] = (1 / se2(m), m.mean, None)
            continue
        if p not in est:
            continue
        mu = est[p].value
        if m.n == 0:
            est[node] = Pooled(node, mu, 0, 0, p, mu, 1.0, None, "none", est[p].sd)
            continue
        sibs = [total[s] for s in h.children(p) if total[s].n > 0]
        if options.strength is None and len(sibs) >= options.min_siblings:
            tau2 = max(0.0, float(np.mean([(s.mean - mu) ** 2 - se2(s) for s in sibs])))
            source = "empirical_bayes"
        else:
            tau2, source = (options.fallback_cv * abs(mu)) ** 2, "fallback"
        prior = 1 / tau2 if tau2 > 0 else math.inf
        precision = 1 / se2(m)
        weight = 1.0 if math.isinf(prior) else prior / (prior + precision)
        value = (
            mu
            if math.isinf(prior)
            else (m.mean * precision + mu * prior) / (prior + precision)
        )
        sd = 0.0 if math.isinf(prior) else math.sqrt(1 / (prior + precision))
        est[node] = Pooled(
            node, value, m.n, m.n, p, mu, weight, tau2, source, sd, len(sibs)
        )
        post[node] = (precision, m.mean, tau2)

    def draw(rng: np.random.Generator, size: int) -> dict[str, np.ndarray]:
        out: dict[str, np.ndarray] = {}
        for node in h.topdown():
            if node not in est:
                continue
            p = h.parent[node]
            if p is not None and total[node].n == 0:
                out[node] = out[p]
                continue
            precision, ybar, tau2 = post[node]
            if p is None:
                out[node] = rng.normal(ybar, 1 / math.sqrt(precision), size)
            elif not tau2:
                out[node] = out[p]
            else:
                prior = 1 / tau2
                mean = (ybar * precision + out[p] * prior) / (prior + precision)
                out[node] = rng.normal(mean, 1 / math.sqrt(prior + precision))
        return out

    return PooledSet("normal_mean", h, est, draw)


# ---- censored incidence ------------------------------------------------------------------


@dataclass(frozen=True, eq=False)
class PooledIncidence:
    """A node's incidence after shrinkage toward its parent. `estimate` is the curve of the
    combined risk set, with its `n`, `effective_n` and `variance` replaced by the node's own:
    the parent's pseudo-observations are a shrinkage device, not information."""

    node: str
    estimate: IncidenceEstimate
    count: float  # the node's own wins
    exposure: float  # the node's own observations (rows)
    parent: str | None
    weight: float | None  # weight on the parent: m / (own units + m)
    prior_strength: float | None
    prior_source: str
    sample: Sample = field(repr=False, default=None)
    own_deals: float = 0.0


@dataclass(frozen=True, eq=False)
class PooledIncidenceSet:
    hierarchy: Hierarchy
    estimates: dict[str, PooledIncidence]


def pool_incidence(
    samples: dict[str, Sample],
    hierarchy: Hierarchy,
    horizon_days: int = 365,
    min_at_risk: int = 5,
    options: PoolOptions = PoolOptions(),
    deals: dict[str, float] | None = None,
) -> PooledIncidenceSet:
    """Shrink censored incidence toward the parent: add the parent's risk set, scaled to total
    weight m, to the child's, and take the Aalen-Johansen curve of the combination. `deals` gives
    each leaf's distinct-deal count (the cluster size), used for the weight and the prior strength."""
    h = hierarchy
    empty = Sample(np.zeros(0, int), np.zeros(0, int))
    total = _totals({k: v.aggregate() for k, v in samples.items()}, h, empty)
    n_deals = _totals(dict(deals or {}), h, 0.0) if deals else None

    def units(node: str) -> float:
        return float(n_deals[node]) if n_deals else total[node].total

    own = {
        n: aalen_johansen(s, horizon_days, min_at_risk, units(n) if n_deals else None)
        for n, s in total.items()
        if s.total > 0
    }

    def shown(pooled: IncidenceEstimate, node: str) -> IncidenceEstimate:
        mine = own.get(node)
        return replace(
            pooled,
            variance=None,
            n=mine.n if mine else 0.0,
            effective_n=mine.effective_n if mine else 0.0,
            n_deals=units(node) if mine else 0.0,
        )

    out: dict[str, PooledIncidence] = {}
    for node in h.topdown():
        s, p = total[node], h.parent[node]
        if s.total <= 0 and p is None:
            continue
        if p is None:
            out[node] = PooledIncidence(
                node, shown(own[node], node), own[node].wins, s.total, None, None, None, "none", s, units(node)
            )  # fmt: skip
            continue
        if p not in out:
            continue
        up = out[p]
        if s.total <= 0:
            out[node] = PooledIncidence(
                node, shown(up.estimate, node), 0.0, 0.0, p, 1.0, None, "none", up.sample, 0.0
            )  # fmt: skip
            continue
        mu = up.estimate.p_win
        sibs = [
            Counts(own[c].p_win * own[c].effective_n, own[c].effective_n)
            for c in h.children(p)
            if c in own and own[c].effective_n > 0
        ]
        m, source = _strength(
            _Beta.loglik(sibs, mu), len(sibs), options.fallback_strength, options
        )
        pooled = s.plus(up.sample.scaled(m))
        fit = aalen_johansen(pooled, horizon_days, min_at_risk)
        if not fit.supported and up.estimate.supported:
            # too little weight to support any day even with the prior: take the parent whole
            out[node] = PooledIncidence(
                node, shown(up.estimate, node), own[node].wins, s.total, p, 1.0, m, "parent", up.sample, units(node)
            )  # fmt: skip
            continue
        out[node] = PooledIncidence(
            node, shown(fit, node), own[node].wins, s.total, p, m / (units(node) + m), m, source, pooled, units(node)
        )  # fmt: skip
    return PooledIncidenceSet(h, out)
