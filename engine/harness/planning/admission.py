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

import numpy as np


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
