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
from collections.abc import Mapping
from dataclasses import dataclass, field, fields, replace
from functools import partial

import numpy as np

from .incidence import CENSORED, LOSS, WIN, IncidenceEstimate, Sample, aalen_johansen
from .priors import INCIDENCE_INTERVAL_DAYS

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


STRENGTH_CHOICES = ("best", "interval_low", "interval_high")


@dataclass(frozen=True, repr=False)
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
    strength_choice: str = "best"  # best | interval_low | interval_high: which end of a FITTED strength's 95% interval is used
    fit_log: list | None = field(
        default=None, repr=False, compare=False
    )  # every `StrengthFit` made with these options is appended here (a record, never read by a fit)

    def __post_init__(self):
        if self.strength_choice not in STRENGTH_CHOICES:
            raise ValueError(
                f"strength_choice must be one of {STRENGTH_CHOICES}, not {self.strength_choice!r}"
            )

    def __repr__(self) -> str:
        """The default dataclass text, less `strength_choice` while it is "best": an options text (and
        so the fingerprint of a run) is the same as before the choice existed."""
        shown = [
            f"{f.name}={getattr(self, f.name)!r}"
            for f in fields(self)
            if f.name not in ("fit_log", "strength_choice")
            or (f.name == "strength_choice" and self.strength_choice != "best")
        ]
        return f"PoolOptions({', '.join(shown)})"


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
    prior_source: str  # empirical_bayes | fallback | given | frozen | none
    sd: float  # posterior sd of the value, given the parent's value
    n_siblings: int = 0
    strength_at_bound: bool | None = (
        None  # the fitted strength is the lower or upper bound
    )
    strength_plateau: tuple[float, float] | None = (
        None  # strengths the likelihood cannot tell from the best
    )
    strength_interval: tuple[float, float] | None = (
        None  # 95% profile-likelihood interval of the strength
    )
    strength_interval_open: tuple[bool, bool] | None = (
        None  # that interval runs to the (lower, upper) bound
    )
    weight_plateau: tuple[float, float] | None = (
        None  # the parent weight over the plateau (smallest, largest)
    )
    weight_interval: tuple[float, float] | None = None  # ... and over the interval
    prior_choice: str = (
        "best"  # which strength was used: the fitted best or an end of its interval
    )


@dataclass(frozen=True)
class PooledSet:
    likelihood: str
    hierarchy: Hierarchy
    estimates: dict[str, Pooled]
    _draw: object = field(repr=False, compare=False, default=None)
    shrinkage: dict[str, tuple[float, float | None]] = field(
        default_factory=dict, compare=False
    )  # normal means: node -> (precision of its mean, prior variance toward the parent)

    def draw(self, rng: np.random.Generator, n: int) -> dict[str, np.ndarray]:
        """Joint posterior draws: each parent once per draw, shared by its children."""
        return self._draw(rng, n)


# ---- empirical Bayes ---------------------------------------------------------------------


STRENGTH_STEP = 0.01  # the grid's spacing in strength: 1%
STRENGTH_TOLERANCE = (
    1e-6  # log-likelihood differences below this say nothing about the strength
)
PROFILE_INTERVAL_DROP = (
    1.92  # half the chi-square(1) 95% point: the profile-likelihood interval
)
_STIRLING = 20.0  # from here the Stirling series is exact to about 5e-13
_SUPPORTED_COUNT = 1e5  # the float path is accurate to 1e-9 per term for counts and exposures up to this
_SUPPORTED_STRENGTH = (
    1e6  # ... and for strengths up to this; beyond either, the exact path is used
)
_HALF_LOG_TWO_PI = 0.9189385332046727


@dataclass(frozen=True)
class StrengthFit:
    """The prior strength and how well the likelihood pins it down (the diagnostics are None unless fitted)."""

    strength: float
    source: str
    at_bound: bool | None = None  # the selected strength is the upper or lower bound
    plateau: tuple[float, float] | None = (
        None  # grid strengths within the tolerance of the best
    )
    interval: tuple[float, float] | None = (
        None  # grid strengths within 1.92 of the best (95% profile)
    )
    interval_open: tuple[bool, bool] | None = (
        None  # the interval runs to the (lower, upper) bound
    )
    choice: str = (
        "best"  # which strength `strength` is: the best or an end of the interval
    )


def _fit_grid(ll, lo: float, hi: float, source: str = "empirical_bayes") -> StrengthFit:
    """Fit the strength by evaluating the likelihood on the whole fixed grid, 1% apart from `lo` to `hi`.

    The estimate is the LARGEST grid strength whose log-likelihood is within the tolerance of the grid's best.
    Numerically indistinguishable strengths must not be told apart by last-bit noise; the largest is taken
    because it reproduces what the earlier search returned whenever the likelihood rises toward the upper
    bound (the bound itself), so the estimate changes only where the earlier answer was arbitrary.
    The estimate changes under evaluation noise only if a grid point's log-likelihood lies within the
    evaluation error of the band's edge. `ll` takes and returns an array over the grid.
    """
    steps = max(1, math.ceil(math.log(hi / lo) / math.log1p(STRENGTH_STEP)))
    grid = lo * (hi / lo) ** (np.arange(steps + 1) / steps)
    grid[0], grid[-1] = lo, hi
    values = np.broadcast_to(np.asarray(ll(grid), dtype=float), grid.shape)
    best = np.nanmax(values)
    plateau = np.flatnonzero(values >= best - STRENGTH_TOLERANCE)
    interval = np.flatnonzero(values >= best - PROFILE_INTERVAL_DROP)
    chosen = int(plateau[-1])
    return StrengthFit(
        float(grid[chosen]),
        source,
        chosen in (0, steps),
        (float(grid[plateau[0]]), float(grid[plateau[-1]])),
        (float(grid[interval[0]]), float(grid[interval[-1]])),
        (bool(interval[0] == 0), bool(interval[-1] == steps)),
    )


def _stirling(y):
    """lgamma(y) from the Stirling series, for y of 20 or more."""
    series = 1 / (12 * y) - 1 / (360 * y**3) + 1 / (1260 * y**5)
    return (y - 0.5) * np.log(y) - y + _HALF_LOG_TWO_PI + series


def _lgamma(z):
    """lgamma over an array of positive values from the Stirling series, shifted up by recurrence below 20."""
    z = np.asarray(z, dtype=float)
    out = np.empty(z.shape)
    big = z >= _STIRLING
    out[big] = _stirling(z[big])
    low = z[~big]
    prod = low.copy()
    for j in range(1, 20):
        prod *= low + j
    out[~big] = _stirling(low + 20.0) - np.log(prod)
    return out


def _rise(x, n):
    """lgamma(x + n) - lgamma(x) for x > 0 and n >= 0 (arrays broadcast), without the cancellation of
    two large lgamma values: the difference of the Stirling series from x of 20, else the series less
    lgamma(x). Accurate to 1e-9 for counts and exposures up to `_SUPPORTED_COUNT`; the strengths x up to
    `_SUPPORTED_STRENGTH`; the likelihood uses the exact path outside that."""
    x, n = np.broadcast_arrays(np.asarray(x, dtype=float), np.asarray(n, dtype=float))
    y = x + n
    out = np.empty(x.shape)
    big = x >= _STIRLING
    xb, nb, yb = x[big], n[big], y[big]
    series = (1 / yb - 1 / xb) / 12 - (1 / yb**3 - 1 / xb**3) / 360
    series += (1 / yb**5 - 1 / xb**5) / 1260
    out[big] = (xb - 0.5) * np.log1p(nb / xb) + nb * np.log(yb) - nb + series
    out[~big] = _lgamma(y[~big]) - _lgamma(x[~big])
    return out


_BERNOULLI = (
    (1, 12), (-1, 360), (1, 1260), (-1, 1680), (1, 1188), (-691, 360360), (1, 156), (-3617, 122400),
)  # fmt: skip


def _lgamma_exact(z):
    """lgamma of a positive Decimal to about 40 digits: the Stirling series after shifting above 60."""
    from decimal import Decimal

    prod, k = Decimal(1), 0
    while z + k < 60:
        prod *= z + k
        k += 1
    y = z + k
    series = sum(
        Decimal(num) / (Decimal(den) * y ** (2 * i + 1))
        for i, (num, den) in enumerate(_BERNOULLI)
    )
    half = Decimal(
        "0.918938533204672741780329736405617639861397473637783412817151540482765695927260397694743298635954197"
    )
    return (y - Decimal("0.5")) * y.ln() - y + half + series - prod.ln()


def _rise_exact(x, n):
    return _lgamma_exact(x + n) - _lgamma_exact(x)


class _Float:
    rise = staticmethod(_rise)
    log = staticmethod(np.log)
    log1p = staticmethod(np.log1p)
    number = staticmethod(float)
    dtype = float


class _Exact:
    rise = staticmethod(np.frompyfunc(_rise_exact, 2, 1))
    log = staticmethod(np.frompyfunc(lambda v: v.ln(), 1, 1))
    log1p = staticmethod(np.frompyfunc(lambda v: (1 + v).ln(), 1, 1))
    dtype = object

    @staticmethod
    def number(v):
        from decimal import Decimal

        return Decimal(float(v))


def _centered_loglik(sibs: list["Counts"], mu: float, terms, ref: float, trials: bool):
    """The log-likelihood of the strength over an array of strengths, up to a constant: each sibling's
    term less its value at `ref` (strength-independent pieces drop out before summing), summed over the
    siblings in a canonical order so the sum cannot differ by platform or by the order they came in."""
    sibs = sorted(sibs, key=lambda c: (c.count, c.exposure))

    def ll(m):
        scalar = np.ndim(m) == 0
        m = np.atleast_1d(np.asarray(m, dtype=float))
        c = np.array([[s.count] for s in sibs], dtype=float).reshape(-1, 1)
        e = np.array([[s.exposure] for s in sibs], dtype=float).reshape(-1, 1)
        supported = (
            (c >= 0).all()
            and (e > 0).all()
            and (c <= _SUPPORTED_COUNT).all()
            and (e <= _SUPPORTED_COUNT).all()
            and (e >= c).all() >= trials
            and m.max() <= _SUPPORTED_STRENGTH
        )
        be = _Float if supported else _Exact
        if supported:
            cc, ee, mm, rr, mu_ = c, e, m, np.array([ref]), mu
        else:
            conv = np.vectorize(be.number, otypes=[object])
            cc, ee, mm, rr, mu_ = conv(c), conv(e), conv(m), conv([ref]), be.number(mu)
        t = terms(be, cc, ee, mu_, mm) - terms(be, cc, ee, mu_, rr)
        total = t.sum(axis=0)
        out = np.array([float(v) for v in total]) if not supported else total
        return float(out[0]) if scalar else out

    return ll


def _beta_terms(be, c, e, mu, m):
    return be.rise(m * mu, c) + be.rise(m * (1 - mu), e - c) - be.rise(m, e)


def _gamma_terms(be, c, e, mu, m):
    return be.rise(m * mu, c) - m * mu * be.log1p(e / m) - c * be.log(m + e)


def _weights(strengths: tuple[float, float] | None, exposure: float):
    """The parent weight m / (exposure + m) at each end of a strength range."""
    return None if strengths is None else tuple(m / (exposure + m) for m in strengths)


def _strength_fit(
    loglik, siblings: int, fallback: float, options: PoolOptions
) -> StrengthFit:
    """The strength at a node. A fitted one is the best, or an end of its own 95% interval when the options
    say so; the interval is fitted around the parent value the caller passes, which in a pooled hierarchy
    is the parent's already-chosen value, so a descendant's endpoint is that of the interval fitted given the
    moved parent, not the endpoint its best run recorded."""
    if options.strength is not None:
        fit = StrengthFit(options.strength, "given")
    elif siblings < options.min_siblings:
        fit = StrengthFit(fallback, "fallback")
    else:
        fit = _fit_grid(loglik, *options.strength_bounds)
        if options.strength_choice != "best":
            end = 0 if options.strength_choice == "interval_low" else 1
            fit = replace(
                fit, strength=fit.interval[end], choice=options.strength_choice
            )
    if options.fit_log is not None:
        options.fit_log.append(fit)
    return fit


def _strength(
    loglik,
    siblings: int,
    fallback: float,
    options: PoolOptions,
    record: list | None = None,
) -> tuple[float, str]:
    """The strength and its source; the whole `StrengthFit` is appended to `record` when one is given."""
    fit = _strength_fit(loglik, siblings, fallback, options)
    if record is not None:
        record.append(fit)
    return fit.strength, fit.source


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
        return _centered_loglik(
            sibs, min(max(mu, 1e-6), 1 - 1e-6), _beta_terms, 1.0, True
        )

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
        return _centered_loglik(sibs, max(mu, 1e-9), _gamma_terms, 1.0, False)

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
    model,
    data: dict[str, Counts],
    h: Hierarchy,
    options: PoolOptions,
    strengths: Mapping[str, float] | None = None,
) -> PooledSet:
    """Pool counts down the hierarchy. A node named in `strengths` takes that prior strength as given
    (source "frozen", no plateau or interval); any other node fits its own."""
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
        if strengths is not None and node in strengths:
            m = strengths[node]
            value, weight, sd = model.child(c, mu, m)
            strength[node] = m
            est[node] = Pooled(
                node, value, c.count, c.exposure, p, mu, weight, m, "frozen", sd, len(sibs),
            )  # fmt: skip
            continue
        fit = _strength_fit(
            model.loglik(sibs, mu), len(sibs), model.fallback(options), options
        )
        m, source = fit.strength, fit.source
        value, weight, sd = model.child(c, mu, m)
        strength[node] = m
        est[node] = Pooled(
            node, value, c.count, c.exposure, p, mu, weight, m, source, sd, len(sibs),
            fit.at_bound, fit.plateau, fit.interval, fit.interval_open, _weights(fit.plateau, c.exposure), _weights(fit.interval, c.exposure), fit.choice,
        )  # fmt: skip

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
    data: dict[str, Counts],
    hierarchy: Hierarchy,
    options: PoolOptions = PoolOptions(),
    strengths: Mapping[str, float] | None = None,
) -> PooledSet:
    """Probabilities: `Counts(successes, trials)` per node; `strengths` holds nodes' prior strengths fixed."""
    return _pool_counts(_Beta, data, hierarchy, options, strengths)


def pool_gamma_poisson(
    data: dict[str, Counts],
    hierarchy: Hierarchy,
    options: PoolOptions = PoolOptions(),
    strengths: Mapping[str, float] | None = None,
) -> PooledSet:
    """Rates with exposure: `Counts(events, exposure)` per node; `strengths` holds nodes' prior strengths fixed."""
    return _pool_counts(_Gamma, data, hierarchy, options, strengths)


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


def large_thresholds(
    values: dict[str, np.ndarray], segment_of, rule: LargeDealRule = LargeDealRule()
) -> dict[str, float | None]:
    """Each segment's large-deal threshold in dollars: `multiple` times the median win, or None
    when the segment has fewer than `min_count` wins to define a median."""
    by_segment: dict[str, list[np.ndarray]] = {}
    for lane, v in values.items():
        by_segment.setdefault(segment_of(lane), []).append(np.asarray(v, float))
    out = {}
    for seg, parts in by_segment.items():
        everything = np.concatenate(parts) if parts else np.zeros(0)
        out[seg] = (
            rule.multiple * float(np.median(everything))
            if len(everything) >= rule.min_count
            else None
        )
    return out


def split_large(
    values: dict[str, np.ndarray],
    segment_of,
    rule: LargeDealRule = LargeDealRule(),
    thresholds: dict[str, float | None] | None = None,
) -> dict[str, SizeParts]:
    """Split each lane's won amounts (dollars) into ordinary and large, by its segment's median.
    Together the parts hold every win: nothing is dropped or capped. `thresholds` fixes the cut
    per segment (a replicate classifies its resampled wins by the point estimate's cuts, so that
    which segments have a large-deal component does not change with the resample)."""
    threshold = (
        large_thresholds(values, segment_of, rule) if thresholds is None else thresholds
    )
    out = {}
    for lane, raw in values.items():
        v, seg = np.asarray(raw, float), segment_of(lane)
        cut = threshold.get(seg)
        big = v > cut if cut is not None else np.zeros(len(v), dtype=bool)
        out[lane] = SizeParts(Moments.of(v[~big]), Moments.of(v[big]), cut, seg)
    return out


def pool_normal_mean(
    data: dict[str, Moments],
    hierarchy: Hierarchy,
    options: PoolOptions = PoolOptions(),
    frozen: dict[str, tuple[float, float | None]] | None = None,
) -> PooledSet:
    """A mean in dollars: node means are normal around the parent's mean with spread tau, which
    is estimated from the siblings (fallback: `fallback_cv` of the parent's mean).

    `frozen` is the `shrinkage` of an earlier fit of the same nodes (the point estimate): where it
    names a node, that node's precision and tau stand in for the ones this data would give. A
    replicate then moves each mean by its resampled data alone. Re-deriving the weight from the
    resample's own spread would let a replicate that happens to miss a lane's one outlier trust the
    lane far more than the point does, and the replicates would average above it."""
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

    frozen = frozen or {}
    est: dict[str, Pooled] = {}
    post: dict[str, tuple] = {}  # node -> (data precision, mean, tau2)
    shrinkage: dict[str, tuple[float, float | None]] = {}
    for node in h.topdown():
        m, p = total[node], h.parent[node]
        if m.n == 0 and p is None:
            continue
        if p is None:
            precision = frozen[node][0] if node in frozen else 1 / se2(m)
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
                math.sqrt(1 / precision),
            )
            post[node] = (precision, m.mean, None)
            shrinkage[node] = (precision, None)
            continue
        if p not in est:
            continue
        mu = est[p].value
        if m.n == 0:
            est[node] = Pooled(node, mu, 0, 0, p, mu, 1.0, None, "none", est[p].sd)
            continue
        precision = frozen[node][0] if node in frozen else 1 / se2(m)
        sibs = [total[s] for s in h.children(p) if total[s].n > 0]
        if node in frozen:
            tau2, source = frozen[node][1], "frozen"
        elif options.strength is None and len(sibs) >= options.min_siblings:
            tau2 = max(0.0, float(np.mean([(s.mean - mu) ** 2 - se2(s) for s in sibs])))
            source = "empirical_bayes"
        else:
            tau2, source = (options.fallback_cv * abs(mu)) ** 2, "fallback"
        prior = 1 / tau2 if tau2 > 0 else math.inf
        shrinkage[node] = (precision, tau2)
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

    return PooledSet("normal_mean", h, est, draw, shrinkage)


# ---- censored incidence ------------------------------------------------------------------


@dataclass(frozen=True, eq=False)
class PooledIncidence:
    """A node's incidence after shrinkage toward its parent. `estimate` is the curve of the
    combined risk set, with its `n`, `effective_n` and `variance` replaced by the node's own:
    the parent's pseudo-observations are a shrinkage device, not information. `weight` and
    `prior_strength` summarize the per-interval strengths at the node's own events. `notes` say
    where a strength was borrowed from a neighbouring interval or from the win-probability fit."""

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
    notes: tuple[str, ...] = ()
    strength_at_bound: bool | None = (
        None  # a fitted interval's strength is the lower or upper bound
    )
    strength_plateau: tuple[float, float] | None = (
        None  # `prior_strength` taken at each interval's plateau ends
    )
    strength_interval: tuple[float, float] | None = (
        None  # ... and at the ends of its 95% profile interval
    )
    strength_interval_open: tuple[bool, bool] | None = (
        None  # a fitted interval is unbounded below, above
    )
    weight_plateau: tuple[float, float] | None = (
        None  # `weight` over the plateau (smallest, largest)
    )
    weight_interval: tuple[float, float] | None = None  # ... and over the interval
    prior_choice: str = (
        "best"  # which strength was used: the fitted best or an end of its interval
    )


@dataclass(frozen=True, eq=False)
class PooledIncidenceSet:
    hierarchy: Hierarchy
    estimates: dict[str, PooledIncidence]


def _daily(sample: Sample, size: int):
    """At risk at the start of each day, and the wins, losses and censorings that end on it."""
    t, e, w = sample.time, sample.event, sample.weight
    ends = np.bincount(t, w, minlength=size)[:size]
    at_risk = float(w.sum()) - np.concatenate(([0.0], np.cumsum(ends)[:-1]))
    count = lambda ev: np.bincount(t[e == ev], w[e == ev], minlength=size)[:size]
    return at_risk, count(WIN), count(LOSS), count(CENSORED)


def _interval_counts(sample: Sample, size: int, days: int):
    """Per interval of `days`: exposure (at risk at its start less half those censored in it)
    and the events of each cause in it."""
    at_risk, d_win, d_loss, cens = _daily(sample, size)
    edges = np.arange(0, size, days)
    sums = lambda x: np.add.reduceat(x, edges)
    return at_risk[edges] - sums(cens) / 2, sums(d_win), sums(d_loss)


def _interval_strengths(
    siblings: list[Sample],
    parent: Sample,
    size: int,
    fallback_fit,
    options: PoolOptions,
    fits: dict | None = None,
):
    """Prior strength for each cause (win, loss) and interval of `INCIDENCE_INTERVAL_DAYS`, fitted
    by the beta-binomial on the siblings' own interval hazards around the parent's. An interval
    with too few siblings or no events to fit borrows the neighbouring interval's (the earlier
    one first), then the win-probability strength; every borrowing is returned as a note."""
    days = INCIDENCE_INTERVAL_DAYS
    k = -(-size // days)
    sib = [_interval_counts(s, size, days) for s in siblings]
    par = _interval_counts(parent, size, days)
    out = np.full((2, k), np.nan)
    for c in (0, 1):
        for j in range(k):
            rows = [
                Counts(float(x[1 + c][j]), float(x[0][j])) for x in sib if x[0][j] > 0
            ]
            mu = par[1 + c][j] / par[0][j] if par[0][j] > 0 else 0.0
            if options.strength is not None:
                out[c, j] = options.strength
            elif len(rows) >= options.min_siblings and sum(r.count for r in rows) > 0:
                record: list = []
                out[c, j] = _strength(
                    _Beta.loglik(rows, mu),
                    len(rows),
                    options.fallback_strength,
                    options,
                    record,
                )[0]
                if fits is not None and record:
                    fits[c, j] = record[0]
    notes = []
    for c, cause in enumerate(("win", "loss")):
        seen = np.flatnonzero(
            ~np.isnan(out[c])
        )  # the fitted ones, frozen before filling
        for j in range(k):
            if not np.isnan(out[c, j]):
                continue
            if len(seen):
                src = int(seen[np.argmin(np.abs(seen - j) + 1e-3 * (seen > j))])
                out[c, j] = out[c, src]
                if fits is not None and (c, src) in fits:
                    fits[c, j] = fits[c, src]
                notes.append(
                    f"{cause} strength for days {j * days}-{(j + 1) * days - 1} borrowed from days {src * days}-{(src + 1) * days - 1}: too few siblings or events to fit"
                )
            else:
                fit = fallback_fit()
                if not isinstance(fit, StrengthFit):
                    fit = StrengthFit(float(fit), "fallback")
                out[c, j] = fit.strength
                if fits is not None and fit.interval is not None:
                    fits[c, j] = fit
                notes.append(
                    f"{cause} strength for days {j * days}-{(j + 1) * days - 1} is the win-probability fit: no interval had siblings and events to fit"
                )
    return out, tuple(notes)


def _geometric_by_events(grid: np.ndarray, events: np.ndarray, mass: float) -> float:
    """The strengths of the two causes, averaged, then averaged over the intervals by their events."""
    if mass > 0:
        return float(np.exp((np.log(grid.mean(axis=0)) * events).sum() / mass))
    return float(grid.mean())


def _incidence_diagnostics(
    fits: dict, strength: np.ndarray, summary, units: float
) -> tuple:
    """(at bound, plateau, interval, interval open, weight plateau, weight interval) of the pooled
    strength, from the per-interval fits: each end summarized as the strength itself is; all None when
    no interval was fitted here."""
    if not fits:
        return (None,) * 6

    def ends(field: str) -> tuple[float, float]:
        low, high = strength.copy(), strength.copy()
        for (c, j), fit in fits.items():
            low[c, j], high[c, j] = getattr(fit, field)
        return summary(low), summary(high)

    plateau, interval = ends("plateau"), ends("interval")
    return (
        any(f.at_bound for f in fits.values()),
        plateau,
        interval,
        (
            any(f.interval_open[0] for f in fits.values()),
            any(f.interval_open[1] for f in fits.values()),
        ),
        _weights(plateau, units),
        _weights(interval, units),
    )


def _combine(child: Sample, up: Sample, strength: np.ndarray, min_at_risk: int):
    """Daily cause-specific hazards of the child's events plus the parent's, whose risk set is
    scaled to the interval's strength for each cause; returned as an equivalent weighted sample
    (the pooled curve's own risk set, supported while the child's at-risk plus the pseudo at-risk
    reaches `min_at_risk`) so that children of this node pool toward it in turn."""
    size = max(int(child.time.max()), int(up.time.max())) + 1
    days = INCIDENCE_INTERVAL_DAYS
    at_c, dw_c, dl_c, _ = _daily(child, size)
    at_p, dw_p, dl_p, _ = _daily(up, size)
    k_w, k_l = (np.repeat(strength[c], days)[:size] for c in (0, 1))
    share = at_p / max(
        float(up.weight.sum()), 1e-12
    )  # parent's risk set per unit of strength
    with np.errstate(divide="ignore", invalid="ignore"):
        pw = np.where(at_p > 0, dw_p / np.where(at_p > 0, at_p, 1.0), 0.0)
        pl = np.where(at_p > 0, dl_p / np.where(at_p > 0, at_p, 1.0), 0.0)
        h_w = (dw_c + k_w * share * pw) / (at_c + k_w * share)
        h_l = (dl_c + k_l * share * pl) / (at_c + k_l * share)
    h_w, h_l = np.nan_to_num(h_w), np.nan_to_num(h_l)
    total = h_w + h_l
    scale = np.where(total > 1.0, 1.0 / np.maximum(total, 1e-12), 1.0)
    h_w, h_l = h_w * scale, h_l * scale
    reach = at_c + np.maximum(k_w, k_l) * share
    ok = np.flatnonzero(reach >= min_at_risk)
    if len(ok) == 0:
        return None
    end = int(ok[-1])
    surv = np.cumprod(1.0 - h_w - h_l)
    before = np.concatenate(([1.0], surv[:-1]))
    cohort = (min_at_risk + 1.0) / max(float(before[end]), 1e-12)
    days_ = np.arange(end + 1)
    rows_t, rows_e, rows_w = [], [], []
    for event, h in ((WIN, h_w), (LOSS, h_l)):
        weight = cohort * before[: end + 1] * h[: end + 1]
        keep = weight > 0
        rows_t.append(days_[keep])
        rows_e.append(np.full(int(keep.sum()), event))
        rows_w.append(weight[keep])
    rows_t.append(np.array([end]))
    rows_e.append(np.array([CENSORED]))
    rows_w.append(np.array([cohort * surv[end]]))
    return Sample(
        np.concatenate(rows_t), np.concatenate(rows_e), np.concatenate(rows_w)
    ).aggregate()


def _win_probability_strength(siblings, mu: float, options: PoolOptions) -> StrengthFit:
    """One fit on the siblings' eventual win probabilities (the last fallback): the whole `StrengthFit`,
    so a node that rests on it reports its choice and interval."""
    counts = [Counts(e.p_win * e.effective_n, e.effective_n) for e in siblings]
    return _strength_fit(
        _Beta.loglik(counts, mu), len(counts), options.fallback_strength, options
    )


def pool_incidence(
    samples: dict[str, Sample],
    hierarchy: Hierarchy,
    horizon_days: int = 365,
    min_at_risk: int = 5,
    options: PoolOptions = PoolOptions(),
    deals: dict[str, float] | None = None,
) -> PooledIncidenceSet:
    """Shrink censored incidence toward the parent, each cause and each interval of
    `INCIDENCE_INTERVAL_DAYS` on its own: the parent's risk set, scaled to that interval's
    strength, is added to the child's and the Aalen-Johansen curve is taken. The strength is the
    beta-binomial empirical-Bayes fit on the siblings' own hazards in that interval, so a lane
    keeps a timing its siblings do not share and pools one they do. `deals` gives each leaf's
    distinct-deal count (the cluster size), used for the weight."""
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
        sibs = [c for c in h.children(p) if c in own and own[c].effective_n > 0]

        size = max(int(s.time.max()), int(up.sample.time.max())) + 1
        fits: dict = {}
        strength, notes = _interval_strengths(
            [total[c] for c in sibs],
            up.sample,
            size,
            partial(
                _win_probability_strength,
                [own[c] for c in sibs],
                up.estimate.p_win,
                options,
            ),
            options,
            fits,
        )
        pooled = _combine(s, up.sample, strength, min_at_risk)
        fit = aalen_johansen(pooled, horizon_days, min_at_risk) if pooled else None
        if fit is None or (not fit.supported and up.estimate.supported):
            # too little weight to support any day even with the prior: take the parent whole
            out[node] = PooledIncidence(
                node, shown(up.estimate, node), own[node].wins, s.total, p, 1.0, None, "parent", up.sample, units(node), notes
            )  # fmt: skip
            continue
        at_risk, d_win, d_loss, _ = _daily(
            s, strength.shape[1] * INCIDENCE_INTERVAL_DAYS
        )
        events = np.add.reduceat(
            d_win + d_loss, np.arange(0, len(at_risk), INCIDENCE_INTERVAL_DAYS)
        )
        mass = events.sum()

        summary = partial(_geometric_by_events, events=events, mass=mass)
        m = summary(strength)
        diagnostics = _incidence_diagnostics(fits, strength, summary, units(node))
        source = (
            "given" if options.strength is not None else "empirical_bayes_by_interval"
        )
        out[node] = PooledIncidence(
            node, shown(fit, node), own[node].wins, s.total, p, m / (units(node) + m), m, source, pooled, units(node), notes, *diagnostics,
            next((f.choice for f in fits.values() if f.choice != "best"), "best"),
        )  # fmt: skip
    return PooledIncidenceSet(h, out)
