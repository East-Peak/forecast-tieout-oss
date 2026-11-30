"""The screen document: pure assembly and checks on hand-built inputs, and one real company."""

import copy
import json
from datetime import date

import pytest

from engine.harness.planning.bridge import (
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
             what_if(dollars(-30), [(BETA, dollars(-30))])),
        item("sales_cycle_median", f"{BETA};source.group=M", what_if(None, reason="no run"),
             what_if(None, reason="no run")),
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
    {"lane": f"{ALPHA};source=ABM", "modeled_rate": 0.2, "exposure": 30.0, "count": 4.0,
     "parent": ALPHA, "weight_on_parent": 0.3, "wins": 1, "losses": 1, "censored": 0},
    {"lane": f"{ALPHA};source=Paid", "modeled_rate": 0.1, "exposure": 10.0, "count": 1.0,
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


def small_doc(b=None, evidence=None, sources=None) -> dict:
    return screen_data.assemble(
        meta(), b or small_bridge(), BOOK, evidence_input() if evidence is None else evidence,
        SOURCES if sources is None else sources,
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
    assert doc["schema_version"] == 1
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
        abm["modeled_rate"] == 0.2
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


def test_every_check_says_whether_it_is_independent_or_document_consistency():
    checks = small_doc()["checks"]
    assert {c["kind"] for c in checks} == {"independent", "document_consistency"}
    assert {c["name"] for c in checks if c["kind"] == "independent"} == INDEPENDENT
    assert all(c["basis"] for c in checks if c["kind"] == "independent")


def test_independent_checks_are_skipped_not_faked_when_a_source_is_absent():
    doc = small_doc(sources={})
    assert not INDEPENDENT & {c["name"] for c in doc["checks"]} - {
        "evidence_cohort_equals_estimator_input_count"
    }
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
    ],
)  # fmt: skip
def test_a_broken_document_fails_the_named_check_with_its_difference(edit, failing):
    doc = copy.deepcopy(small_doc())
    edit(doc)
    broken = next(c for c in screen_data.run_checks(doc) if c["name"] == failing)
    assert broken["ok"] is False and broken["difference_cents"] != 0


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
    assert json.loads(out.read_text())["schema_version"] == 1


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
