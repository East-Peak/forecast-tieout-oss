"""The three-part gap bridge on a hand-built world: the parts, the items, the remainder."""

import numpy as np

from engine.harness.planning.bridge import gap_bridge
from engine.harness.planning.forecast import ForecastOptions
from engine.harness.planning.tieout import tie_out
from engine.harness.tests import bridge_support as bs

OPTIONS = ForecastOptions(step_days=bs.OPTIONS_STEP)


def bridge(plan=None, today=bs.TODAY, evidence_today=None, late=4):
    freeze = bs.state(bs.FREEZE, extra_late=late)
    now = freeze if today == bs.FREEZE else bs.state(today, evidence_today, late)
    return gap_bridge(freeze, now, plan or bs.plan(), today, OPTIONS)


def test_the_three_parts_sum_to_target_less_forecast_in_total_and_by_lane():
    b = bridge()
    assert b.target_cents - b.forecast_cents == b.total.gap_cents != 0
    for lane in (*b.by_lane, b.total):
        assert lane.plan_never_tied + lane.state_against_phasing + lane.assumptions_not_holding == lane.target_cents - lane.forecast_cents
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
    tie = tie_out(freeze.snapshot, freeze.deals, freeze.roster, bs.plan(), freeze.evidence, bs.FREEZE, OPTIONS)
    closed_months = [m for m in snap.months if "2025-01" < m]  # February through September
    for p in b.phasing:
        i = snap.lanes.index(bs.SMB if p.lane == "segment=SMB" else bs.MID)
        assert p.closed_cents == int(snap.bookings_cents.values[i, 1:].sum())
        assert p.plan_run_same_months_cents == sum(
            m.implied_cents for m in tie.months if m.lane == p.lane and m.month in closed_months
        )
        assert p.open_pipeline_cents > 0
        assert p.closed_cents + p.open_pipeline_cents + p.new_demand_cents == next(
            x.plan_from_today_cents for x in b.by_lane if x.lane == p.lane
        )
    assert b.phasing_total.closed_cents == sum(p.closed_cents for p in b.phasing)
