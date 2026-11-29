"""The open pipeline: deals open at T, each with the incidence curve of the cell it sits in.

`open_book` lists the spells open at (T, K) with the lane, stage, age group and amount known by K,
the same predictors the incidence table was fitted on. `pipeline_curves` gives each deal the
cumulative win and loss incidence by days from T of its (lane, stage, age group) cell, which was
fitted at monthly landmarks and so already conditions on being open and on the stage and age
reached. Where a lane has no such cell the creation cohort's curve, conditioned on the deal's age
(and on having survived to it), stands in and the deal is marked `creation`; where that does not
reach the deal's age either, the deal is marked `none` and nothing is invented for it.
"""

from dataclasses import dataclass

import numpy as np

from engine.harness.contract.snapshot import DealObservations

from .clock import check_clocks
from .incidence import UNKNOWN_STAGE, IncidenceOptions, effective_end

DAY = np.timedelta64(1, "D")


@dataclass(frozen=True)
class OpenBook:
    lane: np.ndarray  # index into the snapshot's lanes
    stage: tuple[str, ...]
    age_days: np.ndarray
    age_group: tuple[str, ...]
    amount: np.ndarray  # dollars; NaN where no amount is known
    deal_id: tuple[str, ...]
    dropped_lane: int = (
        0  # open deals whose lane is unknown to the snapshot or not yet known
    )

    def __len__(self) -> int:
        return len(self.deal_id)


TAIL_WINDOW_DAYS = (
    91  # the last supported quarter of the root curve sets the constant hazard
)
MAX_EXTENSION_DAYS = 2000


@dataclass(frozen=True)
class Curves:
    """Cumulative incidence by day for k curves; `support < 0` marks a curve with nothing behind it.

    `support` is where the cell's own evidence ends. The arrays go on past it along the parent
    curve's conditional hazards (the lane's creation curve at the deal's age), and past the end of
    the arrays a constant hazard (`tail_hazard` a day, `tail_win_share` of it wins) takes over, so
    an unresolved deal eventually wins or loses. Both continuations are assumptions: see
    `assumed_from` (the day the evidence ends) and the engine's `assumed_tail` flag."""

    win: np.ndarray  # (k, D)
    loss: np.ndarray
    support: np.ndarray  # last supported day of each curve
    survival_end: np.ndarray  # share unresolved at the support limit
    tail_hazard: np.ndarray | None = None  # (k,) per day beyond the arrays
    tail_win_share: np.ndarray | None = None
    last_day: np.ndarray | None = (
        None  # (k,) the last day each curve's own array reaches
    )

    def at(self, rows, tau) -> tuple[np.ndarray, np.ndarray]:
        """(win, loss) incidence of curves `rows` at fractional days `tau`."""
        rows, tau = np.asarray(rows, dtype=int), np.asarray(tau, dtype=float)
        last_row = (
            np.full(len(self.win), self.win.shape[1] - 1)
            if self.last_day is None
            else self.last_day
        )[rows]
        last = last_row.astype(float)
        t = np.clip(tau, 0.0, last)
        lo = np.floor(t).astype(int)
        hi = np.minimum(lo + 1, last_row)
        frac = t - lo
        live = self.support[rows] >= 0
        out = []
        for curve in (self.win, self.loss):
            v = curve[rows, lo] * (1 - frac) + curve[rows, hi] * frac
            out.append(np.where(live, v, 0.0))
        if self.tail_hazard is not None:
            over = np.maximum(tau - last, 0.0)
            at_end = last_row.astype(int)
            surv = np.maximum(
                1.0 - self.win[rows, at_end] - self.loss[rows, at_end], 0.0
            )
            done = surv * (1.0 - np.exp(-self.tail_hazard[rows] * over))
            rho = self.tail_win_share[rows]
            out[0] = out[0] + np.where(live, done * rho, 0.0)
            out[1] = out[1] + np.where(live, done * (1.0 - rho), 0.0)
        return out[0], out[1]


def _last_per_row(deal_of_rows: np.ndarray) -> np.ndarray:
    if len(deal_of_rows) == 0:
        return np.zeros(0, dtype=np.int64)
    return np.flatnonzero(np.append(deal_of_rows[1:] != deal_of_rows[:-1], True))


def open_book(
    deals: DealObservations, as_of, known_at, lanes, options: IncidenceOptions
) -> OpenBook:
    T, K = check_clocks(as_of, known_at)
    n, sd = deals.n_deals, deals.spell_deal
    end_of_day = (T + DAY).astype("datetime64[s]")
    end_known = ~np.isnat(deals.spell_end) & (deals.spell_end_recorded_at <= K)
    on = (
        (deals.spell_start <= T)
        & (~end_known | (effective_end(deals) > T))
        & (deals.created[sd] <= T)
        & (deals.observed_from[sd] <= T)
        & (deals.observed_to[sd] >= T)
    )
    rows = np.flatnonzero(on)
    rows = rows[_last_per_row(sd[rows])]
    d = sd[rows]
    start_of = np.full(n, np.datetime64("NaT", "D"))
    start_of[d] = deals.spell_start[rows]
    td = deals.transition_deal
    seen = (
        (deals.transition_effective < end_of_day)
        & (deals.transition_recorded <= K)
        & (deals.transition_recorded < end_of_day)
        & (deals.transition_effective.astype("datetime64[D]") >= start_of[td])
    )
    trows = np.flatnonzero(seen)
    trows = trows[_last_per_row(td[trows])]
    closed = [i for i, s in enumerate(deals.stages) if s in options.closed_stages]
    stage_of = np.full(n, -1, dtype=np.int64)
    stage_of[td[trows]] = deals.transition_stage[trows]
    stage_of[np.isin(stage_of, closed)] = -1
    lane_ok = (
        (deals.lane_valid_from <= T)
        & (deals.lane_recorded_at <= K)
        & (deals.lane_recorded_at < end_of_day)
    )
    lrows = np.flatnonzero(lane_ok)
    lrows = lrows[_last_per_row(deals.lane_deal[lrows])]
    lane_name = np.full(n, "", dtype=object)
    lane_name[deals.lane_deal[lrows]] = [
        deals.lanes[i] for i in deals.lane_index[lrows]
    ]
    where = {lane: i for i, lane in enumerate(lanes)}
    lane_ix = np.array([where.get(lane_name[x], -1) for x in d], dtype=np.int64)
    arows = np.flatnonzero(
        (deals.amount_effective < end_of_day) & (deals.amount_recorded <= K)
    )
    arows = arows[_last_per_row(deals.amount_deal[arows])]
    cents = np.full(n, np.nan)
    cents[deals.amount_deal[arows]] = deals.amount_cents[arows]
    keep = lane_ix >= 0
    d, lane_ix = d[keep], lane_ix[keep]
    age = ((T - deals.created[d]) // DAY).astype(np.int64)
    group = options.age_group(age)
    stages = tuple(deals.stages[s] if s >= 0 else UNKNOWN_STAGE for s in stage_of[d])
    return OpenBook(
        lane_ix,
        stages,
        age,
        tuple(options.age_labels[g] for g in group),
        cents[d] / 100.0,
        tuple(str(x) for x in deals.deal_ids[d]),
        int((~keep).sum()),
    )


def _arrays(ci) -> tuple[np.ndarray, np.ndarray, int, float]:
    return (
        np.asarray(ci.win, dtype=float),
        np.asarray(ci.loss, dtype=float),
        int(ci.support_end),
        float(ci.survival[ci.support_end]),
    )


def root_tail(ci) -> tuple[float, float]:
    """The constant daily hazard and its win share, from the root curve's last supported quarter:
    -ln(S_end / S_start) over the window, and the wins' share of the window's incidence."""
    end = int(ci.support_end)
    a = max(0, end - TAIL_WINDOW_DAYS)
    surv = np.asarray(ci.survival, dtype=float)
    win, loss = np.asarray(ci.win, dtype=float), np.asarray(ci.loss, dtype=float)
    if end <= a or surv[a] <= 1e-12 or surv[end] <= 1e-12:
        return 0.0, 0.5
    h = float(-np.log(surv[end] / surv[a]) / (end - a))
    dw, dl = win[end] - win[a], loss[end] - loss[a]
    return max(h, 0.0), float(dw / (dw + dl)) if dw + dl > 1e-12 else 0.5


def _extend(w, lo, end, parent, offset: int, tail) -> tuple[np.ndarray, np.ndarray]:
    """Continue (w, lo), supported to day `end`, on the parent's conditional daily hazards from its
    age `offset + end` onward, as far as the parent's own support goes."""
    if parent is None or end >= MAX_EXTENSION_DAYS:
        return w, lo
    pw, pl, pend, _ = _arrays(parent)
    psurv = np.asarray(parent.survival, dtype=float)
    first = offset + end + 1  # the parent's age on the cell's first unsupported day
    if first > pend:
        return w, lo
    ages = np.arange(first, pend + 1)
    s_prev = np.maximum(psurv[ages - 1], 1e-12)
    dw = np.maximum(pw[ages] - pw[ages - 1], 0.0) / s_prev
    dl = np.maximum(pl[ages] - pl[ages - 1], 0.0) / s_prev
    tot = dw + dl
    scale = np.where(tot > 1.0, 1.0 / np.maximum(tot, 1e-12), 1.0)
    dw, dl = dw * scale, dl * scale
    surv0 = max(1.0 - w[end] - lo[end], 0.0)
    surv = surv0 * np.cumprod(np.concatenate([[1.0], 1.0 - dw - dl]))[:-1]
    return (
        np.concatenate([w[: end + 1], w[end] + np.cumsum(surv * dw)]),
        np.concatenate([lo[: end + 1], lo[end] + np.cumsum(surv * dl)]),
    )


def _continue(w, lo, end, ancestors):
    """Continue (w, lo), supported to day `end`, along the same cell's curves above it: each, in turn,
    gives its conditional daily hazards over the days it supports beyond where the curve so far
    stops. Returns the longer curves, the new last supported day and the curve that reaches furthest
    (None if none was used)."""
    top = None
    for ci in ancestors:
        pw, pl, pend, _ = _arrays(ci)
        if pend <= end:
            continue
        psurv = np.asarray(ci.survival, dtype=float)
        days = np.arange(end + 1, pend + 1)
        s_prev = np.maximum(psurv[days - 1], 1e-12)
        dw = np.maximum(pw[days] - pw[days - 1], 0.0) / s_prev
        dl = np.maximum(pl[days] - pl[days - 1], 0.0) / s_prev
        tot = dw + dl
        scale = np.where(tot > 1.0, 1.0 / np.maximum(tot, 1e-12), 1.0)
        dw, dl = dw * scale, dl * scale
        surv0 = max(1.0 - w[end] - lo[end], 0.0)
        surv = surv0 * np.cumprod(np.concatenate([[1.0], 1.0 - dw - dl]))[:-1]
        w = np.concatenate([w[: end + 1], w[end] + np.cumsum(surv * dw)])
        lo = np.concatenate([lo[: end + 1], lo[end] + np.cumsum(surv * dl)])
        end, top = pend, ci
    return w, lo, end, top


def _conditional(ci, age: int):
    """The incidence of a deal that has survived to `age`, by days from now; None if the evidence ends before."""
    win, loss, end, _ = _arrays(ci)
    surv = np.asarray(ci.survival, dtype=float)
    if age > end:  # older than the evidence: only the root's constant tail applies
        return (np.zeros(1), np.zeros(1), 0, 1.0) if surv[end] > 1e-12 else None
    if surv[age] <= 1e-12:
        return None
    days = np.minimum(np.arange(end - age + 1) + age, end)
    return (
        (win[days] - win[age]) / surv[age],
        (loss[days] - loss[age]) / surv[age],
        end - age,
        float(surv[end] / surv[age]),
    )


def _pack(rows: list, tails: list | None = None) -> Curves:
    width = max([len(r[0]) for r in rows if r is not None], default=1)
    k = len(rows)
    win, loss = np.zeros((k, width)), np.zeros((k, width))
    support, surv = np.full(k, -1, dtype=np.int64), np.ones(k)
    hz, rho = np.zeros(k), np.full(k, 0.5)
    last_day = np.zeros(k, dtype=np.int64)
    for i, r in enumerate(rows):
        if r is None:
            continue
        w, lo, end, s = r
        win[i], loss[i] = (
            np.pad(w, (0, width - len(w)), "edge"),
            np.pad(lo, (0, width - len(lo)), "edge"),
        )
        support[i], surv[i] = end, s
        last_day[i] = len(w) - 1
        if tails is not None and tails[i] is not None:
            hz[i], rho[i] = tails[i]
    return Curves(win, loss, support, surv, hz, rho, last_day)


def _usable(ci) -> bool:
    return ci is not None and ci.support_end >= 0


def pipeline_curves(book: OpenBook, win_by_lane, lanes) -> tuple[Curves, np.ndarray]:
    """One curve per open deal, and where it came from: `cell`, `creation` or `none`."""
    cells = {
        lane: {(c.stage, c.age_group): c for c in (wp.cells if wp else ())}
        for lane, wp in win_by_lane.items()
    }
    rows, source, tails = [], [], []
    for i in range(len(book)):
        lane = lanes[book.lane[i]]
        wp = win_by_lane.get(lane)
        root = (
            wp.creation.incidence
            if wp is not None
            and wp.creation is not None
            and _usable(wp.creation.incidence)
            else None
        )
        tail = root_tail(root) if root is not None else None
        cell = cells.get(lane, {}).get((book.stage[i], book.age_group[i]))
        if cell is not None and _usable(cell.incidence):
            w, lo, end, sv = _arrays(cell.incidence)
            w, lo, end, top = _continue(w, lo, end, cell.ancestors)
            if (
                top is not None
            ):  # the evidence now reaches as far as the pooled cell above does
                sv = float(max(1.0 - w[end] - lo[end], 0.0))
                tail = root_tail(top)
            w, lo = _extend(w, lo, end, root, int(book.age_days[i]), tail)
            rows.append((w, lo, end, sv))
            tails.append(tail)
            source.append("cell")
            continue
        cond = _conditional(root, int(book.age_days[i])) if root is not None else None
        rows.append(cond)
        tails.append(tail)
        source.append("creation" if cond else "none")
    return _pack(rows, tails), np.array(source)


def creation_curves(win_by_lane, lanes) -> Curves:
    """The incidence from creation of each lane, for deals not yet created."""
    rows, tails = [], []
    for lane in lanes:
        wp = win_by_lane.get(lane)
        ok = (
            wp is not None
            and wp.creation is not None
            and _usable(wp.creation.incidence)
        )
        rows.append(_arrays(wp.creation.incidence) if ok else None)
        tails.append(root_tail(wp.creation.incidence) if ok else None)
    return _pack(rows, tails)
