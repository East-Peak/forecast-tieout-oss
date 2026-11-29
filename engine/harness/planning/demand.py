"""The future level of a lane's demand: a damped trend times month-of-year factors, or the trailing level.

Per lane, on its monthly history as known at K (the newest, still-arriving months left out):

* The trend model is a Poisson log-linear fit, `log mu = a + b (t - ref)/12 + month factor`; the
  month factors need two full years. A lane too thin to carry its own slope (fewer than a declared
  number of months or events) takes the slope, factors and model choice of its team's lanes pooled,
  then of all lanes, and keeps only its own level.
* The level model is the trailing twelve months' level times the same factors, no growth.
* The choice between them is a rolling-origin check on the series itself: fit on the months up to
  an origin, forecast the next twelve months' total, compare with what happened; the model with the
  smaller mean absolute percentage error wins. Too few origins and the pooled series chooses.
* The annual growth applies in full until a year past the newest closed month and at a declared
  fraction thereafter. A forecast month's volume is `level x exp(damped growth) x factor`.
* The yearly shock: the spread of whole-year residuals around the fitted trend, net of Poisson
  noise, pooled across lanes (a stated prior under three years). One lognormal draw per future
  fiscal year, shared by every lane, is applied by the engine in a simulation.

A replicate fit takes block-resampled months (the convention of `estimate_draws`); the model
choice and the shock scale come from the history itself and are held fixed across replicates.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache

import numpy as np

from . import priors
from .assumptions import DemandTrend

MONTHS_AHEAD = 12


def ordinal(label: str) -> int:
    return int(label[:4]) * 12 + int(label[5:7]) - 1


def _design(t: np.ndarray, ref: int, season: bool) -> np.ndarray:
    cols = [np.ones(len(t)), (t - ref) / 12.0]
    if season:
        cm = t % 12
        dummies = np.zeros((len(t), 11))
        for m in range(11):
            dummies[cm == m, m] = 1.0
        dummies[
            cm == 11
        ] = -1.0  # sum-to-zero coding: the factors have geometric mean 1
        return np.column_stack([*cols, dummies])
    return np.column_stack(cols)


def _poisson(X: np.ndarray, y: np.ndarray, iters: int = 25) -> np.ndarray:
    beta = np.zeros(X.shape[1])
    beta[0] = np.log(max(float(y.mean()), 0.5))
    ridge = 1e-6 * np.eye(X.shape[1])
    for _ in range(iters):
        eta = np.clip(X @ beta, -30.0, 30.0)
        mu = np.exp(eta)
        z = eta + (y - mu) / mu
        new = np.linalg.solve(X.T @ (X * mu[:, None]) + ridge, X.T @ (mu * z))
        done = float(np.abs(new - beta).max()) < 1e-8
        beta = new
        if done:
            break
    return beta


@dataclass(frozen=True)
class _Fit:
    level: float  # deseasonalized monthly volume at ref
    growth: float  # annual log growth
    factors: np.ndarray  # 12, January first, mean 1


def _fit(t: np.ndarray, y: np.ndarray, ref: int) -> _Fit:
    """Poisson trend (and month-of-year factors given two full years) on months `t`."""
    season = len(t) >= priors.DEMAND_SEASONAL_MIN_MONTHS
    if float(y.sum()) <= 0:
        return _Fit(0.0, 0.0, np.ones(12))
    beta = _poisson(_design(t, ref, season), y)
    s = np.zeros(12)
    if season:
        s[:11] = beta[2:]
        s[11] = -beta[2:].sum()
    factors = np.exp(s)
    mean = float(factors.mean())
    cap = priors.DEMAND_MAX_ANNUAL_LOG_GROWTH
    return _Fit(
        float(np.exp(beta[0])) * mean,
        float(np.clip(beta[1], -cap, cap)),
        factors / mean,
    )


def _level_at(t, y, factors, growth, ref) -> float:
    """Level at `ref` from months `t`: observed volume over what a unit level would have produced."""
    unit = factors[t % 12] * np.exp(growth * (t - ref) / 12.0)
    return float(y.sum() / unit.sum()) if unit.sum() > 0 else 0.0


def _years(ref, full_until, damping, t) -> np.ndarray:
    """Years of growth accrued by month `t`: in full until `full_until`, damped after."""
    u = (np.asarray(t) - ref) / 12.0
    full = (full_until - ref) / 12.0
    return np.minimum(u, full) + damping * np.maximum(u - full, 0.0)


def _path(level, growth, ref, full_until, damping, factors, t) -> np.ndarray:
    cum = growth * _years(ref, full_until, damping, t)
    return level * np.exp(cum) * factors[np.asarray(t) % 12]


def rolling_origin(
    t: np.ndarray, y: np.ndarray
) -> tuple[float | None, float | None, int]:
    """Mean one-year-ahead absolute percentage error of the trend model and of the trailing level
    over the origins the series allows, and how many there are. `t` are distinct, sorted months."""
    present = dict(zip(t.tolist(), y.tolist(), strict=True))
    err_trend, err_level = [], []
    for origin in t.tolist():
        ahead = range(origin + 1, origin + MONTHS_AHEAD + 1)
        train = t[t <= origin]
        if len(train) < priors.DEMAND_MIN_TRAIN_MONTHS or any(
            m not in present for m in ahead
        ):
            continue
        actual = sum(present[m] for m in ahead)
        if actual <= 0:
            continue
        ty = y[: len(train)]
        fit = _fit(train, ty, origin)
        recent = train > origin - 12
        ahead_t = np.array(list(ahead))
        trend = _path(
            fit.level, fit.growth, origin, origin + 12, 1.0, fit.factors, ahead_t
        )
        level = _level_at(train[recent], ty[recent], fit.factors, 0.0, origin)
        flat = _path(level, 0.0, origin, origin + 12, 1.0, fit.factors, ahead_t)
        err_trend.append(abs(trend.sum() - actual) / actual)
        err_level.append(abs(flat.sum() - actual) / actual)
    if not err_trend:
        return None, None, 0
    return float(np.mean(err_trend)), float(np.mean(err_level)), len(err_trend)


@dataclass(frozen=True)
class _Plan:
    source: str  # "lane", "team", "all lanes" or "none"
    pool: int | None  # team index when pooled to the team
    choice: str
    choice_source: str
    err_trend: float | None
    err_level: float | None
    n_origins: int
    cov: tuple[float, float, float] = (
        0.0,
        0.0,
        0.0,
    )  # level, level-growth, growth (log scale)


def _enough(y: np.ndarray, ok: np.ndarray) -> bool:
    return (
        int(ok.sum()) >= priors.DEMAND_MIN_LANE_MONTHS
        and float(y[ok].sum()) >= priors.DEMAND_MIN_LANE_EVENTS
    )


def _choose(t, y) -> tuple[str, float | None, float | None, int]:
    et, el, n = rolling_origin(t, y)
    if n < priors.DEMAND_MIN_ORIGINS:
        return "", et, el, n
    return ("trend" if et < el else "level"), et, el, n


def _series(volumes, ok, members):
    """Summed volume over `members` and the months in which all of them are known."""
    return volumes[members].sum(axis=0), ok[members].all(axis=0)


def _parameter_cov(y, ords, sel, sigma) -> tuple[float, float, float]:
    """Covariance of (level at ref, annual growth) from the whole years of the series: a line
    through the years' log totals with the year-level scatter `sigma` (plus Poisson noise of a
    year's total). Under two whole years only the level's variance is known; growth gets the same."""
    ref = int(ords[sel[-1]])
    t, tot = ords[sel], y[sel]
    years = []
    for k in range(len(sel) // 12):
        block = (t > ref - 12 * (k + 1)) & (t <= ref - 12 * k)
        if block.sum() < 12:
            break
        years.append(float(tot[block].sum()))
    if not years or min(years) <= 0:
        return (sigma**2, 0.0, sigma**2)
    s2 = sigma**2 + float(np.mean([1.0 / v for v in years]))
    if len(years) < 2:
        return (s2, 0.0, s2)
    X = np.column_stack([np.ones(len(years)), -(np.arange(len(years)) + 0.5)])
    c = s2 * np.linalg.inv(X.T @ X)
    return (float(c[0, 0]), float(c[0, 1]), float(c[1, 1]))


def _plan_all(volumes, ok, ords, lane_team, history) -> tuple[list[_Plan], float]:
    L = volumes.shape[0]
    hist = np.array(sorted(history), dtype=int)
    groups = {"all lanes": np.arange(L)}
    for k in sorted(set(lane_team)):
        groups[k] = np.flatnonzero(lane_team == k)
    pooled = {}
    for name, members in groups.items():
        y, good = _series(volumes, ok, members)
        sel = hist[good[hist]]
        pooled[name] = (y, good, sel, _enough(y, good) and len(sel) > 0)
    plans: list[_Plan] = []
    own_ok = [_enough(volumes[i], ok[i]) and bool(ok[i][hist].any()) for i in range(L)]
    sigma = _shock_sigma(volumes, ok, ords, hist, own_ok)
    for i in range(L):
        y, good = volumes[i], ok[i]
        sel = hist[good[hist]]
        own = own_ok[i] and len(sel) > 0
        order: list[tuple[str, str | int, np.ndarray, np.ndarray, np.ndarray]] = []
        if own:
            order.append(("lane", i, y, good, sel))
        for name in (lane_team[i], "all lanes"):
            py, pg, ps, p_ok = pooled[name]
            if p_ok:
                order.append(
                    ("all lanes" if name == "all lanes" else "team", name, py, pg, ps)
                )
        if not order:
            plans.append(_Plan("none", None, "level", "default", None, None, 0))
            continue
        src, key, py, pg, ps = order[0]
        pool = key if src == "team" else None
        t = ords[ps]
        choice, et, el, n = _choose(t, py[ps])
        where = src
        if not choice:  # too few origins on this series: the pooled series chooses
            for src2, _key2, py2, _pg2, ps2 in order[1:]:
                c2, et2, el2, n2 = _choose(ords[ps2], py2[ps2])
                if c2:
                    choice, et, el, n, where = c2, et2, el2, n2, src2
                    break
            else:
                # No series has the origins to choose: take the trend of all lanes pooled, the
                # series with the most events, which keeps only the lane's own level.
                choice, where, et, el, n = "trend", "default", None, None, 0
                if pooled["all lanes"][3]:
                    src, pool = "all lanes", None
                    py, _pg, ps, _ok = pooled["all lanes"]
        plans.append(
            _Plan(
                src, pool, choice, where, et, el, n, _parameter_cov(py, ords, ps, sigma)
            )
        )
    return plans, sigma


def _shock_sigma(volumes, ok, ords, hist, own_ok) -> float:
    """Log scale of the yearly demand shock: whole-year residuals around each lane's own fitted
    trend, net of the Poisson variance of a year's total, pooled across lanes by degrees of
    freedom (a line through K years leaves K - 2) and combined with the stated prior as a few
    pseudo-years, so two or three years' scatter cannot call the shock zero. A lane needs the
    declared number of whole years; with none, it is the prior."""
    ref = int(ords[hist[-1]])
    prior = priors.DEMAND_SHOCK_SIGMA_PRIOR**2
    num, dof = (
        prior * priors.DEMAND_SHOCK_PRIOR_YEARS,
        float(priors.DEMAND_SHOCK_PRIOR_YEARS),
    )
    used = False
    for i, usable in enumerate(own_ok):
        if not usable:
            continue
        sel = hist[ok[i][hist]]
        t = ords[sel]
        fit = _fit(t, volumes[i][sel], ref)
        years = []
        for k in range(len(sel) // 12):
            lo, hi = ref - 12 * (k + 1), ref - 12 * k
            block = (t > lo) & (t <= hi)
            if block.sum() < 12:
                break
            y = volumes[i][sel][block]
            mu = _path(fit.level, fit.growth, ref, ref, 1.0, fit.factors, t[block])
            if y.sum() <= 0 or mu.sum() <= 0:
                break
            years.append((np.log(y.sum() / mu.sum()), 1.0 / mu.sum()))
        if len(years) >= priors.DEMAND_MIN_SHOCK_YEARS:
            r = np.array([a for a, _ in years])
            noise = float(np.mean([b for _, b in years]))
            df = len(r) - 2
            num += df * max(float((r**2).sum() / df) - noise, 0.0)
            dof += df
            used = True
    return float(np.sqrt(num / dof)) if used else priors.DEMAND_SHOCK_SIGMA_PRIOR


@lru_cache(maxsize=256)
def _plan_cached(shape, vbytes, obytes, ords_bytes, team_bytes, hbytes):
    volumes = np.frombuffer(vbytes, dtype=float).reshape(shape)
    ok = np.frombuffer(obytes, dtype=bool).reshape(shape)
    return _plan_all(
        volumes,
        ok,
        np.frombuffer(ords_bytes, dtype=np.int64),
        np.frombuffer(team_bytes, dtype=np.int64),
        np.frombuffer(hbytes, dtype=np.int64),
    )


def plan_demand(volumes, ok, ords, lane_team, history):
    """Source, model choice and shock scale per lane, from the history itself (memoized: replicates
    share it)."""
    v = np.ascontiguousarray(volumes, dtype=float)
    return _plan_cached(
        v.shape,
        v.tobytes(),
        np.ascontiguousarray(ok, dtype=bool).tobytes(),
        np.ascontiguousarray(ords, dtype=np.int64).tobytes(),
        np.ascontiguousarray(lane_team, dtype=np.int64).tobytes(),
        np.ascontiguousarray(sorted(history), dtype=np.int64).tobytes(),
    )


def fit_demand(
    volumes: np.ndarray,
    ok: np.ndarray,
    labels: Sequence[str],
    lane_team: Sequence[int],
    history: Sequence[int],
    now: str,
    draw: Sequence[int] | None = None,
    rng: np.random.Generator | None = None,
) -> list[DemandTrend | str]:
    """A `DemandTrend` per lane, or the reason there is none. `volumes` and `ok` are (lane, month);
    `history` are the usable month indices (distinct), `now` the newest closed month.

    A replicate passes `rng` and `draw`, a block resample of `history`. The month-of-year factors
    come from the refit on the resampled months. The level and the growth are the history's own,
    moved by a draw from their sampling covariance over whole years (see `_parameter_cov`): with
    three or four years a block bootstrap of the trend is too erratic to be a range."""
    volumes = np.asarray(volumes, dtype=float)
    ok = np.asarray(ok, dtype=bool)
    ords = np.array([ordinal(x) for x in labels], dtype=np.int64)
    team = np.asarray(lane_team, dtype=np.int64)
    plans, sigma = plan_demand(volumes, ok, ords, team, history)
    hist = np.array(sorted(history), dtype=int)
    recent = hist[-12:]
    ref = int(ords[hist[-1]])
    full_until = ordinal(now) + 12
    out: list[DemandTrend | str] = []
    shared: dict = {}  # a replicate's draw for each pooled series, taken once
    for i, plan in enumerate(plans):
        own = recent[ok[i][recent]]
        if plan.source == "none":
            out.append("too little history to fit a demand level")
            continue
        if len(own) == 0:
            out.append("mqls are masked in the window")
            continue
        if plan.source == "lane":
            y, good = volumes[i], ok[i]
        else:
            members = (
                np.arange(len(team))
                if plan.source == "all lanes"
                else np.flatnonzero(team == plan.pool)
            )
            y, good = _series(volumes, ok, members)
        sel = hist[good[hist]]
        fit = _fit(ords[sel], y[sel], ref)
        factors = fit.factors
        if rng is not None and draw is not None:
            resampled = np.array(draw, dtype=int)
            resampled = resampled[good[resampled]]
            factors = _fit(ords[resampled], y[resampled], ref).factors
        trend = plan.choice == "trend"
        growth = fit.growth if trend else 0.0
        if trend and plan.source == "lane":
            level = fit.level
        else:
            level = _level_at(ords[own], volumes[i][own], fit.factors, growth, ref)
        draw_cov = (0.0, 0.0, 0.0)
        if rng is not None:
            v00, v01, v11 = plan.cov
            if not trend:
                v01 = v11 = 0.0
            # its own level rests on its own window's few events
            extra = (
                0.0
                if plan.source == "lane"
                else 1.0 / max(float(volumes[i][own].sum()), 1.0)
            )
            if plan.source == "lane":
                z, own_z = rng.standard_normal(2), 0.0
            else:  # lanes on one pooled series draw its parameters once, and only add their own level
                key = (plan.source, plan.pool)
                if key not in shared:
                    shared[key] = rng.standard_normal(2)
                z, own_z = shared[key], rng.standard_normal()
            cov = np.array([[v00, v01], [v01, v11]])
            da, db = np.linalg.cholesky(cov + 1e-12 * np.eye(2)) @ z
            level *= float(np.exp(da + np.sqrt(extra) * own_z))
            growth = growth + db if trend else 0.0
            draw_cov = (v00 + extra, v01, v11)
        out.append(
            DemandTrend(
                plan.choice, level, growth, ref, full_until, priors.DEMAND_DAMPING,
                tuple(float(f) for f in factors), sigma, plan.source, plan.choice_source,
                plan.err_trend, plan.err_level, plan.n_origins, draw_cov=draw_cov,
            )
        )  # fmt: skip
    return out


def demand_path(
    trend: DemandTrend, labels: Sequence[str], shock: np.ndarray | float = 1.0
) -> np.ndarray:
    """Monthly volume for the labeled months, times a shock (one value or one per month)."""
    t = np.array([ordinal(x) for x in labels])
    path = _path(
        trend.level, trend.growth, trend.ref, trend.full_until, trend.damping,
        np.array(trend.seasonal), t,
    )  # fmt: skip
    # a replicate's level and growth were drawn on the log scale: divide out the mean effect of
    # the log perturbation at each month, so the replicates average the point path
    v00, v01, v11 = trend.draw_cov
    g = _years(trend.ref, trend.full_until, trend.damping, t)
    return path * np.exp(-(v00 + 2 * g * v01 + g * g * v11) / 2) * shock


def draw_shocks(sigma: float, years: Sequence, rng: np.random.Generator) -> dict:
    """One mean-one lognormal factor per future year, drawn once and shared by every lane."""
    return {
        y: float(np.exp(sigma * rng.standard_normal() - sigma**2 / 2)) for y in years
    }


def exit_shares(snapshot, lane: int, idx: Sequence[int]) -> tuple[float, ...] | None:
    """Exits by reason over arrivals in the months `idx`; NaN for a reason whose exits are masked;
    None when the arrivals are masked or there are none."""
    idx = list(idx)
    if not idx or snapshot.arrivals.missing[lane, idx].any():
        return None
    arrivals = float(snapshot.arrivals.values[lane, idx].sum())
    if arrivals <= 0:
        return None
    out = []
    for r in range(len(snapshot.exit_reasons)):
        if snapshot.exits.missing[lane][np.ix_(idx, [r])].any():
            out.append(float("nan"))
        else:
            out.append(
                float(snapshot.exits.values[lane][np.ix_(idx, [r])].sum()) / arrivals
            )
    return tuple(out)
