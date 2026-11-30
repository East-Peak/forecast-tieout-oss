"""An unidentified start-delay median is unidentified, never the last event day."""

import pytest

from engine.harness.planning import roster
from engine.harness.planning.assumptions import Heads, RequisitionStart, StartDelay
from engine.harness.planning.bridge import gap_bridge
from engine.harness.planning.forecast import ForecastOptions
from engine.harness.tests import bridge_support as bs

OPTIONS = ForecastOptions(step_days=bs.OPTIONS_STEP)
LANE = "role=AE"


def test_five_hires_at_ten_days_and_six_requisitions_censored_at_a_hundred_never_reach_one_half():
    days, survival, _ = roster._km([10] * 5, [100] * 6)
    assert survival == pytest.approx((6 / 11,))
    assert roster.survival_median(days, survival) is None


def test_the_median_is_the_first_day_survival_is_at_or_below_one_half():
    days, survival, _ = roster._km([7, 14, 21, 28], [])
    assert survival == pytest.approx((0.75, 0.5, 0.25, 0.0))
    assert roster.survival_median(days, survival) == 14
    assert roster.survival_median((), ()) is None


def bridge_over(delay):
    heads = Heads(
        (RequisitionStart("REQ-0", "AE-X", "AE", "2025-10-01", 0, delay, None),)
    )
    freeze, now = bs.hiring_states(heads)
    inputs = bs.series("provisional_hire_slip_days", LANE, 90.0, "days")
    return gap_bridge(freeze, now, bs.plan(inputs=inputs), bs.TODAY, OPTIONS)


def slip_item(b):
    return next(i for i in b.items if i.metric == "provisional_hire_slip_days")


def test_the_bridge_prices_no_slip_item_whose_evidence_median_is_unidentified():
    b = bridge_over(StartDelay((10,), (6 / 11,), 5, 6, "AE", 100))
    item = slip_item(b)
    assert item.evidence_value is None
    assert "median" in item.evidence_note and "not identified" in item.evidence_note
    for dollars in (item.removal_dollars, item.add_back_dollars):
        assert dollars.cents is None
        assert "not identified" in dollars.reason
    named = {(w.item, w.measure) for w in b.items_without_dollars}
    assert {
        ("provisional_hire_slip_days on role=AE", "removal"),
        ("provisional_hire_slip_days on role=AE", "add_back"),
    } <= named


def test_an_identified_median_is_still_the_evidence_value():
    b = bridge_over(StartDelay((7, 14, 21), (0.75, 0.25, 0.0), 4, 0, "AE", 21))
    assert slip_item(b).evidence_value == 14.0
