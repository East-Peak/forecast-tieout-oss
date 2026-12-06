"""The history and per-deal forecast blocks as the screen document carries them: wiring, checks and the schema version."""

import copy
from datetime import date

import numpy as np

from engine.harness.planning.engine import OpenDealExpectation
from engine.harness.scripts import overview_data as od
from engine.harness.scripts import screen_data
from engine.harness.tests.test_screen_data import (
    BOOK,
    SOURCES,
    evidence_input,
    explore_input,
    meta,
    small_bridge,
)

D = date.fromisoformat


def sources():
    adm = [
        ("a", D("2025-03-01"), "admission"),
        ("b", D("2025-05-02"), "admission"),
        ("a", D("2025-06-10"), "win"),
    ]
    points = [
        ("a", D("2025-03-01"), 10000, D("2025-06-10")),
        ("b", D("2025-05-02"), 5000, D("2025-09-15")),
    ]
    return {
        "deals": {x.id: x for x in od.index_deals(adm, points, {"a": ((D("2025-01-01"), None),)})},
        "admitted": {"a": D("2025-03-01"), "b": D("2025-05-02")},
        "latest": [od.Latest("a", "Closed Won", D("2025-06-10"), 10000)],
    }


def expectation():
    zero = np.zeros((2, 3))
    return OpenDealExpectation(
        ("p1", "p2"), np.array([0, 0]), np.array([[0.1, 0.2, 0.0], [0.0] * 3]), np.array([[100.0, 200.0, 0.0], [0.0] * 3]),
        np.array([False, False]), zero, zero, ("cell", "none"),
    )  # fmt: skip


def doc(**over):
    explore = explore_input(history=sources(), deal_forecast=od.deal_forecast_block(expectation(), ["2025-08", "2025-09", "2025-10"]), **over)  # fmt: skip
    return screen_data.assemble(
        meta(), small_bridge(), BOOK, evidence_input(), SOURCES, explore
    )


def test_the_document_carries_the_history_and_the_per_deal_forecast_at_schema_nine():
    d = doc()
    assert d["schema_version"] == screen_data.SCHEMA_VERSION == 9
    assert (
        d["history"]["scope"] == "new-business"
        and d["history"]["window"]["as_of"] == d["meta"]["as_of"]
    )
    assert d["history"]["window"]["start"] == f"{d['meta']['fiscal_year']}-02-01"
    assert d["deal_forecast"]["counts"] == {
        "deals": 2,
        "supported": 1,
        "unsupported": 1,
        "amount_imputed": 0,
    }


def test_the_history_checks_run_and_pass_and_the_funnel_ties_are_skipped_when_there_is_no_funnel():
    d = doc()
    names = {c["name"]: c for c in d["checks"]}
    assert names["history_bridge_closes:FY2025 Q2"]["status"] == "ok"
    assert names["history_weeks_are_sums_of_days:won"]["status"] == "ok"
    assert names["history_months_equal_funnel_actual:won_deals"]["status"] == "skipped"
    assert names["deal_forecast_chances_are_probabilities"]["status"] == "ok"
    assert not screen_data.blocking(d["checks"]), screen_data.blocking(d["checks"])


def test_a_broken_history_fails_its_check_by_name():
    d = doc()
    d["history"]["bridges"][0]["bridge"]["residual_cents"] = 7
    failed = [
        c["name"]
        for c in screen_data.blocking(screen_data.run_checks(copy.deepcopy(d)))
    ]
    assert failed == ["history_bridge_closes:FY2025 Q2"]


def test_without_the_sources_the_new_blocks_are_unavailable_not_empty():
    d = screen_data.assemble(
        meta(), small_bridge(), BOOK, evidence_input(), SOURCES, explore_input()
    )
    assert (
        d["history"]["status"] == "unavailable"
        and d["deal_forecast"]["status"] == "unavailable"
    )
    assert not [
        c for c in d["checks"] if c["name"].startswith(("history_", "deal_forecast_"))
    ]


def test_a_tie_is_an_independent_check_and_an_arithmetic_check_is_document_consistency():
    names = {c["name"]: c for c in doc()["checks"]}
    assert names["history_bridge_closes:FY2025 Q2"]["kind"] == screen_data.CONSISTENCY
    assert names["history_weeks_are_sums_of_days:won"]["kind"] == screen_data.CONSISTENCY
    assert names["history_months_equal_funnel_actual:won_deals"]["kind"] == screen_data.INDEPENDENT
    assert names["deal_forecast_chances_are_probabilities"]["kind"] == screen_data.CONSISTENCY
