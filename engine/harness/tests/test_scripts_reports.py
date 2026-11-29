"""The two report scripts: planning_report and demand_response, over generated development companies.

The held-out refusal, the failure handling and the cleanup are tested with the heavy computation
replaced; one real company (seed 1, demand_limited, from the shared cache) runs through each script."""

import json
from functools import cache

import pytest

from engine.harness.scripts import demand_response, planning_report, report_common
from engine.harness.synth.params import CompanyParams
from engine.harness.tests.generated_support import generated_dir

VARIANT = "demand_limited"
GRID = [0, 0.5, 0.75, 1, 1.25, 1.5, 1.75, 2, 2.5, 3, 4]
CONFIGS = ["as_built", "stretch_off", "monthly", "monthly_stretch_off"]


@cache
def shared(variant: str, seed: int):
    return generated_dir(CompanyParams.for_variant(variant), seed)


@pytest.fixture
def cached_company(monkeypatch):
    """Companies come from the shared cache; run with --keep so the cache is never deleted."""
    monkeypatch.setattr(report_common, "generate_company", lambda v, s, w: shared(v, s))


@pytest.mark.parametrize("module", [planning_report, demand_response])
@pytest.mark.parametrize("seed", ["101", "120"])
def test_held_out_seeds_are_refused(module, seed, tmp_path):
    with pytest.raises(SystemExit) as stop:
        module.main(["--seeds", seed, "--workdir", str(tmp_path)])
    assert stop.value.code == 2
    assert not list(tmp_path.iterdir())


def stub_generate(variant, seed, workdir):
    root = workdir / f"{variant}_{seed}"
    (root / "extracts").mkdir(parents=True)
    (root / "extracts" / "x.txt").write_text("x")
    return root


def stub_reports(monkeypatch, module):
    monkeypatch.setattr(module, "render", lambda companies: "rendered")
    monkeypatch.setattr(module, "summarize", lambda companies: {})


@pytest.mark.parametrize(
    ("module", "hook"),
    [(planning_report, "analyze"), (demand_response, "analyze")],
)
def test_a_failing_company_is_recorded_the_rest_report_and_the_exit_is_nonzero(
    module, hook, monkeypatch, tmp_path, capsys
):
    monkeypatch.setattr(report_common, "generate_company", stub_generate)

    def fake(root, variant, seed):
        if seed == 2:
            raise RuntimeError("boom on two")
        return {}

    monkeypatch.setattr(module, hook, fake)
    stub_reports(monkeypatch, module)
    out = tmp_path / "out.json"
    code = module.main(
        ["--variants", VARIANT, "--seeds", "1", "2", "3", "--workers", "1",
         "--workdir", str(tmp_path / "w"), "--out", str(out)]
    )  # fmt: skip
    assert code == 1
    companies = json.loads(out.read_text())["companies"]
    assert [c["seed"] for c in companies] == [1, 2, 3]
    assert "boom on two" in companies[1]["error"]
    assert "error" not in companies[0] and "error" not in companies[2]
    assert "boom on two" in capsys.readouterr().out


@pytest.mark.parametrize("module", [planning_report, demand_response])
def test_generated_folders_are_removed_unless_kept(module, monkeypatch, tmp_path):
    monkeypatch.setattr(report_common, "generate_company", stub_generate)
    monkeypatch.setattr(module, "analyze", lambda root, variant, seed: {})
    stub_reports(monkeypatch, module)
    args = ["--variants", VARIANT, "--seeds", "1", "2", "--workers", "1"]
    gone, kept = tmp_path / "gone", tmp_path / "kept"
    assert module.main([*args, "--workdir", str(gone)]) == 0
    assert not list(gone.iterdir())
    assert module.main([*args, "--workdir", str(kept), "--keep"]) == 0
    assert sorted(p.name for p in kept.iterdir()) == [f"{VARIANT}_1", f"{VARIANT}_2"]


@cache
def planning_run(tmp):
    out = tmp / "planning.json"
    return out, planning_report.main(
        ["--variants", VARIANT, "--seeds", "1", "--workers", "1", "--keep",
         "--workdir", str(tmp / "w"), "--out", str(out)]
    )  # fmt: skip


def test_planning_report_on_a_real_company_has_the_expected_blocks_and_reconciles(
    cached_company, tmp_path_factory, capsys
):
    out, code = planning_run(tmp_path_factory.mktemp("planning"))
    assert code == 0
    data = json.loads(out.read_text())
    (company,) = data["companies"]
    assert (company["variant"], company["seed"]) == (VARIANT, 1)
    tie, solve, bridge = company["tieout"], company["solve"], company["bridge"]
    assert {"target", "implied_plan", "implied_evidence", "by_lane", "inputs"} <= set(
        tie
    )
    assert {"used", "unused", "not_stated", "unused_reasons"} <= set(tie["inputs"])
    assert solve["status"] in ("feasible", "infeasible", "not_found")
    assert {"s", "forecast", "floor", "upper_bound", "binding", "beyond_base_load",
            "last_month_marginal_positive"} <= set(solve)  # fmt: skip
    assert bridge["reconciles"] is True and bridge["failed_identities"] == []
    assert {"A", "B", "C0", "C", "D"} <= set(bridge["total"])
    assert len(bridge["top_items"]) <= 5
    assert {"unattributed_removal", "unattributed_add_back", "comparable",
            "fallback_fill_by_run"} <= set(bridge)  # fmt: skip
    assert VARIANT in data["summary"]
    text = capsys.readouterr().out
    assert f"{VARIANT} seed 1" in text and "SUMMARY" in text


@cache
def response_run(tmp):
    out = tmp / "response.json"
    return out, demand_response.main(
        ["--variants", VARIANT, "--seeds", "1", "--workers", "1", "--keep",
         "--workdir", str(tmp / "w"), "--out", str(out)]
    )  # fmt: skip


def test_demand_response_on_a_real_company_has_four_configurations_over_the_grid(
    cached_company, tmp_path_factory, capsys
):
    out, code = response_run(tmp_path_factory.mktemp("response"))
    assert code == 0
    (company,) = json.loads(out.read_text())["companies"]
    assert company["grid"] == GRID
    assert list(company["configs"]) == CONFIGS
    for name, cfg in company["configs"].items():
        assert len(cfg["bookings"]) == len(GRID), name
        assert cfg["peak"]["s"] in GRID and cfg["peak"]["bookings"] == max(
            cfg["bookings"]
        )
        assert cfg["drop_to_s4"] == pytest.approx(
            cfg["peak"]["bookings"] - cfg["bookings"][-1]
        )
        assert cfg["peak_load"] and all(
            len(v) == len(GRID) for v in cfg["peak_load"].values()
        )
    assert company["history_peak_load"] is not None
    assert "bookings by s" in capsys.readouterr().out
