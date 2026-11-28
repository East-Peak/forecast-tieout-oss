"""Lane attribution: where the catalog and the generator's truth place a deal differently.

The truth gives a deal the segment of its account tier as first observed, but falls back to the
lane the deal was created in when that segment and source are not a generator lane. That lane
shows in no extract. The builder follows the catalog (attribute time `at_creation`, the account as
first observed); the named records below are the only difference, shown by correcting exactly them.
"""

import pytest

from engine.harness.evidence.snapshot_builder import build_snapshot
from engine.harness.tests.test_snapshot_builder_support import (
    catalog,
    company,
    compare,
    end_of,
    unseen_lane_records,
)

CASES = [("demand_limited", 2, True)]


@pytest.mark.parametrize("variant,seed,small", CASES)
def test_naming_the_records_the_truth_places_by_hidden_lanes_removes_every_difference(
    variant, seed, small
):
    co = company(variant, seed, small)
    hidden = unseen_lane_records(co)
    mine = build_snapshot(
        co.store, catalog(), end_of(co), mode="reconstructed", lane_overrides=hidden
    )
    assert {k: v for k, v in compare(mine, co.truth).items() if v} == {}


@pytest.mark.parametrize("variant,seed,small", CASES)
def test_those_records_are_deals_whose_account_was_retiered_before_the_first_sighting(
    variant, seed, small
):
    co = company(variant, seed, small)
    hidden = unseen_lane_records(co)
    sim = co.sim
    from engine.harness.synth.sim import sfid

    by_id = {sfid("opp", o.n): o for o in sim.opps}
    assert hidden, "this seed should exercise the case"
    for opp in hidden:
        assert by_id[opp].account.tier_changes, opp
