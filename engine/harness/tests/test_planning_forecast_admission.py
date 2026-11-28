"""Admission through capacity: the contract's routing, fraction and queue rules, and fixture B reproduced."""

import numpy as np
import pytest

from engine.harness.contract.workload import load_workload_b
from engine.harness.planning.admission import split_slots, step_queue


def test_largest_remainder_gives_leftovers_to_the_largest_fractions_ties_to_the_earlier():
    assert split_slots(4, [4, 2], True).tolist() == [3, 1]  # fixture B, month 1
    assert split_slots(1, [2, 2], True).tolist() == [
        1,
        0,
    ]  # a tie goes to the earlier lane
    assert split_slots(5, [3, 3], True).tolist() == [3, 2]
    assert split_slots(9, [3, 4], True).tolist() == [
        3,
        4,
    ]  # room for all: everyone takes all


def test_fractional_split_is_proportional_and_never_exceeds_a_lane_or_the_room():
    got = split_slots(4.0, [4.0, 2.0], False)
    assert got == pytest.approx([8 / 3, 4 / 3])
    assert split_slots(10.0, [4.0, 2.0], False).tolist() == [4.0, 2.0]
    assert split_slots(0.0, [4.0, 2.0], False).tolist() == [0.0, 0.0]
    assert split_slots(3.0, [0.0, 0.0], False).tolist() == [0.0, 0.0]


def test_oldest_demand_goes_first_and_the_unadmitted_expire_after_the_wait():
    queue = np.array([[3, 2]])  # arrived last period: this is their one retry
    step = step_queue(4, queue, np.array([5, 5]), 1, True)
    assert step.admitted.tolist() == [
        2,
        2,
    ]  # 4 slots over 3:2 -> 2.4 / 1.6 -> 2, 2 (largest remainder)
    assert step.expired.tolist() == [1, 0]
    assert step.queue_end.tolist() == [[5, 5]]  # new demand finds no room and waits


def test_a_longer_wait_serves_the_oldest_age_class_first():
    queue = np.array([[1, 1], [2, 0]])  # age 1 is older than age 0
    step = step_queue(2, queue, np.array([4, 4]), 2, True)
    assert step.admitted.tolist() == [2, 0]  # the two oldest take both slots
    assert step.expired.tolist() == [0, 0]  # age 1 was served; nothing aged out
    assert step.queue_end.tolist() == [[4, 4], [1, 1]]


def test_zero_wait_means_unadmitted_new_demand_expires_at_once():
    step = step_queue(1, np.zeros((0, 2), dtype=int), np.array([2, 2]), 0, True)
    assert step.admitted.sum() == 1
    assert step.expired.sum() == 3
    assert step.queue_end.shape == (0, 2)


def test_fractional_mode_conserves_demand_exactly():
    queue = np.array([[1.5, 0.5], [0.7, 0.2]])
    new = np.array([2.2, 1.1])
    step = step_queue(2.5, queue, new, 2, False)
    total_in = queue.sum() + new.sum()
    total_out = step.admitted.sum() + step.expired.sum() + step.queue_end.sum()
    assert total_out == pytest.approx(total_in)
    assert step.admitted.sum() == pytest.approx(2.5)


def reference_closings(inputs, lane, m, admitted):
    """Fixture B's lifetime rule: the initial closings, plus what was admitted two months earlier."""
    return inputs["lane_inputs"][lane]["initial_closings"][m] + (
        admitted[m - 2] if m >= 2 else 0
    )


def test_fixture_b_admissions_queue_and_expiry_are_reproduced_exactly():
    _, inputs, expected = load_workload_b()
    lanes, n = inputs["lanes"], len(inputs["months"])
    ceiling = inputs["carrying_ceiling"]
    capacity = expected["team_tables"][inputs["team"]]["carrying_capacity"]
    open_now = np.array([inputs["lane_inputs"][k]["initial_open"] for k in lanes])
    queue = np.zeros(
        (1, len(lanes)), dtype=np.int64
    )  # one retry age: demand waits one month
    admitted = {k: [] for k in lanes}
    got = {k: {"expired": [], "queue_end": []} for k in lanes}
    assert capacity[0] == 2 * ceiling
    for m in range(n):
        closings = np.array(
            [reference_closings(inputs, k, m, admitted[k]) for k in lanes]
        )
        room = int(capacity[m] - open_now.sum() + closings.sum())
        new = np.array(
            [
                inputs["lane_inputs"][k]["arrivals"][m]
                - inputs["lane_inputs"][k]["rejected_fit"][m]
                for k in lanes
            ]
        )
        step = step_queue(room, queue, new, 1, True)
        queue = step.queue_end
        open_now = open_now + step.admitted - closings
        for i, k in enumerate(lanes):
            admitted[k].append(int(step.admitted[i]))
            got[k]["expired"].append(int(step.expired[i]))
            got[k]["queue_end"].append(int(queue[0, i]))
    for k in lanes:
        want = expected["lane_tables"][k]
        assert admitted[k] == want["admissions"], k
        assert got[k]["expired"] == want["exits"]["expired_no_capacity"], k
        assert got[k]["queue_end"] == want["queue_end"], k
