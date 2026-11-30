"""The screen document: pure assembly and checks on hand-built inputs, and one real company."""

import copy
import dataclasses
import json
from collections import Counter
from datetime import date
from types import SimpleNamespace

import numpy as np
import pytest

from engine.harness.planning.bridge import (
    CurveChange,
    GapBridge,
    Item,
    LaneBridge,
    RunStatus,
    WhatIf,
)
from engine.harness.planning.plan_assumptions import Unused
from engine.harness.scripts import screen_data
from engine.harness.synth.params import CompanyParams
from engine.harness.tests.generated_support import generated_dir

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
    assert doc["schema_version"] == 2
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
    assert "first spell" in ev["row_basis"]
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
    assert all(c["ok"] for c in doc["checks"]), [
        c for c in doc["checks"] if not c["ok"]
    ]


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
    assert all(c["ok"] for c in doc["checks"]), [
        c for c in doc["checks"] if not c["ok"]
    ]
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
    assert all(c["ok"] for c in doc["checks"])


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
        assert "deprecated" in comp["Total"]["definitions"][old]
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
        == 12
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
        == 2 + 12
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


def test_an_item_of_another_metric_has_no_evidence_id():
    b = small_bridge()
    other = item("mql_to_opportunity", "source=Paid", what_if(dollars(5), [(ALPHA, dollars(5))]),
                 what_if(dollars(5), [(ALPHA, dollars(5)), (BETA, 0)]))  # fmt: skip
    doc = small_doc(GapBridge(**{**b.__dict__, "items": (*b.items, other)}))
    entry = next(
        i
        for i in doc["bridge"]["Total"]["assumptions"]["items"]
        if i["metric"] == "mql_to_opportunity"
    )
    assert (
        entry["evidence_id"] is None
        and entry["scenario_id"] == "mql_to_opportunity|source=Paid"
    )
    assert "mql_to_opportunity|source=Paid" not in doc["evidence_by_item"]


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
    assert all(c["ok"] for c in doc["checks"]), [
        c for c in doc["checks"] if not c["ok"]
    ]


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
    monkeypatch.setattr(screen_data, "build", lambda root, variant, seed: doc)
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
    monkeypatch.setattr(screen_data, "build", lambda root, variant, seed: doc)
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
    assert json.loads(out.read_text())["schema_version"] == 2


@pytest.fixture(scope="module")
def seed_one_document():
    root = generated_dir(CompanyParams.for_variant("demand_limited"), 1)
    return screen_data.build(root, "demand_limited", 1)


def test_seed_one_demand_limited_reconciles_and_reproduces_the_known_figures(
    seed_one_document,
):
    doc = seed_one_document
    assert all(c["ok"] for c in doc["checks"]), [
        c for c in doc["checks"] if not c["ok"]
    ]
    grid = doc["grid"]
    whole = lambda cents: round(cents / 100)
    # Engine dollars are pinned from macOS and differ on Linux: about $14 on the $13.5M runs and
    # about $4.6K on the scenario run (0.04%; cause not yet traced). Plan lines are exact everywhere.
    near = lambda cents, dollars: abs(whole(cents) - dollars) <= dollars * 0.001
    assert whole(grid["Total"]["target_cents"]) == 13_574_366
    assert whole(grid["Enterprise"]["target_cents"]) == 5_475_554
    assert near(grid["Total"]["plan_implied_cents"], 13_495_499)
    assert near(grid["Total"]["forecast_cents"], 12_206_157)
    assert near(grid["Enterprise"]["plan_implied_cents"], 3_567_965)
    assert near(grid["Enterprise"]["forecast_cents"], 2_372_461)
    assert near(doc["scenario"]["forecast_cents"]["Total"], 12_698_326)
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
    near = lambda cents, dollars: abs(round(cents / 100) - dollars) <= dollars * 0.001
    assert (
        comp["closed_to_date_cents"] == 582_440_000
        and comp["part_month_actual_cents"] == 0
    )
    assert near(comp["from_open_deals_cents"], 2_839_439) and near(
        comp["from_future_pipeline_cents"], 3_542_318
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
        e for block in doc["bridge"].values() for a in block["assumptions"].values()
        if isinstance(a, list) for e in a
    ]  # fmt: skip
    assert entries
    for e in entries:
        traced = e["metric"] in screen_data.EVIDENCE_METRICS
        assert (e["evidence_id"] is not None) == traced
        assert e["evidence_id"] is None or e["evidence_id"] in doc["evidence_by_item"]
        assert e["scenario_id"] is None or e["scenario_id"] in doc["scenario_by_item"]
    by_metric = Counter(
        b["metric"] for b in doc["evidence_by_item"].values() if "metric" in b
    )
    assert by_metric == {"win_rate": 9, "sales_cycle_median": 9, "average_deal": 9}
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
        if "status" not in ev:
            assert f"evidence_cohort_equals_estimator_input_count@{i}" in ran
            assert f"evidence_lane_weights_reproduce_modeled_value@{i}" in ran


def test_cycle_evidence_names_each_basis_and_says_they_differ():
    ev = small_doc()["evidence_by_item"][CYCLE_ID]
    assert "closed-won" in ev["plan_basis"] and "prior fiscal year" in ev["plan_basis"]
    assert "supported win" in ev["modeled_basis"]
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
        "effective at the close" in ev["row_basis"]
        and "knowledge cutoff" in ev["row_basis"]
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
