"""Admission through a team's carrying capacity: the stock-and-flow contract's queue rules.

Demand is served oldest first: each age class of the queue, then the period's new demand (arrivals
net of what leaves for fit). Within a class the room splits across lanes in proportion to class
size (the lanes of a team share one pool). In whole deals the split is the contract's largest
remainder (floors, then one slot each to the largest fractions, ties to the earlier lane); in
expectation it is the exact proportional share. Demand not admitted in its arrival period waits;
once it has waited `max_wait` periods without room it expires.

`queue[a, lane]` at the start of a period is demand that arrived `a + 1` periods ago. A queue
with `max_wait` rows is complete: the oldest row is on its last retry.
"""

from dataclasses import dataclass
from datetime import date

import numpy as np

from .priors import EXPIRY_WAIT_MIN_EPISODES, EXPIRY_WAIT_PRIOR_DAYS


@dataclass(frozen=True)
class QueueStep:
    admitted: np.ndarray  # per lane
    expired: np.ndarray  # per lane: waited the configured wait and found no room
    queue_end: np.ndarray  # (age, lane): row 0 arrived this period and waits one more


def split_slots(slots, sizes, integer: bool) -> np.ndarray:
    """What each class member takes of `slots`: all of it if the room suffices, else its share."""
    sizes = np.asarray(sizes, dtype=np.int64 if integer else float)
    total = sizes.sum()
    if total <= slots:
        return sizes.copy()
    if slots <= 0 or total <= 0:
        return np.zeros_like(sizes)
    if not integer:
        return sizes * (slots / total)
    exact = sizes * int(slots) / total
    out = np.floor(exact).astype(np.int64)
    order = sorted(range(len(sizes)), key=lambda i: (-(exact[i] - out[i]), i))
    for i in order[: int(slots) - int(out.sum())]:
        out[i] += 1
    return out


def serve(room, queue, new, integer: bool):
    """Serve the queue oldest first, then `new`, within `room`: (admitted, queue left, new left)."""
    dtype = np.int64 if integer else float
    queue, new = np.asarray(queue, dtype=dtype), np.asarray(new, dtype=dtype)
    admitted = np.zeros(new.shape, dtype=dtype)
    left = queue.copy()
    remaining = room
    for age in range(len(queue) - 1, -1, -1):  # oldest class first
        take = split_slots(remaining, left[age], integer)
        left[age] -= take
        admitted += take
        remaining -= take.sum()
    take = split_slots(remaining, new, integer)
    return admitted + take, left, new - take


def age(left, new_left, max_wait: int) -> tuple[np.ndarray, np.ndarray]:
    """End of the period: what is still unserved waits one more period, or expires after `max_wait`."""
    expired = np.zeros(new_left.shape, dtype=new_left.dtype)
    queue_end = np.zeros((max_wait, new_left.size), dtype=new_left.dtype)
    if max_wait > 0:
        queue_end[0] = new_left
        for a in range(len(left)):
            if a + 1 < max_wait:
                queue_end[a + 1] = left[a]
            else:
                expired += left[a]
    else:
        expired += new_left
        expired += left.sum(axis=0) if len(left) else 0
    return expired, queue_end


def step_queue(room, queue, new, max_wait: int, integer: bool) -> QueueStep:
    """One period: serve the queue oldest first, then `new`, within `room`, then age what is left."""
    admitted, left, new_left = serve(room, queue, new, integer)
    expired, queue_end = age(left, new_left, max_wait)
    return QueueStep(admitted, expired, queue_end)


# ---- dated sub-steps ------------------------------------------------------------------------------


@dataclass(frozen=True)
class Stepping:
    """Options a run may carry (mix into ForecastOptions): admission in sub-steps of `step_days`
    inside each month, instead of one round per month. 0 keeps the monthly rounds and the
    configured `queue_max_wait` periods. `expiry_wait_days` overrides the evidence."""

    step_days: int = 0
    expiry_wait_days: float | None = None


def step_days_of(options) -> int:
    return int(getattr(options, "step_days", 0) or 0)


def steps_in(days: int, step_days: int) -> int:
    """Sub-steps in a period of `days` days (a stub month has fewer): at least one."""
    return max(1, int(days / step_days + 0.5)) if step_days > 0 else 1


def wait_steps_of(wait_days: float, step_days: int) -> int:
    """Queue rows for a wait of `wait_days`: demand is offered a place at the end of each step, so
    a wait of k steps is its arrival step plus k-1 more (the queue keeps k-1 rows)."""
    return max(0, int(wait_days / step_days + 0.5) - 1)


def step_room(room, free0, nsub: int, step: int, carry) -> float:
    """Room offered at a sub-step: the room free at the start of the period (`free0`) is all open
    to the first step; the rest of the period's room, released by wins and losses as the period
    goes, arrives evenly over the steps; unused room carries forward. A single step gets it all."""
    if nsub == 1 or np.isinf(room):
        return room
    return (free0 if step == 0 else 0.0) + (room - free0) / nsub + carry


def age_days(episode, as_of: date) -> int:
    return max(0, (as_of - date.fromisoformat(episode.offered_on)).days)


def expiry_wait(episodes, as_of: date, options) -> tuple[float, str]:
    """Days demand waits before it expires: given, else the age of the oldest outstanding episode
    when enough are outstanding, else the declared prior (priors.py)."""
    given = getattr(options, "expiry_wait_days", None)
    if given is not None:
        return float(given), "given"
    ages = [age_days(e, as_of) for e in episodes]
    if len(ages) >= EXPIRY_WAIT_MIN_EPISODES:
        return float(max(ages)), f"the oldest of {len(ages)} outstanding episodes at T"
    return (
        float(EXPIRY_WAIT_PRIOR_DAYS),
        f"prior: {len(ages)} outstanding episodes, fewer than {EXPIRY_WAIT_MIN_EPISODES} (priors.py)",
    )
