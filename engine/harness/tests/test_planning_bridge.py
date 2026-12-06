"""The three-part gap bridge on a hand-built world: the parts, the items, the remainder."""

import dataclasses
from types import SimpleNamespace

import numpy as np
import pytest

from engine.harness.planning import bridge as bridge_module
from engine.harness.planning.bridge import WhatIf, funnel_link, gap_bridge
from engine.harness.planning.forecast import ForecastOptions
from engine.harness.planning.tieout import tie_out
from engine.harness.tests import bridge_support as bs
from engine.harness.tests.forecast_support import deal_size

OPTIONS = ForecastOptions(step_days=bs.OPTIONS_STEP)


def bridge(plan=None, today=bs.TODAY, evidence_today=None, late=4):
    freeze = bs.state(bs.FREEZE, extra_late=late)
    now = freeze if today == bs.FREEZE else bs.state(today, evidence_today, late)
    return gap_bridge(freeze, now, plan or bs.plan(), today, OPTIONS)


def test_the_three_parts_sum_to_target_less_forecast_in_total_and_by_lane():
    b = bridge()
    assert b.target_cents - b.forecast_cents == b.total.gap_cents != 0
    for lane in (*b.by_lane, b.total):
        assert (
            lane.plan_never_tied
            + lane.state_against_phasing
            + lane.evidence_refresh_of_unstated_inputs
            + lane.assumptions_not_holding
            == lane.target_cents - lane.forecast_cents
        )
    assert sum(x.target_cents for x in b.by_lane) == b.total.target_cents
    assert {x.lane for x in b.by_lane} == {"segment=SMB", "segment=Mid-Market"}


def test_at_the_freeze_date_state_against_phasing_is_exactly_zero():
    b = bridge(today=bs.FREEZE)
    assert all(x.state_against_phasing == 0 for x in (*b.by_lane, b.total))
    assert all(i.holds for i in b.reconciles())


def test_target_and_check_lines_never_enter_the_runs_b_c_or_d():
    plain = bridge()
    other = bridge(
        bs.plan(
            smb_target=96_000_000,
            extra=bs.series("won_deals", "segment=SMB", 99.0, "count", "check"),
        )
    )
    assert other.target_cents != plain.target_cents
    assert [m.assumption_fingerprint for _, m in other.runs] == [
        m.assumption_fingerprint for _, m in plain.runs
    ]
    assert other.freeze_implied_cents == plain.freeze_implied_cents
    assert other.plan_from_today_cents == plain.plan_from_today_cents
    assert other.forecast_cents == plain.forecast_cents


def test_nothing_recorded_after_t_is_read():
    few, many = bridge(late=0), bridge(late=14)
    assert few.by_lane == many.by_lane
    assert [m.run_id for _, m in few.runs] == [m.run_id for _, m in many.runs]


def test_phasing_describes_closed_bookings_and_the_open_pipeline_beside_the_part():
    b = bridge()
    now = bs.state(bs.TODAY)
    snap = now.snapshot
    assert sorted(p.lane for p in b.phasing) == sorted(x.lane for x in b.by_lane)
    freeze = bs.state(bs.FREEZE)
    tie = tie_out(
        freeze.snapshot,
        freeze.deals,
        freeze.roster,
        bs.plan(),
        freeze.evidence,
        bs.FREEZE,
        OPTIONS,
    )
    closed_months = [
        m for m in snap.months if "2025-01" < m
    ]  # February through September
    for p in b.phasing:
        i = snap.lanes.index(bs.SMB if p.lane == "segment=SMB" else bs.MID)
        assert p.closed_cents == int(snap.bookings_cents.values[i, 1:].sum())
        assert p.plan_run_same_months_cents == sum(
            m.implied_cents
            for m in tie.months
            if m.lane == p.lane and m.month in closed_months
        )
        assert p.open_pipeline_cents > 0
        assert p.closed_cents + p.open_pipeline_cents + p.new_demand_cents == next(
            x.plan_from_today_cents for x in b.by_lane if x.lane == p.lane
        )
    assert b.phasing_total.closed_cents == sum(p.closed_cents for p in b.phasing)


SMB = "segment=SMB"
MID = "segment=Mid-Market"
EVIDENCE_WIN_RATE = 1 / 3  # 0.01 / (0.01 + 0.02): the hand-built evidence's win share
EVIDENCE_DEAL_MID = 2_000_000  # cents: the evidence's $20,000 on the Partner lane


def item_of(b, metric, lane):
    return next(i for i in b.items if i.metric == metric and i.plan_lane == lane)


def without_series(plan, metric, lane):
    return dataclasses.replace(
        plan,
        lines=tuple(
            x
            for x in plan.lines
            if not (x.role == "input" and (x.metric, x.lane) == (metric, lane))
        ),
    )


def implied_at_today(plan):
    """C less one series, by a tie-out at T on the plan without it: the independent oracle for a swap."""
    now = bs.state(bs.TODAY)
    return tie_out(
        now.snapshot, now.deals, now.roster, plan, now.evidence, bs.TODAY, OPTIONS
    )


def test_with_exactly_one_item_differing_it_carries_the_whole_part_and_the_remainder_is_zero():
    b = bridge(bs.plan(inputs=bs.win_rate(SMB, 0.5)))
    (item,) = b.items
    assert (item.metric, item.plan_lane) == ("win_rate", SMB)
    assert item.removal_dollars.cents == b.total.assumptions_not_holding != 0
    assert dict(item.removal_dollars.by_lane) == {
        SMB: b.by_lane[1].assumptions_not_holding,
        MID: 0,
    }
    assert b.unattributed_remainder == 0
    assert all(r == 0 for _, r in b.unattributed)


def test_an_item_carries_plan_value_evidence_value_counts_owner_funnel_link_and_typed_dollars():
    b = bridge(bs.plan(inputs=bs.win_rate(SMB, 0.5, author="A. Planner")))
    item = item_of(b, "win_rate", SMB)
    assert item.plan_value == 0.5
    assert item.evidence_value == pytest.approx(EVIDENCE_WIN_RATE)
    assert (item.evidence_count, item.evidence_exposure) == (10.0, 10.0)
    assert item.owner == "A. Planner" and item.funnel_link == "win rate"
    assert (
        isinstance(item.removal_dollars, WhatIf)
        and "conditional" in item.removal_dollars.kind
    )
    assert item.model_lanes == (bs.SMB,)


def test_the_funnel_link_is_a_fixed_table_and_an_unknown_metric_is_other():
    assert funnel_link("average_deal") == "deal size"
    assert funnel_link("sales_cycle_median") == "cycle"
    assert funnel_link("provisional_carrying_capacity_per_ae") == "capacity"
    assert funnel_link("mql_to_opportunity") == "conversion"
    assert funnel_link("provisional_bdr_opps_per_ramped_month") == "demand"
    assert funnel_link("no_such_metric") == "other"


def test_an_item_whose_plan_value_equals_the_evidence_has_zero_dollars():
    b = bridge(bs.plan(inputs=bs.average_deal(MID, EVIDENCE_DEAL_MID)))
    item = item_of(b, "average_deal", MID)
    assert item.evidence_value == EVIDENCE_DEAL_MID == item.plan_value
    assert item.removal_dollars.cents == 0 and b.total.assumptions_not_holding == 0
    assert b.unattributed_remainder == 0


def test_two_interacting_items_keep_their_own_dollars_and_the_remainder_is_the_interaction():
    plan = bs.plan(inputs=[*bs.win_rate(SMB, 0.5), *bs.average_deal(SMB, 3_000_000)])
    b = bridge(plan)
    c = b.plan_from_today_cents
    for metric in ("win_rate", "average_deal"):
        alone = implied_at_today(without_series(plan, metric, SMB)).implied_cents
        assert (
            item_of(b, metric, SMB).removal_dollars.cents == c - alone
        )  # swapped alone, never rescaled
    items = sum(i.removal_dollars.cents for i in b.items)
    assert b.unattributed_remainder == b.total.assumptions_not_holding - items != 0
    assert items + b.unattributed_remainder == b.total.assumptions_not_holding
    for lane in b.by_lane:
        mine = sum(dict(i.removal_dollars.by_lane)[lane.lane] for i in b.items)
        assert dict(b.unattributed)[lane.lane] == lane.assumptions_not_holding - mine


def test_items_are_sorted_by_absolute_dollars():
    plan = bs.plan(
        inputs=[
            *bs.win_rate(SMB, 0.5),
            *bs.average_deal(SMB, 1_000_000),
            *bs.win_rate(MID, 0.34),
        ]
    )
    cents = [abs(i.removal_dollars.cents) for i in bridge(plan).items]
    assert cents == sorted(cents, reverse=True) and len(cents) == 3


def test_what_the_plan_does_not_state_contributes_nothing_and_every_identity_holds():
    b = bridge(
        bs.plan(inputs=[*bs.win_rate(SMB, 0.5), *bs.average_deal(SMB, 3_000_000)])
    )
    names = {i.name for i in b.reconciles()}
    assert "plan states nothing else: C and D share every other assumption" in names
    assert "items and the unattributed remainder sum to C less D" in names
    assert all(i.holds for i in b.reconciles())


def test_a_plan_series_the_model_cannot_use_is_listed_and_is_no_item():
    b = bridge(bs.plan(inputs=bs.series("provisional_spend", SMB, 5_000_000, "cents")))
    assert b.items == () and [u.metric for u in b.unused] == ["provisional_spend"]


def test_a_swap_that_cannot_run_reports_no_dollars_and_its_amount_stays_in_the_remainder(
    monkeypatch,
):
    plan = bs.plan(inputs=[*bs.win_rate(SMB, 0.5), *bs.average_deal(SMB, 3_000_000)])
    real = bridge_module.plan_assumptions
    calls = []

    def flaky(plan_lines, *a, **kw):
        calls.append(1)
        if any(x.metric == "win_rate" for x in plan_lines.lines if x.role == "input"):
            return real(plan_lines, *a, **kw)
        raise ValueError(
            "no forecast for this swap"
        )  # the rerun without win_rate (the deal size alone)

    monkeypatch.setattr(bridge_module, "plan_assumptions", flaky)
    b = bridge(plan)
    broken = item_of(b, "win_rate", SMB)
    assert (
        broken.removal_dollars.cents is None
        and "no forecast for this swap" in broken.removal_dollars.reason
    )
    ok = item_of(b, "average_deal", SMB)
    assert ok.removal_dollars.cents is not None
    assert (
        b.unattributed_remainder
        == b.total.assumptions_not_holding - ok.removal_dollars.cents
    )
    assert b.items[-1] is broken  # no dollars sorts last


def test_a_ramp_item_swaps_the_ramp_the_run_counts_heads_by_as_well():
    plan = bs.plan(inputs=bs.series("provisional_ramp_days", "role=AE", 400.0, "days"))
    b = bridge(plan)
    item = item_of(b, "provisional_ramp_days", "role=AE")
    assert item.funnel_link == "capacity" and item.removal_dollars.cents is not None
    alone = implied_at_today(without_series(plan, "provisional_ramp_days", "role=AE"))
    assert item.removal_dollars.cents == b.plan_from_today_cents - alone.implied_cents
    assert all(i.holds for i in b.reconciles())


# ---- two measures of each item, one anchored on each side ----


def only_series(plan, metric, lane):
    """`plan` with just one input series: the evidence at T with only that item at the plan's value."""
    return dataclasses.replace(
        plan,
        lines=tuple(
            x
            for x in plan.lines
            if x.role != "input" or (x.metric, x.lane) == (metric, lane)
        ),
    )


def forecast_at_today(plan):
    """D when the plan states nothing, else the evidence at T with the plan's series laid over it."""
    return implied_at_today(plan).implied_cents


def test_with_one_differing_item_removal_and_add_back_dollars_are_equal_and_both_remainders_zero():
    b = bridge(bs.plan(inputs=bs.win_rate(SMB, 0.5)))
    (item,) = b.items
    assert item.removal_dollars.cents == item.add_back_dollars.cents != 0
    assert item.removal_dollars.by_lane == item.add_back_dollars.by_lane
    assert b.unattributed_remainder == 0 == b.add_back_remainder
    assert all(r == 0 for _, r in (*b.unattributed, *b.add_back_unattributed))
    assert item.removal_dollars.kind != item.add_back_dollars.kind
    assert "conditional" in item.add_back_dollars.kind
    assert "less D" in item.add_back_dollars.kind


def test_two_interacting_items_differ_in_the_two_measures_and_each_remainder_is_its_own_interaction():
    plan = bs.plan(inputs=[*bs.win_rate(SMB, 0.5), *bs.average_deal(SMB, 3_000_000)])
    b = bridge(plan)
    c, d = b.plan_from_today_cents, b.forecast_cents
    assert d == forecast_at_today(
        without_series(without_series(plan, "win_rate", SMB), "average_deal", SMB)
    )
    for metric in ("win_rate", "average_deal"):
        item = item_of(b, metric, SMB)
        alone = forecast_at_today(only_series(plan, metric, SMB))
        assert (
            item.add_back_dollars.cents == alone - d
        )  # the evidence with only this one at the plan's
        assert (
            item.removal_dollars.cents != item.add_back_dollars.cents
        )  # they interact
    removal = sum(i.removal_dollars.cents for i in b.items)
    add_back = sum(i.add_back_dollars.cents for i in b.items)
    assert b.unattributed_remainder == c - d - removal
    assert b.add_back_remainder == c - d - add_back
    assert b.unattributed_remainder != b.add_back_remainder
    for lane in b.by_lane:
        mine = sum(dict(i.add_back_dollars.by_lane)[lane.lane] for i in b.items)
        assert (
            dict(b.add_back_unattributed)[lane.lane]
            == lane.assumptions_not_holding - mine
        )
    assert all(i.holds for i in b.reconciles())
    names = {i.name for i in b.reconciles()}
    assert "items (add-back) and the add-back remainder sum to C less D" in names
    assert "items and the unattributed remainder sum to C less D" in names


def test_an_add_back_the_evidence_set_cannot_take_alone_reports_none_with_the_reason():
    inputs = [
        *bs.series("provisional_hire_slip_days", "role=AE", 10.0, "days"),
        *bs.stepped("provisional_planned_heads", PLANNED_SMB, "count", 2, {"2025-10-01": 6}),
    ]  # fmt: skip
    _, _, b = hiring_bridge(inputs, heads=bs.Heads(()))
    for item in b.items:
        assert item.add_back_dollars.cents is None
        assert (
            "cannot be imposed on the evidence set alone"
            in item.add_back_dollars.reason
        )
    assert b.add_back_remainder == b.total.assumptions_not_holding
    assert {(w.item, w.measure) for w in b.items_without_dollars} == {
        (f"{i.metric} on {i.plan_lane}", m)
        for i in b.items
        for m in ("removal", "add_back")
    }
    assert all(w.reason for w in b.items_without_dollars)


def test_the_unattributed_remainder_is_interactions_between_items_plus_items_with_no_isolated_swap():
    assert (
        "interactions between items"
        in bridge_module.GapBridge.unattributed_remainder.__doc__
    )
    assert "no isolated swap" in bridge_module.GapBridge.unattributed_remainder.__doc__


# ---- independent items do not block each other ----


def hiring_bridge(inputs, heads=None, roles=("AE", "BDR")):
    freeze, now = bs.hiring_states(heads or bs.requisitions(*roles))
    return (
        freeze,
        now,
        gap_bridge(freeze, now, bs.plan(inputs=inputs), bs.TODAY, OPTIONS),
    )


def alone_from(now, plan, metric, lane):
    """C less one series, by a tie-out at T on the plan without it: the independent oracle for a swap."""
    out = tie_out(
        now.snapshot, now.deals, now.roster, without_series(plan, metric, lane),
        now.evidence, bs.TODAY, OPTIONS,
    )  # fmt: skip
    return out.implied_cents


def slips():
    return [
        *bs.series("provisional_hire_slip_days", "role=AE", 90.0, "days"),
        *bs.series("provisional_hire_slip_days", "role=BDR", 120.0, "days"),
    ]


def test_separate_ae_and_bdr_hire_slip_lines_are_each_swapped_and_carry_their_own_dollars():
    inputs = slips()
    _, now, b = hiring_bridge(inputs)
    plan = bs.plan(inputs=inputs)
    assert {(i.metric, i.plan_lane) for i in b.items} == {
        ("provisional_hire_slip_days", "role=AE"),
        ("provisional_hire_slip_days", "role=BDR"),
    }
    for lane in ("role=AE", "role=BDR"):
        item = item_of(b, "provisional_hire_slip_days", lane)
        assert item.removal_dollars.cents is not None, item.removal_dollars.reason
        assert item.removal_dollars.cents == b.plan_from_today_cents - alone_from(
            now, plan, "provisional_hire_slip_days", lane
        )
    assert any(i.removal_dollars.cents for i in b.items)
    assert all(i.holds for i in b.reconciles())


def test_planned_heads_lines_for_two_segments_are_each_swapped_and_carry_their_own_dollars():
    inputs = [
        *bs.series("provisional_hire_slip_days", "role=AE", 90.0, "days"),
        *bs.stepped("provisional_planned_heads", "role=AE;segment=SMB", "count", 2, {"2025-11-01": 4}),
        *bs.stepped("provisional_planned_heads", "role=AE;segment=Mid-Market", "count", 1, {"2025-11-01": 3}),
    ]  # fmt: skip
    _, now, b = hiring_bridge(inputs, roles=("AE",))
    plan = bs.plan(inputs=inputs)
    for lane in ("role=AE;segment=SMB", "role=AE;segment=Mid-Market"):
        item = item_of(b, "provisional_planned_heads", lane)
        assert item.removal_dollars.cents is not None, item.removal_dollars.reason
        assert item.removal_dollars.cents == b.plan_from_today_cents - alone_from(
            now, plan, "provisional_planned_heads", lane
        )
    assert any(i.removal_dollars.cents for i in b.items)
    assert all(i.holds for i in b.reconciles())


def test_a_truly_broader_line_of_the_same_metric_over_the_same_lanes_still_reports_no_dollars():
    plan = bs.plan(inputs=[*bs.win_rate(bs.SMB, 0.5), *bs.win_rate(SMB, 0.4)])
    b = bridge(plan)
    narrow = item_of(b, "win_rate", bs.SMB)
    assert narrow.removal_dollars.cents is None
    assert "broader plan line of win_rate" in narrow.removal_dollars.reason
    assert "win_rate" in {
        u.metric for u in b.unused
    }  # the broader line is not used while the narrow one is
    assert all(i.holds for i in b.reconciles())


# ---- removing one series must not remove another ----

PLANNED_SMB = "role=AE;segment=SMB"


def test_removing_a_slip_that_also_drops_planned_heads_is_no_isolated_swap_and_stays_in_the_remainder():
    inputs = [
        *bs.series("provisional_hire_slip_days", "role=AE", 10.0, "days"),
        *bs.stepped("provisional_planned_heads", PLANNED_SMB, "count", 2, {"2025-10-01": 6}),
    ]  # fmt: skip
    _, _, b = hiring_bridge(
        inputs, heads=bs.Heads(())
    )  # no evidence requisitions: no delay but the slip
    slip = item_of(b, "provisional_hire_slip_days", "role=AE")
    assert slip.removal_dollars.cents is None
    assert slip.removal_dollars.reason == (
        "an isolated swap is not available: removing provisional_hire_slip_days on role=AE "
        f"also changes provisional_planned_heads on {PLANNED_SMB}"
    )
    heads = item_of(b, "provisional_planned_heads", PLANNED_SMB)
    assert (
        heads.removal_dollars.cents is None
    )  # and the slip has no requisition to apply to without the heads
    assert (
        "also changes provisional_hire_slip_days on role=AE"
        in heads.removal_dollars.reason
    )
    assert b.unattributed_remainder == b.total.assumptions_not_holding != 0
    assert all(i.holds for i in b.reconciles())


def test_a_slip_over_evidence_requisitions_stays_isolated_from_planned_heads():
    inputs = [
        *bs.series("provisional_hire_slip_days", "role=AE", 90.0, "days"),
        *bs.stepped("provisional_planned_heads", PLANNED_SMB, "count", 2, {"2025-11-01": 5}),
    ]  # fmt: skip
    _, _, b = hiring_bridge(inputs, roles=("AE",))
    assert all(i.removal_dollars.cents is not None for i in b.items)


def test_a_ramp_item_declares_both_curves_it_changes_with_their_plan_and_replacement_values():
    plan = bs.plan(inputs=bs.series("provisional_ramp_days", "role=AE", 200.0, "days"))
    item = item_of(bridge(plan), "provisional_ramp_days", "role=AE")
    planned = (0.0,) * 7 + (
        1.0,
    ) * 5  # ramped from the first month whose midpoint is past 200 days
    sourcing, capacity = item.curves
    assert sourcing.curve == "sourcing ramp (AE)"
    assert sourcing.plan == planned
    assert sourcing.replacement == (1.0,) * 12  # the hand-built evidence's ramp
    assert "evidence estimate" in sourcing.source
    assert capacity.curve == "capacity ramp"
    assert capacity.plan == planned
    assert capacity.replacement == OPTIONS.carry_ramp.weights
    assert "option default" in capacity.source


def test_an_item_that_is_not_a_ramp_declares_no_curves():
    assert (
        item_of(bridge(bs.plan(inputs=bs.win_rate(SMB, 0.5))), "win_rate", SMB).curves
        == ()
    )


# ---- part 2: the state of the pipeline against the refresh of what the plan does not state ----


def bridge_between(evidence_freeze, evidence_today, when=bs.FREEZE):
    """The freeze state and a state at `when` that differ in their evidence sets only (at the freeze
    date itself the snapshot, deals and roster are identical)."""
    freeze = bs.state(bs.FREEZE, evidence_freeze)
    return gap_bridge(freeze, bs.state(when, evidence_today), bs.plan(), when, OPTIONS)


def refreshed_deal_size():
    return bs.evidence_at(**{f"deal_size|{bs.SMB}": deal_size(15_000.0)})


def test_part_two_is_two_sublines_that_sum_to_the_freeze_run_less_the_plan_run_from_today():
    b = bridge(evidence_today=refreshed_deal_size())
    assert any(x.evidence_refresh_of_unstated_inputs != 0 for x in b.by_lane)
    for x in (*b.by_lane, b.total):
        assert (
            x.state_against_phasing + x.evidence_refresh_of_unstated_inputs
            == x.freeze_implied_cents - x.plan_from_today_cents
        )
        assert (
            x.state_against_phasing
            == x.freeze_implied_cents - x.freeze_evidence_from_today_cents
        )
    names = {i.name for i in b.reconciles()}
    assert (
        "state and evidence refresh sum to the freeze run less the plan run from today"
        in names
    )
    assert all(i.holds for i in b.reconciles())
    assert "C0" in dict(b.runs)


def test_when_unstated_evidence_is_identical_at_both_dates_the_refresh_is_exactly_zero():
    b = bridge()
    assert all(
        x.evidence_refresh_of_unstated_inputs == 0 for x in (*b.by_lane, b.total)
    )
    assert (
        b.total.state_against_phasing
        == b.total.freeze_implied_cents - b.total.plan_from_today_cents
        != 0
    )


def test_when_only_an_unstated_input_changes_the_state_subline_is_zero_and_the_refresh_carries_it():
    b = bridge_between(bs.evidence_at(), refreshed_deal_size())
    assert all(x.state_against_phasing == 0 for x in (*b.by_lane, b.total))
    smb = next(x for x in b.by_lane if x.lane == SMB)
    assert (
        smb.evidence_refresh_of_unstated_inputs
        == smb.freeze_implied_cents - smb.plan_from_today_cents
        != 0
    )
    mid = next(x for x in b.by_lane if x.lane == MID)
    assert mid.evidence_refresh_of_unstated_inputs == 0
    assert all(i.holds for i in b.reconciles())


def test_a_lane_the_freeze_evidence_never_estimated_takes_todays_evidence_and_the_bridge_says_so():
    full = bs.evidence_at()
    thin = dataclasses.replace(
        full,
        assumptions=tuple(a for a in full.assumptions if a.lane != bs.MID),
    )
    b = bridge_between(thin, full)
    assert any(bs.MID in n and "today's estimates" in n for n in b.notes)
    assert all(i.holds for i in b.reconciles())


def test_a_freeze_evidence_run_that_cannot_run_falls_back_to_todays_evidence_with_a_note(
    monkeypatch,
):
    real, calls = bridge_module.plan_assumptions, []

    def flaky(*a, **kw):
        calls.append(1)
        if len(calls) == 2:  # the freeze-evidence run's assumptions, after C's
            raise ValueError("no freeze-date set for this lane")
        return real(*a, **kw)

    monkeypatch.setattr(bridge_module, "plan_assumptions", flaky)
    b = bridge()
    assert any("no freeze-date set for this lane" in n for n in b.notes)
    assert all(x.evidence_refresh_of_unstated_inputs == 0 for x in b.by_lane)
    assert all(i.holds for i in b.reconciles())


# ---- phasing when T falls inside a month ----


def stub_forecast(actual_cents, forecast_dollars, open_dollars):
    """A forecast of one lane whose only month is the month T is in: part of it recorded, the rest
    of it (the stub) forecast."""
    return SimpleNamespace(
        lanes=("segment=SMB;source=Paid",),
        actual_months=("2025-09",),
        actual_bookings_cents=np.array([[actual_cents]]),
        months=("2025-09",),
        bookings=np.array([[forecast_dollars]]),
        bookings_open=np.array([[open_dollars]]),
    )


def test_closed_is_the_recorded_actuals_and_the_current_month_stub_is_its_own_figure():
    fc = stub_forecast(actual_cents=100, forecast_dollars=3.0, open_dollars=1.0)
    (p,) = bridge_module._phasing(fc, fc, {SMB: {"2025-09": 0}}, [SMB], {SMB: 400})
    assert p.closed_cents == 100
    assert p.current_month_forecast_cents == 300
    assert p.open_pipeline_cents == 100
    assert p.new_demand_cents == 200  # never negative from the stub
    assert p.closed_cents + p.open_pipeline_cents + p.new_demand_cents == 400


# ---- target lanes are resolved against every lane either state has ----

FREEZE_LANES = (bs.SMB, bs.MID)
PARTNER_SMB = "segment=SMB;source=Partner"


def test_targets_disjoint_at_the_freeze_overlap_once_a_lane_appears_and_the_bridge_raises():
    targets = {"segment=SMB": {"2025-09": 1}, "source=Partner": {"2025-09": 1}}
    assert bridge_module._resolve_top(targets, FREEZE_LANES, FREEZE_LANES) == [
        "segment=SMB",
        "source=Partner",
    ]
    with pytest.raises(
        ValueError, match="segment=SMB.*source=Partner|source=Partner.*segment=SMB"
    ):
        bridge_module._resolve_top(targets, FREEZE_LANES, (*FREEZE_LANES, PARTNER_SMB))
    with pytest.raises(ValueError, match="overlap"):
        bridge_module._resolve_top(targets, (*FREEZE_LANES, PARTNER_SMB), FREEZE_LANES)


def test_nested_targets_stay_nested_when_a_lane_appears():
    targets = {"segment=SMB": {"2025-09": 1}, "segment=SMB;source=Paid": {"2025-09": 1}}
    top = bridge_module._resolve_top(
        targets, FREEZE_LANES, (*FREEZE_LANES, PARTNER_SMB)
    )
    assert top == ["segment=SMB"]


# ---- the knowledge cutoff is a state's own, checked, never inferred ----


def test_evidence_known_later_than_the_states_cutoff_raises():
    now = bs.state(bs.TODAY)
    late = dataclasses.replace(
        now, evidence=bs.evidence_at()
    )  # stamped end of December
    with pytest.raises(ValueError, match="cutoff"):
        gap_bridge(bs.state(bs.FREEZE), late, bs.plan(), bs.TODAY, OPTIONS)
    early = dataclasses.replace(bs.state(bs.FREEZE), evidence=bs.evidence_at())
    with pytest.raises(ValueError, match="cutoff"):
        gap_bridge(early, now, bs.plan(), bs.TODAY, OPTIONS)


def test_a_snapshot_that_reaches_past_the_states_date_raises():
    now = bs.state(bs.TODAY)
    ahead = dataclasses.replace(bs.state(bs.FREEZE), snapshot=now.snapshot)
    with pytest.raises(ValueError, match="snapshot"):
        gap_bridge(ahead, now, bs.plan(), bs.TODAY, OPTIONS)


def test_the_state_dates_must_be_the_plans_freeze_date_and_the_bridge_date():
    now = bs.state(bs.TODAY)
    with pytest.raises(ValueError, match="as_of"):
        gap_bridge(bs.state(bs.FREEZE), now, bs.plan(), bs.FREEZE, OPTIONS)


def test_each_run_reads_what_was_known_by_its_own_states_cutoff():
    b = bridge()
    known = {name: m.known_at for name, m in b.runs}
    assert known["B"] == bs.cutoff(bs.FREEZE)
    assert {known[n] for n in ("C0", "C", "D")} == {bs.cutoff(bs.TODAY)}


def test_a_later_recorded_correction_to_an_existing_deal_leaves_the_bridge_unchanged():
    freeze = bs.state(bs.FREEZE)
    plain = gap_bridge(freeze, bs.state(bs.TODAY), bs.plan(), bs.TODAY, OPTIONS)
    fixed = gap_bridge(
        freeze, bs.state(bs.TODAY, corrections=True), bs.plan(), bs.TODAY, OPTIONS
    )
    assert fixed.by_lane == plain.by_lane
    assert [m.run_id for _, m in fixed.runs] == [m.run_id for _, m in plain.runs]


# ---- a dollar total can hide a run that is not complete ----


def test_every_run_reports_each_top_lanes_availability_and_fallback_status():
    b = bridge()
    assert {(s.run, s.lane) for s in b.run_status} == {
        (run, x.lane) for run in ("B", "C0", "C", "D") for x in b.by_lane
    }
    assert all(s.unavailable == () for s in b.run_status)
    for s in b.run_status:
        assert isinstance(s.supported_cents, int) and isinstance(s.filled, tuple)
    assert all(x.comparable and x.not_comparable == "" for x in (*b.by_lane, b.total))
    assert not any(x.fallback_fills_differ for x in (*b.by_lane, b.total))
    assert all(s.filled_cents == 0 for s in b.run_status)


def test_a_lane_unavailable_in_d_but_available_in_c_is_marked_not_comparable_with_the_reason(
    monkeypatch,
):
    now = bs.state(bs.TODAY)
    real = bridge_module._Runs.forecast

    def forecast(self, assumptions, options):
        fc = real(self, assumptions, options)
        if assumptions is now.evidence:  # D, the evidence forecast at T
            return dataclasses.replace(fc, unavailable={bs.SMB: "no demand evidence"})
        return fc

    monkeypatch.setattr(bridge_module._Runs, "forecast", forecast)
    b = gap_bridge(bs.state(bs.FREEZE), now, bs.plan(), bs.TODAY, OPTIONS)
    smb = next(x for x in b.by_lane if x.lane == SMB)
    mid = next(x for x in b.by_lane if x.lane == MID)
    assert not smb.comparable and mid.comparable
    assert smb.not_comparable.startswith("not comparable: ")
    assert "D" in smb.not_comparable and bs.SMB in smb.not_comparable
    assert "unavailable" in smb.not_comparable
    assert not b.total.comparable and b.total.not_comparable == smb.not_comparable
    d = next(s for s in b.run_status if (s.run, s.lane) == ("D", SMB))
    assert d.unavailable == ((bs.SMB, "no demand evidence"),)
    assert all(i.holds for i in b.reconciles())  # the parts are still reported


def test_runs_that_differ_only_in_fallback_fills_stay_comparable_and_report_the_dollars_each_carries(
    monkeypatch,
):
    now = bs.state(bs.TODAY)
    real = bridge_module._Runs.forecast

    def forecast(self, assumptions, options):
        fc = real(self, assumptions, options)
        if assumptions is now.evidence:  # D, the evidence forecast at T
            lane = fc.lanes.index(bs.SMB)
            filled = np.zeros((len(fc.lanes), len(fc.months)), bool)
            filled[lane] = True
            return dataclasses.replace(fc, filled_new=filled)
        return fc

    monkeypatch.setattr(bridge_module._Runs, "forecast", forecast)
    b = gap_bridge(bs.state(bs.FREEZE), now, bs.plan(), bs.TODAY, OPTIONS)
    smb = next(x for x in b.by_lane if x.lane == SMB)
    mid = next(x for x in b.by_lane if x.lane == MID)
    assert smb.comparable and smb.not_comparable == "" and b.total.comparable
    assert smb.fallback_fills_differ and not mid.fallback_fills_differ
    assert b.total.fallback_fills_differ
    assert dict(smb.fallback_fill_cents) == {
        "B": 0,
        "C0": 0,
        "C": 0,
        "D": smb.forecast_cents,
    }
    assert smb.forecast_cents > 0  # the whole of D's SMB year rests on the fallback
    assert set(dict(mid.fallback_fill_cents).values()) == {0}
    assert dict(b.total.fallback_fill_cents)["D"] == smb.forecast_cents
    d = next(s for s in b.run_status if (s.run, s.lane) == ("D", SMB))
    assert d.filled == (bs.SMB,) and d.filled_cents == smb.forecast_cents
    assert all(i.holds for i in b.reconciles())
