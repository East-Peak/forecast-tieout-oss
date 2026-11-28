"""build_snapshot on golden estate A at T = 2025-06-30, K = the last extract, against hand-derived answers.

Estate A has eight new-business deals (O1 to O8), eight leads (L1 to L8; L1, L2, L3 and L6 converted
into O2, O1, O3 and O4, the other four deals were created straight into the pipeline) and the
episodes of expected.yaml: L4 rejected (fit) on 03-25 and offered again on 05-10; L5 and L7 expired
(no capacity) on 04-28 and 06-14; L8 open. Months run 2025-01 to 2025-06.
"""

from datetime import date

import numpy as np
import pytest

from engine.harness.contract.snapshot import flow_check
from engine.harness.evidence import Coverage, load
from engine.harness.evidence.snapshot_builder import build_snapshot
from engine.harness.tests.test_evidence_support import (
    copy_estate,
    estate_dirs,
    rewrite_manifest,
)

T = date(2025, 6, 30)


@pytest.fixture(scope="module")
def snapshot(estate, cat):
    return build_snapshot(estate, cat, T, mode="reconstructed")


def monthly(snapshot, name):
    return list(getattr(snapshot, name).values.sum(axis=0))


@pytest.mark.parametrize(
    "name,expected",
    [
        ("leads", [2, 0, 4, 2, 0, 0]),
        ("mqls", [1, 0, 3, 3, 0, 0]),
        ("arrivals", [2, 0, 4, 4, 3, 0]),
        ("admissions", [1, 1, 2, 2, 2, 0]),
        ("opportunities_created", [1, 1, 2, 2, 2, 0]),
        ("queue_end", [1, 0, 1, 2, 3, 2]),
        ("wins", [0, 0, 1, 0, 2, 1]),
        ("losses", [0, 0, 0, 1, 1, 0]),
        ("reopened", [0, 0, 0, 0, 1, 0]),
        ("deleted", [0, 0, 0, 0, 0, 1]),
        ("open_end", [1, 2, 3, 4, 4, 2]),
        ("bookings_cents", [0, 0, 2_400_000, 1_500_000, 1_200_000, 800_000]),
    ],
)
def test_monthly_totals_equal_the_hand_derived_answers(snapshot, name, expected):
    assert snapshot.months == tuple(f"2025-0{m}" for m in range(1, 7))
    assert monthly(snapshot, name) == expected


def test_exits_by_reason(snapshot):
    by = {
        r: list(snapshot.exits.values[:, :, i].sum(axis=0))
        for i, r in enumerate(snapshot.exit_reasons)
    }
    assert by["rejected_fit"] == [0, 0, 1, 0, 0, 0]
    assert by["expired_no_capacity"] == [0, 0, 0, 1, 0, 1]


def test_the_outstanding_queue_is_two_episodes_with_their_ages(snapshot):
    got = {
        (e.lead_id, e.offer_seq, e.offered_on, e.age_months)
        for e in snapshot.outstanding_episodes
    }
    assert got == {
        ("00QFX0000000004", 2, "2025-05-10", 1),
        ("00QFX0000000008", 1, "2025-04-28", 2),
    }


def test_the_flow_identities_hold_and_every_cell_is_exact(snapshot):
    report = flow_check(snapshot)
    assert report.violations == []
    assert all(
        getattr(snapshot, n).bound == "exact"
        for n in ("arrivals", "queue_end", "admissions")
    )


def test_pending_requisitions_and_masked_spend(snapshot):
    assert [
        (r.req_id, r.team, r.role, r.planned_start)
        for r in snapshot.pending_requisitions
    ] == [("REQ-001", "AE-MidMarket", "AE", "2025-08-01")]
    assert snapshot.spend_cents.missing.all()  # lane spend is masked, never zero-filled


def test_a_contemporaneous_snapshot_does_not_know_what_was_entered_later(estate, cat):
    early = build_snapshot(estate, cat, date(2025, 4, 30), mode="contemporaneous")
    assert early.months == tuple(f"2025-0{m}" for m in range(1, 5))
    assert monthly(early, "wins") == [0, 0, 1, 0]  # O2's closing was entered on 05-06
    assert monthly(early, "bookings_cents") == [
        0,
        0,
        2_000_000,
        0,
    ]  # before O1's amendment of 05-20


def history_without(fields):
    standard = Coverage.standard()
    return Coverage(
        tuple(h for h in standard.history if not (h[0] == "Lead" and h[1] in fields)),
        standard.immutable,
    )


def test_demand_is_a_lower_bound_when_dispositions_have_no_history(cat):
    estate = load(
        estate_dirs(),
        coverage=history_without({"Disposition__c", "Disposition_Reason__c"}),
    )
    snap = build_snapshot(estate, cat, T, mode="reconstructed")
    for name in ("arrivals", "admissions", "queue_start", "queue_end", "exits"):
        assert getattr(snap, name).bound == "lower_bound", name
    assert snap.leads.bound == "exact"
    report = flow_check(snap)
    assert report.violations == []
    assert any("lower_bound" in why for _, why in report.unavailable)


def test_demand_is_unavailable_when_the_lead_history_was_never_extracted(cat, tmp_path):
    dirs = copy_estate(tmp_path / "estate")
    for folder in dirs:
        if (folder / "LeadHistory.jsonl").exists():
            (folder / "LeadHistory.jsonl").unlink()
            rewrite_manifest(folder)
    snap = build_snapshot(load(dirs), cat, T, mode="reconstructed")
    for name in ("arrivals", "queue_start", "queue_end", "exits"):
        assert getattr(snap, name).missing.all(), name
    # the deals themselves are still read, but ghosts (known only from leads) are not: lower bounds
    for name in ("admissions", "opportunities_created", "deleted"):
        assert getattr(snap, name).bound == "lower_bound", name
    assert monthly(snap, "admissions") == [1, 1, 2, 2, 2, 0]
    assert snap.outstanding_episodes == ()
    assert np.array_equal(
        snap.wins.values.sum(axis=0), [0, 0, 1, 0, 2, 1]
    )  # the stock does not need leads
