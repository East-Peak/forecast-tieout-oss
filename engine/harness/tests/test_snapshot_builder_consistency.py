"""The deal observations and the Snapshot are two readings of one evidence: they must agree.

Spell counts by outcome equal the Snapshot's wins, losses and deleted; open spells at T equal
open_end; every recorded time is at or before K; the lane of a deal at its creation is the lane the
Snapshot counted it in. A ghost (a lead that says Admitted whose opportunity no extract shows) is in
the Snapshot as admitted and deleted in one month and has no deal.
"""

import numpy as np
import pytest

from engine.harness.contract.snapshot import DELETED, LOST, OPEN, WON
from engine.harness.evidence.deal_observations import build_deal_observations
from engine.harness.tests.test_snapshot_builder_support import (
    catalog,
    end_of,
    snapshot_for,
)

CASES = [("demand_limited", 1), ("capacity_constrained", 2)]


@pytest.fixture(scope="module", params=CASES, ids=lambda c: f"{c[0]}-{c[1]}")
def pair(request):
    co, snap = snapshot_for(*request.param, True)
    deals = build_deal_observations(
        co.store, catalog(), end_of(co), mode="reconstructed", lanes=snap.lanes
    )
    return co, snap, deals


def counts(deals, snap, rows, when):
    """Deals counted on the Snapshot's lane and month axes: lane at creation, month of `when` per row."""
    out = np.zeros((len(snap.lanes), len(snap.months)), dtype=np.int64)
    first = int(snap.months[0][:4]) * 12 + int(snap.months[0][5:7]) - 1
    for r in rows:
        d = deals.spell_deal[r] if when.startswith("spell") else r
        lane = deals.lane_index[d]  # one lane row per deal at its creation
        at = np.datetime64(getattr(deals, when)[r], "M").astype(int) + 1970 * 12 - first
        out[lane, at] += 1
    return out


def test_spell_counts_by_outcome_equal_the_snapshot_totals(pair):
    _, snap, deals = pair
    for code, name in ((WON, "wins"), (LOST, "losses")):
        rows = np.flatnonzero(deals.spell_outcome == code)
        assert np.array_equal(
            counts(deals, snap, rows, "spell_end"), getattr(snap, name).values
        ), name
    reopened = np.flatnonzero(deals.spell_seq > 1)
    assert np.array_equal(
        counts(deals, snap, reopened, "spell_start"), snap.reopened.values
    )


def test_deleted_spells_equal_snapshot_deletions_less_the_ghosts(pair):
    _, snap, deals = pair
    deleted = counts(
        deals, snap, np.flatnonzero(deals.spell_outcome == DELETED), "spell_end"
    )
    created = counts(deals, snap, range(deals.n_deals), "created")
    ghosts = snap.admissions.values - created
    assert (ghosts >= 0).all()
    assert np.array_equal(
        snap.deleted.values - deleted, ghosts
    )  # a ghost is admitted and deleted at once
    assert ghosts.sum() == (snap.opportunities_created.values - created).sum()


def test_open_spells_at_t_equal_open_end_by_lane(pair):
    _, snap, deals = pair
    rows = np.flatnonzero(deals.spell_outcome == OPEN)
    open_at_t = np.bincount(
        deals.lane_index[deals.spell_deal[rows]], minlength=len(snap.lanes)
    )
    assert np.array_equal(open_at_t, snap.open_end.values[:, -1])


def test_every_recorded_time_is_at_or_before_k(pair):
    co, _, deals = pair
    k = np.datetime64(co.store.latest_extract_at, "s")
    for name in (
        "transition_recorded",
        "amount_recorded",
        "lane_recorded_at",
        "spell_end_recorded_at",
    ):
        times = getattr(deals, name)
        assert (times[~np.isnat(times)] <= k).all(), name


def test_a_won_or_lost_spell_names_its_close_date_and_a_deletion_does_not(pair):
    _, _, deals = pair
    has = ~np.isnat(deals.spell_close_date)
    assert np.array_equal(has, np.isin(deals.spell_outcome, (WON, LOST)))
