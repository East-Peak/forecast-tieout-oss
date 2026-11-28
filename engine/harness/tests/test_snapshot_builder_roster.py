"""The roster side of the Snapshot against the observable truth: people, sourcing, requisitions,
lane-to-team routing, the outstanding queue and the masked latent measures."""

from datetime import date

import numpy as np
import pytest

from engine.harness.contract.snapshot import flow_check
from engine.harness.evidence.roster_builder import (
    build_roster_observations,
    build_sourcing_counts,
)
from engine.harness.evidence.snapshot_builder import MASK_REASONS, build_snapshot
from engine.harness.tests.test_snapshot_builder_support import (
    MASKED,
    catalog,
    company,
    lane_name,
    snapshot_for,
)

CASES = [("demand_limited", 1), ("capacity_constrained", 2)]
END = date(2025, 3, 31)


@pytest.fixture(scope="module", params=CASES, ids=lambda c: f"{c[0]}-{c[1]}")
def built(request):
    co, snapshot = snapshot_for(*request.param, True)
    return snapshot, co.truth


def test_the_people_with_sourcing_counts_are_the_trutys(built):
    mine, truth = built
    assert set(mine.persons) == set(
        truth.persons
    )  # the order is the generator's, not evidence
    assert len(mine.persons) == len(truth.persons)


def test_sourcing_counts_by_person_and_month_equal_the_truth(built):
    mine, truth = built
    cols = [mine.months.index(m) for m in truth.months]
    rows = [mine.persons.index(p) for p in truth.persons]
    assert np.array_equal(
        mine.sourced_by_person.values[rows][:, cols], truth.sourced_by_person.values
    )


def test_each_person_latest_observation_equals_the_truth(built):
    mine, truth = built
    assert set(mine.roster.persons()) == set(truth.roster.persons())
    known = "2999-01-01T00:00:00Z"
    for person in truth.roster.persons():
        a, b = mine.roster.latest(person, known), truth.roster.latest(person, known)
        assert (
            a.role,
            a.team,
            a.segment,
            a.start_date,
            a.end_date,
            a.planned_start,
        ) == (
            b.role,
            b.team,
            b.segment,
            b.start_date,
            b.end_date,
            b.planned_start,
        ), person


def test_roster_observations_carry_both_clocks_and_are_learned_at_an_extract():
    co = company("demand_limited", 1, True)
    snap = build_snapshot(co.store, catalog(), END, mode="reconstructed")
    learned = {
        e.strftime("%Y-%m-%dT%H:%M:%SZ")
        for (e,) in co.store.con.execute(
            "SELECT extracted_at FROM extract WHERE source_system = 'people_system'"
        ).fetchall()
    }
    assert snap.roster.rows
    for r in snap.roster.rows:
        assert r.effective_at.startswith(r.end_date or r.start_date)  # business time
        assert (
            r.recorded_at in learned
        )  # knowledge time: the extract that first showed it


def test_pending_requisitions_of_every_role_equal_the_truth(built):
    mine, truth = built
    assert set(mine.pending_requisitions) == set(truth.pending_requisitions)
    assert truth.pending_requisitions


def test_each_lane_is_sold_by_the_truths_team(built):
    mine, truth = built
    want = {
        lane_name(lane): team
        for lane, team in zip(truth.lanes, truth.lane_team, strict=True)
    }
    for lane, team in zip(mine.lanes, mine.lane_team, strict=True):
        if lane in want:
            assert team == want[lane], lane
    assert set(truth.teams) <= set(mine.teams)


def test_outstanding_episodes_equal_the_truth(built):
    mine, truth = built
    got = {
        (lane_name(e.lane), e.lead_id, e.offer_seq, e.offered_on, e.age_months)
        for e in truth.outstanding_episodes
    }
    assert got == {
        (e.lane, e.lead_id, e.offer_seq, e.offered_on, e.age_months)
        for e in mine.outstanding_episodes
    }


def test_latent_measures_are_masked_with_a_reason_never_zero_filled(built):
    mine, _ = built
    for name in MASKED:
        measure = getattr(mine, name)
        assert measure.missing.all(), name
        assert MASK_REASONS[name], name


def test_the_flow_check_finds_no_violation(built):
    mine, _ = built
    report = flow_check(mine)
    assert report.violations == []
    assert report.checked > 0


def test_roster_observations_alone_match_the_snapshots_roster():
    co = company("demand_limited", 1, True)
    alone = build_roster_observations(co.store, catalog(), END, mode="reconstructed")
    snap = build_snapshot(co.store, catalog(), END, mode="reconstructed")
    assert alone.rows == snap.roster.rows


def test_sourcing_counts_alone_match_the_snapshots():
    co, snap = snapshot_for("demand_limited", 1, True)
    persons, months, counts = build_sourcing_counts(
        co.store, catalog(), END, mode="reconstructed"
    )
    assert (persons, months) == (snap.persons, snap.months)
    assert np.array_equal(counts.values, snap.sourced_by_person.values)
    assert counts.values.sum() > 0
