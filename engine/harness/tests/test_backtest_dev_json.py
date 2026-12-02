"""The backtest's JSON document: one row per company and date, built from scored rows."""

from datetime import date

import pytest

from engine.harness.scripts import backtest_dev as bt


def forecasted(seed=1, label="plan", as_of=date(2025, 1, 24), variant="demand_limited"):
    return bt.Forecasted(
        variant, seed, label, as_of, 1000.0, 1100.0, 900.0, 1050.0, 1300.0,
        0.0, 0.0, 0.0, {"SMB": 600.0, "Enterprise": 400.0}, (), {}, "run", 20, 1.0,
        by_segment_mean={"SMB": 650.0, "Enterprise": 450.0},
    )  # fmt: skip


def scored(**kw):
    return bt.Row(
        forecasted(**kw), 1200.0, 0.0, 0.0, 0.0, {"SMB": 700.0, "Enterprise": 500.0}
    )


def test_a_row_becomes_one_document_row_with_its_segments():
    out = bt.row_to_json(scored())
    assert out == {
        "variant": "demand_limited",
        "seed": 1,
        "label": "plan",
        "as_of": "2025-01-24",
        "outcome": 1200.0,
        "point": 1000.0,
        "mean": 1100.0,
        "q10": 900.0,
        "q90": 1300.0,
        "segments": {
            "SMB": {"point": 600.0, "mean": 650.0, "outcome": 700.0},
            "Enterprise": {"point": 400.0, "mean": 450.0, "outcome": 500.0},
        },
    }


def test_a_segment_missing_from_the_forecast_is_left_out_of_its_fields():
    row = scored()
    row.by_segment["Mid"] = 50.0
    seg = bt.row_to_json(row)["segments"]["Mid"]
    assert seg == {"outcome": 50.0}


def test_the_document_carries_the_run_and_the_held_out_flag():
    rows = [scored(seed=2), scored(seed=1, label="mid", as_of=date(2025, 7, 31))]
    doc = bt.backtest_document(
        rows, draws=20, seeds=[1, 2], dates=["plan", "mid"],
        variants=["demand_limited"], held_out=False, commit="abc123",
    )  # fmt: skip
    assert doc["meta"] == {
        "draws": 20,
        "seeds": [1, 2],
        "dates": ["plan", "mid"],
        "variants": ["demand_limited"],
        "bias_limit": bt.BIAS_LIMIT,
        "coverage_band": list(bt.COVERAGE_BAND),
        "held_out": False,
        "commit": "abc123",
    }
    assert [(r["seed"], r["label"]) for r in doc["rows"]] == [(1, "mid"), (2, "plan")]


def test_the_commit_is_omitted_when_unknown():
    doc = bt.backtest_document(
        [], draws=1, seeds=[1], dates=["plan"], variants=["v"], held_out=True, commit=None
    )  # fmt: skip
    assert "commit" not in doc["meta"] and doc["meta"]["held_out"] is True


def test_held_out_is_true_when_any_seed_is_in_the_reserved_set():
    assert bt.uses_held_out_seeds([1, 2]) is False
    assert bt.uses_held_out_seeds([1, 101]) is True
