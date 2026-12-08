"""The screen document: pure assembly and checks on hand-built inputs, and one real company."""

import copy
import dataclasses
import json
import os
from collections import Counter
from datetime import date
from types import SimpleNamespace

import numpy as np
import pytest

from engine.harness.contract.snapshot import Measure
from engine.harness.planning.bridge import (
    CurveChange,
    GapBridge,
    Item,
    LaneBridge,
    RunStatus,
    WhatIf,
)
from engine.harness.planning.estimate import FAMILIES
from engine.harness.planning.plan_assumptions import Unused
from engine.harness.planning.roster import RampCurve
from engine.harness.planning.sensitivity import BridgeSensitivity, FamilyRuns, Witness
from engine.harness.planning.workload import CeilingOptions, estimate_ceilings
from engine.harness.scripts import screen_data
from engine.harness.synth.params import CompanyParams
from engine.harness.tests.generated_support import generated_dir
from engine.harness.tests.test_planning_workload import K as WORKLOAD_K
from engine.harness.tests.test_planning_workload import end_of, flow_world

ALPHA, BETA = "segment=Alpha", "segment=Beta"


def dollars(x: int) -> int:
    return x * 100


def what_if(cents, by_lane=(), reason=""):
    return WhatIf(cents, tuple(by_lane), reason)


def item(metric, plan_lane, removal, add_back, plan=0.3, evidence=0.1):
    return Item(
        metric, plan_lane, "ratio", plan, evidence, "", 8.0, 56.0, (plan_lane,),
        removal, add_back, "Sales Operations (fictional)", "win rate",
    )  # fmt: skip


def small_bridge() -> GapBridge:
    lanes = (
        LaneBridge(ALPHA, dollars(1000), dollars(800), dollars(650), dollars(500), dollars(700)),
        LaneBridge(BETA, dollars(500), dollars(520), dollars(510), dollars(540), dollars(530)),
    )  # fmt: skip
    status = (
        RunStatus("D", ALPHA, ((f"{ALPHA};source=X", "no future"),), (), (), ("F1",), 10, 20),
        RunStatus("D", BETA, (), (), (), (), 30, 30),
    )  # fmt: skip
    items = (
        item("win_rate", f"{ALPHA};source.group=M", what_if(dollars(120), [(ALPHA, dollars(120))]),
             what_if(dollars(150), [(ALPHA, dollars(150)), (BETA, 0)])),
        item("average_deal", f"{BETA};source.group=M", what_if(dollars(-30), [(BETA, dollars(-30))]),
             what_if(dollars(-30), [(ALPHA, 0), (BETA, dollars(-30))]), plan=2_500_000.0, evidence=2_000_000.0),
        item("sales_cycle_median", f"{BETA};source.group=M", what_if(None, reason="no run"),
             what_if(None, reason="no run"), plan=90.0, evidence=60.0),
    )  # fmt: skip
    return GapBridge(
        "FY-test", "2025-02-01", "2025-07-31", 2025, lanes, (), items=items,
        unattributed=((ALPHA, dollars(30)), (BETA, 0)),
        add_back_unattributed=((ALPHA, 0), (BETA, 0)), run_status=status,
    )  # fmt: skip


BOOK = {
    ALPHA: {"closed_cents": dollars(100), "open_count": 2, "open_amount_known_cents": dollars(40),
            "open_missing_amount": 0},
    BETA: {"closed_cents": dollars(200), "open_count": 3, "open_amount_known_cents": dollars(60),
           "open_missing_amount": 1},
}  # fmt: skip

ESTIMATOR = [
    {"lane": f"{ALPHA};source=ABM", "modeled_rate": 0.08, "exposure": 30.0, "count": 4.0,
     "parent": ALPHA, "weight_on_parent": 0.3, "wins": 1, "losses": 1, "censored": 0},
    {"lane": f"{ALPHA};source=Paid", "modeled_rate": 0.16, "exposure": 10.0, "count": 1.0,
     "parent": ALPHA, "weight_on_parent": None, "wins": 0, "losses": 1, "censored": 1},
]  # fmt: skip

SOURCES = {
    "forecast_run_cents": {"Alpha": dollars(500), "Beta": dollars(540), "Total": dollars(1040)},
    "plan_target_cents": {"Alpha": dollars(1000), "Beta": dollars(500), "Total": dollars(1500)},
    "snapshot_closed_cents": {"Alpha": dollars(100), "Beta": dollars(200), "Total": dollars(300)},
    "forecast_open_book_deals": 5,
    "open_deals_without_known_lane": 0,
}  # fmt: skip


def evidence_input(**over):
    return {"rows": rows(), "window": {"created_after": "2024-07-31", "censor_date": "2025-07-20"},
            "estimator_lanes": ESTIMATOR, **over}  # fmt: skip


def rows():
    def row(i, source, created, closed, outcome, amount):
        return {"id": i, "source_lane": source, "created": created, "closed": closed,
                "outcome": outcome, "amount": amount}  # fmt: skip

    return [
        row("o1", f"{ALPHA};source=ABM", "2025-02-10", "2025-05-01", "won", dollars(10)),
        row("o2", f"{ALPHA};source=ABM", "2025-03-01", "2025-06-01", "lost", dollars(20)),
        row("o3", f"{ALPHA};source=Paid", "2025-05-02", "2025-07-01", "lost", None),
        row("o4", f"{ALPHA};source=Paid", "2025-06-02", None, "censored", dollars(5)),
    ]  # fmt: skip


def meta():
    return {"variant": "v", "seed": 1, "commit": None}


MONTHS = [f"2025-{m:02d}" for m in range(2, 13)] + ["2026-01"]
WIN_ID = f"win_rate|{ALPHA};source.group=M"
SIZE_ID = f"average_deal|{BETA};source.group=M"
CYCLE_ID = f"sales_cycle_median|{BETA};source.group=M"


def split(total, n=12):
    base, rest = divmod(total, n)
    return [base + (i < rest) for i in range(n)]


def month_rows(target, implied, forecast, closed):
    t, p, a = split(target), split(implied), split(closed, 6)
    f = a + split(forecast - closed, 6)
    return [{"month": m, "closed": i < 6, "target": t[i], "plan_implied": p[i],
             "actual": a[i] if i < 6 else None, "forecast": f[i]} for i, m in enumerate(MONTHS)]  # fmt: skip


def won(i, seg, closed, cents, created="2025-01-05"):
    days = (date.fromisoformat(closed) - date.fromisoformat(created)).days
    return {"id": i, "segment": seg, "source_lane": f"segment={seg};source=ABM", "created": created,
            "closed": closed, "amount_cents": cents, "amount_at_close_cents": cents + 300,
            "recorded_amount_cents": cents + 500, "cycle_days": days}  # fmt: skip


def open_row(
    i, seg, cents, probability, expected, after_probability=0.0, after_expected=0
):
    row = {"id": i, "segment": seg, "source_lane": f"segment={seg};source=ABM", "stage": "Discovery",
           "created": "2025-06-01", "age_days": 60, "amount_cents": cents,
           "win_probability_fiscal_year": probability + after_probability,
           "expected_cents_fiscal_year": dollars(expected + after_expected),
           "win_probability_current_spell_fiscal_year": probability,
           "expected_cents_current_spell_fiscal_year": dollars(expected),
           "win_probability_after_reopen_fiscal_year": after_probability,
           "expected_cents_after_reopen_fiscal_year": dollars(after_expected),
           "expected_uses_lane_average_size": cents is None}  # fmt: skip
    return row if cents is not None else {**row, "amount": "unavailable"}


def cohort(prefix, seg, spec):
    return [{"id": f"{prefix}{k}", "source_lane": f"segment={seg};source=ABM", "created": created,
             "closed": closed, "outcome": outcome, "amount": amount}
            for k, (created, closed, outcome, amount) in enumerate(spec, 1)]  # fmt: skip


CYCLE_ROWS = cohort("c", "Beta", [
    ("2025-01-01", "2025-03-02", "won", 1), ("2025-02-01", "2025-06-01", "won", 2),
    ("2025-03-01", "2025-03-31", "won", 3), ("2025-04-01", "2025-05-01", "lost", 4),
    ("2025-06-01", None, "censored", 5)])  # fmt: skip
SIZE_ROWS = cohort("s", "Beta", [
    ("2024-08-01", "2024-12-01", "won", 1_000_000), ("2024-09-01", "2025-02-01", "won", 2_000_000),
    ("2025-01-01", "2025-05-01", "won", 6_000_000)])  # fmt: skip


def explore_input(**over):
    return {
        "monthly": {"Alpha": month_rows(dollars(1000), dollars(800), dollars(500), dollars(100)),
                    "Beta": month_rows(dollars(500), dollars(520), dollars(540), dollars(200))},
        "composition": {"Alpha": {"open_cents": dollars(250), "current_spell_cents": dollars(240), "after_reopen_cents": dollars(10),
                                  "new_cents": dollars(150), "not_yet_created_cents": dollars(140), "lost_reopening_cents": dollars(10),
                                  "part_month_actual_cents": 0, "lanes_without_future": []},
                        "Beta": {"open_cents": dollars(240), "current_spell_cents": dollars(240), "after_reopen_cents": 0,
                                 "new_cents": dollars(100), "not_yet_created_cents": dollars(100), "lost_reopening_cents": 0, "part_month_actual_cents": 0, "lanes_without_future": [f"{BETA};source=X"]}},
        "deals": {"known_at": "2025-07-31T23:59:59Z",
                  "closed_won": [won("w1", "Alpha", "2025-03-10", dollars(60)), won("w2", "Alpha", "2025-06-10", dollars(40)),
                                 won("w3", "Beta", "2025-05-10", dollars(200))],
                  "open": [open_row("p1", "Alpha", dollars(15), 0.6, 90, 0.04, 4), open_row("p2", "Alpha", dollars(25), 0.5, 150, 0.05, 6),
                           open_row("p3", "Beta", dollars(20), 0.4, 100), open_row("p4", "Beta", dollars(40), 0.7, 100),
                           open_row("p5", "Beta", None, 0.3, 40)]},
        "evidence": {
            CYCLE_ID: {"rows": CYCLE_ROWS, "window": {"created_after": "2023-07-31"},
                       "estimator_lanes": [{"lane": f"{BETA};source=ABM", "modeled_days": 50.0, "exposure": 20.0,
                                            "count": 2.0, "parent": BETA, "weight_on_parent": None,
                                            "wins": 3, "losses": 1, "censored": 1},
                                           {"lane": f"{BETA};source=Paid", "modeled_days": 70.0, "exposure": 20.0,
                                            "count": 0.0, "parent": BETA, "weight_on_parent": None,
                                            "wins": 0, "losses": 0, "censored": 0}]},
            SIZE_ID: {"rows": SIZE_ROWS, "window": {"closed_after": "2023-07-31"},
                      "estimator_lanes": [{"lane": f"{BETA};source=ABM", "modeled_cents": 1_800_000.0, "exposure": 3.0,
                                           "count": 3.0, "parent": BETA, "weight_on_parent": None, "n_wins": 3, "won_total_cents": 9_000_000},
                                          {"lane": f"{BETA};source=Paid", "modeled_cents": 2_200_000.0, "exposure": 3.0,
                                           "count": 0.0, "parent": BETA, "weight_on_parent": None, "n_wins": 0, "won_total_cents": 0}]},
        },
        **over,
    }  # fmt: skip


def small_doc(b=None, evidence=None, sources=None, explore=None) -> dict:
    return screen_data.assemble(
        meta(), b or small_bridge(), BOOK, evidence_input() if evidence is None else evidence,
        SOURCES if sources is None else sources, explore_input() if explore is None else explore,
    )  # fmt: skip


def check(doc, name):
    return next(c for c in doc["checks"] if c["name"] == name)


def test_fiscal_quarter_starts_in_february():
    assert screen_data.fiscal_quarter(date(2025, 2, 1)) == "FY2025 Q1"
    assert screen_data.fiscal_quarter(date(2025, 4, 30)) == "FY2025 Q1"
    assert screen_data.fiscal_quarter(date(2025, 5, 1)) == "FY2025 Q2"
    assert screen_data.fiscal_quarter(date(2026, 1, 31)) == "FY2025 Q4"
    assert screen_data.fiscal_quarter(date(2025, 1, 31)) == "FY2024 Q4"


def test_a_month_is_closed_once_its_last_day_has_passed():
    assert screen_data.month_closed_by("2025-07", date(2025, 7, 31)) is True
    assert screen_data.month_closed_by("2025-07", date(2025, 7, 30)) is False
    assert screen_data.month_closed_by("2025-12", date(2026, 1, 5)) is True
    assert screen_data.month_closed_by("2025-08", date(2025, 7, 31)) is False


def test_the_document_is_versioned_and_labeled_synthetic():
    doc = small_doc()
    assert doc["schema_version"] == 12
    assert doc["meta"]["synthetic"] is True
    assert doc["meta"]["as_of"] == "2025-07-31" and doc["meta"]["fiscal_year"] == 2025
    assert (
        doc["meta"]["plan_version"] == "FY-test"
        and doc["meta"]["freeze_date"] == "2025-02-01"
    )


def test_grid_rows_hold_cents_for_each_segment_and_total():
    grid = small_doc()["grid"]
    assert list(grid) == ["Alpha", "Beta", "Total"]
    alpha = grid["Alpha"]
    assert alpha["target_cents"] == dollars(1000) and alpha[
        "plan_implied_cents"
    ] == dollars(800)
    assert alpha["forecast_cents"] == dollars(500) and alpha["gap_cents"] == dollars(
        500
    )
    assert alpha["closed_to_date_cents"] == dollars(100)
    assert (alpha["open_deal_count"], alpha["open_amount_cents"]) == (2, dollars(40))
    assert (
        alpha["open_amount_known_cents"] == dollars(40)
        and alpha["open_deals_missing_amount"] == 0
    )
    total = grid["Total"]
    assert total["target_cents"] == dollars(1500) and total["gap_cents"] == dollars(460)
    assert (total["open_deal_count"], total["open_amount_known_cents"]) == (
        5,
        dollars(100),
    )
    assert all(
        isinstance(v, int)
        for k, v in total.items()
        if k.endswith(("_cents", "count")) and k != "open_amount_cents"
    )


def test_forecast_range_is_unavailable_with_a_reason_never_zero():
    cell = small_doc()["grid"]["Alpha"]["forecast_range"]
    assert cell["status"] == "unavailable" and cell["reason"]


def test_bridge_carries_parts_runs_comparability_and_statuses():
    bridge = small_doc()["bridge"]
    alpha = bridge["Alpha"]
    assert alpha["parts"] == {
        "plan_never_tied": dollars(200), "state_against_phasing": dollars(100),
        "evidence_refresh_of_unstated_inputs": dollars(50), "assumptions_not_holding": dollars(150),
    }  # fmt: skip
    assert alpha["runs"]["D"] == dollars(500) and alpha["comparable"] is True
    status = alpha["run_status"][0]
    assert status["run"] == "D" and status["unavailable_model_lanes"] == [
        {"lane": f"{ALPHA};source=X", "reason": "no future"}
    ]
    assert bridge["Total"]["parts"]["plan_never_tied"] == dollars(200) - dollars(20)


def test_assumptions_list_items_with_dollars_remainders_and_items_without():
    alpha = small_doc()["bridge"]["Alpha"]["assumptions"]
    (win,) = alpha["items"]
    assert (
        win["metric"] == "win_rate"
        and win["plan_value"] == 0.3
        and win["evidence_value"] == 0.1
    )
    assert win["removal_cents"] == dollars(120) and win["add_back_cents"] == dollars(
        150
    )
    assert (
        alpha["removal_remainder_cents"] == dollars(30)
        and alpha["add_back_remainder_cents"] == 0
    )
    beta = small_doc()["bridge"]["Beta"]["assumptions"]
    assert [i["metric"] for i in beta["items"]] == ["average_deal"]
    (none,) = beta["items_without_dollars"]
    assert none["metric"] == "sales_cycle_median" and none["reason"] == "no run"
    total = small_doc()["bridge"]["Total"]["assumptions"]
    assert {i["metric"] for i in total["items"]} == {"win_rate", "average_deal"}
    assert total["removal_remainder_cents"] == dollars(30)


def test_an_item_that_could_not_be_run_is_unavailable_not_zero():
    b = small_bridge()
    broken = item(
        "win_rate",
        f"{ALPHA};x",
        what_if(None, reason="no run"),
        what_if(dollars(5), [(ALPHA, dollars(5))]),
    )
    b = GapBridge(**{**b.__dict__, "items": (broken,)})
    (entry,) = screen_data.bridge_blocks(b)["Alpha"]["assumptions"]["items"]
    assert entry["removal_cents"] == {"status": "unavailable", "reason": "no run"}
    assert entry["add_back_cents"] == dollars(5)


def test_the_largest_removal_item_is_chosen_by_rule_in_the_segment():
    b = small_bridge()
    assert screen_data.pick_item(b, ALPHA).metric == "win_rate"
    assert screen_data.pick_item(b, BETA).metric == "average_deal"
    lonely = GapBridge(**{**b.__dict__, "items": ()})
    assert screen_data.pick_item(lonely, ALPHA) is None


def test_evidence_counts_quarters_lanes_and_resolved_rows():
    ev = small_doc()["evidence"]
    assert (
        ev["metric"] == "win_rate"
        and ev["plan_value"] == 0.3
        and ev["modeled_rate"] == 0.1
    )
    assert "evidence_value" not in ev
    assert ev["counts"] == {"won": 1, "lost": 2, "censored": 1}
    assert [r["id"] for r in ev["deals"]] == ["o3", "o2", "o1"]
    assert ev["deals"][0] == {"id": "o3", "source_lane": f"{ALPHA};source=Paid", "created": "2025-05-02",
                              "closed": "2025-07-01", "outcome": "lost", "amount_cents": None}  # fmt: skip
    quarters = {q["quarter"]: q for q in ev["by_fiscal_quarter_of_creation"]}
    assert quarters["FY2025 Q1"]["won"] == 1 and quarters["FY2025 Q1"]["lost"] == 1
    assert quarters["FY2025 Q2"]["lost"] == 1 and quarters["FY2025 Q2"]["censored"] == 1
    lanes = {x["source_lane"]: x for x in ev["by_source_lane"]}
    assert lanes[f"{ALPHA};source=Paid"] == {"source_lane": f"{ALPHA};source=Paid", "won": 0,
                                             "lost": 1, "censored": 1}  # fmt: skip


def test_the_raw_resolved_rate_is_named_apart_from_the_modeled_rate():
    ev = small_doc()["evidence"]
    assert ev["raw_resolved_rate"] == {"won": 1, "lost": 2, "value": 1 / 3}
    assert ev["modeled_rate"] != ev["raw_resolved_rate"]["value"]
    assert "first sales attempt" in ev["row_basis"]
    assert "not necessarily open" in ev["definitions"]["censored"]


def test_the_raw_rate_is_unavailable_with_nothing_resolved():
    only_open = [r for r in rows() if r["outcome"] == "censored"]
    ev = small_doc(evidence=evidence_input(rows=only_open))["evidence"]
    assert ev["raw_resolved_rate"]["value"] is None


def test_the_estimator_block_names_the_method_and_each_lane_weight():
    est = small_doc()["evidence"]["estimator"]
    assert (
        est["method"] == "aalen_johansen_cumulative_incidence"
        and est["pools_toward_parent"] is True
    )
    abm, paid = est["by_model_lane"]
    assert (
        abm["modeled_rate"] == 0.08
        and abm["exposure_weight"] == 0.75
        and paid["exposure_weight"] == 0.25
    )
    assert (
        abm["parent"] == ALPHA
        and abm["weight_on_parent"] == 0.3
        and paid["weight_on_parent"] is None
    )
    assert (abm["wins"], abm["losses"], abm["censored"]) == (1, 1, 0)


def test_a_lane_the_estimator_cannot_report_is_unavailable_and_the_rest_stay():
    lanes = [
        ESTIMATOR[0],
        {
            "lane": f"{ALPHA};source=Paid",
            "unavailable": "no estimate at the as-of date",
        },
    ]
    est = small_doc(evidence=evidence_input(estimator_lanes=lanes))["evidence"][
        "estimator"
    ]
    assert est["by_model_lane"][0]["exposure_weight"] == 1.0
    assert est["by_model_lane"][1] == {"lane": f"{ALPHA};source=Paid", "status": "unavailable",
                                       "reason": "no estimate at the as-of date"}  # fmt: skip


def test_the_estimator_block_is_unavailable_when_the_engine_gave_no_lanes():
    doc = small_doc(evidence=evidence_input(estimator_lanes=None))
    assert doc["evidence"]["estimator"]["status"] == "unavailable"
    assert doc["evidence"]["modeled_rate"] == 0.1
    assert "evidence.estimator" in {u["path"] for u in doc["unavailable"]}


def test_evidence_is_unavailable_when_the_largest_item_is_not_a_win_rate():
    b = small_bridge()
    swapped = tuple(
        item("average_deal", i.plan_lane, i.removal_dollars, i.add_back_dollars)
        if i.metric == "win_rate"
        else i
        for i in b.items
    )
    doc = small_doc(GapBridge(**{**b.__dict__, "items": swapped}))
    assert doc["evidence"]["status"] == "unavailable"


def test_the_bridge_notes_and_unused_inputs_are_carried_into_the_document():
    b = small_bridge()
    b = GapBridge(**{**b.__dict__,
                     "notes": ("a note on everything", f"a note on {BETA} only"),
                     "unused": (Unused("win_rate", "segment=Beta", 2, "no evidence"),),
                     "unused_at_freeze": (Unused("average_deal", "segment=Alpha", 1, "no lines at the freeze"),)})  # fmt: skip
    doc = small_doc(b)
    assert doc["notes"] == ["a note on everything", f"a note on {BETA} only"]
    assert doc["bridge"]["Alpha"]["notes"] == ["a note on everything"]
    assert doc["bridge"]["Beta"]["notes"] == [
        "a note on everything",
        f"a note on {BETA} only",
    ]
    assert doc["bridge"]["Total"]["notes"] == doc["notes"]
    first, second = doc["unused_plan_inputs"]
    assert (
        first["when"] == "as_of"
        and first["metric"] == "win_rate"
        and first["reason"] == "no evidence"
    )
    assert second["when"] == "freeze" and second["lines"] == 1
    assert {"unused_plan_inputs.0", "unused_plan_inputs.1"} <= {
        u["path"] for u in doc["unavailable"]
    }


SUBSTITUTED = (
    (
        "the freeze-evidence run could not run from today's state (boom): "
        "today's evidence stands in, so the refresh of unstated inputs is zero"
    ),
)


def test_a_substituted_freeze_evidence_run_never_leaves_a_bare_zero():
    b = small_bridge()
    doc = small_doc(GapBridge(**{**b.__dict__, "notes": SUBSTITUTED}))
    for name in ("Alpha", "Beta", "Total"):
        parts = doc["bridge"][name]["parts"]
        for part in ("evidence_refresh_of_unstated_inputs", "state_against_phasing"):
            assert parts[part]["status"] == "substituted" and isinstance(
                parts[part]["cents"], int
            )
            assert parts[part]["reason"]
        assert (
            parts["plan_never_tied"]
            == doc["grid"][name]["target_cents"] - doc["bridge"][name]["runs"]["B"]
        )
    paths = {u["path"]: u["status"] for u in doc["unavailable"]}
    assert (
        paths["bridge.Alpha.parts.evidence_refresh_of_unstated_inputs"] == "substituted"
    )
    assert not screen_data.blocking(doc["checks"]), screen_data.blocking(doc["checks"])


def test_a_missing_open_amount_makes_the_cell_unavailable_and_keeps_the_known_subtotal():
    grid = small_doc()["grid"]
    assert grid["Beta"]["open_amount_cents"]["status"] == "unavailable"
    assert "1 open deal" in grid["Beta"]["open_amount_cents"]["reason"]
    assert (
        grid["Beta"]["open_amount_known_cents"],
        grid["Beta"]["open_deals_missing_amount"],
    ) == (dollars(60), 1)
    assert grid["Total"]["open_amount_cents"]["status"] == "unavailable"
    assert grid["Total"]["open_deals_missing_amount"] == 1


def test_open_deals_with_no_known_lane_are_counted_at_the_top():
    assert small_doc()["open_deals_without_known_lane"] == 0
    doc = small_doc(sources={**SOURCES, "open_deals_without_known_lane": 4})
    assert doc["open_deals_without_known_lane"] == 4


def test_the_scenario_restores_the_item_and_is_conditional():
    sc = small_doc()["scenario"]
    assert sc["holds_everything_else_at_evidence"] is True
    assert sc["item"]["metric"] == "win_rate"
    assert sc["forecast_cents"] == {
        "Alpha": dollars(650),
        "Beta": dollars(540),
        "Total": dollars(1190),
    }
    assert sc["gap_cents"] == {
        "Alpha": dollars(350),
        "Beta": dollars(-40),
        "Total": dollars(310),
    }
    assert sc["reset_forecast_cents"] == {
        "Alpha": dollars(500),
        "Beta": dollars(540),
        "Total": dollars(1040),
    }
    assert sc["add_back_cents"] == dollars(150)


def test_a_scenario_missing_a_lane_in_the_add_back_run_is_unavailable_not_zero():
    b = small_bridge()
    partial = item("win_rate", f"{ALPHA};source.group=M", what_if(dollars(120), [(ALPHA, dollars(120))]),
                   what_if(dollars(150), [(ALPHA, dollars(150))]))  # fmt: skip
    doc = small_doc(GapBridge(**{**b.__dict__, "items": (partial,)}))
    assert (
        doc["scenario"]["status"] == "unavailable" and BETA in doc["scenario"]["reason"]
    )


def test_every_check_passes_on_a_consistent_document():
    doc = small_doc()
    names = [c["name"] for c in doc["checks"]]
    assert len(names) == len(set(names))
    assert not screen_data.blocking(doc["checks"]), screen_data.blocking(doc["checks"])
    assert {"parts_sum_to_target_less_forecast:Alpha", "parts_sum_to_target_less_forecast:Total",
            "segments_sum_to_total:target", "segments_sum_to_total:plan_implied",
            "segments_sum_to_total:forecast", "grid_gap_equals_bridge_parts:Total",
            "scenario_less_base_equals_add_back", "evidence_counts_equal_deal_rows",
            "scenario_segments_sum_to_total:forecast", "scenario_segments_sum_to_total:gap"} <= set(names)  # fmt: skip


INDEPENDENT = {
    "forecast_equals_d_run_lane_totals:Alpha", "forecast_equals_d_run_lane_totals:Beta", "forecast_equals_d_run_lane_totals:Total",
    "target_equals_plan_lines:Alpha", "target_equals_plan_lines:Beta", "target_equals_plan_lines:Total",
    "closed_to_date_equals_snapshot_bookings:Alpha", "closed_to_date_equals_snapshot_bookings:Beta", "closed_to_date_equals_snapshot_bookings:Total",
    "open_deal_count_equals_forecast_open_book",
    "evidence_cohort_equals_estimator_input_count",
}  # fmt: skip
FROM_EXPLORATION = {
    f"{label}:{s}"
    for label in ("monthly_target_equals_grid", "monthly_plan_implied_equals_grid", "monthly_forecast_equals_grid",
                  "monthly_actual_closed_equals_closed_to_date", "forecast_composition_sums_to_forecast",
                  "closed_won_equals_closed_to_date")
    for s in ("Alpha", "Beta", "Total")
} | {
    f"{label}@{i}"
    for label in ("evidence_cohort_equals_estimator_input_count", "evidence_lane_weights_reproduce_modeled_value")
    for i in (WIN_ID, SIZE_ID, CYCLE_ID)
} | {f"evidence_amounts_equal_estimator_input_total@{SIZE_ID}"}  # fmt: skip
NEEDS_SOURCES = {"open_deal_rows_equal_forecast_open_book"}


def test_every_check_says_whether_it_is_independent_or_document_consistency():
    checks = small_doc()["checks"]
    assert {c["kind"] for c in checks} == {"independent", "document_consistency"}
    assert {
        c["name"] for c in checks if c["kind"] == "independent"
    } == INDEPENDENT | FROM_EXPLORATION | NEEDS_SOURCES
    assert all(c["basis"] for c in checks if c["kind"] == "independent")


def test_independent_checks_are_skipped_not_faked_when_a_source_is_absent():
    doc = small_doc(sources={})
    names = {c["name"] for c in doc["checks"]}
    assert not (INDEPENDENT | NEEDS_SOURCES) & names - {
        "evidence_cohort_equals_estimator_input_count"
    }
    assert FROM_EXPLORATION <= names
    assert not screen_data.blocking(doc["checks"])
    assert all(c["ok"] for c in doc["checks"] if c["status"] != "skipped")


@pytest.mark.parametrize(
    ("edit", "failing"),
    [
        (lambda d: d["bridge"]["Alpha"]["parts"].update(plan_never_tied=1), "parts_sum_to_target_less_forecast:Alpha"),
        (lambda d: d["grid"]["Total"].update(forecast_cents=1), "segments_sum_to_total:forecast"),
        (lambda d: d["grid"]["Beta"].update(gap_cents=7), "grid_gap_equals_bridge_parts:Beta"),
        (lambda d: d["scenario"]["forecast_cents"].update(Total=1), "scenario_less_base_equals_add_back"),
        (lambda d: d["scenario"]["forecast_cents"].update(Beta=1), "scenario_segments_sum_to_total:forecast"),
        (lambda d: d["scenario"]["gap_cents"].update(Beta=1), "scenario_segments_sum_to_total:gap"),
        (lambda d: d["evidence"]["deals"].pop(), "evidence_counts_equal_deal_rows"),
        (lambda d: d["reconciliation_sources"]["plan_target_cents"].update(Alpha=1), "target_equals_plan_lines:Alpha"),
        (lambda d: d["reconciliation_sources"]["snapshot_closed_cents"].update(Beta=1), "closed_to_date_equals_snapshot_bookings:Beta"),
        (lambda d: d["reconciliation_sources"].update(forecast_open_book_deals=9), "open_deal_count_equals_forecast_open_book"),
        (lambda d: d["evidence"]["estimator"]["by_model_lane"][0].update(wins=5), "evidence_cohort_equals_estimator_input_count"),
        (lambda d: d["monthly"]["Alpha"][0].update(target_cents=1), "monthly_target_equals_grid:Alpha"),
        (lambda d: d["monthly"]["Beta"][1].update(plan_implied_cents=1), "monthly_plan_implied_equals_grid:Beta"),
        (lambda d: d["monthly"]["Alpha"][8].update(forecast_cents=1), "monthly_forecast_equals_grid:Alpha"),
        (lambda d: d["monthly"]["Beta"][2].update(actual_closed_cents=1), "monthly_actual_closed_equals_closed_to_date:Beta"),
        (lambda d: d["monthly"]["Alpha"][2].update(forecast_cents=1), "monthly_closed_forecast_equals_actual:Alpha"),
        (lambda d: d["forecast_composition"]["Alpha"].update(from_open_deals_cents=1), "forecast_composition_sums_to_forecast:Alpha"),
        (lambda d: d["deals"]["closed_won"].pop(), "closed_won_equals_closed_to_date:Beta"),
        (lambda d: d["deals"]["open"].pop(0), "open_deal_rows_equal_grid_count:Alpha"),
        (lambda d: d["deals"]["open"][2].update(amount_cents=1), "open_deal_rows_equal_grid_known_amount:Beta"),
        (lambda d: d["deals"]["open"][4].update(amount_cents=7), "open_deal_rows_equal_grid_missing_amount:Beta"),
        (lambda d: d["deals"]["open"].pop(), "open_deal_rows_equal_forecast_open_book"),
        (lambda d: d["evidence_by_item"][CYCLE_ID]["deals"].pop(), f"evidence_counts_equal_deal_rows@{CYCLE_ID}"),
        (lambda d: d["evidence_by_item"][SIZE_ID]["by_source_lane"][0].update(won=9), f"evidence_by_source_lane_sum_to_counts@{SIZE_ID}"),
        (lambda d: d["evidence_by_item"][CYCLE_ID]["by_fiscal_quarter_of_creation"][0].update(lost=9), f"evidence_by_fiscal_quarter_of_creation_sum_to_counts@{CYCLE_ID}"),
        (lambda d: d["evidence_by_item"][WIN_ID]["estimator"]["by_model_lane"][0].update(modeled_rate=0.9), f"evidence_lane_weights_reproduce_modeled_value@{WIN_ID}"),
        (lambda d: d["evidence_by_item"][SIZE_ID]["estimator"]["by_model_lane"][0].update(n_wins=9), f"evidence_cohort_equals_estimator_input_count@{SIZE_ID}"),
        (lambda d: d["evidence_by_item"][SIZE_ID]["deals"][0].update(amount_cents=1), f"evidence_amounts_equal_estimator_input_total@{SIZE_ID}"),
        (lambda d: d["scenario_by_item"][WIN_ID]["forecast_cents"].update(Total=1), f"scenario_less_base_equals_add_back@{WIN_ID}"),
        (lambda d: d["scenario_by_item"][SIZE_ID]["gap_cents"].update(Beta=1), f"scenario_gap_equals_target_less_forecast@{SIZE_ID}"),
    ],
)  # fmt: skip
def test_a_broken_document_fails_the_named_check_with_its_difference(edit, failing):
    doc = copy.deepcopy(small_doc())
    edit(doc)
    broken = next(c for c in screen_data.run_checks(doc) if c["name"] == failing)
    assert (
        broken["ok"] is False
        and broken["difference_cents"] != 0
        and broken["difference"] != 0
    )


def test_rounding_tolerance_applies_only_where_stated():
    doc = copy.deepcopy(small_doc())
    doc["reconciliation_sources"]["forecast_run_cents"]["Alpha"] += 99
    by_name = {c["name"]: c for c in screen_data.run_checks(doc)}
    ok = by_name["forecast_equals_d_run_lane_totals:Alpha"]
    assert ok["ok"] is True and ok["tolerance_cents"] == 100
    doc["reconciliation_sources"]["forecast_run_cents"]["Alpha"] += 2
    assert {c["name"]: c for c in screen_data.run_checks(doc)}[
        "forecast_equals_d_run_lane_totals:Alpha"
    ]["ok"] is False
    doc["grid"]["Total"]["target_cents"] += 1
    assert {c["name"]: c for c in screen_data.run_checks(doc)}[
        "segments_sum_to_total:target"
    ]["ok"] is False
    assert by_name["segments_sum_to_total:target"]["tolerance_cents"] == 0


def test_unavailable_cells_are_listed_with_their_paths():
    paths = {u["path"] for u in small_doc()["unavailable"]}
    assert "grid.Alpha.forecast_range" in paths
    assert "bridge.Beta.assumptions.items_without_dollars.0" not in paths


def test_monthly_series_hold_twelve_fiscal_months_per_segment_and_total():
    monthly = small_doc()["monthly"]
    assert list(monthly) == ["Alpha", "Beta", "Total"]
    alpha = monthly["Alpha"]
    assert [m["month"] for m in alpha] == MONTHS
    assert all(
        isinstance(m["target_cents"], int) and isinstance(m["plan_implied_cents"], int)
        for m in alpha
    )
    assert sum(m["target_cents"] for m in alpha) == dollars(1000)
    assert sum(m["forecast_cents"] for m in alpha) == dollars(500)
    assert [m["actual_closed_cents"] for m in alpha[:6]] == split(dollars(100), 6)
    assert [m["forecast_cents"] for m in alpha[:6]] == [
        m["actual_closed_cents"] for m in alpha[:6]
    ]
    late = alpha[6]["actual_closed_cents"]
    assert late["status"] == "unavailable" and "not closed" in late["reason"]
    total = monthly["Total"]
    assert (
        total[0]["target_cents"]
        == monthly["Alpha"][0]["target_cents"] + monthly["Beta"][0]["target_cents"]
    )
    assert (
        total[7]["forecast_cents"]
        == alpha[7]["forecast_cents"] + monthly["Beta"][7]["forecast_cents"]
    )
    assert total[6]["actual_closed_cents"]["status"] == "unavailable"


def test_a_month_the_plan_does_not_state_is_unavailable_and_the_total_follows():
    explore = explore_input()
    explore["monthly"]["Beta"][3] = {**explore["monthly"]["Beta"][3], "target": None}
    doc = small_doc(explore=explore)
    cell = doc["monthly"]["Beta"][3]["target_cents"]
    assert cell["status"] == "unavailable" and "plan" in cell["reason"]
    assert doc["monthly"]["Total"][3]["target_cents"]["status"] == "unavailable"
    assert check(doc, "monthly_target_equals_grid:Beta")["ok"] is False


def test_forecast_composition_names_closed_open_deals_and_future_pipeline():
    comp = small_doc()["forecast_composition"]
    assert comp["Alpha"]["closed_to_date_cents"] == dollars(100)
    assert (
        comp["Alpha"]["from_open_deals_cents"],
        comp["Alpha"]["from_future_pipeline_cents"],
    ) == (dollars(250), dollars(150))
    assert comp["Beta"]["model_lanes_without_future_production"] == [f"{BETA};source=X"]
    assert (
        comp["Alpha"]["from_open_deals_current_spell_cents"],
        comp["Alpha"]["from_open_deals_after_reopen_cents"],
        comp["Alpha"]["from_future_pipeline_not_yet_created_cents"],
        comp["Alpha"]["from_lost_deals_reopening_cents"],
    ) == (dollars(240), dollars(10), dollars(140), dollars(10))
    assert (
        comp["Total"]["from_open_deals_current_spell_cents"],
        comp["Total"]["from_open_deals_after_reopen_cents"],
        comp["Total"]["from_future_pipeline_not_yet_created_cents"],
        comp["Total"]["from_lost_deals_reopening_cents"],
    ) == (dollars(480), dollars(10), dollars(240), dollars(10))
    for old, new in (  # one release of aliases for the keys first added on this branch
        ("from_open_deals_currently_open_cents", "from_open_deals_current_spell_cents"),
        ("from_reopen_expectation_cents", "from_open_deals_after_reopen_cents"),
    ):
        assert comp["Alpha"][old] == comp["Alpha"][new]
        assert "older name" in comp["Total"]["definitions"][old]
    defs = comp["Total"]["definitions"]
    assert "lost before the as-of date" in defs["from_lost_deals_reopening_cents"]
    assert "not yet created" in defs["from_future_pipeline_not_yet_created_cents"]
    assert comp["Total"]["from_open_deals_cents"] == dollars(490) and comp["Total"][
        "closed_to_date_cents"
    ] == dollars(300)
    assert "reopen" in comp["Total"]["definitions"]["from_open_deals_cents"]
    assert (
        check(small_doc(), "forecast_composition_sums_to_forecast:Total")[
            "tolerance_cents"
        ]
        == 0
    )


def test_open_deal_expectation_checks_say_which_are_independent_and_catch_a_break():
    doc = small_doc()
    for name in (
        "open_deal_expectation_rows_equal_currently_open:Alpha",
        "open_deal_expectation_rows_after_reopen_equal_composition:Alpha",
        "open_deal_expectation_rows_equal_from_open_deals:Alpha",
        "future_pipeline_split_sums_to_from_future_pipeline:Total",
    ):
        got = check(doc, name)
        assert got["ok"] and got["kind"] == "document_consistency", name
    assert (
        check(doc, "open_deal_expectation_rows_equal_currently_open:Alpha")[
            "tolerance_cents"
        ]
        == 2
    )
    split = check(doc, "open_deals_split_sums_to_from_open_deals:Total")
    assert split["ok"] and split["kind"] == "document_consistency"
    bounds = check(doc, "open_deal_win_probabilities_within_zero_and_one")
    assert bounds["ok"] and bounds["kind"] == "document_consistency"
    explore = explore_input()
    explore["deals"]["open"][0]["win_probability_fiscal_year"] = 1.2
    explore["deals"]["open"][2]["expected_cents_current_spell_fiscal_year"] += dollars(
        1
    )
    explore["composition"]["Beta"]["after_reopen_cents"] = dollars(5)
    explore["composition"]["Alpha"]["lost_reopening_cents"] = dollars(3)
    broken = small_doc(explore=explore)
    for name in (
        "open_deal_win_probabilities_within_zero_and_one",
        "open_deal_expectation_rows_equal_currently_open:Beta",
        "open_deals_split_sums_to_from_open_deals:Beta",
        "future_pipeline_split_sums_to_from_future_pipeline:Alpha",
    ):
        assert check(broken, name)["ok"] is False, name


def test_a_composition_the_engine_cannot_split_is_unavailable_with_the_reason():
    reason = "the run does not split bookings by source"
    doc = small_doc(explore=explore_input(composition={"unavailable": reason}))
    assert doc["forecast_composition"] == {"status": "unavailable", "reason": reason}
    assert "forecast_composition" in {u["path"] for u in doc["unavailable"]}


def test_part_month_actuals_are_a_named_part_of_the_composition_not_a_residual():
    explore = explore_input()
    explore["composition"]["Alpha"] = {
        **explore["composition"]["Alpha"],
        "open_cents": dollars(200),
        "part_month_actual_cents": dollars(50),
    }
    doc = small_doc(explore=explore)
    assert doc["forecast_composition"]["Alpha"]["part_month_actual_cents"] == dollars(
        50
    )
    assert check(doc, "forecast_composition_sums_to_forecast:Alpha")["ok"] is True


def test_deals_list_the_rows_behind_the_grid_known_at_the_as_of_date():
    deals = small_doc()["deals"]
    assert deals["known_at"] == "2025-07-31T23:59:59Z"
    assert [d["id"] for d in deals["closed_won"]] == ["w1", "w2", "w3"]
    assert (
        deals["closed_won"][0]["cycle_days"] == 64
        and deals["closed_won"][0]["recorded_amount_cents"] == dollars(60) + 500
    )
    assert [d["id"] for d in deals["open"]][-1] == "p5"
    assert (
        deals["open"][-1]["amount"] == "unavailable"
        and deals["open"][-1]["amount_cents"] is None
    )
    assert deals["expected_by_deal"]["available"] is True
    assert "fiscal year" in deals["expected_by_deal"]["basis"]
    assert deals["open"][0]["win_probability_fiscal_year"] == pytest.approx(0.64)
    assert deals["open"][0]["win_probability_current_spell_fiscal_year"] == 0.6
    assert deals["open"][0]["expected_cents_after_reopen_fiscal_year"] == dollars(4)
    assert deals["open"][-1]["expected_uses_lane_average_size"] is True
    rec = deals["reconciliation"]["Alpha"]
    assert (
        rec["closed_to_date_cents"],
        rec["closed_won_rows_cents"],
        rec["residual_cents"],
    ) == (dollars(100), dollars(100), 0)
    assert rec["won_after_last_closed_month_cents"] == 0
    assert deals["reconciliation"]["Beta"]["open_rows_without_amount"] == 1


def test_a_win_in_the_part_month_is_reported_apart_from_the_closed_months():
    explore = explore_input()
    explore["deals"]["closed_won"].append(won("w4", "Alpha", "2025-07-31", dollars(5)))
    explore["deals"]["closed_won"].append(won("w5", "Alpha", "2025-08-15", dollars(7)))
    doc = small_doc(explore=explore)
    rec = doc["deals"]["reconciliation"]["Alpha"]
    assert rec["won_after_last_closed_month_cents"] == dollars(7) and rec[
        "closed_won_rows_cents"
    ] == dollars(105)
    assert check(doc, "closed_won_equals_closed_to_date:Alpha")["ok"] is False


def test_evidence_by_item_covers_win_rate_cycle_and_deal_size_items_only():
    doc = small_doc()
    assert set(doc["evidence_by_item"]) == {WIN_ID, SIZE_ID, CYCLE_ID}
    assert doc["evidence_by_item"][WIN_ID] == doc["evidence"]
    alpha = doc["bridge"]["Alpha"]["assumptions"]["items"][0]
    assert (
        alpha["item_id"] == WIN_ID
        and alpha["evidence_id"] == WIN_ID
        and alpha["scenario_id"] == WIN_ID
    )
    (beta_size,) = doc["bridge"]["Beta"]["assumptions"]["items"]
    assert beta_size["evidence_id"] == SIZE_ID and beta_size["scenario_id"] == SIZE_ID
    (cycle,) = doc["bridge"]["Beta"]["assumptions"]["items_without_dollars"]
    assert cycle["evidence_id"] == CYCLE_ID and cycle["scenario_id"] is None


def test_an_item_of_an_untraced_metric_has_no_evidence_id():
    b = small_bridge()
    other = item("spend_per_mql", "source=Paid", what_if(dollars(5), [(ALPHA, dollars(5))]),
                 what_if(dollars(5), [(ALPHA, dollars(5)), (BETA, 0)]))  # fmt: skip
    doc = small_doc(GapBridge(**{**b.__dict__, "items": (*b.items, other)}))
    entry = next(
        i
        for i in doc["bridge"]["Total"]["assumptions"]["items"]
        if i["metric"] == "spend_per_mql"
    )
    assert (
        entry["evidence_id"] is None
        and entry["scenario_id"] == "spend_per_mql|source=Paid"
    )
    assert "spend_per_mql|source=Paid" not in doc["evidence_by_item"]


def test_cycle_evidence_gives_the_modeled_days_beside_raw_median_and_mean_of_won_deals():
    ev = small_doc()["evidence_by_item"][CYCLE_ID]
    assert (ev["metric"], ev["plan_value"], ev["modeled_days"]) == (
        "sales_cycle_median",
        90.0,
        60.0,
    )
    assert ev["raw_won_cycle_days"] == {"won": 3, "median": 60, "mean": 70.0}
    assert ev["counts"] == {"won": 3, "lost": 1, "censored": 1}
    assert (
        sorted(d["cycle_days"] for d in ev["deals"]) == [30, 60, 120]
        and len(ev["deals"]) == 3
    )
    assert "median day" in ev["definitions"]["modeled_days"]
    quarters = {q["quarter"]: q for q in ev["by_fiscal_quarter_of_creation"]}
    assert quarters["FY2024 Q4"]["won"] == 1 and quarters["FY2025 Q1"]["won"] == 2


def test_deal_size_evidence_gives_mean_and_median_won_amount_from_the_estimators_wins():
    ev = small_doc()["evidence_by_item"][SIZE_ID]
    assert (ev["metric"], ev["plan_value"], ev["modeled_cents"]) == (
        "average_deal",
        2_500_000.0,
        2_000_000.0,
    )
    assert ev["raw_won_amount_cents"] == {
        "won": 3,
        "mean": 3_000_000.0,
        "median": 2_000_000.0,
    }
    assert ev["counts"] == {"won": 3}
    assert [d["amount_cents"] for d in ev["deals"]] == [6_000_000, 2_000_000, 1_000_000]
    assert ev["estimation_window"] == {"closed_after": "2023-07-31"}
    assert [x["exposure_weight"] for x in ev["estimator"]["by_model_lane"]] == [
        0.5,
        0.5,
    ]


def test_an_item_whose_cohort_cannot_be_reproduced_is_unavailable_with_the_reason():
    explore = explore_input()
    explore["evidence"][CYCLE_ID] = {
        "unavailable": "the estimator's cohort is not in the observations"
    }
    doc = small_doc(explore=explore)
    assert doc["evidence_by_item"][CYCLE_ID] == {
        "status": "unavailable",
        "reason": "the estimator's cohort is not in the observations",
    }
    assert (
        doc["bridge"]["Beta"]["assumptions"]["items_without_dollars"][0]["evidence_id"]
        == CYCLE_ID
    )
    assert not [c for c in doc["checks"] if c["name"].endswith(f"@{CYCLE_ID}")]


def test_weights_check_states_its_unit_and_numeric_tolerance():
    doc = small_doc()
    win = check(doc, f"evidence_lane_weights_reproduce_modeled_value@{WIN_ID}")
    assert (win["unit"], win["kind"], win["ok"]) == (
        "rate",
        "independent",
        True,
    ) and 0 < win["tolerance"] <= 1e-6
    assert (
        check(doc, f"evidence_lane_weights_reproduce_modeled_value@{CYCLE_ID}")["unit"]
        == "days"
    )
    assert (
        check(doc, f"evidence_lane_weights_reproduce_modeled_value@{SIZE_ID}")["unit"]
        == "cents"
    )


def test_scenario_by_item_holds_the_two_point_what_if_for_each_item_with_an_add_back():
    doc = small_doc()
    assert set(doc["scenario_by_item"]) == {WIN_ID, SIZE_ID}
    win = doc["scenario_by_item"][WIN_ID]
    assert {k: v for k, v in win.items() if k != "item"} == {
        k: v for k, v in doc["scenario"].items() if k != "item"
    }
    assert (
        win["item"]["evidence_value"] == 0.1
        and win["item"]["unit"] == "rate"
        and "modeled_rate" not in win["item"]
    )
    assert (
        doc["scenario"]["item"]["modeled_rate"] == 0.1
        and doc["scenario"]["item"]["unit"] == "rate"
    )
    size = doc["scenario_by_item"][SIZE_ID]
    assert (
        size["add_back_cents"] == dollars(-30)
        and size["item"]["metric"] == "average_deal"
    )
    assert size["forecast_cents"] == {
        "Alpha": dollars(500),
        "Beta": dollars(510),
        "Total": dollars(1010),
    }
    assert (
        size["gap_cents"]["Beta"] == dollars(-10)
        and size["holds_everything_else_at_evidence"] is True
    )
    assert check(doc, f"scenario_segments_sum_to_total:forecast@{SIZE_ID}")["ok"]


def test_scenario_by_item_leaves_out_an_item_without_an_add_back_run():
    doc = small_doc()
    assert CYCLE_ID not in doc["scenario_by_item"]


def test_without_exploration_the_new_blocks_are_unavailable_not_empty():
    doc = screen_data.assemble(meta(), small_bridge(), BOOK, evidence_input(), SOURCES)
    for key in ("monthly", "forecast_composition", "deals"):
        assert doc[key]["status"] == "unavailable"
    assert set(doc["evidence_by_item"]) == {WIN_ID, SIZE_ID, CYCLE_ID}
    assert doc["evidence_by_item"][SIZE_ID]["status"] == "unavailable"
    assert not screen_data.blocking(doc["checks"]), screen_data.blocking(doc["checks"])


@pytest.mark.parametrize("seed", ["101", "120"])
def test_held_out_seeds_are_refused(seed, tmp_path, capsys):
    with pytest.raises(SystemExit) as stop:
        screen_data.main(
            [
                "--variant",
                "demand_limited",
                "--seed",
                seed,
                "--workdir",
                str(tmp_path),
                "--out",
                str(tmp_path / "s.json"),
            ]
        )
    assert stop.value.code == 2
    assert "held out" in capsys.readouterr().err
    assert not list(tmp_path.iterdir())


def test_a_failing_check_exits_nonzero_and_writes_no_file(
    monkeypatch, tmp_path, capsys
):
    doc = copy.deepcopy(small_doc())
    doc["bridge"]["Alpha"]["parts"]["plan_never_tied"] = 1
    doc["checks"] = screen_data.run_checks(doc)
    monkeypatch.setattr(screen_data, "build", lambda root, variant, seed, **kw: doc)
    monkeypatch.setattr(screen_data, "generate_company", lambda v, s, w: w / "x")
    out = tmp_path / "s.json"
    code = screen_data.main(
        [
            "--variant",
            "demand_limited",
            "--seed",
            "1",
            "--workdir",
            str(tmp_path / "w"),
            "--out",
            str(out),
            "--keep",
        ]
    )
    assert code == 1 and not out.exists()
    assert "parts_sum_to_target_less_forecast:Alpha" in capsys.readouterr().out


def test_a_passing_document_is_written(monkeypatch, tmp_path):
    doc = small_doc()
    monkeypatch.setattr(screen_data, "build", lambda root, variant, seed, **kw: doc)
    monkeypatch.setattr(screen_data, "generate_company", lambda v, s, w: w / "x")
    out = tmp_path / "s.json"
    assert (
        screen_data.main(
            [
                "--variant",
                "demand_limited",
                "--seed",
                "1",
                "--workdir",
                str(tmp_path / "w"),
                "--out",
                str(out),
                "--keep",
            ]
        )
        == 0
    )
    assert json.loads(out.read_text())["schema_version"] == 12


# ---- the sensitivity of the bridge to how much thin lanes borrow, one pooling family at a time -------------


def shifted(b: GapBridge, extra: int) -> GapBridge:
    """The bridge with every lane's forecast and every item's dollars moved by `extra` cents."""
    move = lambda w: (
        w if w.cents is None else dataclasses.replace(w, cents=w.cents + extra)
    )
    return dataclasses.replace(
        b,
        by_lane=tuple(dataclasses.replace(x, forecast_cents=x.forecast_cents + extra) for x in b.by_lane),
        items=tuple(
            dataclasses.replace(i, removal_dollars=move(i.removal_dollars), add_back_dollars=move(i.add_back_dollars))
            for i in b.items
        ),
    )  # fmt: skip


def witnesses_for(family, choice):
    fitted = {"win_probability", "deal_size"}
    return tuple(
        Witness(
            state,
            ((family, choice),),
            tuple((f, (choice,) if f == family else ("best",)) for f in sorted(fitted)),
        )
        for state in ("freeze", "today")
    )


def sensitivity_of(b=None, least=-500, most=700):
    b = b or small_bridge()
    families = {}
    for family in FAMILIES:
        if family in ("reopen", "run_rate"):
            families[family] = FamilyRuns(
                family, "", {}, not_run="feeds no plan assumption"
            )
            continue
        if family not in ("win_probability", "deal_size"):
            families[family] = FamilyRuns(
                family, "no fitted strength: every strength is given or a fallback", {}
            )
            continue
        counts = {
            s: {
                "fitted": 4,
                "open_high": 1,
                "moved_borrow_least": 3,
                "moved_borrow_most": 2,
                "at_bound_borrow_least": 0,
                "at_bound_borrow_most": 2,
            }
            for s in ("freeze", "today")
        }
        families[family] = FamilyRuns(
            family, "", counts,
            {"borrow_least": shifted(b, least), "borrow_most": shifted(b, most)}, (),
            {"borrow_least": witnesses_for(family, "interval_low"), "borrow_most": witnesses_for(family, "interval_high")},
        )  # fmt: skip
    best_w = tuple(
        Witness(s, (), (("win_probability", ("best",)), ("deal_size", ("best",))))
        for s in ("freeze", "today")
    )
    return BridgeSensitivity(b, families, best_w)


def sens_doc(**kw):
    return screen_data.assemble(
        meta(), small_bridge(), BOOK, evidence_input(), SOURCES, explore_input(), sensitivity=sensitivity_of(**kw)
    )  # fmt: skip


WIN = "win_rate|segment=Alpha;source.group=M"
DEAL = "average_deal|segment=Beta;source.group=M"


def test_the_sensitivity_block_has_families_with_counts_and_a_triple_per_family_and_lane():
    sens = sens_doc()["sensitivity"]
    assert "not a confidence interval" in sens["note"]
    assert (
        "one pooling family at a time" in sens["note"]
        and "refitted around" in sens["note"]
    )
    by_name = {f["family"]: f for f in sens["families"]}
    assert list(by_name) == list(FAMILIES)
    assert by_name["win_probability"]["skipped"] is None
    assert by_name["win_probability"]["counts"]["today"]["fitted"] == 4
    assert by_name["win_probability"]["feeds_items"] == [
        "win_rate",
        "sales_cycle_median",
    ]
    assert "no fitted strength" in by_name["offers_per_mql"]["skipped"]
    assert (
        by_name["win_probability"]["runs"]["borrow_least"]["strength_choice"]
        == "interval_low"
    )
    total = sens["forecast_cents"]["win_probability"]["Total"]
    assert (
        total["best"] == dollars(1040) and total["borrow_least"] == dollars(1040) - 1000
    )
    assert (
        total["borrow_most"] == dollars(1040) + 1400
        and total["coverage_differs"] is None
    )
    assert set(sens["forecast_cents"]) == {"win_probability", "deal_size"}
    assert set(sens["forecast_cents"]["deal_size"]) == {"Total", "Alpha", "Beta"}


def test_an_item_carries_its_own_familys_triple_or_is_not_varied_with_the_reason():
    items = sens_doc()["sensitivity"]["items"]
    win = items[WIN]
    assert win["family"] == "win_probability" and win["not_varied"] is None
    assert win["removal_cents"] == {"best": dollars(120), "borrow_least": dollars(120) - 500,
                                    "borrow_most": dollars(120) + 700, "coverage_differs": None}  # fmt: skip
    assert win["add_back_cents"]["borrow_most"] == dollars(150) + 700
    cycle = items["sales_cycle_median|segment=Beta;source.group=M"]
    assert cycle["family"] == "win_probability"
    assert cycle["removal_cents"]["borrow_least"]["status"] == "unavailable"
    ratio = [v for v in items.values() if v["family"] is None]
    assert not ratio  # the small bridge has only pooled metrics
    forced = sensitivity_of()
    forced.families["deal_size"] = FamilyRuns(
        "deal_size", "no fitted strength moves from its best", {}
    )
    skipped = screen_data.assemble(
        meta(),
        small_bridge(),
        BOOK,
        evidence_input(),
        SOURCES,
        explore_input(),
        sensitivity=forced,
    )
    deal = skipped["sensitivity"]["items"][DEAL]
    assert (
        deal["family"] == "deal_size"
        and "no fitted strength moves" in deal["not_varied"]
    )
    assert "removal_cents" not in deal


def test_each_run_carries_its_lane_status_and_a_differing_coverage_is_flagged():
    sens = sensitivity_of()
    runs = sens.families["win_probability"].bridges
    runs["borrow_most"] = dataclasses.replace(
        runs["borrow_most"],
        run_status=tuple(
            dataclasses.replace(x, unavailable=((f"{ALPHA};source=X", "gone"),)) if x.run == "D" and x.lane == ALPHA else x
            for x in runs["borrow_most"].run_status
        ),
    )  # fmt: skip
    doc = screen_data.assemble(
        meta(),
        small_bridge(),
        BOOK,
        evidence_input(),
        SOURCES,
        explore_input(),
        sensitivity=sens,
    )
    block = doc["sensitivity"]
    most = next(f for f in block["families"] if f["family"] == "win_probability")[
        "runs"
    ]["borrow_most"]
    assert most["lane_status"]["Alpha"]["comparable"] is True
    assert [e["run"] for e in most["lane_status"]["Alpha"]["run_status"]] == [
        "C",
        "D",
    ] or most["lane_status"]["Alpha"]["run_status"]
    assert "gone" in json.dumps(most["lane_status"]["Alpha"])
    assert (
        "gone"
        in block["forecast_cents"]["win_probability"]["Alpha"]["coverage_differs"]
    )
    assert (
        block["forecast_cents"]["win_probability"]["Beta"]["coverage_differs"] is None
    )
    assert block["best_lane_status"]["Alpha"]["run_status"]


def named_checks(doc):
    return {c["name"]: c for c in doc["checks"] if c["name"].startswith("sensitivity_")}


def test_the_sensitivity_checks_pass_and_are_document_consistency_not_independent():
    doc = sens_doc()
    assert not screen_data.blocking(doc["checks"]), screen_data.blocking(doc["checks"])
    named = named_checks(doc)
    assert {
        "sensitivity_best_equals_bridge_forecast:win_probability:Alpha",
        "sensitivity_best_equals_bridge_forecast:deal_size:Total",
        f"sensitivity_best_equals_bridge_removal@{WIN}",
        f"sensitivity_best_equals_bridge_add_back@{DEAL}",
        "sensitivity_win_probability_borrow_least_made_with_stated_choice",
        "sensitivity_deal_size_borrow_most_made_with_stated_choice",
        "sensitivity_best_made_with_best", "sensitivity_every_family_present",
        "sensitivity_every_lane_present", "sensitivity_every_item_present",
    } <= set(named)  # fmt: skip
    assert all(
        c["status"] == "ok" and c["kind"] == "document_consistency"
        for c in named.values()
    )


def drop_witness(d):
    d["sensitivity"]["families"][0]["runs"]["borrow_least"]["witnesses"].pop()


def break_choice(d):
    d["sensitivity"]["families"][0]["runs"]["borrow_most"]["witnesses"][1]["observed"][
        "deal_size"
    ] = ["interval_high"]


@pytest.mark.parametrize(
    ("edit", "failing"),
    [
        (lambda d: d["sensitivity"]["forecast_cents"]["deal_size"]["Beta"].update(best=1), "sensitivity_best_equals_bridge_forecast:deal_size:Beta"),
        (lambda d: d["sensitivity"]["items"][WIN]["removal_cents"].update(best=1), f"sensitivity_best_equals_bridge_removal@{WIN}"),
        (lambda d: d["sensitivity"]["items"][DEAL]["add_back_cents"].update(best=1), f"sensitivity_best_equals_bridge_add_back@{DEAL}"),
        (drop_witness, "sensitivity_win_probability_borrow_least_made_with_stated_choice"),
        (break_choice, "sensitivity_win_probability_borrow_most_made_with_stated_choice"),
        (lambda d: d["sensitivity"]["families"][0]["runs"]["borrow_least"].update(strength_choice="interval_high"),
         "sensitivity_win_probability_borrow_least_made_with_stated_choice"),
        (lambda d: d["sensitivity"]["best_witnesses"][0]["observed"].update(win_probability=["interval_low"]), "sensitivity_best_made_with_best"),
        (lambda d: d["sensitivity"]["forecast_cents"]["win_probability"].pop("Alpha"), "sensitivity_every_lane_present"),
        (lambda d: d["sensitivity"]["items"].pop(WIN), "sensitivity_every_item_present"),
        (lambda d: d["sensitivity"]["families"].pop(), "sensitivity_every_family_present"),
    ],
)  # fmt: skip
def test_a_broken_or_incomplete_sensitivity_block_fails_the_named_check(edit, failing):
    doc = copy.deepcopy(sens_doc())
    edit(doc)
    broken = next(c for c in screen_data.run_checks(doc) if c["name"] == failing)
    assert broken["status"] == "failed" and broken["difference"] != 0


def test_a_document_without_the_sensitivity_runs_says_not_run_and_skips_its_checks():
    doc = small_doc()
    assert doc["sensitivity"] == {"status": "not_run"}
    named = named_checks(doc)
    assert list(named) == ["sensitivity_not_run"]
    assert named["sensitivity_not_run"]["status"] == "skipped"
    assert named["sensitivity_not_run"]["ok"] is None
    assert not screen_data.blocking(doc["checks"])


def test_families_that_feed_no_item_are_listed_not_run_with_the_reason():
    by_name = {f["family"]: f for f in sens_doc()["sensitivity"]["families"]}
    assert by_name["reopen"]["not_run"] == "feeds no plan assumption"
    assert by_name["run_rate"]["not_run"] == "feeds no plan assumption"
    assert by_name["win_probability"]["not_run"] is None
    assert "reopen" not in sens_doc()["sensitivity"]["forecast_cents"]


def test_an_unchanged_end_is_named_in_the_triple_not_repeated_as_a_number():
    sens = sensitivity_of()
    deal = sens.families["deal_size"]
    sens.families["deal_size"] = dataclasses.replace(
        deal,
        unchanged=("borrow_most",),
        bridges={**deal.bridges, "borrow_most": sens.best},
    )
    doc = screen_data.assemble(
        meta(),
        small_bridge(),
        BOOK,
        evidence_input(),
        SOURCES,
        explore_input(),
        sensitivity=sens,
    )
    cell = doc["sensitivity"]["items"][DEAL]["removal_cents"]
    assert cell["borrow_most"]["status"] == "unchanged" and isinstance(
        cell["best"], int
    )
    assert isinstance(cell["borrow_least"], int)
    total = doc["sensitivity"]["forecast_cents"]["deal_size"]["Total"]
    assert total["borrow_most"]["status"] == "unchanged"
    assert not screen_data.blocking(doc["checks"])


def test_an_item_counts_moved_strengths_at_the_search_bound_and_the_note_says_what_that_means():
    doc = sens_doc()["sensitivity"]
    win = doc["items"][WIN]
    assert win["borrow_most_at_bound"] == {"at_bound": 4, "moved": 4}
    assert win["borrow_least_at_bound"] == {"at_bound": 0, "moved": 6}
    assert "search bound, not an estimate" in doc["note"]


def test_a_reused_best_state_is_a_valid_witness_only_if_it_reports_best():
    doc = copy.deepcopy(sens_doc())
    run = doc["sensitivity"]["families"][0]["runs"]["borrow_most"]
    run["witnesses"][0].update(
        reused=True, observed={"win_probability": ["best"], "deal_size": ["best"]}
    )
    ok = next(
        c
        for c in screen_data.run_checks(doc)
        if c["name"]
        == "sensitivity_win_probability_borrow_most_made_with_stated_choice"
    )
    assert ok["status"] == "ok"
    run["witnesses"][0]["observed"]["win_probability"] = ["interval_high"]
    bad = next(
        c
        for c in screen_data.run_checks(doc)
        if c["name"]
        == "sensitivity_win_probability_borrow_most_made_with_stated_choice"
    )
    assert bad["status"] == "failed"


@pytest.fixture(scope="session")
def seed_one_document():
    """The one seed-one build of the session, with the sensitivity runs (the only one that runs them).
    `FT_JOBS` worker processes share the reruns; unset, the build is serial. The document is the same."""
    root = generated_dir(CompanyParams.for_variant("demand_limited"), 1)
    jobs = screen_data.resolve_jobs(None, os.environ, 1)
    return screen_data.build(root, "demand_limited", 1, sensitivity=True, jobs=jobs)


def test_seed_one_carries_the_family_sensitivity_with_its_checks_passing(
    seed_one_document,
):
    doc = seed_one_document
    sens = doc["sensitivity"]
    assert [f["family"] for f in sens["families"]] == list(FAMILIES)
    ran = [f for f in sens["families"] if not f["skipped"]]
    assert ran
    for family in sens["forecast_cents"]:
        assert (
            sens["forecast_cents"][family]["Total"]["best"]
            == doc["grid"]["Total"]["forecast_cents"]
        )
    assert sens["best_witnesses"] and all(
        {c for choices in w["observed"].values() for c in choices} == {"best"}
        for w in sens["best_witnesses"]
    )
    named = [c for c in doc["checks"] if c["name"].startswith("sensitivity_")]
    assert len(named) >= 8 and all(c["status"] == "ok" for c in named)


def test_seed_one_demand_limited_reconciles_and_reproduces_the_known_figures(
    seed_one_document,
):
    doc = seed_one_document
    assert not screen_data.blocking(doc["checks"]), screen_data.blocking(doc["checks"])
    grid = doc["grid"]
    whole = lambda cents: round(cents / 100)
    # Engine dollars are the same on macOS and Linux to far better than a dollar in a million; the
    # relative tolerance only absorbs the rounding to whole dollars. Plan lines are exact.
    near = lambda cents, dollars: abs(whole(cents) - dollars) <= dollars * 1e-6
    assert whole(grid["Total"]["target_cents"]) == 13_574_366
    assert whole(grid["Enterprise"]["target_cents"]) == 5_475_554
    # Re-pinned with the grid-searched prior strength. origin/main: Total plan_implied 13_495_499, forecast 12_206_157;
    # Enterprise plan_implied 3_567_965, forecast 2_372_461; scenario 12_698_326. First grid rule (smallest within
    # tolerance): 13_496_102, 12_206_256, 3_568_426, 2_372_560, 12_762_806.
    # Then the thin-lane offers gross-up pooled with other teams' BDR lanes (Enterprise outbound's ratio is its
    # peers', not its team's): 13_496_010, 12_206_124, 3_567_650, 2_372_423, 12_652_966.
    assert near(grid["Total"]["plan_implied_cents"], 13_317_675)
    assert near(grid["Total"]["forecast_cents"], 12_199_561)
    assert near(grid["Enterprise"]["plan_implied_cents"], 3_389_314)
    assert near(grid["Enterprise"]["forecast_cents"], 2_365_860)
    assert near(doc["scenario"]["forecast_cents"]["Total"], 12_646_404)
    assert doc["evidence"]["metric"] == "win_rate"
    assert doc["evidence"]["plan_lane"] == "segment=Enterprise;source.group=Marketing"
    assert doc["meta"]["synthetic"] is True


def test_seed_one_evidence_explains_the_gap_between_raw_and_modeled_rates(
    seed_one_document,
):
    ev = seed_one_document["evidence"]
    raw = ev["raw_resolved_rate"]
    assert raw["value"] == raw["won"] / (raw["won"] + raw["lost"])
    lanes = [x for x in ev["estimator"]["by_model_lane"] if "status" not in x]
    assert lanes and abs(sum(x["exposure_weight"] for x in lanes) - 1) < 1e-9
    weighted = sum(x["modeled_rate"] * x["exposure_weight"] for x in lanes)
    assert abs(weighted - ev["modeled_rate"]) < 1e-9


def test_seed_one_independent_checks_ran_and_hold(seed_one_document):
    ran = {
        c["name"]: c for c in seed_one_document["checks"] if c["kind"] == "independent"
    }
    expected = {n for n in INDEPENDENT if ":" not in n}
    expected |= {
        f"{label}:{s}"
        for label in (
            "forecast_equals_d_run_lane_totals",
            "target_equals_plan_lines",
            "closed_to_date_equals_snapshot_bookings",
        )
        for s in ("Enterprise", "Mid-Market", "SMB", "Total")
    }
    assert expected <= set(ran)
    assert all(c["ok"] for c in ran.values()), [c for c in ran.values() if not c["ok"]]
    assert seed_one_document["open_deals_without_known_lane"] == 0


def test_seed_one_monthly_composition_and_deals_reconcile_to_the_grid(
    seed_one_document,
):
    doc = seed_one_document
    assert [m["month"] for m in doc["monthly"]["Total"]] == MONTHS
    assert [m["closed"] for m in doc["monthly"]["Total"]] == [True] * 6 + [False] * 6
    names = {c["name"] for c in doc["checks"]}
    assert {"monthly_target_equals_grid:Total", "monthly_forecast_equals_grid:Enterprise",
            "forecast_composition_sums_to_forecast:Total", "closed_won_equals_closed_to_date:SMB",
            "open_deal_rows_equal_forecast_open_book"} <= names  # fmt: skip
    comp = doc["forecast_composition"]["Total"]
    near = lambda cents, dollars: abs(round(cents / 100) - dollars) <= dollars * 1e-6
    # re-pinned with the grid-searched prior strength. origin/main: open deals 2_839_439, future pipeline 3_542_318;
    # first grid rule: 2_839_523 and 3_542_333. Then the thin-lane offers gross-up pooled with other teams'
    # BDR lanes: future pipeline 3_542_366 (open deals unchanged)
    assert (
        comp["closed_to_date_cents"] == 582_440_000
        and comp["part_month_actual_cents"] == 0
    )
    assert near(comp["from_open_deals_cents"], 2_839_358) and near(
        comp["from_future_pipeline_cents"], 3_535_803
    )
    deals = doc["deals"]
    assert (len(deals["closed_won"]), len(deals["open"])) == (212, 151)
    assert doc["grid"]["Total"]["open_deal_count"] == 151
    assert {r["segment"] for r in deals["open"]} <= {"Enterprise", "Mid-Market", "SMB"}
    assert all(r["residual_cents"] == 0 for r in deals["reconciliation"].values())
    assert len({r["id"] for r in deals["open"]}) == len(deals["open"])
    assert all(r["closed"] <= doc["meta"]["as_of"] for r in deals["closed_won"])


def test_seed_one_open_deals_carry_what_the_forecast_expects_from_each(
    seed_one_document,
):
    doc = seed_one_document
    rows = doc["deals"]["open"]
    assert all(0 <= r["win_probability_fiscal_year"] <= 1 for r in rows)
    assert all(isinstance(r["expected_cents_fiscal_year"], int) for r in rows)
    assert sum(r["expected_uses_lane_average_size"] for r in rows) == sum(
        r["amount_cents"] is None for r in rows
    )
    comp = doc["forecast_composition"]["Total"]
    assert comp["from_open_deals_after_reopen_cents"] > 0
    assert comp["from_lost_deals_reopening_cents"] > 0
    assert (
        abs(
            comp["from_open_deals_current_spell_cents"]
            + comp["from_open_deals_after_reopen_cents"]
            - comp["from_open_deals_cents"]
        )
        <= 12
    )
    assert (
        abs(
            comp["from_future_pipeline_not_yet_created_cents"]
            + comp["from_lost_deals_reopening_cents"]
            - comp["from_future_pipeline_cents"]
        )
        <= 12
    )
    ran = {c["name"]: c for c in doc["checks"]}
    for s in ("Enterprise", "Mid-Market", "SMB", "Total"):
        for name in (
            "open_deal_expectation_rows_equal_currently_open",
            "open_deal_expectation_rows_after_reopen_equal_composition",
            "open_deal_expectation_rows_equal_from_open_deals",
            "open_deals_split_sums_to_from_open_deals",
            "future_pipeline_split_sums_to_from_future_pipeline",
        ):
            assert ran[f"{name}:{s}"]["ok"], name
    assert ran["open_deal_win_probabilities_within_zero_and_one"]["ok"]


def test_seed_one_every_traceable_item_has_evidence_and_the_rest_do_not(
    seed_one_document,
):
    doc = seed_one_document
    entries = [
        e for block in doc["bridge"].values()
        for key in ("items", "items_without_dollars") for e in block["assumptions"][key]
    ]  # fmt: skip
    assert entries
    for e in entries:
        traced = (
            e["metric"] in screen_data.EVIDENCE_METRICS
            or e["metric"] in screen_data.NONDEAL_BLOCKS
        )
        assert (e["evidence_id"] is not None) == traced
        assert e["evidence_id"] is None or e["evidence_id"] in doc["evidence_by_item"]
        assert e["scenario_id"] is None or e["scenario_id"] in doc["scenario_by_item"]
    by_metric = Counter(
        b["metric"] for b in doc["evidence_by_item"].values() if "metric" in b
    )
    assert by_metric == {"win_rate": 9, "sales_cycle_median": 9, "average_deal": 9, "mql_to_opportunity": 4,
                         "provisional_bdr_opps_per_ramped_month": 3, "provisional_ae_self_sourced_per_ramped_month": 3,
                         "provisional_carrying_capacity_per_ae": 3, "provisional_ramp_days": 1,
                         "provisional_hire_slip_days": 1, "provisional_planned_heads": 1}  # fmt: skip
    assert len(doc["scenario_by_item"]) == 43
    focus = next(
        i
        for i in doc["evidence_by_item"].values()
        if i.get("plan_lane") == doc["evidence"]["plan_lane"]
        and i["metric"] == "win_rate"
    )
    assert focus == doc["evidence"]
    assert doc["scenario_by_item"] and all(
        s["holds_everything_else_at_evidence"]
        for s in doc["scenario_by_item"].values()
        if s["kind"] == "scalar"
    )


def test_seed_one_evidence_cohorts_reproduce_the_estimators_own_inputs(
    seed_one_document,
):
    ran = {c["name"] for c in seed_one_document["checks"] if c["kind"] == "independent"}
    for i, ev in seed_one_document["evidence_by_item"].items():
        if ev.get("metric") in screen_data.EVIDENCE_METRICS:
            assert f"evidence_cohort_equals_estimator_input_count@{i}" in ran
            assert f"evidence_lane_weights_reproduce_modeled_value@{i}" in ran


def test_cycle_evidence_names_each_basis_and_says_they_differ():
    ev = small_doc()["evidence_by_item"][CYCLE_ID]
    assert "closed-won" in ev["plan_basis"] and "prior fiscal year" in ev["plan_basis"]
    assert "support limit" in ev["modeled_basis"]
    assert ev["comparable"] is False and ev["comparable_reason"]
    text = json.dumps(ev["definitions"])
    assert "eventual" not in text and "runs short" not in text
    assert (ev["unit"], ev["evidence_value"]) == ("days", 60.0)
    assert ev["support_limit_days_by_lane"]["status"] == "unavailable"


def test_cycle_support_limits_are_listed_when_the_estimator_lanes_carry_them():
    explore = explore_input()
    for k, lane in enumerate(explore["evidence"][CYCLE_ID]["estimator_lanes"]):
        lane["support_end_days"] = 300 + k
    ev = small_doc(explore=explore)["evidence_by_item"][CYCLE_ID]
    assert ev["support_limit_days_by_lane"] == [
        {"lane": f"{BETA};source=ABM", "days": 300},
        {"lane": f"{BETA};source=Paid", "days": 301},
    ]


def compound_doc():
    b = small_bridge()
    ramp = dataclasses.replace(
        item("provisional_ramp_days", "role=AE", what_if(dollars(5), [(ALPHA, dollars(5))]),
             what_if(dollars(40), [(ALPHA, dollars(25)), (BETA, dollars(15))]), plan=90.0, evidence=60.0),
        unit="days",
        curves=(CurveChange("sourcing ramp (AE)", (0.1, 0.5), (0.2, 0.6), "evidence estimate at T"),
                CurveChange("capacity ramp", (0.1, 0.4), (0.3, 0.7), "option default (options.carry_ramp)")),
    )  # fmt: skip
    heads = item("provisional_planned_heads", "role=AE;segment=Alpha", what_if(None, reason="x"),
                 what_if(dollars(10), [(ALPHA, dollars(10)), (BETA, 0)]), plan=4.0, evidence=None)  # fmt: skip
    return small_doc(GapBridge(**{**b.__dict__, "items": (*b.items, ramp, heads)}))


def test_every_what_if_says_it_cannot_be_added_to_another():
    doc = compound_doc()
    blocks = [doc["scenario"], *doc["scenario_by_item"].values()]
    assert all(
        x["additive"] is False and "alone" in x["additive_reason"] for x in blocks
    )


def test_a_scalar_what_if_carries_its_two_endpoints_and_unit():
    size = small_doc()["scenario_by_item"][SIZE_ID]
    assert size["kind"] == "scalar" and size["changed"] is None
    assert size["item"] == {"metric": "average_deal", "plan_lane": f"{BETA};source.group=M", "unit": "cents",
                            "plan_value": 2_500_000.0, "evidence_value": 2_000_000.0}  # fmt: skip


def test_an_ae_ramp_what_if_is_compound_and_names_what_it_changed_and_its_baseline():
    ramp = compound_doc()["scenario_by_item"]["provisional_ramp_days|role=AE"]
    assert ramp["kind"] == "compound" and ramp["label"] == "the plan's AE ramp schedule"
    assert (ramp["item"]["plan_value"], ramp["item"]["evidence_value"]) == (None, None)
    assert [c["curve"] for c in ramp["changed"]] == [
        "sourcing ramp (AE)",
        "capacity ramp",
    ]
    assert ramp["changed"][1]["source"] == "option default (options.carry_ramp)"
    assert ramp["holds_everything_else_at_evidence"] is False
    assert (
        "option default" in ramp["baseline"] and "option default" in ramp["conditional"]
    )
    assert ramp["add_back_cents"] == dollars(40)


def test_a_planned_heads_what_if_is_compound_with_a_monthly_series():
    heads = compound_doc()["scenario_by_item"][
        "provisional_planned_heads|role=AE;segment=Alpha"
    ]
    assert (
        heads["kind"] == "compound" and heads["label"] == "the plan's monthly headcount"
    )
    assert heads["item"]["plan_value"] is None and heads["changed"][0]["series"]


def test_every_evidence_block_names_its_unit_and_value():
    doc = small_doc()
    assert doc["evidence"]["unit"] == "rate" and "evidence_value" not in doc["evidence"]
    for i in (SIZE_ID, CYCLE_ID):
        ev = doc["evidence_by_item"][i]
        assert ev["unit"] and ev["evidence_value"] is not None


def deals_with_correction():
    day = lambda t: np.datetime64(t, "D")
    sec = lambda t: np.datetime64(t, "s")
    return SimpleNamespace(
        spell_deal=np.array([0]), spell_outcome=np.array([screen_data.WON]), spell_seq=np.array([1]),
        spell_close_date=np.array([day("2025-03-01")]), spell_start=np.array([day("2025-01-01")]),
        spell_end_recorded_at=np.array([sec("2025-03-01T10:00:00")]),
        amount_deal=np.array([0, 0]), amount_cents=np.array([10_000, 12_000]),
        amount_effective=np.array([sec("2025-01-10T00:00:00"), sec("2025-03-01T00:00:00")]),
        amount_recorded=np.array([sec("2025-01-10T00:00:00"), sec("2025-05-01T00:00:00")]),
        lane_deal=np.array([0]), lane_valid_from=np.array([day("2025-01-01")]),
        lane_recorded_at=np.array([sec("2025-01-01T00:00:00")]), lane_index=np.array([0]),
        lanes=(f"{ALPHA};source=ABM",), created=np.array([day("2025-01-01")]), deal_ids=np.array(["d1"], dtype=object),
    )  # fmt: skip


def test_the_amount_at_close_is_the_one_known_at_the_knowledge_cutoff():
    deals, after, through = (
        deals_with_correction(),
        np.datetime64("2025-01-01", "D"),
        np.datetime64("2025-07-31", "D"),
    )
    (late,) = screen_data._won_spells(
        deals, np.datetime64("2025-07-31T23:59:59"), after, through
    )
    assert (late["cents"], late["latest"]) == (12_000, 12_000)
    (early,) = screen_data._won_spells(
        deals, np.datetime64("2025-04-01T00:00:00"), after, through
    )
    assert (early["cents"], early["latest"]) == (10_000, 10_000)


def test_the_size_evidence_states_the_knowledge_cutoff_in_its_row_basis_and_window():
    ev = small_doc()["evidence_by_item"][SIZE_ID]
    assert (
        "in effect at the close" in ev["row_basis"]
        and "as known at the as-of date" in ev["row_basis"]
    )
    assert "recorded by the close" not in ev["row_basis"]


def _won_for_row(recorded_amount):
    deals = deals_with_correction()
    deals.amount_deal = np.array([0])
    deals.amount_cents = np.array([recorded_amount])
    deals.amount_effective = np.array([np.datetime64("2025-03-10T00:00:00")])
    deals.amount_recorded = np.array([np.datetime64("2025-03-10T00:00:00")])
    return deals


def test_a_zero_recorded_amount_is_zero_and_a_missing_one_is_null():
    as_of = np.datetime64("2025-07-31", "D")
    deals = deals_with_correction()
    deals.amount_deal = np.array([0])
    deals.amount_cents = np.array([0])
    deals.amount_effective = np.array([np.datetime64("2025-01-02T00:00:00")])
    deals.amount_recorded = np.array([np.datetime64("2025-01-02T00:00:00")])
    mid = SimpleNamespace(deals=deals)
    w = {"deal": 0, "spell": 0, "created": "2025-01-01", "closed": "2025-03-01", "cents": 0, "latest": 0,
         "lane": f"{ALPHA};source=ABM", "amounts": (0, 1)}  # fmt: skip
    assert screen_data._won_row(mid, w, as_of)["recorded_amount_cents"] == 0
    late = _won_for_row(500)
    w2 = {**w, "amounts": (0, 1)}
    assert (
        screen_data._won_row(SimpleNamespace(deals=late), w2, as_of)[
            "recorded_amount_cents"
        ]
        is None
    )


def test_seed_one_compound_what_ifs_are_the_ramp_and_planned_heads(seed_one_document):
    scen = seed_one_document["scenario_by_item"]
    kinds = Counter((i.split("|")[0], s["kind"]) for i, s in scen.items())
    assert {m for m, k in kinds if k == "compound"} == {
        "provisional_ramp_days",
        "provisional_planned_heads",
    }
    assert all(s["additive"] is False for s in scen.values())
    cycle = next(
        v
        for v in seed_one_document["evidence_by_item"].values()
        if v["metric"] == "sales_cycle_median"
    )
    assert (
        isinstance(cycle["support_limit_days_by_lane"], list)
        and cycle["comparable"] is False
    )


# ---- the evidence of items whose evidence is not deals --------------------------------------------

MQL_ID = "mql_to_opportunity|source=ABM"
BDR_ID = f"provisional_bdr_opps_per_ramped_month|{ALPHA}"
HEADS_ID = f"provisional_planned_heads|role=AE;{ALPHA}"
MQL_LANES = (f"{ALPHA};source=ABM", f"{BETA};source=ABM")


def nd_item(metric, plan_lane, unit, plan, evidence, lanes=None, curves=(), note=""):
    gone = what_if(dollars(5), [(ALPHA, dollars(5)), (BETA, 0)])
    return Item(metric, plan_lane, unit, plan, evidence, note, None, None, lanes or (plan_lane,),
                gone, gone, "Sales Operations (fictional)", "demand", curves)  # fmt: skip


def nd_row(month, lane, mqls, offers, admissions, opportunities, in_mql, in_ratio):
    return {"month": month, "source_lane": lane, "mqls": mqls, "offers": offers, "admissions": admissions,
            "opportunities_created": opportunities, "in_offers_per_mql_window": in_mql,
            "in_offers_per_admission_window": in_ratio}  # fmt: skip


def mql_input(**over):
    a, b = MQL_LANES
    rows = [nd_row("2025-05", a, 10, 12, 3, 3, True, False), nd_row("2025-06", a, 20, 18, 4, 4, True, True),
            nd_row("2025-07", a, 15, 9, 3, 3, False, True), nd_row("2025-05", b, 20, 10, 2, 2, True, False),
            nd_row("2025-06", b, 20, 20, 4, 4, True, True), nd_row("2025-07", b, 10, 5, 1, 1, False, True)]  # fmt: skip
    lanes = [{"lane": a, "per_mql": 1.0, "offer_ratio": 27 / 7, "ratio_basis": "the lane's arrivals over admissions",
              "modeled_value": 7 / 27, "exposure": 30.0, "count": 30.0, "parent": ALPHA, "weight_on_parent": 0.2},
             {"lane": b, "per_mql": 0.75, "offer_ratio": 5.0, "ratio_basis": "the lane's arrivals over admissions",
              "modeled_value": 0.15, "exposure": 40.0, "count": 30.0, "parent": BETA, "weight_on_parent": 0.1}]  # fmt: skip
    window = {"offers_per_mql_months": ["2025-05", "2025-06"], "offers_per_admission_months": ["2025-06", "2025-07"],
              "known_at": "2025-07-31T23:59:59Z"}  # fmt: skip
    return {"rows": rows, "lanes": lanes, "window": window, **over}


MQL_MODELED = (7 / 27 * 30 + 0.15 * 40) / 70


def srow(month, heads, months, tenured, sourced, by_tenured):
    return {"month": month, "segment": "Alpha", "employed_heads": heads, "person_months": months,
            "tenured_person_months": tenured, "opportunities_sourced": sourced,
            "opportunities_sourced_by_tenured": by_tenured}  # fmt: skip


def sourcing_input(**over):
    rows = [
        srow("2025-05", 3, 3.0, 2.0, 10, 8),
        srow("2025-06", 3, 3.0, 2.0, 12, 9),
        srow("2025-07", 4, 3.5, 2.0, 11, 7),
    ]
    people = [{"person_id": "P-1", "start_date": "2021-06-01", "person_months": 3.0, "tenured_person_months": 3.0,
               "opportunities_sourced": 14, "opportunities_sourced_by_tenured": 12},
              {"person_id": "P-2", "start_date": "2022-01-03", "person_months": 3.0, "tenured_person_months": 2.0,
               "opportunities_sourced": 10, "opportunities_sourced_by_tenured": 8},
              {"person_id": "P-3", "start_date": "2024-09-02", "person_months": 3.5, "tenured_person_months": 1.0,
               "opportunities_sourced": 9, "opportunities_sourced_by_tenured": 4}]  # fmt: skip
    estimator = {"lane": f"{ALPHA};source=BDR", "count": 24.0, "exposure": 6.0, "aggregate_rate": 4.5,
                 "lane_share": 1.0, "parent": "*", "weight_on_parent": 0.4, "low95": 3.0, "high95": 6.0,
                 "months_with_two_roles_excluded_all_history": 0}  # fmt: skip
    window = {"months": ["2025-05", "2025-07"], "known_at": "2025-07-31T23:59:59Z"}
    return {
        "rows": rows,
        "people": people,
        "estimator": estimator,
        "window": window,
        **over,
    }


def hrow(month, planned, stated, employed, by_segment, source, snapshot=None):
    return {"month": month, "planned_heads": planned, "plan_line_stated": stated, "employed_heads": employed,
            "employed_by_segment": by_segment, "employed_source": source, "snapshot_heads": snapshot}  # fmt: skip


def heads_input(**over):
    rows = [hrow("2025-06", 3.0, True, 2, {"Alpha": 2, "Beta": 1}, "roster", 2),
            hrow("2025-07", 4.0, True, 3, {"Alpha": 3, "Beta": 1}, "roster", 3),
            hrow("2025-08", 5.0, True, 3.4, {"Alpha": 3.4, "Beta": 1.0}, "projection")]  # fmt: skip
    return {
        "rows": rows,
        "window": {
            "as_of": "2025-07-31",
            "projection": "the evidence forecast (run D)",
        },
        **over,
    }


def nd_doc(**inputs):
    b = small_bridge()
    items = (
        nd_item("mql_to_opportunity", "source=ABM", "ratio", 0.19, MQL_MODELED, MQL_LANES),
        nd_item("provisional_bdr_opps_per_ramped_month", ALPHA, "count", 3.0, 4.5),
        nd_item("provisional_planned_heads", f"role=AE;{ALPHA}", "count", 5.0, None, ("*",),
                note="heads planned by month are not one value to compare"),
    )  # fmt: skip
    supplied = {
        MQL_ID: mql_input(),
        BDR_ID: sourcing_input(),
        HEADS_ID: heads_input(),
        **inputs,
    }
    ex = explore_input()
    ex["evidence"] = {**ex["evidence"], **supplied}
    return small_doc(
        GapBridge(**{**b.__dict__, "items": (*b.items, *items)}), explore=ex
    )


def nd(doc, item_id):
    return doc["evidence_by_item"][item_id]


def test_a_non_deal_item_gets_an_evidence_block_and_its_entry_points_at_it():
    doc = nd_doc()
    assert {MQL_ID, BDR_ID, HEADS_ID} <= set(doc["evidence_by_item"])
    entry = next(
        i
        for i in doc["bridge"]["Total"]["assumptions"]["items"]
        if i["item_id"] == MQL_ID
    )
    assert entry["evidence_id"] == MQL_ID
    for i in (MQL_ID, BDR_ID, HEADS_ID):
        ev = nd(doc, i)
        assert {
            "metric",
            "plan_lane",
            "unit",
            "plan_value",
            "evidence_value",
            "plan_basis",
            "modeled_basis",
            "comparable",
            "raw",
            "estimation_window",
            "rows_kind",
            "rows",
        } <= set(ev)
        assert ev["unit"] and ev["plan_basis"] and ev["modeled_basis"]


def test_a_non_deal_item_with_no_rows_supplied_is_unavailable_with_a_reason():
    doc = nd_doc(**{MQL_ID: {"unavailable": "arrivals masked in the window"}})
    assert nd(doc, MQL_ID) == {
        "status": "unavailable",
        "reason": "arrivals masked in the window",
    }
    b = small_bridge()
    unread = nd_item("mql_to_opportunity", "source=ABM", "ratio", 0.19, 0.2)
    plain = small_doc(GapBridge(**{**b.__dict__, "items": (*b.items, unread)}))
    assert nd(plain, MQL_ID)["status"] == "unavailable"


def test_mql_evidence_is_a_monthly_flow_with_the_estimators_windows_and_a_plain_raw_figure():
    ev = nd(nd_doc(), MQL_ID)
    assert ev["rows_kind"] == "monthly_flow" and len(ev["rows"]) == 6
    assert (
        ev["evidence_value"] == pytest.approx(MQL_MODELED) and ev["plan_value"] == 0.19
    )
    raw = ev["raw"]
    assert (raw["numerator"], raw["denominator"]) == (13, 70)
    assert (
        raw["value"] == pytest.approx(13 / 70)
        and "opportunities_created" in raw["formula"]
    )
    assert (
        raw["offers_per_mql"]["numerator"],
        raw["offers_per_mql"]["denominator"],
    ) == (60, 70)
    assert (
        raw["offers_per_admission"]["numerator"],
        raw["offers_per_admission"]["denominator"],
    ) == (52, 12)
    assert {b["source_lane"]: (b["mqls"], b["opportunities"]) for b in ev["by_source_lane"]} == {
        MQL_LANES[0]: (30, 7), MQL_LANES[1]: (40, 6)}  # fmt: skip
    assert ev["estimator"]["by_model_lane"][0]["exposure_weight"] == pytest.approx(
        30 / 70
    )
    assert "not lagged" in ev["modeled_basis"] or "same month" in ev["modeled_basis"]
    assert ev["comparable"] is False and ev["comparable_reason"]


def test_mql_checks_hold_and_the_independent_ones_catch_a_break():
    doc = nd_doc()
    names = [
        f"evidence_rows_equal_estimator_offers@{MQL_ID}",
        f"evidence_rows_equal_estimator_mqls@{MQL_ID}",
        f"evidence_lane_weights_reproduce_modeled_value@{MQL_ID}",
        f"evidence_by_source_lane_sums_to_raw@{MQL_ID}",
    ]
    assert all(check(doc, n)["ok"] for n in names)
    assert [check(doc, n)["kind"] for n in names] == [
        "independent",
        "independent",
        "independent",
        "document_consistency",
    ]
    bad = mql_input()
    bad["rows"][0] = {**bad["rows"][0], "offers": 13}
    assert not check(nd_doc(**{MQL_ID: bad}), names[0])["ok"]
    wrong = mql_input()
    wrong["lanes"][1] = {**wrong["lanes"][1], "modeled_value": 0.3}
    assert not check(nd_doc(**{MQL_ID: wrong}), names[2])["ok"]


def test_a_mql_lane_the_estimator_cannot_report_is_unavailable_and_its_rows_stay_out_of_the_raw_figure():
    s = mql_input()
    s["lanes"][1] = {"lane": MQL_LANES[1], "unavailable": "mqls masked in the window"}
    s["rows"] = [r for r in s["rows"] if r["source_lane"] == MQL_LANES[0]]
    ev = nd(nd_doc(**{MQL_ID: s}), MQL_ID)
    assert (
        ev["raw"]["denominator"] == 30
        and ev["estimator"]["by_model_lane"][1]["status"] == "unavailable"
    )


def test_sourcing_evidence_is_person_months_with_a_plain_rate_over_tenured_months():
    ev = nd(nd_doc(), BDR_ID)
    assert ev["rows_kind"] == "person_month" and [r["month"] for r in ev["rows"]] == [
        "2025-05",
        "2025-06",
        "2025-07",
    ]
    assert (ev["raw"]["numerator"], ev["raw"]["denominator"], ev["raw"]["value"]) == (
        24,
        6.0,
        4.0,
    )
    assert ev["evidence_value"] == 4.5 and ev["plan_value"] == 3.0
    assert [p["person_id"] for p in ev["people"]] == ["P-1", "P-2", "P-3"]
    assert (
        ev["comparable"] is False
        and "tenure month 13" in ev["comparable_reason"] + ev["modeled_basis"]
    )
    assert ev["estimator"]["aggregate_rate"] == 4.5 and ev["estimator"]["parent"] == "*"


def test_sourcing_checks_compare_the_rows_to_the_estimators_own_counts():
    doc = nd_doc()
    names = {f"evidence_rows_equal_estimator_sourced@{BDR_ID}": "independent",
             f"evidence_rows_equal_estimator_person_months@{BDR_ID}": "independent",
             f"evidence_people_sum_to_raw@{BDR_ID}": "document_consistency",
             f"evidence_modeled_value_equals_estimator_aggregate@{BDR_ID}": "independent"}  # fmt: skip
    for n, kind in names.items():
        assert check(doc, n)["ok"] and check(doc, n)["kind"] == kind
    bad = sourcing_input()
    bad["estimator"] = {**bad["estimator"], "exposure": 7.0}
    assert not check(
        nd_doc(**{BDR_ID: bad}), f"evidence_rows_equal_estimator_person_months@{BDR_ID}"
    )["ok"]


def test_planned_heads_rows_set_the_plan_beside_the_roster_and_the_projection():
    ev = nd(nd_doc(), HEADS_ID)
    assert (
        ev["rows_kind"] == "month"
        and ev["evidence_value"] is None
        and ev["evidence_note"]
    )
    assert [(r["month"], r["planned_heads"], r["employed_source"]) for r in ev["rows"]] == [
        ("2025-06", 3.0, "roster"), ("2025-07", 4.0, "roster"), ("2025-08", 5.0, "projection")]  # fmt: skip
    assert [r["short_of_plan"] for r in ev["rows"]] == [1.0, 1.0, pytest.approx(1.6)]
    assert ev["comparable"] is False and ev["plan_value"] == 5.0


def test_planned_heads_checks_tie_the_roster_to_the_snapshot_and_the_series_to_the_plan_value():
    doc = nd_doc()
    for n in (f"evidence_last_planned_head_equals_plan_value@{HEADS_ID}",
              f"evidence_roster_heads_equal_snapshot_heads@{HEADS_ID}",
              f"evidence_heads_by_segment_equal_employed@{HEADS_ID}"):  # fmt: skip
        assert check(doc, n)["ok"]
    bad = heads_input()
    bad["rows"][1] = {**bad["rows"][1], "employed_heads": 4}
    assert not check(
        nd_doc(**{HEADS_ID: bad}),
        f"evidence_roster_heads_equal_snapshot_heads@{HEADS_ID}",
    )["ok"]


NON_DEAL_METRICS = (
    "mql_to_opportunity",
    "provisional_bdr_opps_per_ramped_month",
    "provisional_ae_self_sourced_per_ramped_month",
    "provisional_planned_heads",
)


def test_seed_one_flow_and_headcount_items_open_onto_their_rows(seed_one_document):
    doc = seed_one_document
    entries = [e for b in doc["bridge"].values() for e in b["assumptions"]["items"] + b["assumptions"]["items_without_dollars"]]  # fmt: skip
    traced = [e for e in entries if e["metric"] in NON_DEAL_METRICS]
    assert traced and all(e["evidence_id"] in doc["evidence_by_item"] for e in traced)
    blocks = [doc["evidence_by_item"][e["evidence_id"]] for e in traced]
    assert all(b["metric"] in NON_DEAL_METRICS for b in blocks), [
        b for b in blocks if "metric" not in b
    ]
    by_metric = Counter(
        b["metric"] for b in {b["plan_lane"] + b["metric"]: b for b in blocks}.values()
    )
    assert by_metric == {"mql_to_opportunity": 4, "provisional_bdr_opps_per_ramped_month": 3,
                         "provisional_ae_self_sourced_per_ramped_month": 3, "provisional_planned_heads": 1}  # fmt: skip
    ran = {c["name"]: c for c in doc["checks"] if c["kind"] == "independent"}
    for e in traced:
        i = e["evidence_id"]
        assert not [n for n in ran if n.endswith(f"@{i}") and not ran[n]["ok"]]
    for prefix in ("evidence_rows_equal_estimator_offers@", "evidence_rows_equal_estimator_sourced@",
                   "evidence_roster_heads_equal_snapshot_heads@"):  # fmt: skip
        assert any(n.startswith(prefix) for n in ran), prefix


def test_seed_one_enterprise_bdr_rate_is_raw_over_tenured_months_and_pooling_lifts_it(
    seed_one_document,
):
    ev = seed_one_document["evidence_by_item"][
        "provisional_bdr_opps_per_ramped_month|segment=Enterprise"
    ]
    est, raw = ev["estimator"], ev["raw"]
    assert (raw["numerator"], raw["denominator"]) == (
        est["count"],
        pytest.approx(est["exposure"]),
    )
    assert raw["value"] < ev["evidence_value"] and ev["plan_value"] == 1.0
    assert ev["people"] and all(p["person_id"].startswith("P-") for p in ev["people"])
    assert {r["segment"] for r in ev["rows"]} == {"Enterprise"} and len(
        ev["rows"]
    ) == 12


def test_seed_one_planned_heads_series_runs_the_fiscal_year_with_roster_then_projection(
    seed_one_document,
):
    ev = seed_one_document["evidence_by_item"][
        "provisional_planned_heads|role=AE;segment=Enterprise"
    ]
    assert len(ev["rows"]) == 12 and ev["rows"][0]["month"] == "2025-02"
    assert {r["employed_source"] for r in ev["rows"]} == {"roster", "projection"}
    assert [r["employed_source"] for r in ev["rows"]].index("projection") == 6
    assert all(r["planned_heads"] == 4.0 for r in ev["rows"])


CAP_ID = f"provisional_carrying_capacity_per_ae|{ALPHA}"
RAMP_ID = "provisional_ramp_days|role=AE"
SLIP_ID = "provisional_hire_slip_days|role=AE"


def crow(month, ramped, start, admitted, end, queue, used, usable=True):
    after = start + admitted
    return {"month": month, "heads": ramped + 1, "ramped_heads": ramped, "open_start": start, "admissions": admitted,
            "reopened": 0, "open_end": end, "queue_end": queue, "load_end": end / ramped, "load_after_admissions": after / ramped,
            "usable": usable, "used_for_ceiling": used}  # fmt: skip


def capacity_input(**over):
    rows = [crow("2025-03", 4, 38, 6, 40, 3, True), crow("2025-04", 4, 44, 8, 48, 2, True), crow("2025-05", 4, 30, 6, 36, 0, False),
            crow("2025-06", 5, 66, 9, 70, 4, True), crow("2025-07", 5, 58, 5, 60, 0, False)]  # fmt: skip
    estimator = {"team": "Alpha-AE", "status": "estimated", "reason": "", "ceiling": 13.0, "ceiling_low": 12.0,
                 "ceiling_high": 13.0, "quantile": 0.75, "months_used": 5, "constrained_months": 3,
                 "excluded_overhang_months": 0, "observed_upper_tail": 14.0, "ramped_source": "snapshot"}  # fmt: skip
    return {
        "rows": rows,
        "estimator": estimator,
        "carry_ramp": screen_data._carry_ramp(
            (0.0, 0.5), (0.0, 0.5), "the option default (priors.CARRY_RAMP_WEIGHTS)"
        ),
        "window": {
            "months": ["2025-03", "2025-07"],
            "known_at": "2025-07-31T23:59:59Z",
        },
        **over,
    }


def ramp_input(**over):
    people = [{"person_id": "P-1", "segment": "Alpha", "start_date": "2023-01-02", "months_observed": 24,
               "person_months_by_bin": [1.0, 2.0, 3.0, 6.0], "tenured_person_months": 12.0, "opportunities_sourced": 30},
              {"person_id": "P-2", "segment": "Beta", "start_date": "2024-06-03", "months_observed": 12,
               "person_months_by_bin": [0.5, 1.0, 1.5, 3.0], "tenured_person_months": 6.0, "opportunities_sourced": 9}]  # fmt: skip
    weights = [0.1, 0.3, 0.3, 0.6, 0.6, 0.6] + [0.9] * 6
    bins = [{"first_tenure_month": a, "last_tenure_month": z, "person_months": pm, "fitted_ratio": r, "fitted_range": [r - 0.1, r + 0.1],
             "raw_ratio_to_tenured": None, "plan_weights": [0.0] * (z - a + 1)}
            for (a, z), pm, r in zip([(1, 1), (2, 3), (4, 6), (7, 12)], [1.5, 3.0, 4.5, 9.0], [0.1, 0.3, 0.6, 0.9])]  # fmt: skip
    estimator = {"role": "AE", "source": "fitted", "reason": "", "person_months": [1.5, 3.0, 4.5, 9.0],
                 "tenured_person_months": 18.0, "weights": weights}  # fmt: skip
    curves = [
        {
            "curve": "sourcing ramp (AE)",
            "plan_weights": [0.0] * 2 + [1.0] * 10,
            "evidence_weights": weights,
            "source": "evidence estimate at T",
        }
    ]
    observed = [pm_row(p["person_id"], "2025-06", p["segment"], p["start_date"],
                       [m * screen_data.DAYS_PER_MONTH for m in p["person_months_by_bin"]],
                       p["tenured_person_months"] * screen_data.DAYS_PER_MONTH, p["opportunities_sourced"])
                for p in people]  # fmt: skip
    return {
        "person_months": observed,
        "people": people,
        "bins": bins,
        "estimator": estimator,
        "curves": curves,
        "window": {"known_at": "2025-07-31T23:59:59Z"},
        **over,
    }


def slip_input(**over):
    def row(kind, i, planned, start, slip, waiting):
        return {"kind": kind, "id": i, "role": "AE", "team": "Alpha-AE", "segment": "Alpha", "planned_start": planned,
                "start": start, "slip_days": slip, "waiting_days": waiting}  # fmt: skip

    rows = [
        row("hired", f"P-{k}", "2025-01-01", f"2025-01-{1 + d:02d}", d, None)
        for k, d in enumerate([0, 7, 14, 21, 28], 1)
    ]
    rows.append(row("open", "REQ-1", "2025-07-21", None, None, 10))
    rows.append(row("not_yet_due", "REQ-2", "2025-09-01", None, None, None))
    days, survival, follow = screen_data._km([0, 7, 14, 21, 28], [10])
    estimator = {
        "source": "AE",
        "n_completed": 5,
        "n_open": 1,
        "days": list(days),
        "survival": list(survival),
        "max_followup": follow,
    }
    return {
        "rows": rows,
        "estimator": estimator,
        "window": {"as_of": "2025-07-31"},
        **over,
    }


def nd2_doc(**inputs):
    b = small_bridge()
    curve = CurveChange(
        "sourcing ramp (AE)",
        (0.0,) * 12,
        tuple(ramp_input()["estimator"]["weights"]),
        "evidence estimate at T",
    )
    items = (
        nd_item("provisional_carrying_capacity_per_ae", ALPHA, "count", 7.0, 13.0, (ALPHA,)),
        nd_item("provisional_ramp_days", "role=AE", "days", 75.0, 3.5 * screen_data_month_days(), ("role=AE",), (curve,)),
        nd_item("provisional_hire_slip_days", "role=AE", "days", 0.0, 14.0, ("*",)),
    )  # fmt: skip
    supplied = {
        CAP_ID: capacity_input(),
        RAMP_ID: ramp_input(),
        SLIP_ID: slip_input(),
        **inputs,
    }
    ex = explore_input()
    ex["evidence"] = {**ex["evidence"], **supplied}
    return small_doc(
        GapBridge(**{**b.__dict__, "items": (*b.items, *items)}), explore=ex
    )


def screen_data_month_days():
    from engine.harness.planning.plan_assumptions import MONTH_DAYS

    return MONTH_DAYS


def test_capacity_evidence_is_team_months_with_the_estimators_rule_named():
    ev = nd(nd2_doc(), CAP_ID)
    assert ev["rows_kind"] == "team_month" and len(ev["rows"]) == 5
    raw = ev["raw"]
    assert raw["value"] == pytest.approx(13.0) and raw["constrained_months"] == 3
    assert (raw["median_month_end_load"], raw["median_load_after_admissions"]) == (
        12.0,
        13.0,
    )
    assert raw["historical_maximum"] == {"value": 14.0, "month": "2025-06"}
    assert "0.75 quantile" in ev["how_taken"] and ev["comparable"] is True
    assert ev["evidence_value"] == 13.0 and ev["plan_value"] == 7.0


def test_capacity_text_prints_the_highest_load_to_one_decimal():
    s = capacity_input()
    s["estimator"]["observed_upper_tail"] = 25.666666666666668
    text = json.dumps(nd(nd2_doc(**{CAP_ID: s}), CAP_ID))
    assert "25.666" not in text.replace('"observed_upper_tail": 25.666666666666668', "")
    assert "is 25.7" in text


def test_capacity_checks_rebuild_the_ceiling_from_the_rows():
    doc = nd2_doc()
    names = {f"evidence_constrained_rows_equal_estimator_months@{CAP_ID}", f"evidence_usable_rows_equal_estimator_months_used@{CAP_ID}",
             f"evidence_ceiling_rebuilt_from_rows_equals_estimator@{CAP_ID}", f"evidence_modeled_value_equals_estimator_ceiling@{CAP_ID}"}  # fmt: skip
    shared = {n for n in names if n.startswith("evidence_constrained_rows")}
    assert all(check(doc, n)["ok"] for n in names)
    assert all(
        check(doc, n)["kind"]
        == ("document_consistency" if n in shared else "independent")
        for n in names
    )
    bad = capacity_input()
    bad["rows"][1] = {**bad["rows"][1], "used_for_ceiling": False}
    broken = nd2_doc(**{CAP_ID: bad})
    assert not check(
        broken, f"evidence_constrained_rows_equal_estimator_months@{CAP_ID}"
    )["ok"]


def test_an_unidentified_ceiling_keeps_the_rows_and_says_why_there_is_no_value():
    s = capacity_input()
    s["estimator"] = {**s["estimator"], "status": "unidentified", "ceiling": None, "ceiling_low": None, "ceiling_high": None,
                      "constrained_months": 1, "reason": "1 admission-constrained months (3 needed)"}  # fmt: skip
    s["rows"] = [{**r, "used_for_ceiling": r["month"] == "2025-04"} for r in s["rows"]]
    doc = nd2_doc(**{CAP_ID: s})
    ev = nd(doc, CAP_ID)
    assert (
        ev["raw"]["value"] is None
        and "3 needed" in ev["raw"]["reason"]
        and len(ev["rows"]) == 5
    )
    assert ev["raw"]["historical_maximum"]["value"] == 14.0
    assert not [c for c in doc["checks"] if "ceiling_rebuilt" in c["name"]]


def test_ramp_evidence_lists_the_people_and_both_curves_and_the_bins_sum_to_the_estimators():
    doc = nd2_doc()
    ev = nd(doc, RAMP_ID)
    assert ev["rows_kind"] == "person_months" and [
        r["person_id"] for r in ev["people"]
    ] == [
        "P-1",
        "P-2",
    ]
    assert (
        ev["curves"][0]["curve"] == "sourcing ramp (AE)"
        and len(ev["curves"][0]["evidence_weights"]) == 12
    )
    assert ev["comparable"] is False and "midpoint" in ev["modeled_basis"]
    assert ev["evidence_value"] == pytest.approx(3.5 * screen_data_month_days())
    for n in (f"evidence_bin_person_months_equal_estimator@{RAMP_ID}", f"evidence_tenured_person_months_equal_estimator@{RAMP_ID}",
              f"evidence_modeled_days_reproduce_from_fitted_weights@{RAMP_ID}"):  # fmt: skip
        assert check(doc, n)["ok"] and check(doc, n)["kind"] == "independent"
    bad = ramp_input()
    bad["estimator"] = {**bad["estimator"], "tenured_person_months": 19.0}
    assert not check(
        nd2_doc(**{RAMP_ID: bad}),
        f"evidence_tenured_person_months_equal_estimator@{RAMP_ID}",
    )["ok"]


def test_hire_slip_evidence_lists_each_requisition_and_rebuilds_the_kaplan_meier_median():
    doc = nd2_doc()
    ev = nd(doc, SLIP_ID)
    assert (
        ev["rows_kind"] == "requisitions"
        and [r["kind"] for r in ev["rows"]].count("hired") == 5
    )
    raw = ev["raw"]
    assert (
        raw["completed"],
        raw["open"],
        raw["median_completed_days"],
        raw["km_median_days"],
    ) == (5, 1, 14, 14)
    assert ev["comparable"] is True and ev["plan_value"] == 0.0
    assert [r["kind"] for r in ev["rows"]][-1] == "not_yet_due"
    for n in (f"evidence_hired_rows_equal_estimator_completed@{SLIP_ID}", f"evidence_open_rows_equal_estimator_open@{SLIP_ID}",
              f"evidence_survival_rebuilt_from_rows_equals_estimator@{SLIP_ID}", f"evidence_km_median_equals_modeled_value@{SLIP_ID}"):  # fmt: skip
        want = "document_consistency" if "survival_rebuilt" in n else "independent"
        assert check(doc, n)["ok"] and check(doc, n)["kind"] == want
    bad = slip_input()
    bad["rows"][0] = {**bad["rows"][0], "slip_days": 3}
    assert not check(
        nd2_doc(**{SLIP_ID: bad}),
        f"evidence_survival_rebuilt_from_rows_equals_estimator@{SLIP_ID}",
    )["ok"]


def test_seed_one_enterprise_capacity_is_rebuilt_from_its_constrained_months_and_smb_has_none(
    seed_one_document,
):
    items = seed_one_document["evidence_by_item"]
    ent = items["provisional_carrying_capacity_per_ae|segment=Enterprise"]
    assert (
        ent["rows_kind"] == "team_month"
        and ent["raw"]["value"] == pytest.approx(ent["evidence_value"]) == 15.5
    )
    assert (
        ent["raw"]["constrained_months"] == 3
        and ent["raw"]["historical_maximum"]["value"] >= 15.5
    )
    smb = items["provisional_carrying_capacity_per_ae|segment=SMB"]
    assert (
        smb["evidence_value"] is None
        and smb["raw"]["value"] is None
        and "3 needed" in smb["raw"]["reason"]
    )
    assert smb["raw"]["historical_maximum"]["value"] == pytest.approx(
        smb["estimator"]["observed_upper_tail"], abs=1.0
    )


def test_seed_one_ramp_and_hire_slip_rows_reproduce_the_estimators_own_summaries(
    seed_one_document,
):
    items = seed_one_document["evidence_by_item"]
    ramp = items["provisional_ramp_days|role=AE"]
    assert (
        ramp["rows_kind"] == "person_months"
        and len(ramp["people"]) == 21
        and len(ramp["rows"]) > 21
        and len(ramp["curves"]) == 2
    )
    assert ramp["plan_value"] == 75.0 and ramp["evidence_value"] == pytest.approx(
        106.53125
    )
    slip = items["provisional_hire_slip_days|role=AE"]
    assert (
        slip["rows_kind"] == "requisitions"
        and slip["plan_value"] == 0.0
        and slip["evidence_value"] == 21.0
    )
    assert (
        slip["raw"]["completed"],
        slip["raw"]["open"],
        slip["raw"]["km_median_days"],
    ) == (12, 0, 21)
    assert [r["kind"] for r in slip["rows"]].count("not_yet_due") == 2
    ran = {
        c["name"]: c for c in seed_one_document["checks"] if c["kind"] == "independent"
    }
    for prefix in (
        "evidence_ceiling_rebuilt_from_rows_equals_estimator@",
        "evidence_bin_person_months_equal_estimator@",
    ):
        assert any(n.startswith(prefix) and ran[n]["ok"] for n in ran), prefix
    every = {c["name"]: c for c in seed_one_document["checks"]}
    assert any(
        n.startswith("evidence_survival_rebuilt_from_rows_equals_estimator@")
        and c["status"] == "ok"
        for n, c in every.items()
    )


# ---- review round: skipped checks, planned heads for BDRs, hand-built Kaplan-Meier ----------------


def future_bdr_heads(whole=False, **over):
    gone = screen_data.unavailable("the forecast projects heads for AE teams only")
    rows = [hrow("2025-06", 3.0, True, 3 if whole else 2, {"Alpha": 2, "Beta": 1}, "roster", None),
            hrow("2025-07", 4.0, True, 4 if whole else 3, {"Alpha": 3, "Beta": 1}, "roster", None),
            hrow("2025-08", 5.0, True, gone, gone, "projection")]  # fmt: skip
    return {"rows": rows, "window": {"as_of": "2025-07-31"}, **over}


def bdr_heads_doc(plan_lane, **over):
    b = small_bridge()
    one = nd_item(
        "provisional_planned_heads",
        plan_lane,
        "count",
        5.0,
        None,
        ("*",),
        note="by month",
    )
    ex = explore_input()
    ex["evidence"] = {
        **ex["evidence"],
        f"provisional_planned_heads|{plan_lane}": future_bdr_heads(
            whole=plan_lane == "role=BDR", **over
        ),
    }
    return small_doc(GapBridge(**{**b.__dict__, "items": (*b.items, one)}), explore=ex)


def test_a_check_with_nothing_to_compare_is_skipped_with_its_reason_not_passed():
    empty = screen_data._check(
        "none", 0, 0, compared=0, reason="no month has both heads"
    )
    assert (empty["status"], empty["ok"], empty["reason"]) == (
        "skipped",
        None,
        "no month has both heads",
    )
    held, broke = (
        screen_data._check("a", 1, 1, compared=3),
        screen_data._check("b", 1, 2),
    )
    assert (held["status"], held["ok"]) == ("ok", True) and (
        broke["status"],
        broke["ok"],
    ) == ("failed", False)


def test_the_document_counts_ok_skipped_and_failed_checks_apart_and_only_failed_ones_block():
    doc = bdr_heads_doc("role=BDR;segment=Alpha")
    counts = Counter(c["status"] for c in doc["checks"])
    assert doc["check_summary"] == {
        "ok": counts["ok"],
        "skipped": counts["skipped"],
        "failed": counts["failed"],
    }
    assert counts["skipped"] >= 1 and counts["failed"] == 0
    assert screen_data.blocking(doc["checks"]) == []
    assert screen_data.blocking([screen_data._check("x", 1, 2)])[0]["name"] == "x"


@pytest.mark.parametrize(
    "plan_lane", ["role=BDR;segment=Alpha", "role=BDR", "role=BDR;segment=Gamma"]
)
def test_bdr_planned_heads_with_unavailable_future_cells_report_skips_instead_of_crashing(
    plan_lane,
):
    doc = bdr_heads_doc(plan_lane)
    i = f"provisional_planned_heads|{plan_lane}"
    ran = [c for c in doc["checks"] if c["name"].endswith(f"@{i}")]
    assert ran and all(c["status"] != "failed" for c in ran)
    by = check(doc, f"evidence_heads_by_segment_equal_employed@{i}")
    if plan_lane.endswith("Gamma"):
        assert by["status"] == "skipped" and "Gamma" in by["reason"]
    else:
        assert by["status"] == "ok"
    roster = check(doc, f"evidence_roster_heads_equal_snapshot_heads@{i}")
    assert roster["status"] == "skipped" and "snapshot" in roster["reason"]


def test_a_planned_head_that_is_unavailable_skips_the_plan_value_check():
    i = HEADS_ID
    rows = heads_input()["rows"]
    rows[-1] = {
        **rows[-1],
        "planned_heads": screen_data.unavailable("no plan line yet"),
    }
    doc = nd_doc(**{HEADS_ID: heads_input(rows=rows)})
    assert (
        check(doc, f"evidence_last_planned_head_equals_plan_value@{i}")["status"]
        == "skipped"
    )


def test_the_constrained_mask_and_survival_checks_share_the_estimators_algorithm_so_they_are_consistency_checks():
    doc = nd2_doc()
    for n in (f"evidence_constrained_rows_equal_estimator_months@{CAP_ID}",
              f"evidence_survival_rebuilt_from_rows_equals_estimator@{SLIP_ID}"):  # fmt: skip
        assert (
            check(doc, n)["kind"] == "document_consistency"
            and check(doc, n)["basis"] is None
        )


def hand_slip_input(**over):
    """Five hires, two open: hand-computed Kaplan-Meier (see the comment in the test)."""

    def row(kind, i, slip, waiting):
        return {"kind": kind, "id": i, "role": "AE", "team": "Alpha-AE", "segment": "Alpha", "planned_start": "2025-01-01",
                "start": None, "slip_days": slip, "waiting_days": waiting}  # fmt: skip

    rows = [row("hired", "P-1", 5, None), row("hired", "P-2", 5, None), row("hired", "P-3", 10, None),
            row("hired", "P-4", 20, None), row("open", "R-1", None, 8), row("open", "R-2", None, 15)]  # fmt: skip
    estimator = {"source": "AE", "n_completed": 4, "n_open": 2, "days": [5, 10, 20], "survival": [2 / 3, 4 / 9, 0.0],
                 "max_followup": 20}  # fmt: skip
    return {
        "rows": rows,
        "estimator": estimator,
        "window": {"as_of": "2025-07-31"},
        **over,
    }


def test_the_hire_slip_curve_matches_a_kaplan_meier_computed_by_hand():
    # day 5: 6 at risk, 2 hired -> 4/6; day 10: 3 at risk (10, 20, open 15), 1 hired -> 4/6 * 2/3 = 4/9; day 20: 1 at risk, 1 hired -> 0
    days, survival, follow = screen_data._km([5, 5, 10, 20], [8, 15])
    assert (days, follow) == ((5, 10, 20), 20)
    assert survival == pytest.approx((2 / 3, 4 / 9, 0.0))
    b = small_bridge()
    one = nd_item("provisional_hire_slip_days", "role=AE", "days", 0.0, 10.0, ("*",))
    ex = explore_input()
    ex["evidence"] = {**ex["evidence"], SLIP_ID: hand_slip_input()}
    doc = small_doc(GapBridge(**{**b.__dict__, "items": (*b.items, one)}), explore=ex)
    ev = nd(doc, SLIP_ID)
    assert ev["raw"]["km_median_days"] == 10 and ev["raw"]["km"][
        "survival"
    ] == pytest.approx([2 / 3, 4 / 9, 0.0])
    assert (
        check(doc, f"evidence_survival_rebuilt_from_rows_equals_estimator@{SLIP_ID}")[
            "status"
        ]
        == "ok"
    )


def test_an_unidentified_hire_slip_median_shows_no_value_with_its_reason_and_is_not_comparable():
    s = hand_slip_input()
    s["rows"] = [r for r in s["rows"] if r["kind"] == "hired"][:1] * 5 + [
        {**s["rows"][-1], "waiting_days": 100, "id": f"R-{k}"} for k in range(6)]  # fmt: skip
    s["rows"] = [
        {**r, "slip_days": 10} if r["kind"] == "hired" else r for r in s["rows"]
    ]
    s["estimator"] = {
        "source": "AE",
        "n_completed": 5,
        "n_open": 6,
        "days": [10],
        "survival": [6 / 11],
        "max_followup": 100,
    }
    b = small_bridge()
    note = "the evidence's start-delay median is not identified: survival stays above one half through the 100-day follow-up"
    one = nd_item(
        "provisional_hire_slip_days", "role=AE", "days", 0.0, None, ("*",), note=note
    )
    ex = explore_input()
    ex["evidence"] = {**ex["evidence"], SLIP_ID: s}
    ev = nd(
        small_doc(GapBridge(**{**b.__dict__, "items": (*b.items, one)}), explore=ex),
        SLIP_ID,
    )
    assert ev["evidence_value"] is None and "not identified" in ev["evidence_note"]
    assert ev["raw"]["km_median_days"] is None and ev["comparable"] is False
    assert "not identified" in ev["comparable_reason"]


# ---- review round: raw availability against estimate availability, pooling inputs ----------------


def masked_opportunities(rows, lane):
    gone = screen_data.unavailable("opportunities_created is masked in the month")
    return [
        {**r, "opportunities_created": gone} if r["source_lane"] == lane else r
        for r in rows
    ]


def test_a_masked_opportunity_count_leaves_the_estimator_lane_in_and_marks_the_raw_figure_incomplete():
    s = mql_input()
    s["lanes"][1] = {**s["lanes"][1], "opportunities_available": False}
    s["rows"] = masked_opportunities(s["rows"], MQL_LANES[1])
    doc = nd_doc(**{MQL_ID: s})
    ev = nd(doc, MQL_ID)
    raw = ev["raw"]
    assert (raw["numerator"], raw["denominator"]) == (7, 30) and raw[
        "complete"
    ] is False
    assert raw["lanes_included"] == [MQL_LANES[0]]
    assert [x["lane"] for x in raw["lanes_excluded"]] == [
        MQL_LANES[1]
    ] and "opportunities_created" in raw["lanes_excluded"][0]["reason"]
    for part in ("offers_per_mql", "offers_per_admission"):
        assert (
            raw[part]["complete"] is True
            and raw[part]["lanes_included"] == list(MQL_LANES)
            and raw[part]["lanes_excluded"] == []
        )
    est = ev["estimator"]
    assert est["by_model_lane"][1]["modeled_value"] == 0.15 and est["by_model_lane"][1][
        "exposure_weight"
    ] == pytest.approx(40 / 70)
    assert est["weights_renormalized"] is False and est["lanes_without_weight"] == []
    assert all(check(doc, f"evidence_{n}@{MQL_ID}")["status"] == "ok" for n in
               ("rows_equal_estimator_offers", "rows_equal_estimator_mqls", "lane_weights_reproduce_modeled_value", "by_source_lane_sums_to_raw"))  # fmt: skip
    assert {r["source_lane"]: r["opportunities"] for r in ev["by_source_lane"]}[
        MQL_LANES[0]
    ] == 7


def test_a_lane_without_an_estimate_is_listed_with_its_reason_and_the_weights_say_they_were_renormalized():
    s = mql_input()
    s["lanes"][1] = {"lane": MQL_LANES[1], "unavailable": "mqls masked in the window"}
    s["rows"] = [r for r in s["rows"] if r["source_lane"] == MQL_LANES[0]]
    ev = nd(nd_doc(**{MQL_ID: s}), MQL_ID)
    raw = ev["raw"]
    assert raw["complete"] is False and raw["lanes_excluded"] == [
        {"lane": MQL_LANES[1], "reason": "mqls masked in the window"}
    ]
    assert raw["offers_per_mql"]["lanes_excluded"] == raw["lanes_excluded"]
    assert ev["estimator"]["weights_renormalized"] is True and ev["estimator"][
        "lanes_without_weight"
    ] == [MQL_LANES[1]]
    assert "renormalized" in ev["estimator"]["weights_note"]


def test_every_mql_lane_present_is_a_complete_raw_figure():
    raw = nd(nd_doc(), MQL_ID)["raw"]
    assert (
        raw["complete"] is True
        and raw["lanes_included"] == list(MQL_LANES)
        and raw["lanes_excluded"] == []
    )


def team_support(floored, group="its team"):
    return {"group": group, "ratio": 1.0 if floored else 5.0, "raw_ratio": 0.8 if floored else 5.0, "floored_at_one": floored,
            "lanes": [{"lane": MQL_LANES[0], "offers": 8, "admissions": 10}, {"lane": "segment=Alpha;source=Paid", "offers": 0, "admissions": 0}]}  # fmt: skip


def test_the_offer_ratio_fallback_and_floor_are_stated_per_lane_with_the_rows_they_used():
    s = mql_input()
    s["lanes"][0] = {**s["lanes"][0], "offer_ratio_support": team_support(True)}
    s["lanes"][1] = {
        **s["lanes"][1],
        "offer_ratio_support": team_support(False, "the lane"),
    }
    ev = nd(nd_doc(**{MQL_ID: s}), MQL_ID)
    first, second = ev["offer_ratio_support"]
    assert (
        first["lane"] == MQL_LANES[0]
        and first["group"] == "its team"
        and first["floored_at_one"] is True
        and len(first["lanes"]) == 2
    )
    assert second["group"] == "the lane" and second["floored_at_one"] is False
    text = ev["modeled_basis"]
    assert f"{MQL_LANES[0]}: the team fallback applied, floored at 1" in text
    assert f"{MQL_LANES[1]}: its own ratio, not floored" in text


def test_pooling_support_names_the_other_lanes_the_pooled_fit_also_consumed():
    pool = {"method": "gamma-Poisson over MQL-driven lanes", "lanes": [{"lane": MQL_LANES[0], "parent": ALPHA, "offers": 30, "mqls": 30, "weight_on_parent": 0.2, "implied_parent_rate": 0.9}],
            "other_lanes": [{"lane": "segment=Alpha;source=Paid", "parent": ALPHA, "offers": 9, "mqls": 12}],
            "other_lanes_total": {"offers": 9, "mqls": 12}}  # fmt: skip
    ev = nd(nd_doc(**{MQL_ID: mql_input(pooling_support=pool)}), MQL_ID)
    assert ev["pooling_support"] == pool


def test_sourcing_pooling_support_is_passed_through_beside_the_segments_own_rows():
    pool = {"parent": "*", "weight_on_parent": 0.4, "implied_parent_rate": 3.0,
            "other_segments": [{"segment": "Beta", "opportunities_sourced_by_tenured": 40, "tenured_person_months": 10.0}]}  # fmt: skip
    ev = nd(nd_doc(**{BDR_ID: sourcing_input(pooling_support=pool)}), BDR_ID)
    assert ev["pooling_support"] == pool and ev["rows_kind"] == "person_month"


# ---- review round: carrying ramps, the estimator's own stock mask, ramp observations -------------

STEP_RAMP = (0.0,) * 2 + (1.0,) * 10


def test_identical_carrying_ramps_are_comparable_and_a_stated_step_ramp_is_not():
    default = screen_data._carry_ramp(None, (0.0, 0.5), "the option default")
    assert (
        default["identical"] is True
        and default["plan"] == [0.0, 0.5]
        and "default" in default["plan_source"]
    )
    padded = screen_data._carry_ramp(
        (0.0, 0.5, 1.0, 1.0), (0.0, 0.5), "the option default"
    )
    assert padded["identical"] is True
    step = screen_data._carry_ramp(STEP_RAMP, (0.0, 0.5), "the option default")
    assert (
        step["identical"] is False
        and step["plan"] == list(STEP_RAMP)
        and step["modeled"] == [0.0, 0.5]
    )
    assert RampCurve(tuple(step["plan"])).weight(2) != RampCurve(
        tuple(step["modeled"])
    ).weight(2)
    snapshot = screen_data._carry_ramp(
        None, None, "the snapshot's own ramped_heads count"
    )
    assert (
        snapshot["identical"] is False
        and snapshot["modeled"] is None
        and "snapshot" in snapshot["modeled_source"]
    )


def test_capacity_is_not_comparable_when_the_plans_ramp_differs_from_the_one_the_model_counts_heads_by():
    ramp = screen_data._carry_ramp(
        STEP_RAMP, (0.0, 0.5), "the option default (priors.CARRY_RAMP_WEIGHTS)"
    )
    ev = nd(nd2_doc(**{CAP_ID: capacity_input(carry_ramp=ramp)}), CAP_ID)
    assert ev["comparable"] is False and ev["carry_ramp"] == ramp
    assert "ramp" in ev["comparable_reason"] and "step" in ev["comparable_reason"]
    assert "ramped AE" in ev["plan_basis"] and "carry ramp" in ev["modeled_basis"]
    assert nd(nd2_doc(), CAP_ID)["comparable"] is True


def capacity_world(queue_masked=(), exits=None):
    heads = [2] * 4 + [1] * 10
    snap, labels = flow_world(heads, [16] * 4 + [14] * 10, [16] * 4 + [14] * 10, [3] * 4 + [0] * 2 + [3] * 8,
                              queue=[2] * 13 + [0], capacity_exits=exits if exits is not None else [1] * 14)  # fmt: skip
    if queue_masked:
        missing = np.zeros((1, 14), dtype=bool)
        missing[0, list(queue_masked)] = True
        snap = dataclasses.replace(
            snap,
            queue_end=Measure(
                ("lane", "month"), np.where(missing, 0, snap.queue_end.values), missing
            ),
        )
    return snap, labels


def capacity_rows_of(snap, labels):
    opts = CeilingOptions()
    ramped, heads = np.array([2.0] * 4 + [1.0] * 10), np.array([2.0] * 4 + [1.0] * 10)
    return screen_data._capacity_rows(
        snap, 0, ramped, heads, set(), opts, date.fromisoformat(end_of(labels[-1]))
    )


def test_capacity_rows_take_the_stock_mask_from_the_estimator_and_mask_the_queue_cell_apart():
    snap, labels = capacity_world(queue_masked=(5,))
    rows, selection = capacity_rows_of(snap, labels)
    row = rows[5]
    assert (
        row["usable"] is True
        and row["open_end"] == 14
        and isinstance(row["load_end"], float)
    )
    assert row["queue_end"]["status"] == "unavailable" and rows[4]["queue_end"] == 2
    assert row["capacity_exits"] == 1
    assert selection["queue_known"] is False and selection["exits_known"] is True


def test_capacity_rows_show_the_demand_pressure_and_overhang_the_estimator_selects_months_by():
    snap, labels = capacity_world(queue_masked=(5,))
    rows, _ = capacity_rows_of(snap, labels)
    assert [r["departure_overhang"] for r in rows] == [False] * 4 + [True] * 3 + [
        False
    ] * 7
    chosen = [
        r
        for r in rows
        if r["usable"]
        and r["demand_pressed"] is True
        and r["admitted"]
        and not r["departure_overhang"]
    ]
    payload = estimate_ceilings(snap, end_of(labels[-1]), WORKLOAD_K)["AE-X"].payload
    assert len(chosen) == payload.constrained_months > 0


def test_a_capacity_exit_cell_that_is_masked_is_unavailable_and_a_world_without_either_signal_has_no_pressure():
    snap, labels = capacity_world()
    missing = np.zeros(snap.exits.values.shape, dtype=bool)
    missing[0, 3, 0] = True
    snap = dataclasses.replace(
        snap,
        exits=Measure(
            snap.exits.axes, np.where(missing, 0, snap.exits.values), missing
        ),
    )
    rows, selection = capacity_rows_of(snap, labels)
    assert (
        rows[3]["capacity_exits"]["status"] == "unavailable"
        and selection["exits_known"] is False
    )
    assert all(
        r["demand_pressed"] is True for r in rows[:13]
    )  # the queue alone presses
    both = np.ones((1, 14), dtype=bool)
    snap = dataclasses.replace(
        snap,
        queue_end=Measure(("lane", "month"), np.zeros((1, 14), dtype=np.int64), both),
    )
    rows, selection = capacity_rows_of(snap, labels)
    assert (
        selection["queue_known"] is False
        and rows[0]["demand_pressed"]["status"] == "unavailable"
    )


def test_the_ceiling_is_never_rebuilt_over_unavailable_load_cells():
    s = capacity_input()
    gone = screen_data.unavailable("no ramped head, or the stock is masked")
    s["rows"][0] = {**s["rows"][0], "load_end": gone, "load_after_admissions": gone}
    ev = nd(nd2_doc(**{CAP_ID: s}), CAP_ID)
    assert ev["raw"]["value"] is None and "no load figure" in ev["raw"]["reason"]


def pm_row(person, month, segment, started, bin_days, tenured, sourced):
    return {"person_id": person, "month": month, "segment": segment, "assignment_start": started,
            "tenure_bin_days": bin_days, "tenured_days": tenured, "opportunities_sourced": sourced}  # fmt: skip


def ramp_person_months():
    return [pm_row("P-1", "2025-05", "Alpha", "2023-01-02", [0.0, 0.0, 0.0, 0.0], 31.0, 4),
            pm_row("P-1", "2025-06", "Alpha", "2023-01-02", [0.0, 0.0, 0.0, 0.0], 30.0, 5),
            pm_row("P-2", "2025-05", "Beta", "2025-02-03", [0.0, 0.0, 28.0, 0.0], 0.0, 1),
            pm_row("P-2", "2025-06", "Beta", "2025-02-03", [0.0, 0.0, 0.0, 30.0], 0.0, 2)]  # fmt: skip


def test_ramp_evidence_leads_with_the_person_month_observations_the_fit_consumed():
    pm = ramp_person_months()
    ev = nd(nd2_doc(**{RAMP_ID: ramp_input(person_months=pm)}), RAMP_ID)
    assert ev["rows_kind"] == "person_months" and ev["rows"] == pm
    assert [p["person_id"] for p in ev["people"]] == ["P-1", "P-2"]
    pb = ev["raw"]["person_months_by_bin"]
    assert pb == pytest.approx(
        [0.0, 0.0, 28.0 / screen_data.DAYS_PER_MONTH, 30.0 / screen_data.DAYS_PER_MONTH]
    )
    assert ev["raw"]["tenured_person_months"] == pytest.approx(
        61.0 / screen_data.DAYS_PER_MONTH
    )


def test_ramp_checks_reconcile_the_person_month_rows_and_the_per_person_view_to_the_estimator():
    pm = ramp_person_months()
    est = {**ramp_input()["estimator"], "person_months": [0.0, 0.0, 28.0 / screen_data.DAYS_PER_MONTH, 30.0 / screen_data.DAYS_PER_MONTH],
           "tenured_person_months": 61.0 / screen_data.DAYS_PER_MONTH}  # fmt: skip
    people = [{**p, "person_months_by_bin": b, "tenured_person_months": t, "opportunities_sourced": n} for p, b, t, n in zip(
        ramp_input()["people"], [[0.0] * 4, [0.0, 0.0, 28.0 / screen_data.DAYS_PER_MONTH, 30.0 / screen_data.DAYS_PER_MONTH]],
        [61.0 / screen_data.DAYS_PER_MONTH, 0.0], [9, 3], strict=True)]  # fmt: skip
    doc = nd2_doc(
        **{RAMP_ID: ramp_input(person_months=pm, estimator=est, people=people)}
    )
    for n in (
        "bin_person_months_equal_estimator",
        "tenured_person_months_equal_estimator",
    ):
        c = check(doc, f"evidence_{n}@{RAMP_ID}")
        assert c["status"] == "ok" and c["kind"] == "independent"
    assert (
        check(doc, f"evidence_people_sum_to_person_month_rows@{RAMP_ID}")["kind"]
        == "document_consistency"
    )
    assert (
        check(doc, f"evidence_people_sum_to_person_month_rows@{RAMP_ID}")["status"]
        == "ok"
    )
    bad = [
        {**r, "tenure_bin_days": [0.0, 0.0, 29.0, 0.0]}
        if r["person_id"] == "P-2" and r["month"] == "2025-05"
        else r
        for r in pm
    ]
    broken = nd2_doc(
        **{RAMP_ID: ramp_input(person_months=bad, estimator=est, people=people)}
    )
    assert (
        check(broken, f"evidence_bin_person_months_equal_estimator@{RAMP_ID}")["status"]
        == "failed"
    )


def test_the_composition_allocates_cents_by_lane_and_month_so_its_parts_sum_to_the_bridges_cents():
    """Ten lanes of $0.004 a month for six months: each lane-month is 0 cents, so the whole is 0 cents; rounding
    the segment-month aggregate (0.04 dollars = 4 cents a month) would book 24 cents the bridge never counted."""
    from engine.harness.planning.tieout import _cell_cents

    lanes = tuple(f"{ALPHA};source=S{i}" for i in range(10))
    months = tuple(f"2025-{m:02d}" for m in range(8, 14 - 1))[:5] + ("2026-01",)
    cell = lambda v: np.full((10, 6), v)
    fc = SimpleNamespace(
        lanes=lanes, months=months, actual_months=(), unavailable={},
        actual_bookings_cents=np.zeros((10, 0), dtype=np.int64),
        bookings_open=cell(0.004), bookings_new=cell(0.0),
        bookings_reopen_of_open=cell(0.0), bookings_reopen_of_lost=cell(0.0),
        bookings=cell(0.004),
    )  # fmt: skip
    got = screen_data._composition(small_bridge(), fc)[ALPHA.split("=")[1]]
    rows = list(range(10))
    bridge_cents = sum(_cell_cents(fc, rows, m) for m in months)
    assert bridge_cents == 0
    assert got["open_cents"] + got["new_cents"] == bridge_cents
    assert got["current_spell_cents"] + got["after_reopen_cents"] == got["open_cents"]
    assert (
        got["not_yet_created_cents"] + got["lost_reopening_cents"] == got["new_cents"]
    )


def test_the_composition_parts_sum_exactly_when_the_cells_carry_real_cents():
    from engine.harness.planning.tieout import _cell_cents

    rng = np.random.default_rng(6)
    lanes = tuple(f"{ALPHA};source=S{i}" for i in range(7))
    months = tuple(f"2025-{m:02d}" for m in range(8, 13)) + ("2026-01",)
    open_ = rng.random((7, 6)) * 50
    reopen_open = open_ * rng.random((7, 6)) * 0.3
    new = rng.random((7, 6)) * 80
    reopen_lost = new * rng.random((7, 6)) * 0.2
    fc = SimpleNamespace(
        lanes=lanes, months=months, actual_months=(), unavailable={},
        actual_bookings_cents=np.zeros((7, 0), dtype=np.int64),
        bookings_open=open_, bookings_new=new, bookings_reopen_of_open=reopen_open,
        bookings_reopen_of_lost=reopen_lost, bookings=open_ + new,
    )  # fmt: skip
    got = screen_data._composition(small_bridge(), fc)["Alpha"]
    assert got["open_cents"] + got["new_cents"] == sum(
        _cell_cents(fc, list(range(7)), m) for m in months
    )
    assert got["after_reopen_cents"] == sum(
        round(float(reopen_open[i, p]) * 100) for i in range(7) for p in range(6)
    )
    assert got["current_spell_cents"] + got["after_reopen_cents"] == got["open_cents"]


def test_the_unavailable_index_is_the_same_whether_or_not_the_document_already_carries_one():
    doc = {
        "a": screen_data.unavailable("no run"),
        "b": {"c": [screen_data.unavailable("none")]},
    }
    first = screen_data.list_unavailable(doc)
    assert [u["path"] for u in first] == ["a", "b.c.0"]
    doc["unavailable"] = first
    assert screen_data.list_unavailable(doc) == first


# ---- the facts behind a region or owner split: additive actuals and the open balance, with their checks ------------------


@pytest.fixture(scope="session")
def seed_one_light_document():
    """Seed one without the sensitivity runs (which the facts do not depend on): about two minutes quicker."""
    root = generated_dir(CompanyParams.for_variant("demand_limited"), 1)
    return screen_data.build(root, "demand_limited", 1, sensitivity=False)


def _facts_checks(doc):
    return {
        c["name"]: c
        for c in screen_data.run_checks(doc)
        if c["name"].startswith("funnel_facts_")
    }


def _broken(doc, change):
    broken = copy.deepcopy(doc)
    change(broken)
    return _facts_checks(broken)


def test_seed_one_carries_the_facts_their_owners_and_the_clocks(
    seed_one_light_document,
):
    funnel = seed_one_light_document["funnel"]
    facts = funnel["facts"]
    assert seed_one_light_document["schema_version"] == 12
    assert facts["actual"]["columns"][:5] == [
        "segment",
        "source",
        "region",
        "owner",
        "month",
    ]
    assert facts["open"]["as_of"] == seed_one_light_document["meta"]["as_of"]
    assert {r[2] for r in facts["actual"]["rows"]} == {"North America", "EMEA"}
    assert set(funnel["people"]) >= {r[3] for r in facts["actual"]["rows"]} | {
        r[3] for r in facts["open"]["rows"]
    } | {r[2] for r in facts["by_sourcing_rep"]["rows"]}
    eli = funnel["people"]["005SY0000000025"]  # a departed rep stays
    assert (eli["name"], eli["role"], eli["end"]) == (
        "Eli Samplewood",
        "AE",
        "2025-06-17",
    )
    assert {p["team"] for p in funnel["people"].values() if p["role"] == "AE"} <= {
        "AE-Enterprise",
        "AE-MidMarket",
        "AE-SMB",
    }
    assert set(funnel["campaigns"]) >= {r[2] for r in facts["by_campaign"]["rows"]} | {
        "None"
    }
    assert all(
        {"region", "owner", "sourcing_rep", "campaign"} <= r.keys()
        for r in funnel["records"]["opportunities"]
    )
    deals = seed_one_light_document["deals"]
    assert all(
        {"region", "owner", "sourcing_rep", "campaign"} <= r.keys()
        for r in deals["closed_won"] + deals["open"]
    )
    assert set(facts["owner_clocks"]) == {
        "opportunities_created",
        "won_deals",
        "bookings_cents",
        "lost_deals",
        "open",
    }


def test_seed_one_facts_totals_are_the_figures_the_grid_states(seed_one_light_document):
    facts = seed_one_light_document["funnel"]["facts"]
    total = {
        c: sum(r[i] for r in facts["actual"]["rows"])
        for i, c in enumerate(facts["actual"]["columns"])
        if i > 4
    }
    row = {r["id"]: r for r in seed_one_light_document["funnel"]["rows"]}["total"][
        "cells"
    ]
    assert total["won_deals"] == row["won_deals"]["actual"] == 212
    assert total["bookings_cents"] == row["bookings"]["actual"] == 582_440_000
    attributed = sum(
        r[5] for r in facts["actual"]["rows"] if r[0] != "Unknown" or r[1] != "Unknown"
    )
    unattributed = sum(r[3] for r in facts["unattributed"]["rows"])
    assert attributed + unattributed == row["opportunities_created"]["actual"] == 804
    open_ = facts["open"]["rows"]
    assert (
        sum(r[4] for r in open_)
        == seed_one_light_document["grid"]["Total"]["open_deal_count"]
        == 151
    )
    assert (
        sum(r[5] for r in open_)
        == seed_one_light_document["grid"]["Total"]["open_amount_known_cents"]
    )


def test_seed_one_facts_checks_ran_passed_and_compared_something(
    seed_one_light_document,
):
    found = _facts_checks(seed_one_light_document)
    assert {
        "funnel_facts_equal_leaf_monthly_actuals:opportunities_created",
        "funnel_facts_equal_leaf_monthly_actuals:won_deals",
        "funnel_facts_equal_leaf_monthly_actuals:bookings",
        "funnel_facts_equal_leaf_actual_to_date:opportunities_created",
        "funnel_facts_equal_leaf_actual_to_date:won_deals",
        "funnel_facts_equal_leaf_actual_to_date:bookings",
        "funnel_facts_equal_total_actual:opportunities_created",
        "funnel_facts_equal_total_actual:won_deals",
        "funnel_facts_equal_total_actual:bookings",
        "funnel_facts_open_equals_grid:deals",
        "funnel_facts_open_equals_grid:amount",
        "funnel_facts_open_equals_grid:missing_amount",
        "funnel_facts_open_without_known_lane_equals_document",
        "funnel_facts_opportunity_records_agree",
        "funnel_facts_won_deal_rows_agree",
        "funnel_facts_open_deal_rows_agree",
        "funnel_facts_owner_ids_are_in_the_people_table",
    } <= set(found)
    assert (
        len(found) == 44
    )  # the three tables' nine lane checks each, the open balance, the records and rows, the ids, three on lost deals
    assert all(c["status"] == "ok" for c in found.values()), [
        c for c in found.values() if c["status"] != "ok"
    ]


def _move_a_won_fact(doc):
    row = next(
        r
        for r in doc["funnel"]["facts"]["actual"]["rows"]
        if r[6] and r[0] != "Unknown"
    )
    row[6] += 1


def _move_a_booking(doc):
    row = next(r for r in doc["funnel"]["facts"]["actual"]["rows"] if r[7])
    row[7] += 100


def _drop_an_admission(doc):
    row = next(r for r in doc["funnel"]["facts"]["actual"]["rows"] if r[5])
    row[5] -= 1


def test_a_fact_that_no_longer_adds_to_its_lane_or_the_total_fails_its_check(
    seed_one_light_document,
):
    won = _broken(seed_one_light_document, _move_a_won_fact)
    assert (
        won["funnel_facts_equal_leaf_monthly_actuals:won_deals"]["status"] == "failed"
    )
    assert won["funnel_facts_equal_leaf_actual_to_date:won_deals"]["status"] == "failed"
    assert won["funnel_facts_equal_total_actual:won_deals"]["status"] == "failed"
    assert (
        _broken(seed_one_light_document, _move_a_booking)[
            "funnel_facts_equal_leaf_monthly_actuals:bookings"
        ]["status"]
        == "failed"
    )
    assert _broken(seed_one_light_document, _drop_an_admission)["funnel_facts_equal_leaf_monthly_actuals:opportunities_created"]["status"] == "failed"  # fmt: skip


def test_an_open_balance_that_no_longer_adds_to_the_grid_fails_its_check(
    seed_one_light_document,
):
    def count(doc):
        doc["funnel"]["facts"]["open"]["rows"][0][4] += 1

    def amount(doc):
        doc["funnel"]["facts"]["open"]["rows"][0][5] += 1

    def lost_lane(doc):
        doc["open_deals_without_known_lane"] = (
            doc["open_deals_without_known_lane"] or 0
        ) + 1

    assert (
        _broken(seed_one_light_document, count)["funnel_facts_open_equals_grid:deals"][
            "status"
        ]
        == "failed"
    )
    assert (
        _broken(seed_one_light_document, amount)[
            "funnel_facts_open_equals_grid:amount"
        ]["status"]
        == "failed"
    )
    assert (
        _broken(seed_one_light_document, lost_lane)[
            "funnel_facts_open_without_known_lane_equals_document"
        ]["status"]
        == "failed"
    )


def test_a_record_whose_region_or_owner_disagrees_with_the_facts_fails(
    seed_one_light_document,
):
    def record_region(doc):
        r = doc["funnel"]["records"]["opportunities"][0]
        r["region"] = "EMEA" if r["region"] != "EMEA" else "North America"

    def won_owner(doc):
        doc["deals"]["closed_won"][0]["owner"] = "005SY0000000099"

    def open_region(doc):
        r = doc["deals"]["open"][0]
        r["region"] = "EMEA" if r["region"] != "EMEA" else "North America"

    assert (
        _broken(seed_one_light_document, record_region)[
            "funnel_facts_opportunity_records_agree"
        ]["status"]
        == "failed"
    )
    assert (
        _broken(seed_one_light_document, won_owner)["funnel_facts_won_deal_rows_agree"][
            "status"
        ]
        == "failed"
    )
    assert (
        _broken(seed_one_light_document, open_region)[
            "funnel_facts_open_deal_rows_agree"
        ]["status"]
        == "failed"
    )


def test_an_owner_missing_from_the_table_fails_the_check(seed_one_light_document):
    def drop(doc):
        owner = doc["funnel"]["facts"]["actual"]["rows"][0][3]
        del doc["funnel"]["people"][owner]

    assert (
        _broken(seed_one_light_document, drop)[
            "funnel_facts_owner_ids_are_in_the_people_table"
        ]["status"]
        == "failed"
    )


def test_a_sourcing_rep_or_campaign_fact_that_no_longer_adds_to_its_lane_fails(
    seed_one_light_document,
):
    def rep(doc):
        doc["funnel"]["facts"]["by_sourcing_rep"]["rows"][0][5] += 1

    def campaign(doc):
        next(r for r in doc["funnel"]["facts"]["by_campaign"]["rows"] if r[5])[5] += 1

    assert (
        _broken(seed_one_light_document, rep)[
            "funnel_facts_sourcing_rep_equal_leaf_monthly_actuals:won_deals"
        ]["status"]
        == "failed"
    )
    assert (
        _broken(seed_one_light_document, campaign)[
            "funnel_facts_campaign_equal_leaf_monthly_actuals:won_deals"
        ]["status"]
        == "failed"
    )


def test_a_record_or_deal_row_that_disagrees_on_sourcing_rep_or_campaign_fails(
    seed_one_light_document,
):
    def record(doc):
        doc["funnel"]["records"]["opportunities"][0]["campaign"] = "701SY9999999999"

    def deal(doc):
        doc["deals"]["closed_won"][0]["sourcing_rep"] = "005SY0000000099"

    assert (
        _broken(seed_one_light_document, record)[
            "funnel_facts_campaign_opportunity_records_agree"
        ]["status"]
        == "failed"
    )
    assert (
        _broken(seed_one_light_document, deal)[
            "funnel_facts_sourcing_rep_won_deal_rows_agree"
        ]["status"]
        == "failed"
    )
    assert (
        _broken(seed_one_light_document, record)[
            "funnel_facts_campaign_ids_are_in_the_campaigns_table"
        ]["status"]
        == "failed"
    )


def _lost_facts(actual, sourcing, campaign, lost_in_attribution):
    table = lambda rows: {"columns": ["segment", "source", "x", "month", "c", "w", "b", "lost_deals"], "rows": rows}  # fmt: skip
    return {
        "actual": {
            "columns": ["segment", "source", "region", "owner", "month", "c", "w", "b", "lost_deals"],
            "rows": actual,
        },
        "by_sourcing_rep": table(sourcing),
        "by_campaign": table(campaign),
        "attribution": {"lost_deals": {"facts": lost_in_attribution}},
    }  # fmt: skip


def test_lost_deals_in_each_table_are_checked_against_the_actual_facts_by_lane_and_month():
    actual = [
        ["A", "x", "R", "o1", "2025-03", 0, 0, 0, 2],
        ["A", "x", "R", "o2", "2025-03", 0, 0, 0, 1],
    ]
    same = [["A", "x", "rep", "2025-03", 0, 0, 0, 3]]
    checks = {
        c["name"]: c
        for c in screen_data._lost_deal_checks(_lost_facts(actual, same, same, 3))
    }
    assert set(checks) == {
        "funnel_facts_sourcing_rep_equal_actual_monthly:lost_deals",
        "funnel_facts_campaign_equal_actual_monthly:lost_deals",
        "funnel_facts_lost_deals_equal_attribution",
    }
    assert all(c["status"] == "ok" for c in checks.values())
    off = [["A", "x", "rep", "2025-03", 0, 0, 0, 2]]
    broken = {
        c["name"]: c
        for c in screen_data._lost_deal_checks(_lost_facts(actual, off, same, 4))
    }
    assert (
        broken["funnel_facts_sourcing_rep_equal_actual_monthly:lost_deals"]["status"]
        == "failed"
    )
    assert (
        broken["funnel_facts_campaign_equal_actual_monthly:lost_deals"]["status"]
        == "ok"
    )
    assert broken["funnel_facts_lost_deals_equal_attribution"]["status"] == "failed"
