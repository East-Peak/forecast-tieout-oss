"""Competing-risk win and loss incidence, from DealObservations.

Estimand. Among deals open in a (lane, stage, deal-age group) cell on a monthly snapshot
date, the joint cumulative incidence of a win and of a loss by days since the snapshot, with
the survival curve (unresolved), over the days the evidence supports. The target population is
the open stock: every (deal spell, monthly landmark) row at which the spell is open is a
sampling unit, so a long deal that sits open through several snapshots is represented several
times, as it is in the stock. The deal is the cluster for uncertainty (see `estimate_draws`).

Clocks. Predictors (stage, deal age, lane) are what had been recorded by the landmark and by K.
The event time of a win or loss is the effective close date (`spell_close_date`; a deletion has
none and uses `spell_end`, the first extract lacking the record). A closing counts only if it
was recorded by K (`spell_end_recorded_at`). Closes are entered in arrears, so the newest days
before K are immature: the recording lag (recorded minus effective, over closings recorded by
K) is estimated, and the risk set is censored at K minus its `lag_quantile` (default 95th
percentile); the lag used is returned. The creation cohort's lane is the lane recorded by the
creation date, else the first known lane (counted, flagged), never a later correction.

Assumption. Censoring is treated as independent of the outcome: open spells at the censoring
date, and deletions, are assumed to resolve like the deals that stay observed. That is an
assumption, not something the data can show.

Support. Incidence is reported only where at least `min_at_risk` remain at risk. Beyond that
nothing is identified: a request returns `Unestimated(unidentified)` with the supported lower
bound, and the mass still unresolved at the support limit is carried (`survival_at_support`),
never converted into losses or ignored.
"""

from dataclasses import dataclass

import numpy as np

from engine.harness.contract.snapshot import DealObservations

from .assumptions import CumulativeIncidence, TimingDistribution
from .clock import add_months, as_date, as_instant, check_clocks

UNKNOWN_STAGE = "unknown"  # no transition recorded yet within the spell
CREATION = "creation"  # the cohort observed from creation, for deals not yet created
CENSORED, WIN, LOSS = 0, 1, 2
_EVENT_OF_OUTCOME = np.array(
    [CENSORED, WIN, LOSS, CENSORED]
)  # OPEN, WON, LOST, DELETED
DAY = np.timedelta64(1, "D")
RESOLVED = 1e-12  # unresolved share below this: every deal has won or lost


@dataclass(frozen=True)
class IncidenceOptions:
    horizon_days: int = 365
    recency_months: int = 24  # monthly landmarks in the trailing window
    age_groups: tuple[tuple[int, str], ...] = ((90, "0-90d"), (180, "91-180d"))
    oldest_age_group: str = "181d+"
    min_at_risk: int = (
        5  # the curve is read only where at least this many remain at risk
    )
    closed_stages: tuple[str, ...] = ("Closed Won", "Closed Lost")
    predictor_clock: str = (
        "recorded"  # "effective" is a diagnostic: it lets hindsight in
    )
    lag_quantile: float | None = (
        0.95  # censor the newest days by this quantile of the recording lag
    )

    def age_group(self, days: np.ndarray) -> np.ndarray:
        """Index of each age's group."""
        edges = np.array([limit for limit, _ in self.age_groups])
        return np.searchsorted(edges, days, side="left")

    @property
    def age_labels(self) -> tuple[str, ...]:
        return (*(label for _, label in self.age_groups), self.oldest_age_group)


@dataclass(frozen=True, eq=False)
class Sample:
    """(days, event) pairs with weights: event 0 censored, 1 win, 2 loss."""

    time: np.ndarray
    event: np.ndarray
    weight: np.ndarray | None = None

    def __post_init__(self):
        object.__setattr__(self, "time", np.asarray(self.time, dtype=np.int64))
        object.__setattr__(self, "event", np.asarray(self.event, dtype=np.int64))
        w = (
            np.ones(len(self.time))
            if self.weight is None
            else np.asarray(self.weight, float)
        )
        object.__setattr__(self, "weight", w)

    @property
    def total(self) -> float:
        return float(self.weight.sum())

    def aggregate(self) -> "Sample":
        """The same sample with equal (time, event) pairs merged."""
        if len(self.time) == 0:
            return self
        key = self.time * 4 + self.event
        uniq, inverse = np.unique(key, return_inverse=True)
        return Sample(uniq // 4, uniq % 4, np.bincount(inverse, self.weight))

    def scaled(self, total: float) -> "Sample":
        """The same shape with weights summing to `total`."""
        return Sample(self.time, self.event, self.weight * (total / self.total))

    def __add__(self, other: "Sample") -> "Sample":
        return self.plus(other)

    def plus(self, other: "Sample") -> "Sample":
        return Sample(
            np.concatenate([self.time, other.time]),
            np.concatenate([self.event, other.event]),
            np.concatenate([self.weight, other.weight]),
        ).aggregate()


@dataclass(frozen=True, eq=False)
class IncidenceEstimate:
    p_win: float  # win incidence at the support limit (0.0 with `support_end` -1: nothing supported)
    p_win_horizon: (
        float | None
    )  # ... by the horizon; None when the horizon is beyond the support
    support_end: int  # last day with at least `min_at_risk` still at risk; -1 if none
    horizon_days: int
    timing: TimingDistribution | None
    wins: float
    losses: float
    censored: float
    n: float
    effective_n: float
    variance: (
        float | None
    )  # of p_win, treating rows as independent; None where it would mislead
    sample: Sample
    incidence: CumulativeIncidence | None = None
    p_loss: float = 0.0
    survival_at_support: float = 1.0
    n_deals: float = 0.0

    @property
    def supported(self) -> bool:
        return self.support_end >= 0


def aalen_johansen(
    sample: Sample,
    horizon_days: int = 365,
    min_at_risk: int = 5,
    n_deals: float | None = None,
) -> IncidenceEstimate:
    """Weighted Aalen-Johansen joint incidence of win and loss, with survival and a support limit."""
    t, e, w = sample.time, sample.event, sample.weight
    n = float(w.sum())
    deals = n if n_deals is None else float(n_deals)
    if len(t) == 0:
        return IncidenceEstimate(
            0.0,
            None,
            -1,
            horizon_days,
            None,
            0.0,
            0.0,
            0.0,
            0.0,
            0.0,
            None,
            sample,
            n_deals=deals,
        )
    size = int(t.max()) + 1
    d_all = np.bincount(t, w, minlength=size)
    d_win = np.bincount(t[e == WIN], w[e == WIN], minlength=size)
    d_loss = np.bincount(t[e == LOSS], w[e == LOSS], minlength=size)
    at_risk = n - np.concatenate(([0.0], np.cumsum(d_all)[:-1]))
    d_event = d_win + d_loss
    safe = np.where(at_risk > 0, at_risk, 1.0)
    surv_after = np.cumprod(1.0 - d_event / safe)
    surv_before = np.concatenate(([1.0], surv_after[:-1]))
    cif_win = np.cumsum(surv_before * d_win / safe)
    cif_loss = np.cumsum(surv_before * d_loss / safe)
    ok = np.flatnonzero(at_risk >= min_at_risk)
    wins, losses = float(d_win.sum()), float(d_loss.sum())
    if len(ok) == 0:
        return IncidenceEstimate(
            0.0,
            None,
            -1,
            horizon_days,
            None,
            wins,
            losses,
            n - wins - losses,
            n,
            0.0,
            None,
            sample,
            n_deals=deals,
        )
    end = int(ok[-1])
    p_win, p_loss, surv = (
        float(cif_win[end]),
        float(cif_loss[end]),
        float(surv_after[end]),
    )
    incidence = CumulativeIncidence(
        tuple(float(x) for x in cif_win[: end + 1]),
        tuple(float(x) for x in cif_loss[: end + 1]),
        tuple(float(x) for x in surv_after[: end + 1]),
        end,
        horizon_days,
    )
    i = np.flatnonzero(d_event[: end + 1] > 0)
    variance = 0.0
    if len(i):
        r, d, wv, s0, gap = (
            at_risk[i],
            d_event[i],
            d_win[i],
            surv_before[i],
            p_win - cif_win[i],
        )
        room = r > d
        variance = max(
            0.0,
            float(
                (gap[room] ** 2 * d[room] / (r[room] * (r[room] - d[room]))).sum()
                + (s0**2 * wv * (r - wv) / r**3).sum()
                - 2 * (gap * s0 * wv / r**2).sum()
            ),
        )
    known = float(
        w[(t >= horizon_days) | ((e != CENSORED) & (t <= horizon_days))].sum()
    )
    effective = (
        min(n, p_win * (1 - p_win) / variance)
        if variance > 0 and 0.0 < p_win < 1.0
        else known
    )
    if n_deals is not None and n > 0:
        effective *= min(1.0, deals / n)  # rows of one deal are one cluster
    resolved = surv <= RESOLVED
    by_horizon = (
        float(cif_win[min(horizon_days, end)])
        if horizon_days <= end or resolved
        else None
    )
    return IncidenceEstimate(
        p_win, by_horizon, end, horizon_days,
        _timing(cif_win, surv_before * d_win / safe, end, horizon_days, p_win, surv),
        wins, losses, n - wins - losses, n, effective, variance, sample.aggregate(),
        incidence, p_loss, surv, deals,
    )  # fmt: skip


def _timing(
    cif, increments, end, horizon, total, surv_end
) -> TimingDistribution | None:
    """Increments of the win curve over its supported days, normalized by the identified win
    mass, with the supported mass beyond the horizon as a tail and the unresolved mass apart."""
    if total <= 0:
        return None
    upto = min(horizon, end)
    pmf = np.zeros(horizon + 1)
    pmf[: upto + 1] = increments[: upto + 1]
    tail = float(cif[end] - cif[upto]) if end > horizon else 0.0
    return TimingDistribution(
        tuple(float(x) for x in pmf / total),
        tail / total,
        horizon,
        float(total),
        float(surv_end),
        end,
    )


# ---- landmark observations -----------------------------------------------------------------


@dataclass(frozen=True, eq=False)
class Observations:
    """One row per (deal spell, landmark) at which the spell was open and observable."""

    deal: np.ndarray
    seq: np.ndarray
    lane: np.ndarray
    stage: np.ndarray  # index into stage_labels
    age_group: np.ndarray  # index into age_labels; -1 for the creation cohort
    landmark: np.ndarray  # datetime64[D]
    time: np.ndarray  # days from the landmark to the outcome or to censoring
    event: np.ndarray
    lanes: tuple[str, ...]
    stage_labels: tuple[str, ...]
    age_labels: tuple[str, ...]
    dropped_no_lane: int = 0
    recording_lag_days: float | None = None
    censor_date: np.datetime64 | None = None
    creation_lane_fallbacks: int = 0


def _last_per_deal(deal_of_rows: np.ndarray) -> np.ndarray:
    """Positions of the last row of each deal in rows already sorted by deal."""
    if len(deal_of_rows) == 0:
        return np.zeros(0, dtype=np.int64)
    return np.flatnonzero(np.append(deal_of_rows[1:] != deal_of_rows[:-1], True))


def _lane_known(deals, mask: np.ndarray, n: int) -> np.ndarray:
    rows = np.flatnonzero(mask)
    keep = rows[_last_per_deal(deals.lane_deal[rows])]
    lane = np.full(n, -1, dtype=np.int64)
    lane[deals.lane_deal[keep]] = deals.lane_index[keep]
    return lane


def effective_end(deals: DealObservations) -> np.ndarray:
    """When each spell ended commercially: the effective close date; a deletion has only its end."""
    return np.where(
        np.isnat(deals.spell_close_date), deals.spell_end, deals.spell_close_date
    )


def recording_lag_days(deals: DealObservations, known_at, quantile: float) -> float:
    """The `quantile` of recorded minus effective close, in days, over closings recorded by K."""
    K = as_instant(known_at)
    known = ~np.isnat(deals.spell_end) & (deals.spell_end_recorded_at <= K)
    if not known.any():
        return 0.0
    lag = (
        deals.spell_end_recorded_at[known].astype("datetime64[D]")
        - effective_end(deals)[known]
    ) // DAY
    return float(max(0.0, np.ceil(np.quantile(lag, quantile))))


def observe(
    deals: DealObservations,
    as_of,
    known_at,
    options: IncidenceOptions = IncidenceOptions(),
) -> Observations:
    T, K = check_clocks(as_of, known_at)
    if options.predictor_clock not in ("recorded", "effective"):
        raise ValueError("predictor_clock is 'recorded' or 'effective'")
    n = deals.n_deals
    stage_labels = (*deals.stages, UNKNOWN_STAGE, CREATION)
    unknown, creation = len(deals.stages), len(deals.stages) + 1
    closed_idx = [i for i, s in enumerate(deals.stages) if s in options.closed_stages]
    recorded_clock = options.predictor_clock == "recorded"
    lag = None
    cutoff = T
    if options.lag_quantile is not None:
        lag = recording_lag_days(deals, K, options.lag_quantile)
        cutoff = min(T, K.astype("datetime64[D]") - int(lag) * DAY)
    window_end = np.minimum(
        deals.observed_to, cutoff
    )  # a closing after this is not seen
    sd = deals.spell_deal
    end_at = effective_end(deals)
    end_known = ~np.isnat(deals.spell_end) & (deals.spell_end_recorded_at <= K)
    td = deals.transition_deal
    tr_day = deals.transition_effective.astype("datetime64[D]")
    earliest = deals.created.min() if n else T
    landmarks = [
        lm
        for k in range(1, options.recency_months + 1)
        if (lm := add_months(T, -k)) >= earliest
    ]
    parts = []

    def labels(rows: np.ndarray, at: np.ndarray):
        d = sd[rows]
        closed = end_known[rows] & (end_at[rows] <= window_end[d])
        stop = np.where(closed, end_at[rows], window_end[d])
        event = np.where(closed, _EVENT_OF_OUTCOME[deals.spell_outcome[rows]], CENSORED)
        return ((stop - at) // DAY).astype(np.int64), event

    dropped = 0
    for lm in landmarks:
        end_of_day = (lm + DAY).astype("datetime64[s]")
        on = (
            (deals.spell_start <= lm)
            & (~end_known | (end_at > lm))
            & (deals.created[sd] <= lm)
            & (deals.observed_from[sd] <= lm)
            & (window_end[sd] > lm)
        )
        rows = np.flatnonzero(on)
        rows = rows[_last_per_deal(sd[rows])]
        if len(rows) == 0:
            continue
        d = sd[rows]
        time, event = labels(rows, np.full(len(rows), lm))
        start_of = np.full(n, np.datetime64("NaT", "D"))
        start_of[d] = deals.spell_start[rows]
        seen = (deals.transition_effective < end_of_day) & (
            deals.transition_recorded <= K
        )
        if recorded_clock:
            seen &= deals.transition_recorded < end_of_day
        seen &= tr_day >= start_of[td]
        trows = np.flatnonzero(seen)
        trows = trows[_last_per_deal(td[trows])]
        stage_of = np.full(n, unknown, dtype=np.int64)
        stage_of[td[trows]] = deals.transition_stage[trows]
        stage_of[np.isin(stage_of, closed_idx)] = unknown
        lane_mask = (deals.lane_valid_from <= lm) & (deals.lane_recorded_at <= K)
        if recorded_clock:
            lane_mask &= deals.lane_recorded_at < end_of_day
        lane = _lane_known(deals, lane_mask, n)[d]
        ok = lane >= 0
        dropped += int((~ok).sum())
        age = options.age_group(((lm - deals.created[d]) // DAY).astype(np.int64))
        parts.append(
            (d[ok], deals.spell_seq[rows][ok], lane[ok], stage_of[d][ok], age[ok],
             np.full(int(ok.sum()), lm), time[ok], event[ok])
        )  # fmt: skip

    # the creation cohort: first spells created in the window, observed from creation
    first = np.flatnonzero(deals.spell_seq == 1)
    d = sd[first]
    lo = add_months(T, -options.recency_months)
    born = (
        (deals.created[d] > lo)
        & (deals.created[d] <= window_end[d])
        & (deals.created[d] >= deals.observed_from[d])
    )
    first, d = first[born], d[born]
    fallbacks = 0
    if len(first):
        time, event = labels(first, deals.created[d])
        made = deals.created[deals.lane_deal]
        by_creation = (deals.lane_valid_from <= made) & (deals.lane_recorded_at <= K)
        by_creation &= deals.lane_recorded_at < (made + DAY).astype("datetime64[s]")
        lane = _lane_known(deals, by_creation, n)
        for deal in np.unique(
            d[lane[d] < 0]
        ):  # nothing recorded by creation: the first known lane
            rows_of = np.flatnonzero(
                (deals.lane_deal == deal) & (deals.lane_recorded_at <= K)
            )
            if len(rows_of):
                lane[deal] = deals.lane_index[
                    rows_of[np.argmin(deals.lane_recorded_at[rows_of])]
                ]
                fallbacks += 1
        lane = lane[d]
        ok = lane >= 0
        dropped += int((~ok).sum())
        parts.append(
            (d[ok], deals.spell_seq[first][ok], lane[ok], np.full(int(ok.sum()), creation),
             np.full(int(ok.sum()), -1), deals.created[d][ok], time[ok], event[ok])
        )  # fmt: skip
    cols = [
        np.concatenate([p[i] for p in parts]) if parts else np.zeros(0)
        for i in range(8)
    ]
    deal, seq, lane, stage, age, landmark, time, event = cols
    return Observations(
        deal.astype(np.int64), seq.astype(np.int64), lane.astype(np.int64),
        stage.astype(np.int64), age.astype(np.int64),
        landmark.astype("datetime64[D]") if len(landmark) else np.zeros(0, "datetime64[D]"),
        time.astype(np.int64), event.astype(np.int64),
        deals.lanes, stage_labels, options.age_labels, dropped, lag, cutoff, fallbacks,
    )  # fmt: skip


# ---- estimation ----------------------------------------------------------------------------


@dataclass(frozen=True, eq=False)
class IncidenceTable:
    stages: dict[tuple[str, str], IncidenceEstimate]  # (lane, stage)
    cells: dict[tuple[str, str, str], IncidenceEstimate]  # (lane, stage, age group)
    creation: dict[str, IncidenceEstimate]  # lane
    options: IncidenceOptions
    dropped_no_lane: int
    recording_lag_days: float | None = None
    censor_date: np.datetime64 | None = None
    creation_lane_fallbacks: int = 0


def _group(obs: Observations, rows: np.ndarray, keys: list[np.ndarray]):
    """(Sample, distinct deals) by key over the given observation rows."""
    if len(rows) == 0:
        return {}
    key = np.column_stack([k[rows] for k in keys])
    uniq, inverse = np.unique(key, axis=0, return_inverse=True)
    inverse = np.asarray(inverse).reshape(-1)
    out = {}
    for i, u in enumerate(uniq):
        sel = rows[inverse == i]
        out[tuple(int(x) for x in u)] = (
            Sample(obs.time[sel], obs.event[sel]),
            len(np.unique(obs.deal[sel])),
        )
    return out


def fit_table(
    obs: Observations, options: IncidenceOptions = IncidenceOptions()
) -> IncidenceTable:
    creation_idx = obs.stage_labels.index(CREATION)
    land = np.flatnonzero(obs.stage != creation_idx)
    born = np.flatnonzero(obs.stage == creation_idx)

    def fit(pair) -> IncidenceEstimate:
        sample, deals = pair
        return aalen_johansen(sample, options.horizon_days, options.min_at_risk, deals)

    stages = {
        (obs.lanes[a], obs.stage_labels[b]): fit(p)
        for (a, b), p in _group(obs, land, [obs.lane, obs.stage]).items()
    }
    cells = {
        (obs.lanes[a], obs.stage_labels[b], obs.age_labels[c]): fit(p)
        for (a, b, c), p in _group(
            obs, land, [obs.lane, obs.stage, obs.age_group]
        ).items()
    }
    creation = {
        obs.lanes[a]: fit(p) for (a,), p in _group(obs, born, [obs.lane]).items()
    }
    return IncidenceTable(
        stages, cells, creation, options, obs.dropped_no_lane,
        obs.recording_lag_days, obs.censor_date, obs.creation_lane_fallbacks,
    )  # fmt: skip


def estimate_incidence(
    deals: DealObservations,
    as_of,
    known_at,
    options: IncidenceOptions = IncidenceOptions(),
) -> IncidenceTable:
    return fit_table(observe(deals, as_of, known_at, options), options)


__all__ = [
    "CREATION", "UNKNOWN_STAGE", "IncidenceEstimate", "IncidenceOptions", "IncidenceTable",
    "Observations", "Sample", "aalen_johansen", "as_date", "effective_end", "estimate_incidence",
    "fit_table", "observe", "recording_lag_days",
]  # fmt: skip
