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
             what_if(dollars(150), [(ALPHA, dollars(150))])),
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
    ALPHA: {
        "closed_cents": dollars(100),
        "open_count": 2,
        "open_amount_cents": dollars(40),
    },
    BETA: {
        "closed_cents": dollars(200),
        "open_count": 3,
        "open_amount_cents": dollars(60),
    },
}


def rows():
    def row(i, source, created, closed, outcome, amount):
        return {"id": i, "source_lane": source, "created": created, "closed": closed,
                "outcome": outcome, "amount": amount}  # fmt: skip

    return [
        row("o1", f"{ALPHA};source=ABM", "2025-02-10", "2025-05-01", "won", dollars(10)),
        row("o2", f"{ALPHA};source=ABM", "2025-03-01", "2025-06-01", "lost", dollars(20)),
        row("o3", f"{ALPHA};source=Paid", "2025-05-02", "2025-07-01", "lost", None),
        row("o4", f"{ALPHA};source=Paid", "2025-06-02", None, "open", dollars(5)),
    ]  # fmt: skip


def small_doc() -> dict:
    b = small_bridge()
    return screen_data.assemble(
        {"variant": "v", "seed": 1, "commit": None}, b, BOOK, rows(), {"created_after": "2024-07-31", "censor_date": "2025-07-20"}
    )  # fmt: skip


def check(doc, name):
    return next(c for c in doc["checks"] if c["name"] == name)


def test_fiscal_quarter_starts_in_february():
    assert screen_data.fiscal_quarter(date(2025, 2, 1)) == "FY2025 Q1"
    assert screen_data.fiscal_quarter(date(2025, 4, 30)) == "FY2025 Q1"
    assert screen_data.fiscal_quarter(date(2025, 5, 1)) == "FY2025 Q2"
    assert screen_data.fiscal_quarter(date(2026, 1, 31)) == "FY2025 Q4"
    assert screen_data.fiscal_quarter(date(2025, 1, 31)) == "FY2024 Q4"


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
    total = grid["Total"]
    assert total["target_cents"] == dollars(1500) and total["gap_cents"] == dollars(460)
    assert (total["open_deal_count"], total["open_amount_cents"]) == (5, dollars(100))
    assert all(
        isinstance(v, int) for k, v in total.items() if k.endswith(("_cents", "count"))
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
        and ev["evidence_value"] == 0.1
    )
    assert ev["counts"] == {"won": 1, "lost": 2, "open": 1}
    assert [r["id"] for r in ev["deals"]] == ["o3", "o2", "o1"]
    assert ev["deals"][0] == {"id": "o3", "source_lane": f"{ALPHA};source=Paid", "created": "2025-05-02",
                              "closed": "2025-07-01", "outcome": "lost", "amount_cents": None}  # fmt: skip
    quarters = {q["quarter"]: q for q in ev["by_fiscal_quarter_of_creation"]}
    assert quarters["FY2025 Q1"]["won"] == 1 and quarters["FY2025 Q1"]["lost"] == 1
    assert quarters["FY2025 Q2"]["lost"] == 1 and quarters["FY2025 Q2"]["open"] == 1
    lanes = {x["source_lane"]: x for x in ev["by_source_lane"]}
    assert lanes[f"{ALPHA};source=Paid"] == {
        "source_lane": f"{ALPHA};source=Paid",
        "won": 0,
        "lost": 1,
        "open": 1,
    }


def test_evidence_is_unavailable_when_the_largest_item_is_not_a_win_rate():
    b = small_bridge()
    swapped = tuple(
        item("average_deal", i.plan_lane, i.removal_dollars, i.add_back_dollars)
        if i.metric == "win_rate"
        else i
        for i in b.items
    )
    doc = screen_data.assemble({"variant": "v", "seed": 1, "commit": None},
                               GapBridge(**{**b.__dict__, "items": swapped}), BOOK, rows(), {})  # fmt: skip
    assert doc["evidence"]["status"] == "unavailable"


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
            "scenario_less_base_equals_add_back", "evidence_counts_equal_deal_rows"} <= set(names)  # fmt: skip


@pytest.mark.parametrize(
    ("edit", "failing"),
    [
        (
            lambda d: d["bridge"]["Alpha"]["parts"].update(plan_never_tied=1),
            "parts_sum_to_target_less_forecast:Alpha",
        ),
        (
            lambda d: d["grid"]["Total"].update(forecast_cents=1),
            "segments_sum_to_total:forecast",
        ),
        (
            lambda d: d["grid"]["Beta"].update(gap_cents=7),
            "grid_gap_equals_bridge_parts:Beta",
        ),
        (
            lambda d: d["scenario"]["forecast_cents"].update(Total=1),
            "scenario_less_base_equals_add_back",
        ),
        (lambda d: d["evidence"]["deals"].pop(), "evidence_counts_equal_deal_rows"),
    ],
)
def test_a_broken_document_fails_the_named_check_with_its_difference(edit, failing):
    doc = copy.deepcopy(small_doc())
    edit(doc)
    bad = screen_data.run_checks(doc)
    broken = next(c for c in bad if c["name"] == failing)
    assert broken["ok"] is False and broken["difference_cents"] != 0


def test_rounding_tolerance_applies_only_where_stated():
    doc = copy.deepcopy(small_doc())
    doc["grid"]["Total"]["open_amount_cents"] += 99
    ok = {c["name"]: c for c in screen_data.run_checks(doc)}[
        "segments_sum_to_total:open_amount"
    ]
    assert ok["ok"] is True and ok["tolerance_cents"] == 100
    doc["grid"]["Total"]["target_cents"] += 1
    assert {c["name"]: c for c in screen_data.run_checks(doc)}[
        "segments_sum_to_total:target"
    ]["ok"] is False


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
    assert whole(grid["Total"]["target_cents"]) == 13_574_366
    assert whole(grid["Total"]["plan_implied_cents"]) == 13_495_499
    assert whole(grid["Total"]["forecast_cents"]) == 12_206_157
    assert whole(grid["Enterprise"]["target_cents"]) == 5_475_554
    assert whole(grid["Enterprise"]["plan_implied_cents"]) == 3_567_965
    assert whole(grid["Enterprise"]["forecast_cents"]) == 2_372_461
    assert whole(doc["scenario"]["forecast_cents"]["Total"]) == 12_698_326
    assert doc["evidence"]["metric"] == "win_rate"
    assert doc["evidence"]["plan_lane"] == "segment=Enterprise;source.group=Marketing"
    assert doc["meta"]["synthetic"] is True
