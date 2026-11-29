"""Amounts of open deals: what a win books against the amount on record before it.

An open deal carries the amount on record (list). A win closes at the amount on record at the
close, which is often lower (a discount) and sometimes amended. So a won deal's booked amount is
measured against the amount on record at a monthly landmark before the close, the same
information the open book has at T, as recorded by then on both clocks (effective and recorded),
never the final amount.
"""

import numpy as np

from engine.harness.contract.snapshot import WON, DealObservations

from .clock import add_months, check_clocks

DAY = np.timedelta64(1, "D")


def _amount_at(
    deals: DealObservations, a0: int, a1: int, effective_before, recorded_by
):
    """The latest amount (cents) in rows a0:a1 effective before and recorded by the given instants."""
    seen = np.flatnonzero(
        (deals.amount_effective[a0:a1] < effective_before)
        & (deals.amount_recorded[a0:a1] <= recorded_by)
    )
    return float(deals.amount_cents[a0 + seen[-1]]) if len(seen) else None


def booked_to_recorded(
    deals: DealObservations,
    as_of,
    known_at,
    months: int,
    landmarks: int = 24,
    upto=None,
) -> dict[str, np.ndarray]:
    """Booked amount over the amount on record at the last monthly landmark before the close, for
    each deal won in the trailing `months`, by the lane it was in at the close. A win counts at its
    effective close date and only if recorded by K; one that was not open at any landmark before
    its close (created and won within a month) has no ratio."""
    T, K = check_clocks(as_of, known_at)
    last = T if upto is None else min(T, upto)
    marks = [add_months(T, -k) for k in range(1, landmarks + 1)]
    spell = np.flatnonzero(
        (deals.spell_outcome == WON)
        & (deals.spell_close_date > add_months(T, -months))
        & (deals.spell_close_date <= last)
        & (deals.spell_end_recorded_at <= K)
    )
    out: dict[str, list[float]] = {}
    for r in spell:
        d, close = deals.spell_deal[r], deals.spell_close_date[r]
        before = [m for m in marks if deals.spell_start[r] <= m < close]
        if not before:
            continue
        mark = max(before)
        a0, a1 = np.searchsorted(deals.amount_deal, [d, d + 1])
        l0, l1 = np.searchsorted(deals.lane_deal, [d, d + 1])
        booked = _amount_at(deals, a0, a1, (close + DAY).astype("datetime64[s]"), K)
        recorded = _amount_at(
            deals,
            a0,
            a1,
            (mark + DAY).astype("datetime64[s]"),
            (mark + DAY).astype("datetime64[s]"),
        )
        seen_lane = np.flatnonzero(
            (deals.lane_valid_from[l0:l1] <= close)
            & (deals.lane_recorded_at[l0:l1] <= K)
        )
        if booked is None or not recorded or len(seen_lane) == 0:
            continue
        lane = deals.lanes[int(deals.lane_index[l0 + seen_lane[-1]])]
        out.setdefault(lane, []).append(booked / recorded)
    return {k: np.array(v) for k, v in out.items()}


def ratio_draws(rng: np.random.Generator, mean, sd) -> np.ndarray:
    """One ratio per deal: lognormal with exactly this `mean` and standard deviation `sd`. It is
    positive without a clip, so the draws average the ratio the point forecast uses."""
    mean, sd = np.asarray(mean, dtype=float), np.asarray(sd, dtype=float)
    var = np.log1p((sd / np.maximum(mean, 1e-12)) ** 2)
    return np.exp(
        np.log(np.maximum(mean, 1e-12))
        - var / 2
        + np.sqrt(var) * rng.standard_normal(var.shape)
    )


def open_ratios(
    lane_of_deal: np.ndarray, size: dict, lanes
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Per open deal: the booked-to-recorded ratio and its spread from its lane's deal size, and
    whether the ratio was measured (a lane whose size lacks one books at the recorded amount)."""
    mean, sd, measured = (
        np.ones(len(lane_of_deal)),
        np.zeros(len(lane_of_deal)),
        np.zeros(len(lane_of_deal), dtype=bool),
    )
    for i, lane in enumerate(lanes):
        sz = size.get(lane)
        if sz is None or getattr(sz, "n_ratio", 0) <= 0:
            continue
        here = lane_of_deal == i
        mean[here], sd[here], measured[here] = (
            sz.booked_to_recorded,
            sz.booked_ratio_sd,
            True,
        )
    return mean, sd, measured
