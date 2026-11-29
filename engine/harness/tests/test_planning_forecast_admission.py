"""Admission through capacity: the contract's routing, fraction and queue rules, and fixture B reproduced."""

import dataclasses
from datetime import date

import numpy as np
import pytest

from engine.harness.contract.snapshot import OutstandingEpisode
from engine.harness.contract.workload import load_workload_b
from engine.harness.planning.admission import (
    expiry_wait,
    split_slots,
    step_queue,
    steps_in,
    wait_steps_of,
)
from engine.harness.planning.assumptions import RunRate
from engine.harness.planning.forecast import ForecastOptions, check_flow, forecast
from engine.harness.planning.simulate import simulate
from engine.harness.tests.forecast_support import AS_OF, with_assumptions, world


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


# ---- dated sub-steps inside each month ---------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class Weekly(ForecastOptions):
    expiry_wait_days: float | None = 14.0


def episodes(n, oldest, lane="Partner"):
    return tuple(
        OutstandingEpisode(
            lane,
            f"L{k}",
            1,
            str(
                date(2025, 12, 31).fromordinal(
                    date(2025, 12, 31).toordinal()
                    - (1 + k * (oldest - 1) // max(n - 1, 1))
                )
            ),
            0,
        )
        for k in range(n)
    )


def test_a_period_has_a_step_for_each_week_and_a_wait_of_k_steps_keeps_k_minus_one_rows():
    assert [steps_in(d, 7) for d in (31, 30, 28, 11, 3)] == [4, 4, 4, 2, 1]
    assert steps_in(31, 0) == 1  # monthly rounds
    assert [wait_steps_of(d, 7) for d in (14, 13, 7, 3, 21)] == [1, 1, 0, 0, 2]


def test_the_expiry_wait_is_the_oldest_outstanding_episode_else_the_declared_prior():
    many = episodes(12, 13)
    assert expiry_wait(many, date(2025, 12, 31), ForecastOptions())[0] == 13.0
    few = episodes(3, 13)
    wait, how = expiry_wait(few, date(2025, 12, 31), ForecastOptions())
    assert wait == 14.0 and "prior" in how
    assert expiry_wait(many, date(2025, 12, 31), Weekly(expiry_wait_days=9.0))[0] == 9.0


def busy_partner(options):
    """Partner offers 30 a month into a team with no room, so everything waits or expires."""
    snap, deals, roster, ev = world()
    ev = with_assumptions(ev, **{"run_rate|Partner": RunRate(30.0, 20.0, 40.0)})
    return forecast(snap, deals, roster, ev, AS_OF, 3, options)


def test_with_weekly_steps_demand_expires_inside_the_month_it_waited_in():
    monthly = busy_partner(
        ForecastOptions(step_days=0, mql_schedule={"Paid": [0.0] * 3})
    )
    weekly = busy_partner(Weekly(mql_schedule={"Paid": [0.0] * 3}))
    # monthly rounds: month 1's demand waits one whole period before it can expire
    assert monthly.exits[1, 0, 1] == 0.0
    # weekly: three of the month's four weekly cohorts (7.5 each) have waited 14 days by month end;
    # the team admits about 9 of the 30 from them, and the rest leave
    assert weekly.exits[1, 0, 1] == pytest.approx(30.0 - 7.5 - weekly.admissions[1, 0])
    assert weekly.queue_end[1, 0] == pytest.approx(
        7.5
    )  # only the last week is still waiting
    assert monthly.queue_end[1, 0] > 20.0  # the whole month waits one more period
    assert check_flow(weekly)["queue"] < 1e-9


def test_default_options_run_weekly_steps_and_step_days_zero_the_monthly_rounds():
    assert ForecastOptions().step_days == 7
    base = {"mql_schedule": {"Paid": [0.0] * 3}}
    default = busy_partner(ForecastOptions(**base))
    weekly = busy_partner(ForecastOptions(step_days=7, **base))
    monthly = busy_partner(ForecastOptions(step_days=0, **base))
    assert default.exits[1, 0, 1] == weekly.exits[1, 0, 1] > 0.0
    assert (
        monthly.exits[1, 0, 1] == 0.0
    )  # monthly: the month's demand waits one more period


def test_outstanding_episodes_enter_the_queue_by_their_age_in_days_and_the_wait_is_flagged():
    snap, deals, roster, ev = world()
    queue_end = snap.queue_end.values.copy()
    queue_end[1, -1] = 12
    snap = dataclasses.replace(
        snap,
        outstanding_episodes=episodes(12, 13),
        queue_end=dataclasses.replace(snap.queue_end, values=queue_end),
    )
    fc = forecast(snap, deals, roster, ev, AS_OF, 2, Weekly(expiry_wait_days=None))
    assert fc.queue_start[1, 0] == 12.0
    assert any(f.code == "admission_steps" and "13 days" in f.message for f in fc.flags)


def test_room_free_at_the_start_of_the_month_is_open_to_the_first_weekly_step():
    snap, deals, roster, ev = world(
        n_open=2
    )  # ceiling 12, two open: ten slots free on day one
    queue_end = snap.queue_end.values.copy()
    queue_end[0, -1] = 10
    snap = dataclasses.replace(
        snap,
        outstanding_episodes=episodes(10, 5, lane="Paid"),  # all on their last retry
        queue_end=dataclasses.replace(snap.queue_end, values=queue_end),
    )
    options = Weekly(arrivals={"Paid": [0.0] * 2, "Partner": [0.0] * 2})
    fc = forecast(snap, deals, roster, ev, AS_OF, 2, options)
    paid = fc.lanes.index("Paid")
    assert fc.queue_start[paid, 0] == 10.0
    assert fc.admissions[paid, 0] == pytest.approx(10.0)
    assert fc.exits[paid, 0, 1] == pytest.approx(0.0)
    assert check_flow(fc)["queue"] < 1e-9


def test_a_simulated_run_with_weekly_steps_is_whole_deals_and_keeps_the_queue_identity():
    snap, deals, roster, ev = world()
    ev = with_assumptions(ev, **{"run_rate|Partner": RunRate(30.0, 20.0, 40.0)})
    dist = simulate(
        snap, deals, roster, [ev] * 10, AS_OF, 3, np.random.default_rng(3),
        Weekly(mql_schedule={"Paid": [50.0] * 3}), 2025, True,
    )  # fmt: skip
    for fc in dist.runs:
        for name in ("arrivals", "admissions", "queue_end", "exits"):
            arr = getattr(fc, name)
            assert np.allclose(
                arr[np.isfinite(arr)], np.round(arr[np.isfinite(arr)])
            ), name
        assert check_flow(fc)["queue"] < 1e-9 and check_flow(fc)["open"] < 1e-9
