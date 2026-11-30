"""The baseline backtest: three naive full-year forecasts as pure functions, the held-out refusal,
the summary arithmetic, and one real generated company scored against the forecast's own outcome."""

import json
from functools import cache

import pytest

from engine.harness.scripts import backtest_baselines as bb
from engine.harness.synth.params import CompanyParams
from engine.harness.tests.generated_support import generated_dir

MONTHS = ("2025-02", "2025-03", "2025-04")


def test_plan_target_sums_the_fiscal_year_in_dollars():
    lines = [
        ("segment=SMB", "2025-02-01", 100_000),
        ("segment=SMB", "2025-03-01", 200_000),
        ("segment=SMB", "2026-02-01", 999_000),
    ]
    assert bb.plan_target(lines, MONTHS) == 3000


def test_plan_target_counts_nested_lines_once_at_the_coarsest():
    lines = [
        ("*", "2025-02-01", 500_000),
        ("segment=SMB", "2025-02-01", 200_000),
        ("segment=SMB;source=Paid", "2025-02-01", 100_000),
    ]
    assert bb.plan_target(lines, MONTHS) == 5000


def test_plan_target_adds_disjoint_lanes():
    lines = [
        ("segment=SMB", "2025-02-01", 100_000),
        ("segment=Enterprise", "2025-02-01", 300_000),
    ]
    assert bb.plan_target(lines, MONTHS) == 4000


def test_plan_target_resolves_nesting_within_each_month():
    lines = [("*", "2025-02-01", 10_000), ("segment=SMB", "2025-03-01", 20_000)]
    assert bb.plan_target(lines, MONTHS) == 300


def test_plan_target_of_no_lines_is_an_error():
    with pytest.raises(ValueError):
        bb.plan_target([], MONTHS)


def test_run_rate_adds_the_trailing_monthly_pace_for_the_months_left():
    assert bb.run_rate(600.0, 1200.0, 5) == 600.0 + 100.0 * 5
    assert bb.run_rate(0.0, 1200.0, 12) == 1200.0


def test_stage_win_rates_count_every_resolved_deal_that_reached_the_stage():
    resolved = [
        (("Discovery", "Proposal"), True),
        (("Discovery", "Proposal"), False),
        (("Discovery",), False),
        (("Discovery", "Proposal", "Negotiation"), True),
    ]
    by_stage, overall = bb.stage_win_rates(resolved)
    assert by_stage == {"Discovery": 0.5, "Proposal": 2 / 3, "Negotiation": 1.0}
    assert overall == 0.5


def test_a_reopened_deal_counts_once_with_its_final_outcome():
    spells = [
        ("d1", 1, True, False, ("Discovery",)),
        ("d1", 2, True, True, ("Proposal",)),
    ]
    assert bb.deal_histories(spells) == [(("Discovery", "Proposal"), True)]


def test_a_deal_reopened_and_still_open_is_not_resolved():
    spells = [
        ("d1", 1, True, False, ("Discovery",)),
        ("d1", 2, False, False, ("Discovery",)),
        ("d2", 1, True, False, ("Discovery",)),
    ]
    assert bb.deal_histories(spells) == [(("Discovery",), False)]


def test_stage_win_rates_with_no_history_are_empty_and_zero():
    assert bb.stage_win_rates([]) == ({}, 0.0)


def test_weighted_pipeline_is_closed_plus_amount_times_stage_rate():
    rates = ({"Proposal": 0.5}, 0.25)
    open_deals = [
        ("Proposal", 1000.0),
        ("Mystery", 400.0),  # a stage with no history takes the overall rate
        ("Proposal", float("nan")),  # no amount known: nothing to weight
    ]
    assert bb.weighted_pipeline(100.0, open_deals, *rates) == 100.0 + 500.0 + 100.0


def test_summary_is_signed_and_absolute_error_against_the_mean_outcome():
    cells = [
        {"outcome": 100.0, "value": 110.0},
        {"outcome": 300.0, "value": 270.0},
    ]
    bias, mean_abs = bb.summarize(cells)
    assert bias == pytest.approx(-20 / 400)
    assert mean_abs == pytest.approx((0.10 + 0.10) / 2)


def test_seeds_accept_ranges_and_numbers():
    assert bb.parse_seeds(["1-3", "7", "5"]) == [1, 2, 3, 7, 5]


@pytest.mark.parametrize("seeds", [["101"], ["120"], ["1", "110"], ["95-105"]])
def test_held_out_seeds_are_refused(seeds, tmp_path, capsys):
    with pytest.raises(SystemExit) as stop:
        bb.main(["--seeds", *seeds, "--workdir", str(tmp_path)])
    assert stop.value.code == 2
    assert "held out" in capsys.readouterr().err
    assert not list(tmp_path.iterdir())


def test_more_than_four_workers_are_refused(tmp_path):
    with pytest.raises(SystemExit) as stop:
        bb.main(["--seeds", "1", "--workers", "5", "--workdir", str(tmp_path)])
    assert stop.value.code == 2


def test_the_workdir_is_required():
    with pytest.raises(SystemExit):
        bb.main(["--seeds", "1"])


@cache
def real_company():
    variant = "demand_limited"
    root = generated_dir(CompanyParams.for_variant(variant), 1)
    return bb.analyze(root, variant, 1)


def test_a_real_company_is_scored_on_the_forecast_backtests_outcome():
    result = real_company()
    cells = {c["label"]: c for c in result["cells"]}
    assert cells["mid"]["as_of"] == "2025-07-31"
    assert cells["mid"]["outcome"] == pytest.approx(12.261e6, rel=2e-3)
    for cell in cells.values():
        assert {"target", "run_rate", "weighted_pipeline"} <= set(cell["baselines"])
        assert all(v > 0 for v in cell["baselines"].values())
    assert cells["plan"]["baselines"]["target"] == pytest.approx(
        1_357_436_600 / 100, rel=1e-9
    )
    assert cells["plan"]["baselines"]["run_rate"] == pytest.approx(
        cells["plan"]["trailing_12"]
    )


def test_a_run_writes_the_table_and_the_json(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(bb, "generate_company", lambda v, s, w: real_root(v, s))
    out = tmp_path / "out.json"
    code = bb.main(
        ["--variants", "demand_limited", "--seeds", "1", "--workers", "1",
         "--workdir", str(tmp_path / "w"), "--json", str(out)]
    )  # fmt: skip
    assert code == 0
    text = capsys.readouterr().out
    assert "demand_limited" in text and "weighted_pipeline" in text
    data = json.loads(out.read_text())
    assert data["companies"][0]["seed"] == 1
    assert "demand_limited" in data["summary"]


def real_root(variant, seed):
    return generated_dir(CompanyParams.for_variant(variant), seed)
