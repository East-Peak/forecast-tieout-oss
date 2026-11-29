"""Reopening: a lost deal that comes back as a new selling spell.

A deal lost before T can come back (the contract starts spell n + 1 and the deal re-enters the open
stock, taking a slot). `reopen_counts` reads from the deals' own history as known at (T, K) how often
that happens, by days since the loss, in fixed intervals; the estimator pools the interval rates
along the lane hierarchy into a `ReopenRate`. `lost_book` lists the deals lost shortly before T that
have not come back, so the forecast can let some of them reopen after T. A reopened deal then follows
the lane's creation curve from its reopen date (the engine's cohort rule), at the amount that was on
record at its loss times the lane's booked-to-recorded ratio.
"""

from dataclasses import dataclass

import numpy as np

from engine.harness.contract.snapshot import LOST, DealObservations

from .assumptions import ReopenRate
from .clock import add_months, check_clocks
from .priors import INCIDENCE_INTERVAL_DAYS, REOPEN_INTERVALS

DAY = np.timedelta64(1, "D")


@dataclass(frozen=True)
class ReopenCounts:
    """Reopenings and lost spells at risk of one, by interval of days since the loss."""

    events: np.ndarray  # (intervals,)
    at_risk: np.ndarray


@dataclass(frozen=True)
class LostBook:
    """Deals lost shortly before T that had not come back by T, as known at (T, K)."""

    lane: np.ndarray  # index into the lanes asked for
    since: np.ndarray  # days from the loss to T
    amount: np.ndarray  # dollars on record at the loss; NaN where none was known
    deal_id: tuple[str, ...]

    def __len__(self) -> int:
        return len(self.deal_id)


def _lost_spells(deals: DealObservations, T, K, lanes, floor):
    """(spell row, lane index, loss date, reopen delay or -1) of each LOST spell recorded by K and
    effective on or before T and after `floor`, in a lane of `lanes`; the delay is of a next spell
    that had started by T."""
    where = {lane: i for i, lane in enumerate(lanes)}
    key = {
        (int(d), int(q)): r
        for r, (d, q) in enumerate(zip(deals.spell_deal, deals.spell_seq, strict=True))
    }
    rows = np.flatnonzero(
        (deals.spell_outcome == LOST)
        & (deals.spell_end_recorded_at <= K)
        & (deals.spell_close_date <= T)
        & (deals.spell_close_date > floor)
    )
    out = []
    for r in rows:
        d, loss = int(deals.spell_deal[r]), deals.spell_close_date[r]
        ix = deals.lane_at(d, loss, K)
        lane = where.get(deals.lanes[ix], -1) if ix >= 0 else -1
        if lane < 0:
            continue
        nxt = key.get((d, int(deals.spell_seq[r]) + 1))
        delay = -1
        if nxt is not None and deals.spell_start[nxt] <= T:
            delay = max(int((deals.spell_start[nxt] - loss) // DAY), 0)
        out.append((r, lane, loss, delay))
    return out


def reopen_counts(
    deals: DealObservations,
    as_of,
    known_at,
    lanes,
    months: int,
    interval_days: int = INCIDENCE_INTERVAL_DAYS,
    intervals: int = REOPEN_INTERVALS,
) -> dict[str, ReopenCounts]:
    """Reopenings by interval since the loss, per lane, over the spells lost in the trailing
    `months`. A lost spell is at risk in an interval if it had not reopened before it and was
    observed (until T) for all of it; a partly observed interval is left out for everyone, so
    that the censored are not dropped while the reopened are kept."""
    T, K = check_clocks(as_of, known_at)
    out = {
        lane: ReopenCounts(np.zeros(intervals), np.zeros(intervals)) for lane in lanes
    }
    for _, lane, loss, delay in _lost_spells(
        deals, T, K, lanes, add_months(T, -months)
    ):
        seen = int((T - loss) // DAY)
        full = min(seen // interval_days, intervals)  # intervals observed in full
        first_gone = intervals if delay < 0 else delay // interval_days
        for k in range(min(full, first_gone + 1)):
            c = out[lanes[lane]]
            c.at_risk[k] += 1
            if delay >= 0 and k == first_gone:
                c.events[k] += 1
    return out


def lost_book(deals: DealObservations, as_of, known_at, lanes, days: int) -> LostBook:
    """The deals lost in the last `days` before T (effective close, recorded by K) that had not
    reopened by T, each with the amount on record at its loss."""
    T, K = check_clocks(as_of, known_at)
    lane, since, amount, ids = [], [], [], []
    for r, ln, loss, delay in _lost_spells(deals, T, K, lanes, T - days * DAY):
        if delay >= 0:
            continue
        d = int(deals.spell_deal[r])
        a0, a1 = np.searchsorted(deals.amount_deal, [d, d + 1])
        seen = np.flatnonzero(
            (deals.amount_effective[a0:a1] < (loss + DAY).astype("datetime64[s]"))
            & (deals.amount_recorded[a0:a1] <= K)
        )
        lane.append(ln)
        since.append(int((T - loss) // DAY))
        amount.append(
            deals.amount_cents[a0 + seen[-1]] / 100.0 if len(seen) else np.nan
        )
        ids.append(str(deals.deal_ids[d]))
    return LostBook(
        np.array(lane, dtype=np.int64),
        np.array(since, dtype=np.int64),
        np.array(amount, dtype=float),
        tuple(ids),
    )


KINDS = (
    "pipeline",
    "lost",
)  # where a reopened deal came from: the open pipeline, or the lost book


class Reopenings:
    """The lost deals that may come back during a run, and when.

    Each loss is an event with a loss time in the run's clock (days from T; negative for a deal
    already lost), the lane it was in, and the dollars it books if it wins after reopening. In
    expectation a loss reopens in a window with the chance the lane's `ReopenRate` gives that window,
    given that it had not reopened by T; with an rng each loss draws once whether and when it does.
    A lane with no rate loses for good."""

    def __init__(self, rates: dict[int, ReopenRate], n_lanes: int, rng=None):
        self.rates, self.n_lanes, self.rng = rates, n_lanes, rng
        self._cols = {
            k: [] for k in ("lane", "kind", "t_loss", "mass", "dollars", "t_reopen")
        }

    def lose(self, lane, kind: int, t_loss, mass, dollars) -> None:
        """Record losses: arrays (or scalars) of lane, loss time, mass (1 each in a simulation) and dollars."""
        lane = np.atleast_1d(lane)
        t_loss = np.broadcast_to(np.asarray(t_loss, dtype=float), lane.shape)
        mass = np.broadcast_to(np.asarray(mass, dtype=float), lane.shape)
        dollars = np.broadcast_to(np.asarray(dollars, dtype=float), lane.shape)
        keep = np.array([int(i) in self.rates for i in lane], dtype=bool)
        if not keep.any():
            return
        lane, t_loss, mass, dollars = (
            lane[keep],
            t_loss[keep],
            mass[keep],
            dollars[keep],
        )
        when = np.full(len(lane), np.inf)
        if self.rng is not None:
            for i in np.unique(lane):
                here = lane == i
                rate = self.rates[int(i)]
                gone = rate.cumulative(np.maximum(-t_loss[here], 0.0))
                v = gone + self.rng.random(int(here.sum())) * (1.0 - gone)
                when[here] = t_loss[here] + rate.delay(v)
        for name, col in (
            ("lane", lane), ("kind", np.full(len(lane), kind)), ("t_loss", t_loss),
            ("mass", mass), ("dollars", dollars), ("t_reopen", when),
        ):  # fmt: skip
            self._cols[name].append(col)

    def entering(self, start: float, end: float) -> tuple[np.ndarray, np.ndarray]:
        """(count, dollars) of deals reopening in [start, end), shaped (kinds, lanes)."""
        n, dollars = (
            np.zeros((len(KINDS), self.n_lanes)),
            np.zeros((len(KINDS), self.n_lanes)),
        )
        if not self._cols["lane"]:
            return n, dollars
        c = {k: np.concatenate(v) for k, v in self._cols.items()}
        for i in np.unique(c["lane"]):
            here = c["lane"] == i
            kind, t_loss = c["kind"][here].astype(int), c["t_loss"][here]
            mass, money = c["mass"][here], c["dollars"][here]
            if self.rng is not None:
                share = (
                    (c["t_reopen"][here] >= start) & (c["t_reopen"][here] < end)
                ).astype(float)
            else:
                rate = self.rates[int(i)]
                first = np.maximum(start, t_loss) - t_loss
                gone = rate.cumulative(np.maximum(-t_loss, 0.0))
                share = np.maximum(
                    rate.cumulative(end - t_loss) - rate.cumulative(first), 0.0
                ) / np.maximum(1.0 - gone, 1e-12)
            np.add.at(n, (kind, int(i)), mass * share)
            np.add.at(dollars, (kind, int(i)), money * share)
        return n, dollars
