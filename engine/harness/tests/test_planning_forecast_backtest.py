"""The development backtest script: its thresholds, its refusal of held-out seeds, its separation of
the truth from the forecasting path, and one run on a small generated company."""

import ast
import sys
from datetime import date
from pathlib import Path

import pytest

from engine.harness.scripts import backtest_dev as bt
from engine.harness.tests.test_snapshot_builder_support import catalog, company

SCRIPT = Path(bt.__file__)
FORECASTING_PATH = (
    "run_forecast",
    "run_unit",
    "generate_company",
    "slipped",
    "segment_of",
)


def functions():
    tree = ast.parse(SCRIPT.read_text())
    return {n.name: n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}


def test_held_out_seeds_are_refused():
    for seeds in (["101"], ["120"], ["1", "2", "110"]):
        with pytest.raises(SystemExit):
            bt.main(["--seeds", *seeds])
    with pytest.raises(SystemExit):
        bt.main(["--seeds", "1", "--hire-seeds", "105"])


def test_the_forecasting_path_has_no_truth_in_scope():
    fns = functions()
    for name in FORECASTING_PATH:
        node = fns[name]
        words = {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}
        words |= {n.attr for n in ast.walk(node) if isinstance(n, ast.Attribute)}
        words |= {a.arg for a in node.args.args}
        words |= {
            k.arg
            for n in ast.walk(node)
            if isinstance(n, ast.Call)
            for k in n.keywords
            if k.arg
        }
        assert not [
            w for w in words if "truth" in w.lower() or w in ("score", "load_truth")
        ], (name, words)
    scoring = fns["score"]
    assert [a.arg for a in scoring.args.args] == [
        "f",
        "truth",
        "final_deals",
    ]  # the finished forecast comes in
    assert scoring.args.args[0].annotation.id == "Forecasted"


def test_truth_is_read_in_one_place_the_scoring_step_of_main():
    tree = ast.parse(SCRIPT.read_text())
    callers = {
        fn.name
        for fn in ast.walk(tree)
        if isinstance(fn, ast.FunctionDef)
        for n in ast.walk(fn)
        if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "load_truth"
    }
    assert callers == {"main"}
    src = SCRIPT.read_text()
    assert src.index("the truth is read from here on") < src.index("load_truth(root")


def test_the_predeclared_thresholds():
    assert [bt.coverage_ok(k, 20) for k in (12, 13, 19, 20)] == [
        False,
        True,
        True,
        False,
    ]
    assert [bt.coverage_ok(k, 5) for k in (3, 4, 5)] == [
        False,
        True,
        False,
    ]  # 13 to 19 of 20, scaled
    assert bt.BIAS_LIMIT == 0.03


def test_the_hire_rule_uses_the_ratio_when_the_effect_is_clear_and_dollars_when_it_is_not():
    assert bt.hire_verdict(-110.0, -200.0, 20.0) == (
        "0.55x",
        "pass",
    )  # 200 > 3 x 20: a ratio of 0.5 to 2
    assert (
        bt.hire_verdict(-100.0, -200.0, 20.0)[1] == "pass"
        and bt.hire_verdict(-400.0, -200.0, 20.0)[1] == "pass"
    )
    assert (
        bt.hire_verdict(-90.0, -200.0, 20.0)[1] == "MISS"
        and bt.hire_verdict(-410.0, -200.0, 20.0)[1] == "MISS"
    )
    assert bt.hire_verdict(10.0, -30.0, 20.0) == (
        "2.0 se off",
        "pass",
    )  # 30 < 3 x 20: within three se in dollars
    assert bt.hire_verdict(60.0, -30.0, 20.0)[1] == "MISS"


def test_a_forecast_from_a_small_generated_company_is_finite_ordered_and_names_its_open_deals():
    co = company("capacity_constrained", 3, True)
    out = bt.run_forecast(
        co.store, catalog(), date(2025, 2, 28), "mid", co.variant, co.seed, 3, {}
    )
    assert out.q10 <= out.q50 <= out.q90 and out.q10 < out.mean < out.q90
    assert out.point > 0 and out.actual >= 0 and len(out.open_ids) > 0
    assert out.open_pipeline + out.new_production == pytest.approx(
        out.point - out.actual
    )
    assert out.draws == 3 and len(out.run_id) == 16
    assert sum(out.by_segment.values()) == pytest.approx(out.point)


def test_planning_imports_nothing_beyond_the_standard_library_numpy_and_the_contract():
    allowed = set(sys.stdlib_module_names) | {"numpy"}
    planning = Path(bt.__file__).resolve().parents[1] / "planning"
    bad = []
    for path in planning.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                names = [node.module]
            else:
                continue
            for name in names:
                if name.split(".")[0] not in allowed and not name.startswith(
                    "engine.harness.contract"
                ):
                    bad.append((path.name, name))
    assert bad == []


def test_the_open_pipeline_is_scored_on_the_months_after_the_as_of_month_not_the_whole_year():
    # a deal the extract still showed open at K whose win took effect in July was won before T: its
    # dollars are in the closed months (the actuals), not in what the open pipeline is to deliver
    assert bt.months_after(date(2025, 7, 31)) == (
        "2025-08",
        "2025-09",
        "2025-10",
        "2025-11",
        "2025-12",
        "2026-01",
    )
    assert (
        bt.months_after(date(2025, 1, 24)) == bt.FY_MONTHS
    )  # the plan date: the whole year is ahead


def test_what_deals_won_is_counted_over_the_months_asked_for():
    import numpy as np

    from engine.harness.tests.planning_support import make_deals

    final = make_deals(
        created=np.array(["2025-06-01", "2025-07-01"], dtype="datetime64[D]"), lane=[0, 0],
        win_t=np.array([50.0, 50.0]), loss_t=np.array([9999.0, 9999.0]), world_end="2026-01-31",
        lanes=("lane",), amount_cents=np.array([1_000_000, 1_000_000]),
    )  # fmt: skip
    ids = {"d0", "d1"}  # d0 closed 2025-07-21, d1 2025-08-20
    assert bt.won_dollars_by_deal(final, ids, "2025-02", "2026-01") == 20_000.0
    assert bt.won_dollars_by_deal(final, ids, "2025-08", "2026-01") == 10_000.0
