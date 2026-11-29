"""The gap bridge on a generated development company (seed 1, demand_limited) at mid-year.

Nothing here pins dollars: it checks that the bridge runs, reconciles exactly, and that the Enterprise
target, which sits above what the plan's own inputs and the evidence deliver, shows up as a positive
gap with the plan's optimism as its largest item.
"""

from functools import cache

from engine.harness.planning.bridge import gap_bridge
from engine.harness.planning.forecast import ForecastOptions
from engine.harness.tests import bridge_generated_support as g

ENTERPRISE = "segment=Enterprise"


@cache
def bridge(variant="demand_limited"):
    return gap_bridge(
        g.state(variant, g.PLAN_DATE),
        g.state(variant, g.MID_YEAR),
        g.plan(variant),
        g.MID_YEAR,
        ForecastOptions(),
    )


def lane(b, name):
    return next(x for x in b.by_lane if x.lane == name)


def test_the_bridge_runs_and_reconciles_exactly_in_total_and_by_segment():
    b = bridge()
    assert {x.lane for x in b.by_lane} == {
        ENTERPRISE,
        "segment=Mid-Market",
        "segment=SMB",
    }
    assert all(i.holds for i in b.reconciles()), [
        i for i in b.reconciles() if not i.holds
    ]
    for x in (*b.by_lane, b.total):
        assert x.gap_cents == x.target_cents - x.forecast_cents
    assert b.items
    assert len(b.runs) == 4 + sum(
        what.cents is not None
        for i in b.items
        for what in (i.removal_dollars, i.add_back_dollars)
    )
    assert b.unused  # spend, source mix and the like: listed, never silently dropped


def test_the_enterprise_target_sits_above_what_its_inputs_and_the_evidence_deliver():
    b = bridge()
    ent = lane(b, ENTERPRISE)
    assert (
        ent.plan_never_tied > 0
    )  # the plan's own inputs never delivered its Enterprise target
    assert ent.gap_cents > 0 and ent.assumptions_not_holding > 0
    biggest = max(
        b.items, key=lambda i: abs(dict(i.removal_dollars.by_lane)[ENTERPRISE])
    )
    assert (
        dict(biggest.removal_dollars.by_lane)[ENTERPRISE] > 0
    )  # the plan's value was the more hopeful
    assert biggest.plan_lane.startswith(ENTERPRISE)
    assert (
        biggest.evidence_value is not None
        and biggest.plan_value > biggest.evidence_value
    )
    assert ent.plan_never_tied == max(
        ent.plan_never_tied,
        abs(ent.state_against_phasing),
        abs(ent.assumptions_not_holding),
    )
