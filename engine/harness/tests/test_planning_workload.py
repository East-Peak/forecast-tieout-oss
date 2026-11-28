"""The carrying ceiling: open deals per ramped AE, from the workload stock."""

import calendar
import dataclasses

import numpy as np
import pytest

from engine.harness.contract.snapshot import Measure
from engine.harness.contract.workload import load_workload_b
from engine.harness.planning.workload import CeilingOptions, estimate_ceilings
from engine.harness.synth.params import CompanyParams
from engine.harness.tests.planning_support import make_snapshot, observable, person_rows

K = "2030-01-01T00:00:00Z"


def end_of(label):
    y, m = int(label[:4]), int(label[5:])
    return f"{label}-{calendar.monthrange(y, m)[1]:02d}"


def masked(measure):
    return Measure(
        measure.axes, np.zeros_like(measure.values), np.ones(measure.shape, dtype=bool)
    )


def test_fixture_b_has_a_ceiling_of_four_per_ramped_ae():
    snap, _, _ = load_workload_b()
    out = estimate_ceilings(snap, "2025-09-30", "2025-09-30T00:00:00Z")["AE-SMB"]
    assert out.payload.status == "estimated" and out.payload.ceiling == pytest.approx(
        4.0
    )
    assert out.ramped_source == "snapshot"
    assert (
        out.payload.constrained_months == 6
    )  # demand waited and admissions flowed, February to July
    assert (
        out.payload.ceiling_low == pytest.approx(4.0)
        and out.payload.ceiling_high >= 4.0
    )


def test_a_masked_stock_makes_the_ceiling_unavailable_with_the_reason():
    snap, _, _ = load_workload_b()
    gone = dataclasses.replace(snap, open_end=masked(snap.open_end))
    out = estimate_ceilings(gone, "2025-09-30", "2025-09-30T00:00:00Z")["AE-SMB"]
    assert out.payload.status == "unavailable" and out.payload.ceiling is None
    assert "open_end" in out.payload.reason and out.completeness == "incomplete"


def test_a_lower_bound_stock_is_not_an_upper_tail():
    snap, _, _ = load_workload_b()
    bound = dataclasses.replace(
        snap,
        open_end=Measure(snap.open_end.axes, snap.open_end.values, bound="lower_bound"),
    )
    out = estimate_ceilings(bound, "2025-09-30", "2025-09-30T00:00:00Z")["AE-SMB"]
    assert out.payload.status == "unavailable" and "lower_bound" in out.payload.reason


def test_without_ramped_heads_or_an_ae_roster_the_ceiling_is_unavailable():
    snap, _, _ = load_workload_b()
    bare = dataclasses.replace(
        snap,
        ramped_heads=masked(snap.ramped_heads),
        roster=type(snap.roster)(()),
        persons=(),
        sourced_by_person=Measure(
            ("person", "month"), np.zeros((0, 8), dtype=np.int64)
        ),
    )
    out = estimate_ceilings(bare, "2025-09-30", "2025-09-30T00:00:00Z")["AE-SMB"]
    assert out.payload.status == "unavailable" and "roster" in out.payload.reason


def test_ramped_heads_come_from_the_roster_when_the_snapshot_masks_them():
    snap, _, _ = load_workload_b()
    derived = dataclasses.replace(snap, ramped_heads=masked(snap.ramped_heads))
    out = estimate_ceilings(
        derived, "2025-09-30", "2025-09-30T00:00:00Z", CeilingOptions()
    )["AE-SMB"]
    assert out.ramped_source == "roster" and out.payload.status == "estimated"
    # the default carry ramp (0 then 1/2 in the first two tenure months) credits the June hire late
    assert out.payload.ceiling == pytest.approx(4.0, rel=0.2)


def stock_world(stock_per_head, queue=0, months=24, heads=5):
    rows = []
    for i in range(heads):
        rows += person_rows(f"A{i}", "AE", "AE-X", "2020-01-01")
    labels = tuple(f"{2024 + k // 12}-{k % 12 + 1:02d}" for k in range(months))
    stock = np.array([[round(s * heads) for s in stock_per_head]], dtype=np.int64)
    q = np.array([[queue] * months], dtype=np.int64)
    return make_snapshot(
        labels, rows, open_end=Measure(("lane", "month"), stock),
        queue_end=Measure(("lane", "month"), q),
        open_start=Measure(("lane", "month"), stock),
        admissions=Measure(("lane", "month"), np.ones((1, months), dtype=np.int64)),
        ramped_heads=Measure(("team", "month"), np.full((1, months), heads)),
        heads=Measure(("team", "month"), np.full((1, months), heads)),
    ), labels  # fmt: skip


def test_a_stock_never_pressed_against_capacity_is_unidentified_not_a_number():
    rng = np.random.default_rng(1)
    snap, labels = stock_world(rng.uniform(4, 8, 24))
    out = estimate_ceilings(snap, end_of(labels[-1]), K)["AE-X"]
    assert out.payload.status == "unidentified" and out.payload.ceiling is None
    assert out.payload.constrained_months == 0
    assert out.payload.observed_upper_tail == pytest.approx(
        7.5, abs=0.6
    )  # what it reached, not a ceiling
    assert "constrained" in out.payload.reason


def test_the_same_stock_with_demand_waiting_at_the_top_is_a_ceiling():
    rng = np.random.default_rng(1)
    top = np.arange(24) % 3 == 0  # every third month the stock is full and demand waits
    snap, labels = stock_world(np.where(top, 8.0, rng.uniform(4, 7, 24)))
    queue = np.where(top, 2, 0)[None, :]
    snap = dataclasses.replace(snap, queue_end=Measure(("lane", "month"), queue))
    out = estimate_ceilings(snap, end_of(labels[-1]), K)["AE-X"]
    assert out.payload.status == "estimated"
    assert out.payload.ceiling == pytest.approx(8.0, abs=0.01)
    assert out.payload.constrained_months == 8


def test_the_ceiling_is_read_where_demand_waited_not_at_the_tallest_stock():
    # demand waits in the quiet months (5 per head); the tall months (12) have no queue
    per_head = np.where(np.arange(24) % 8 == 0, 12.0, 5.0)
    snap, labels = stock_world(per_head)
    queue = np.array(
        [[0 if k % 8 == 0 or k == 23 else 2 for k in range(24)]]
    )  # none in the last month
    snap = dataclasses.replace(snap, queue_end=Measure(("lane", "month"), queue))
    out = estimate_ceilings(snap, end_of(labels[-1]), K)["AE-X"]
    assert out.payload.status == "estimated" and out.payload.ceiling == pytest.approx(
        5.0
    )
    assert out.payload.observed_upper_tail == pytest.approx(
        12.0
    )  # the tall months did not set it


def test_a_team_with_few_months_is_never_shrunk_toward_the_other_teams():
    rows = []
    for i in range(4):
        rows += person_rows(f"A{i}", "AE", "AE-X", "2020-01-01")
        rows += person_rows(f"B{i}", "AE", "AE-Y", "2020-01-01")
    months = 24
    labels = tuple(f"{2024 + k // 12}-{k % 12 + 1:02d}" for k in range(months))
    stock = np.array(
        [[40] * months, [28] * months], dtype=np.int64
    )  # 10 and 7 per head
    ramped = np.array([[4] * months, [4] * months])
    ramped[1, :18] = 0  # team Y has only 6 months with ramped heads
    snap = make_snapshot(
        labels, rows, lanes=("lx", "ly"), teams=("AE-X", "AE-Y"), lane_team=("AE-X", "AE-Y"),
        open_end=Measure(("lane", "month"), stock),
        open_start=Measure(("lane", "month"), stock),
        admissions=Measure(("lane", "month"), np.ones((2, months), dtype=np.int64)),
        queue_end=Measure(("lane", "month"), np.where(np.arange(months) == months - 1, 0, 3) * np.ones((2, 1), dtype=int)),
        ramped_heads=Measure(("team", "month"), ramped),
        heads=Measure(("team", "month"), np.full((2, months), 4)),
    )  # fmt: skip
    out = estimate_ceilings(snap, end_of(labels[-1]), K)
    x, y = out["AE-X"], out["AE-Y"]
    assert x.payload.ceiling == pytest.approx(10.0) and x.weight is None
    assert y.parent is None and y.weight is None
    assert y.payload.ceiling == pytest.approx(
        7.0
    )  # its own six months, whatever the other team shows
    assert y.payload.months_used == 6


# ---- the generator's observable truth, seed 1 ----------------------------------------


def true_ceilings(variant):
    return {s.team: s.ceiling for s in CompanyParams.for_variant(variant).segments}


def run(variant):
    snap, _ = observable(variant)
    found = estimate_ceilings(snap, end_of(snap.months[-1]), "2026-02-15T00:00:00Z")
    truth = true_ceilings(variant)
    for team, res in found.items():
        p = res.payload
        print(
            f"CEILING {variant:21s} {team:13s} true={truth[team]:>3} status={p.status:12s} "
            f"estimate={p.ceiling} constrained={p.constrained_months} months_used={p.months_used} "
            f"observed_tail={p.observed_upper_tail}"
        )  # fmt: skip
    return found, truth


def test_on_a_capacity_constrained_company_the_estimate_is_near_the_generators_ceiling():
    found, truth = run("capacity_constrained")
    assert all(r.payload.status == "estimated" for r in found.values())
    for team, res in found.items():
        assert res.ramped_source == "roster"  # the observable truth masks ramped heads
        assert abs(res.payload.ceiling - truth[team]) / truth[team] < 0.25, team


def test_on_a_demand_limited_company_the_estimator_reports_what_it_finds():
    found, truth = run("demand_limited")
    for team, res in found.items():
        p = res.payload
        if p.status == "estimated":
            # a team that was pressed is allowed to be identified: the truth must then be near
            assert p.ceiling <= truth[team] * 1.25, team
        else:
            assert p.status == "unidentified" and p.ceiling is None
            assert p.observed_upper_tail <= truth[team], (
                team
            )  # the floor never exceeds the truth


# ---- review round: admission-constrained months ----------------------------------------------


def flow_world(
    heads, stock_end, open_start, admissions, queue, months=None, capacity_exits=None
):
    """One team and lane with explicit monthly flows (identities are not enforced here)."""
    n = len(stock_end)
    labels = tuple(f"{2024 + k // 12}-{k % 12 + 1:02d}" for k in range(n))
    rows = []
    for i in range(max(heads)):
        end = None
        leave = [k for k, h in enumerate(heads) if h <= i]
        if leave:
            end = f"{2024 + (leave[0] - 1) // 12}-{(leave[0] - 1) % 12 + 1:02d}-15"
        rows += person_rows(f"A{i}", "AE", "AE-X", "2020-01-01", end)
    arr = lambda v: Measure(("lane", "month"), np.array([v], dtype=np.int64))
    exits = np.zeros((1, n, 1), dtype=np.int64)
    if capacity_exits is not None:
        exits[0, :, 0] = capacity_exits
    snap = make_snapshot(
        labels, rows, open_end=arr(stock_end), open_start=arr(open_start), admissions=arr(admissions),
        queue_end=arr(queue), exits=Measure(("lane", "month", "reason"), exits),
        ramped_heads=Measure(("team", "month"), np.array([heads])),
        heads=Measure(("team", "month"), np.array([heads])),
    )  # fmt: skip
    return snap, labels


def test_departure_overhang_months_do_not_make_a_ceiling_three_such_months_pass_the_old_gate():
    """True ceiling 8 per head. Four constrained months with two heads, then one head leaves: the
    survivor carries 14 inherited deals, demand waits, and admissions stop for ten months."""
    heads = [2] * 4 + [1] * 10
    stock = [16] * 4 + [14] * 10
    open_start = [16] * 4 + [14] * 10
    adm = [3] * 4 + [0] * 10
    snap, labels = flow_world(heads, stock, open_start, adm, queue=[2] * 13 + [0])
    out = estimate_ceilings(snap, end_of(labels[-1]), K)["AE-X"]
    p = out.payload
    assert p.status == "estimated" and p.constrained_months == 4
    assert p.ceiling == pytest.approx(
        8.0, abs=0.01
    )  # the overhang's 14 per head is not the ceiling
    assert (p.ceiling_low, p.ceiling_high) == pytest.approx(
        (8.0, 9.5)
    )  # open_end, and stock after admissions


def test_a_ceiling_that_bound_mid_month_is_reported_with_the_bound_interval():
    n = 12
    snap, labels = flow_world(
        heads=[2] * n,
        stock_end=[12] * n,
        open_start=[14] * n,
        admissions=[4] * n,
        queue=[1] * 11 + [0],
    )
    p = estimate_ceilings(snap, end_of(labels[-1]), K)["AE-X"].payload
    assert (
        p.status == "estimated"
        and p.ceiling_low == pytest.approx(6.0)
        and p.ceiling_high == pytest.approx(9.0)
    )
    assert 6.0 <= p.ceiling <= 9.0


def test_months_with_waiting_demand_but_no_admissions_are_not_constrained_months():
    n = 12
    snap, labels = flow_world(
        heads=[2] * n,
        stock_end=[24] * n,
        open_start=[24] * n,
        admissions=[0] * n,
        queue=[3] * 11 + [0],
    )
    p = estimate_ceilings(snap, end_of(labels[-1]), K)["AE-X"].payload
    assert (
        p.status == "unidentified" and p.ceiling is None and p.constrained_months == 0
    )
    assert p.observed_upper_tail == pytest.approx(12.0)  # the floor the stock reached


def test_congestion_without_waiting_demand_or_capacity_exits_never_yields_a_ceiling():
    n = 24
    snap, labels = flow_world(
        heads=[2] * n,
        stock_end=[30] * n,
        open_start=[30] * n,
        admissions=[5] * n,
        queue=[0] * n,
    )  # a stretched, busy team: the stock is high and admissions flow
    p = estimate_ceilings(snap, end_of(labels[-1]), K)["AE-X"].payload
    assert p.status == "unidentified" and p.ceiling is None


def test_a_team_with_few_months_is_estimated_on_its_own_months_with_no_shrinkage():
    n = 6
    snap, labels = flow_world(
        heads=[2] * n,
        stock_end=[14] * n,
        open_start=[14] * n,
        admissions=[2] * n,
        queue=[1] * 5 + [0],
    )
    out = estimate_ceilings(snap, end_of(labels[-1]), K)["AE-X"]
    assert (
        out.payload.ceiling == pytest.approx(7.0)
        and out.weight is None
        and out.parent is None
    )


def test_ramped_heads_from_the_roster_use_the_month_end_convention_of_snapshot_heads():
    from engine.harness.planning.roster import RampCurve, exposure, people_at

    r = person_rows("A", "AE", "AE-X", "2025-03-16") + person_rows(
        "B", "AE", "AE-X", "2020-01-01"
    )
    snap = make_snapshot(("2025-03", "2025-04", "2025-05"), r)
    ex = exposure(
        people_at(snap.roster, "2025-05-31", "2025-05-31T00:00:00Z"),
        RampCurve((0.0,)),
        ("AE-X",),
        snap.months,
    )
    # A is in tenure month 1 until 04-15, so is not ramped at the end of March or of April's first half;
    # at April's end (04-30) it is in tenure month 2: a month-end head of 1, where the average over April is 0.5
    assert ex.ramped_at_month_end[0].tolist() == [1.0, 2.0, 2.0]
    assert ex.ramped_months()[0, 1] == pytest.approx(1.5)
