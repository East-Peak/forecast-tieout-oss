"""Load-dependent duration: how much longer stages take when a team is loaded.

A hire is worth money mostly through cycle stretch under load, not only through a hard ceiling.
This estimates it from stage sojourn times as an exponential accelerated-time model, fitted as a
Poisson regression on exposure days (a piecewise-exponential model with one piece per sojourn):

    log(mean duration) = stage baseline + slope x max(0, entry_load - knot) + lane + month of year

`entry_load` is the team's open deals per ramped head in the month a stage was entered, from the
snapshot's stock and heads, excluding the focal deal (one is taken off the stock if the deal was
still open at that month's end). The deal's team is that of its lane (`lane_team`): the contract
has no owner history, so the team stands in for the owner. A stage left (progression or closing) is
the event; unfinished sojourns, deletions and anything after the recording-lag cutoff are censored.
Controls are lane (deal mix) and calendar month of year, nothing else. One slope is pooled across
teams; each team has its own knot (0.7 of its ceiling when identified, else the 60th percentile of
its observed load; an explicit `knot` overrides), and the knot's origin is reported. The slope's
interval is deal-cluster robust. The within-stage hazard is taken as constant, a limitation.

Identification gate: enough stage entries above the knot and enough within-team load variation,
otherwise the slope is `unidentified` with the reason.
"""

from dataclasses import dataclass

import numpy as np

from engine.harness.contract.snapshot import DELETED, DealObservations, Snapshot

from .clock import check_clocks
from .incidence import recording_lag_days
from .roster import month_bounds, people_at, to_day
from .workload import (
    NEEDED,
    CeilingOptions,
    estimate_ceilings,
    ramped_heads_by_month,
)

DAY = np.timedelta64(1, "D")
Z95 = 1.959964


DEFAULT_CEILING = CeilingOptions()


@dataclass(frozen=True)
class LoadOptions:
    knot: float | None = None  # one explicit knot for every team
    ceiling_fraction: float = 0.7
    knot_quantile: float = 0.6
    min_above: int = 30  # stage entries above the knot needed
    min_within_sd: float = 0.5  # within-team standard deviation of entry load needed
    min_ramped_heads: float = 1.0
    closed_stages: tuple[str, ...] = ("Closed Won", "Closed Lost")
    lag_quantile: float | None = 0.95
    ceiling: CeilingOptions = DEFAULT_CEILING


@dataclass(frozen=True)
class LoadFit:
    status: str  # identified | unidentified | unavailable
    reason: str = ""
    slope: float | None = None
    slope_low95: float | None = None
    slope_high95: float | None = None
    n_sojourns: int = 0
    n_above_knot: int = 0
    knots: tuple[tuple[str, float, str], ...] = ()


def _poisson(X: np.ndarray, y: np.ndarray, exposure: np.ndarray, cluster: np.ndarray):
    """Poisson IRLS with an exposure offset; returns (coefficients, cluster-robust covariance)."""
    p = X.shape[1]
    beta = np.zeros(p)
    rate = max(y.sum(), 0.5) / exposure.sum()
    eta_off = np.log(exposure)
    mu = exposure * rate
    z = np.log(rate) + (y - mu) / mu
    for _ in range(40):
        w = mu
        A = X.T @ (X * w[:, None]) + 1e-8 * np.eye(p)
        new = np.linalg.solve(A, X.T @ (w * z))
        eta = np.clip(X @ new + eta_off, -30, 30)
        mu = np.exp(eta)
        z = eta - eta_off + (y - mu) / mu
        if np.max(np.abs(new - beta)) < 1e-9:
            beta = new
            break
        beta = new
    A = X.T @ (X * mu[:, None]) + 1e-8 * np.eye(p)
    score = X * (y - mu)[:, None]
    _, inv = np.unique(cluster, return_inverse=True)
    sums = np.zeros((inv.max() + 1, p))
    np.add.at(sums, inv, score)
    Ainv = np.linalg.inv(A)
    return beta, Ainv @ (sums.T @ sums) @ Ainv


def estimate_load_stretch(
    snapshot: Snapshot,
    deals: DealObservations | None,
    as_of,
    known_at,
    options: LoadOptions = LoadOptions(),
) -> LoadFit:
    if deals is None:
        return LoadFit("unavailable", "no deal observations given")
    T, K = check_clocks(as_of, known_at)
    today = to_day(T)
    stock = snapshot.by_team(snapshot.open_end)
    if any(getattr(snapshot, n).bound == "lower_bound" for n in NEEDED):
        return LoadFit(  # the condition under which the ceiling is refused
            "unavailable",
            "the workload stock is a lower_bound, which cannot show a stretch",
        )
    if stock.missing.all():
        return LoadFit("unavailable", "open_end is masked: no workload stock")
    people = people_at(snapshot.roster, as_of, known_at)
    cutoff = T
    if options.lag_quantile is not None:
        lag = recording_lag_days(deals, K, options.lag_quantile)
        cutoff = min(T, K.astype("datetime64[D]") - int(lag) * DAY)
    ended = np.array([month_bounds(m)[1] <= today for m in snapshot.months])
    month_of = {m: i for i, m in enumerate(snapshot.months)}
    ceilings = estimate_ceilings(snapshot, as_of, known_at, options.ceiling)
    heads, load, knots = {}, {}, []
    for t, team in enumerate(snapshot.teams):
        h, _, _ = ramped_heads_by_month(snapshot, t, team, people, options.ceiling)
        if h is None:
            continue
        ok = ended & ~stock.missing[t] & (h >= options.min_ramped_heads)
        heads[t] = h
        load[t] = np.where(ok, stock.values[t] / np.where(h > 0, h, 1.0), np.nan)
        res = ceilings.get(team)
        if options.knot is not None:
            knots.append((team, float(options.knot), "given"))
        elif res is not None and res.payload.status == "estimated":
            c = res.payload.ceiling
            knots.append(
                (
                    team,
                    options.ceiling_fraction * c,
                    f"{options.ceiling_fraction:g} x identified ceiling ({c:.1f})",
                )
            )
        elif ok.any():
            knots.append(
                (
                    team,
                    float(np.percentile(load[t][ok], 100 * options.knot_quantile)),
                    f"{round(options.knot_quantile * 100)}th percentile of observed team load",
                )
            )
    knot = {snapshot.teams.index(t): k for t, k, _ in knots}
    if not knot:
        return LoadFit("unavailable", "no team with ramped heads and a known stock")
    lane_team = {
        i: snapshot.teams.index(snapshot.lane_team[snapshot.lanes.index(n)])
        for i, n in enumerate(deals.lanes)
        if n in snapshot.lanes
    }

    closed_idx = {i for i, s in enumerate(deals.stages) if s in options.closed_stages}
    rows = []
    end_known = ~np.isnat(deals.spell_end) & (deals.spell_end_recorded_at <= K)
    for r in range(len(deals.spell_deal)):
        d = int(deals.spell_deal[r])
        t0, t1 = np.searchsorted(deals.transition_deal, [d, d + 1])
        sel = [
            j for j in range(t0, t1)
            if deals.transition_recorded[j] <= K
            and deals.transition_effective[j].astype("datetime64[D]") >= deals.spell_start[r]
            and deals.transition_effective[j].astype("datetime64[D]") <= cutoff
        ]  # fmt: skip
        if not sel:
            continue
        eff_end = (
            deals.spell_close_date[r]
            if not np.isnat(deals.spell_close_date[r])
            else deals.spell_end[r]
        )
        closed_by = end_known[r] and eff_end <= cutoff
        l0, l1 = np.searchsorted(deals.lane_deal, [d, d + 1])
        for pos, j in enumerate(sel):
            stage = int(deals.transition_stage[j])
            if stage in closed_idx:
                continue
            entry = deals.transition_effective[j].astype("datetime64[D]")
            nxt = sel[pos + 1] if pos + 1 < len(sel) else None
            if nxt is not None:
                nstage = int(deals.transition_stage[nxt])
                leave = (
                    eff_end
                    if nstage in closed_idx and closed_by
                    else deals.transition_effective[nxt].astype("datetime64[D]")
                )
                event = 1
            elif closed_by:
                leave, event = eff_end, 0 if deals.spell_outcome[r] == DELETED else 1
            else:
                leave, event = cutoff, 0
            lane_rows = [
                k
                for k in range(l0, l1)
                if deals.lane_valid_from[k] <= entry and deals.lane_recorded_at[k] <= K
            ]
            if not lane_rows:
                continue
            lane = int(deals.lane_index[lane_rows[-1]])
            if lane not in lane_team:
                continue
            t = lane_team[lane]
            label = str(entry)[:7]
            if t not in knot or label not in month_of:
                continue
            m = month_of[label]
            if np.isnan(load[t][m]):
                continue
            still_open = not closed_by or eff_end > month_bounds(label)[1]
            raw = (stock.values[t][m] - (1 if still_open else 0)) / heads[t][m]
            rows.append(
                (
                    d,
                    stage,
                    lane,
                    int(label[5:7]),
                    t,
                    raw,
                    max(0.0, raw - knot[t]),
                    event,
                    max(0.5, float((leave - entry) // DAY)),
                )
            )
    if not rows:
        return LoadFit(
            "unavailable", "no stage sojourns in the window", knots=tuple(knots)
        )
    deal, stage, lane, moy, team, raw, excess, event, days = (
        np.array(c) for c in zip(*rows, strict=True)
    )
    n_above = int((excess > 0).sum())
    centered = np.concatenate(
        [raw[team == t] - raw[team == t].mean() for t in np.unique(team)]
    )
    within_sd = float(np.sqrt(np.mean(centered**2))) if len(centered) else 0.0
    base = LoadFit(
        "unidentified", n_sojourns=len(raw), n_above_knot=n_above, knots=tuple(knots)
    )
    if n_above < options.min_above:
        return LoadFit(
            **{
                **base.__dict__,
                "reason": f"only {n_above} stage entries above the knot ({options.min_above} needed): load never reached it enough to measure stretch",
            }
        )
    if within_sd < options.min_within_sd:
        return LoadFit(
            **{
                **base.__dict__,
                "reason": f"within-team load varies by only {within_sd:.2f} (sd) around its mean ({options.min_within_sd} needed)",
            }
        )
    cols = [(stage == s).astype(float) for s in np.unique(stage)]
    n_stage = len(cols)
    cols.append(excess)
    cols += [(lane == k).astype(float) for k in np.unique(lane)[1:]]
    cols += [(moy == k).astype(float) for k in np.unique(moy)[1:]]
    X = np.column_stack(cols)
    beta, cov = _poisson(X, event.astype(float), days, deal)
    slope, se = -beta[n_stage], float(np.sqrt(cov[n_stage, n_stage]))
    return LoadFit(
        "identified",
        "",
        float(slope),
        float(slope - Z95 * se),
        float(slope + Z95 * se),
        len(raw),
        n_above,
        tuple(knots),
    )
