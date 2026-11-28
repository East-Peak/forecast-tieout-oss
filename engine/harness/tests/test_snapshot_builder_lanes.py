"""`lane_overrides`: an analyst says a lead or opportunity belongs in another lane."""

import numpy as np

from engine.harness.contract.snapshot import flow_check
from engine.harness.evidence.lanes import make_asof, record_lanes
from engine.harness.evidence.snapshot_builder import build_snapshot
from engine.harness.tests.test_snapshot_builder_support import (
    catalog,
    company,
    end_of,
)


def test_an_overridden_deal_moves_with_its_creation_win_and_booking():
    co = company("demand_limited", 1, True)
    end = end_of(co)
    base = build_snapshot(co.store, catalog(), end, mode="reconstructed")
    asof = make_asof(co.store, end, None, "reconstructed")
    lanes = record_lanes(co.store, catalog(), asof, "opportunities_created")
    won = {
        r[0]
        for r in asof._rows(
            "SELECT opportunity_id FROM asof_opportunity(?, ?) WHERE stage = 'Closed Won' AND type = 'New Business'",
            asof.t,
            asof.k,
        )
    }
    opp = next(o for o in sorted(won) if o in lanes)
    old = lanes[opp]
    new = next(
        l for l in base.lanes if l != old and l.split(";")[0] == old.split(";")[0]
    )
    moved = build_snapshot(
        co.store, catalog(), end, mode="reconstructed", lane_overrides={opp: new}
    )
    a, b = base.lanes.index(old), base.lanes.index(new)
    for name in (
        "opportunities_created",
        "bookings_cents",
        "admissions",
        "wins",
        "open_end",
    ):
        x, y = getattr(base, name).values, getattr(moved, name).values
        assert x.sum() == y.sum(), name  # nothing is created or lost
        diff = y - x
        assert np.array_equal(diff[a], -diff[b]), name
        assert diff[a].any(), name
        diff[[a, b]] = 0
        assert not diff.any(), name  # no other lane moves
    assert flow_check(moved).violations == []
