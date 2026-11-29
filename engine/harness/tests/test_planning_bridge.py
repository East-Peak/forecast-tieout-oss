"""The three-part gap bridge on a hand-built world: the parts, the items, the remainder."""

from engine.harness.planning.bridge import gap_bridge
from engine.harness.tests import bridge_support as bs
from engine.harness.planning.forecast import ForecastOptions

OPTIONS = ForecastOptions(step_days=bs.OPTIONS_STEP)


def bridge(plan=None, today=bs.TODAY, evidence_today=None, **kw):
    freeze = bs.state(bs.FREEZE)
    now = freeze if today == bs.FREEZE else bs.state(today, evidence_today)
    return gap_bridge(freeze, now, plan or bs.plan(), today, OPTIONS, **kw)


def test_the_three_parts_sum_to_target_less_forecast_in_total_and_by_lane():
    b = bridge()
    assert b.target_cents - b.forecast_cents == b.total.gap_cents != 0
    for lane in (*b.by_lane, b.total):
        assert lane.plan_never_tied + lane.state_against_phasing + lane.assumptions_not_holding == lane.target_cents - lane.forecast_cents
    assert sum(x.target_cents for x in b.by_lane) == b.total.target_cents
    assert {x.lane for x in b.by_lane} == {"segment=SMB", "segment=Mid-Market"}
