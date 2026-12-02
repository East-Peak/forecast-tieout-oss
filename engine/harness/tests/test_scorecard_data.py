"""The scorecard combiner: the backtest's rows and the baselines' numbers, arithmetic only."""

import json

import pytest

from engine.harness.scripts import scorecard_data as sd

PLAN, MID = "2025-01-24", "2025-07-31"


def row(
    seed,
    label,
    outcome,
    point,
    mean=None,
    q10=None,
    q90=None,
    variant="v1",
    segments=None,
):
    return {
        "variant": variant, "seed": seed, "label": label,
        "as_of": PLAN if label == "plan" else MID,
        "outcome": outcome, "point": point, "mean": point if mean is None else mean,
        "q10": point * 0.9 if q10 is None else q10,
        "q90": point * 1.1 if q90 is None else q90,
        "segments": segments or {},
    }  # fmt: skip


def company(seed, outcome, base, variant="v1", labels=("plan", "mid")):
    return {
        "variant": variant,
        "seed": seed,
        "cells": [
            {
                "label": label,
                "as_of": PLAN if label == "plan" else MID,
                "outcome": outcome,
                "baselines": dict(base),
            }
            for label in labels
        ],
    }


META = {
    "draws": 20, "seeds": [1, 2], "dates": ["plan", "mid"], "variants": ["v1"],
    "bias_limit": 0.03, "coverage_band": [0.65, 0.95], "held_out": False,
}  # fmt: skip
BASE = {"target": 110.0, "run_rate": 90.0, "weighted_pipeline": 50.0}


def inputs():
    rows = [
        row(1, "plan", 100.0, 110.0, q10=95.0, q90=120.0),
        row(2, "plan", 200.0, 180.0, q10=150.0, q90=190.0),
        row(1, "mid", 100.0, 100.0, mean=101.0, q10=90.0, q90=110.0,
            segments={"SMB": {"point": 60.0, "mean": 61.0, "outcome": 50.0}}),
        row(2, "mid", 200.0, 220.0, mean=215.0, q10=205.0, q90=230.0,
            segments={"SMB": {"point": 90.0, "mean": 88.0, "outcome": 100.0}}),
    ]  # fmt: skip
    backtest = {"meta": META, "rows": rows}
    baselines = {
        "companies": [company(1, 100.0, BASE), company(2, 200.0, {"target": 200.0, "run_rate": 220.0, "weighted_pipeline": 100.0})]
    }  # fmt: skip
    return backtest, baselines


def cell(doc, label, variant="v1"):
    return next(
        c for c in doc["cells"] if c["label"] == label and c["variant"] == variant
    )


def test_point_lean_is_the_signed_error_over_the_mean_outcome():
    doc = sd.combine(*inputs())
    plan = cell(doc, "plan")
    assert plan["n"] == 2
    assert plan["point"]["lean"] == pytest.approx((10 - 20) / 300)


def test_typical_miss_is_the_mean_of_each_companys_absolute_share():
    plan = cell(sd.combine(*inputs()), "plan")
    assert plan["point"]["typical_miss"] == pytest.approx((0.10 + 0.10) / 2)
    mid = cell(sd.combine(*inputs()), "mid")
    assert mid["point"]["typical_miss"] == pytest.approx((0.0 + 0.10) / 2)


def test_range_counts_outcomes_inside_and_measures_the_mean_width():
    plan = cell(sd.combine(*inputs()), "plan")
    assert plan["range"]["inside"] == 1  # 100 in 95..120; 200 not in 150..190
    assert plan["range"]["n"] == 2
    assert plan["range"]["mean_width"] == pytest.approx((25 / 100 + 40 / 200) / 2)


def test_replicate_mean_lean_is_kept():
    mid = cell(sd.combine(*inputs()), "mid")
    assert mid["mean_lean"] == pytest.approx((1 + 15) / 300)


def test_each_baseline_gets_a_lean_and_a_typical_miss():
    plan = cell(sd.combine(*inputs()), "plan")
    target = plan["baselines"]["target"]
    assert target["lean"] == pytest.approx((10 + 0) / 300)
    assert target["typical_miss"] == pytest.approx((0.10 + 0.0) / 2)
    assert set(plan["baselines"]) == {"target", "run_rate", "weighted_pipeline"}


def test_companies_carry_their_errors_as_shares_of_the_outcome():
    plan = cell(sd.combine(*inputs()), "plan")
    first, second = plan["companies"]
    assert [first["seed"], second["seed"]] == [1, 2]
    assert first["outcome"] == 100.0 and first["point"] == 110.0
    assert first["error"] == pytest.approx(0.10)
    assert second["error"] == pytest.approx(-0.10)
    assert first["range_low"] == pytest.approx(-0.05)
    assert first["range_high"] == pytest.approx(0.20)
    assert second["baseline_errors"]["run_rate"] == pytest.approx(0.10)


def test_segments_report_lean_in_dollars_and_share():
    mid = cell(sd.combine(*inputs()), "mid")
    smb = mid["segments"]["SMB"]
    assert smb["lean_dollars"] == pytest.approx((10 - 10) / 2)
    assert smb["lean"] == pytest.approx(0.0)
    assert smb["outcome_mean"] == pytest.approx(75.0)
    assert cell(sd.combine(*inputs()), "plan")["segments"] == {}


def test_meta_is_carried_and_limits_are_added():
    doc = sd.combine(*inputs(), limits=["One.", "Two."])
    assert doc["meta"]["held_out"] is False
    assert doc["meta"]["seeds"] == [1, 2]
    assert doc["meta"]["limits"] == ["One.", "Two."]
    assert "limits" not in sd.combine(*inputs())["meta"]


def test_cells_follow_the_variant_and_date_order_of_the_run():
    doc = sd.combine(*inputs())
    assert [(c["variant"], c["label"]) for c in doc["cells"]] == [
        ("v1", "plan"),
        ("v1", "mid"),
    ]
    assert cell(doc, "plan")["as_of"] == PLAN


def test_nothing_is_rounded():
    backtest, baselines = inputs()
    backtest["rows"][0]["point"] = 110.123456789
    plan = cell(sd.combine(backtest, baselines), "plan")
    assert plan["companies"][0]["point"] == 110.123456789


def test_outcomes_that_disagree_by_more_than_a_dollar_are_refused():
    backtest, baselines = inputs()
    baselines["companies"][0]["cells"][0]["outcome"] = 102.0
    with pytest.raises(ValueError, match="outcome"):
        sd.combine(backtest, baselines)


def test_outcomes_within_a_dollar_are_accepted():
    backtest, baselines = inputs()
    baselines["companies"][0]["cells"][0]["outcome"] = 100.5
    sd.combine(backtest, baselines)


def test_a_company_missing_from_the_baselines_is_refused():
    backtest, baselines = inputs()
    baselines["companies"].pop()
    with pytest.raises(ValueError, match="cover"):
        sd.combine(backtest, baselines)


def test_a_company_missing_from_the_backtest_is_refused():
    backtest, baselines = inputs()
    baselines["companies"].append(company(3, 150.0, BASE))
    with pytest.raises(ValueError, match="cover"):
        sd.combine(backtest, baselines)


def test_a_date_missing_from_the_baselines_is_refused():
    backtest, baselines = inputs()
    baselines["companies"][1]["cells"].pop()
    with pytest.raises(ValueError, match="cover"):
        sd.combine(backtest, baselines)


def test_a_different_as_of_date_is_refused():
    backtest, baselines = inputs()
    baselines["companies"][0]["cells"][1]["as_of"] = "2025-08-31"
    with pytest.raises(ValueError, match="as-of"):
        sd.combine(backtest, baselines)


def test_a_duplicated_row_is_refused():
    backtest, baselines = inputs()
    backtest["rows"].append(dict(backtest["rows"][0]))
    with pytest.raises(ValueError, match="twice"):
        sd.combine(backtest, baselines)


def test_main_writes_the_document_and_reads_limits_one_per_line(tmp_path):
    backtest, baselines = inputs()
    paths = {k: tmp_path / f"{k}.json" for k in ("bt", "bl", "out")}
    paths["bt"].write_text(json.dumps(backtest))
    paths["bl"].write_text(json.dumps(baselines))
    limits = tmp_path / "limits.txt"
    limits.write_text("First limit.\n\nSecond limit.\n")
    code = sd.main(
        ["--backtest", str(paths["bt"]), "--baselines", str(paths["bl"]),
         "--out", str(paths["out"]), "--limits", str(limits)]
    )  # fmt: skip
    assert code == 0
    written = json.loads(paths["out"].read_text())
    assert written["meta"]["limits"] == ["First limit.", "Second limit."]
    assert len(written["cells"]) == 2


def test_main_refuses_with_a_clear_message_and_writes_nothing(tmp_path):
    backtest, baselines = inputs()
    baselines["companies"].pop()
    bt, bl, out = (tmp_path / n for n in ("bt.json", "bl.json", "out.json"))
    bt.write_text(json.dumps(backtest))
    bl.write_text(json.dumps(baselines))
    with pytest.raises(SystemExit) as stop:
        sd.main(["--backtest", str(bt), "--baselines", str(bl), "--out", str(out)])
    assert "cover" in str(stop.value)
    assert not out.exists()


def held_out_inputs():
    """The same invented companies, renumbered to the held-out seeds, as the final runs write them."""
    backtest, baselines = inputs()
    renumber = {1: 101, 2: 102}
    rows = [{**r, "seed": renumber[r["seed"]]} for r in backtest["rows"]]
    meta = {**META, "seeds": [101, 102], "held_out": True}
    companies = [{**c, "seed": renumber[c["seed"]]} for c in baselines["companies"]]
    return {"meta": meta, "rows": rows}, {"companies": companies}


def test_a_held_out_run_is_combined_and_says_so():
    doc = sd.combine(*held_out_inputs())
    assert doc["meta"]["held_out"] is True
    assert doc["meta"]["seeds"] == [101, 102]
    assert [c["seed"] for c in cell(doc, "plan")["companies"]] == [101, 102]


def test_baselines_from_other_seeds_than_the_backtest_are_refused():
    backtest, _ = held_out_inputs()
    _, development = inputs()
    with pytest.raises(ValueError, match="do not cover the same companies"):
        sd.combine(backtest, development)


def test_a_company_that_failed_in_the_baselines_run_is_named_not_a_crash():
    backtest, baselines = held_out_inputs()
    baselines["companies"][1] = {"variant": "v1", "seed": 102, "error": "Traceback"}
    with pytest.raises(ValueError, match="failed.*102"):
        sd.combine(backtest, baselines)
