"""Competing-risk win incidence and its timing, from DealObservations.

Ported idea (the RECENCY estimator of the old fit): observe every open selling
spell at monthly historical landmarks, score win, loss or censoring after each,
and estimate the cumulative incidence of a win by days since the landmark with
loss competing and open spells censored (Aalen-Johansen). Timing is the
increments of the same curve.

What is new is who may know what. At a landmark L the predictors (stage, deal
age, lane) are what had been *recorded* by L (and by K). Labels use the closing
as observed: a closing counts only if it was recorded by K and took effect by
T (or by the deal's observed window); anything later is a censoring. A deleted
record censors, it is not a loss. A reopened deal is a new spell.

Dependence between a deal's monthly landmarks is handled the old way: a deal
enters a stage cell once, at its first landmark in that cell.
"""

from dataclasses import dataclass

import numpy as np

from engine.harness.contract.snapshot import DealObservations

from .assumptions import TimingDistribution
from .clock import add_months, as_date, as_instant, check_clocks

UNKNOWN_STAGE = "unknown"  # no transition recorded yet within the spell
CREATION = "creation"  # the cohort observed from creation, for deals not yet created
CENSORED, WIN, LOSS = 0, 1, 2
_EVENT_OF_OUTCOME = np.array(
    [CENSORED, WIN, LOSS, CENSORED]
)  # OPEN, WON, LOST, DELETED
DAY = np.timedelta64(1, "D")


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
    p_win: float  # cumulative incidence of a win over the supported days
    p_win_horizon: float  # ... by the horizon
    support_end: int  # last day with events and enough still at risk
    horizon_days: int
    timing: TimingDistribution | None
    wins: float
    losses: float
    censored: float
    n: float
    effective_n: float
    variance: float
    sample: Sample


def aalen_johansen(
    sample: Sample, horizon_days: int = 365, min_at_risk: int = 5
) -> IncidenceEstimate:
    """Aalen-Johansen cumulative incidence of a win with loss competing, weighted."""
    t, e, w = sample.time, sample.event, sample.weight
    tmax = int(t.max()) if len(t) else 0
    size = tmax + 1
    d_all = np.bincount(t, w, minlength=size)
    d_win = np.bincount(t[e == WIN], w[e == WIN], minlength=size)
    d_loss = np.bincount(t[e == LOSS], w[e == LOSS], minlength=size)
    n = float(w.sum())
    at_risk = n - np.concatenate(([0.0], np.cumsum(d_all)[:-1]))
    d_event = d_win + d_loss
    safe = np.where(at_risk > 0, at_risk, 1.0)
    surv_before = np.concatenate(([1.0], np.cumprod(1.0 - d_event / safe)[:-1]))
    cif = np.cumsum(surv_before * d_win / safe)
    supported = np.flatnonzero((d_event > 0) & (at_risk >= min_at_risk))
    end = int(supported[-1]) if len(supported) else 0
    p_win = float(cif[end]) if len(supported) else 0.0
    by_horizon = float(cif[min(horizon_days, end)]) if len(supported) else 0.0

    variance = 0.0
    if len(supported):
        i = np.flatnonzero(d_event[: end + 1] > 0)
        r, d, wv, s, gap = (
            at_risk[i],
            d_event[i],
            d_win[i],
            surv_before[i],
            p_win - cif[i],
        )
        room = r > d
        variance = float(
            (gap[room] ** 2 * d[room] / (r[room] * (r[room] - d[room]))).sum()
            + (s**2 * wv * (r - wv) / r**3).sum()
            - 2 * (gap * s * wv / r**2).sum()
        )
        variance = max(0.0, variance)
    known = float(
        w[(t >= horizon_days) | ((e != CENSORED) & (t <= horizon_days))].sum()
    )
    if variance > 0 and 0.0 < p_win < 1.0:
        effective = min(n, p_win * (1 - p_win) / variance)
    else:
        effective = known
    wins, losses = float(d_win.sum()), float(d_loss.sum())
    return IncidenceEstimate(
        p_win, by_horizon, end, horizon_days,
        _timing(cif, surv_before * d_win / safe, end, horizon_days, p_win),
        wins, losses, n - wins - losses, n, effective, variance, sample.aggregate(),
    )  # fmt: skip


def _timing(cif, increments, end, horizon, total) -> TimingDistribution | None:
    """Increments of the curve, normalized by its total, with the mass after the horizon as a tail."""
    if total <= 0:
        return None
    upto = min(horizon, end)
    pmf = np.zeros(horizon + 1)
    pmf[: upto + 1] = increments[: upto + 1]
    tail = float(cif[end] - cif[upto]) if end > horizon else 0.0
    return TimingDistribution(
        tuple(float(x) for x in pmf / total), tail / total, horizon, float(total)
    )


# ---- landmark observations -----------------------------------------------------


@dataclass(frozen=True, eq=False)
class Observations:
    """One row per (deal spell, landmark) in which the spell was open and observable."""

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


def observe(
    deals: DealObservations,
    as_of,
    known_at,
    options: IncidenceOptions = IncidenceOptions(),
) -> Observations:
    T, K = check_clocks(as_of, known_at)
    n = deals.n_deals
    stage_labels = (*deals.stages, UNKNOWN_STAGE, CREATION)
    unknown, creation = len(deals.stages), len(deals.stages) + 1
    closed_idx = {i for i, s in enumerate(deals.stages) if s in options.closed_stages}
    recorded_clock = options.predictor_clock == "recorded"
    if options.predictor_clock not in ("recorded", "effective"):
        raise ValueError("predictor_clock is 'recorded' or 'effective'")
    window_end = np.minimum(deals.observed_to, T)  # a closing after this is not seen
    sd = deals.spell_deal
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
        """(time, event) of spell rows observed from dates `at` (one per row)."""
        d = sd[rows]
        closed = end_known[rows] & (deals.spell_end[rows] <= window_end[d])
        stop = np.where(closed, deals.spell_end[rows], window_end[d])
        event = np.where(closed, _EVENT_OF_OUTCOME[deals.spell_outcome[rows]], CENSORED)
        return ((stop - at) // DAY).astype(np.int64), event

    dropped = 0
    for lm in landmarks:
        end_of_day = (lm + DAY).astype("datetime64[s]")
        on = (
            (deals.spell_start <= lm)
            & (~end_known | (deals.spell_end > lm))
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
        stage_of[np.isin(stage_of, list(closed_idx))] = unknown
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

    # the creation cohort: every first spell created in the window, observed from its creation
    first = np.flatnonzero(deals.spell_seq == 1)
    d = sd[first]
    lo = add_months(T, -options.recency_months)
    born = (
        (deals.created[d] > lo)
        & (deals.created[d] <= window_end[d])
        & (deals.created[d] >= deals.observed_from[d])
    )
    first, d = first[born], d[born]
    if len(first):
        time, event = labels(first, deals.created[d])
        at_creation = deals.lane_valid_from <= deals.created[deals.lane_deal]
        lane = _lane_known(deals, at_creation & (deals.lane_recorded_at <= K), n)[d]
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
        deals.lanes, stage_labels, options.age_labels, dropped,
    )  # fmt: skip


# ---- estimation ----------------------------------------------------------------


@dataclass(frozen=True, eq=False)
class IncidenceTable:
    stages: dict[tuple[str, str], IncidenceEstimate]  # (lane, stage)
    cells: dict[tuple[str, str, str], IncidenceEstimate]  # (lane, stage, age group)
    creation: dict[str, IncidenceEstimate]  # lane
    options: IncidenceOptions
    dropped_no_lane: int


def _group(
    obs: Observations, rows: np.ndarray, keys: list[np.ndarray]
) -> dict[tuple, Sample]:
    """Samples by key, each (deal spell, key) entering once, at its first landmark."""
    if len(rows) == 0:
        return {}
    order = rows[np.argsort(obs.landmark[rows], kind="stable")]
    ident = np.column_stack(
        [obs.deal[order], obs.seq[order], *(k[order] for k in keys)]
    )
    _, first = np.unique(ident, axis=0, return_index=True)
    keep = order[np.sort(first)]
    key = np.column_stack([k[keep] for k in keys])
    uniq, inverse = np.unique(key, axis=0, return_inverse=True)
    inverse = np.asarray(inverse).reshape(-1)
    return {
        tuple(int(x) for x in u): Sample(obs.time[keep][inverse == i], obs.event[keep][inverse == i])
        for i, u in enumerate(uniq)
    }  # fmt: skip


def fit_table(
    obs: Observations, options: IncidenceOptions = IncidenceOptions()
) -> IncidenceTable:
    creation_idx = obs.stage_labels.index(CREATION)
    land = np.flatnonzero(obs.stage != creation_idx)
    born = np.flatnonzero(obs.stage == creation_idx)

    def fit(sample: Sample) -> IncidenceEstimate:
        return aalen_johansen(sample, options.horizon_days, options.min_at_risk)

    stages = {
        (obs.lanes[a], obs.stage_labels[b]): fit(s)
        for (a, b), s in _group(obs, land, [obs.lane, obs.stage]).items()
    }
    cells = {
        (obs.lanes[a], obs.stage_labels[b], obs.age_labels[c]): fit(s)
        for (a, b, c), s in _group(
            obs, land, [obs.lane, obs.stage, obs.age_group]
        ).items()
    }
    creation = {
        obs.lanes[a]: fit(s) for (a,), s in _group(obs, born, [obs.lane]).items()
    }
    return IncidenceTable(stages, cells, creation, options, obs.dropped_no_lane)


def estimate_incidence(
    deals: DealObservations,
    as_of,
    known_at,
    options: IncidenceOptions = IncidenceOptions(),
) -> IncidenceTable:
    return fit_table(observe(deals, as_of, known_at, options), options)


__all__ = [
    "CREATION", "UNKNOWN_STAGE", "IncidenceEstimate", "IncidenceOptions", "IncidenceTable",
    "Observations", "Sample", "aalen_johansen", "as_date", "as_instant", "estimate_incidence",
    "fit_table", "observe",
]  # fmt: skip
