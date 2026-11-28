"""Reason classes: a declared mapping of raw disposition reasons, unknown values falling to `other`."""

from collections import Counter
from datetime import date

import pytest

from engine.harness.contract.keys import (
    REASON_CLASS_OF,
    REASON_CLASSES,
    reason_class_of,
)
from engine.harness.evidence import AsOf, load
from engine.harness.evidence.asof import unmapped_reasons
from engine.harness.tests.test_evidence_support import estate_dirs
from engine.harness.tests.test_snapshot_builder_support import (
    company,
    end_of,
    snapshot_for,
)


def test_each_raw_reason_has_a_declared_class():
    assert REASON_CLASSES == (
        "capacity",
        "fit",
        "no_response",
        "budget",
        "timing",
        "other",
    )
    assert {
        "no_capacity": "capacity",
        "not_a_fit": "fit",
        "no_response": "no_response",
        "no_budget": "budget",
        "timing": "timing",
    } == REASON_CLASS_OF
    assert reason_class_of(None) is None
    assert reason_class_of("meteor_strike") == "other"


def test_the_view_classes_every_episode_by_the_mapping_and_counts_unknown_values():
    co = company("demand_limited", 2, True)
    asof = AsOf.at(co.store, end_of(co), "reconstructed")
    got = Counter(
        (r, c)
        for r, c in asof._rows(
            "SELECT reason, reason_class FROM asof_demand_episode(?, ?) WHERE reason IS NOT NULL",
            asof.t,
            asof.k,
        )
    )
    assert got
    assert {c for _, c in got} - {None} <= set(REASON_CLASSES)
    for raw, cls in got:
        assert cls == reason_class_of(raw), raw
    assert {c for _, c in got} >= {"fit", "no_response", "budget", "timing"}
    assert unmapped_reasons(asof) == {}


def test_an_unknown_raw_reason_is_other_and_counted():
    # estate A has only not_a_fit and no_capacity; rewrite one reason through a fresh assertion
    estate = load(estate_dirs())
    con = estate.con
    con.execute(
        "UPDATE assertion SET value = 'cosmic_rays' WHERE entity = 'Lead' AND field = 'Disposition_Reason__c' AND value = 'not_a_fit'"
    )
    asof = AsOf.at(estate, date(2025, 6, 30), "reconstructed")
    assert unmapped_reasons(asof) == {"cosmic_rays": 1}
    classes = {
        r[0]
        for r in asof._rows(
            "SELECT reason_class FROM asof_demand_episode(?, ?) WHERE reason = 'cosmic_rays'",
            asof.t,
            asof.k,
        )
    }
    assert classes == {"other"}


@pytest.mark.parametrize("variant", ["demand_limited"])
def test_snapshot_exits_follow_outcome_and_class_and_sum_to_the_truths_two_reasons(
    variant,
):
    co, snap = snapshot_for(variant, 2, True)
    names = set(snap.exit_reasons)
    assert {"rejected_fit", "expired_no_capacity"} <= names
    assert {"rejected_no_response", "rejected_budget", "rejected_timing"} <= names
    by = {
        r: int(snap.exits.values[:, :, i].sum())
        for i, r in enumerate(snap.exit_reasons)
    }
    # the truth keeps one reason for every rejection (`rejected_fit`): the sum of mine
    truth = {
        r: int(co.truth.exits.values[:, :, i].sum())
        for i, r in enumerate(co.truth.exit_reasons)
    }
    assert (
        sum(v for k, v in by.items() if k.startswith("rejected_"))
        == truth["rejected_fit"]
    )
    assert (
        sum(v for k, v in by.items() if k.startswith("expired_"))
        == truth["expired_no_capacity"]
    )
    # and each class equals an independent count of raw reasons from the lead history
    raw = Counter(
        reason
        for (reason,) in co.store.con.execute(
            "SELECT value FROM assertion WHERE entity = 'Lead' AND field = 'Disposition_Reason__c' AND value IS NOT NULL AND recorded_at <= ?",
            [co.store.latest_extract_at],
        ).fetchall()
    )
    assert by["rejected_no_response"] == raw["no_response"]
    assert by["rejected_budget"] == raw["no_budget"]
    assert by["rejected_timing"] == raw["timing"]
    assert by["rejected_fit"] == raw["not_a_fit"]
    assert by["expired_no_capacity"] == raw["no_capacity"]
