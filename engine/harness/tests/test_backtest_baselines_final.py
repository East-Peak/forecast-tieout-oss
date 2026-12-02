"""The held-out baselines entry: its fixed arguments and the lifted refusal, with nothing executed."""

from pathlib import Path

import pytest

from engine.harness.scripts import backtest_baselines as bb
from engine.harness.scripts import backtest_baselines_final as final


@pytest.fixture
def recorded(monkeypatch):
    """Replace the baselines run with a recorder; the refusal is restored afterwards."""
    calls = []
    monkeypatch.setattr(bb, "main", lambda argv: calls.append(list(argv)) or 0)
    monkeypatch.setattr(bb, "HELD_OUT_SEEDS", bb.HELD_OUT_SEEDS)  # restored on teardown
    return calls


def test_it_scores_both_variants_on_every_held_out_seed(recorded):
    assert final.main(["--workdir", "w"]) == 0
    argv = recorded[0]
    assert argv[argv.index("--seeds") + 1] == "101-120"
    variants = argv[argv.index("--variants") + 1 :][:2]
    assert variants == list(bb.VARIANTS)
    assert argv[argv.index("--workdir") + 1] == "w"
    assert "--json" not in argv


def test_workers_and_json_are_passed_through(recorded):
    final.main(["--workdir", "w", "--workers", "3", "--json", "out.json"])
    argv = recorded[0]
    assert argv[argv.index("--workers") + 1] == "3"
    assert argv[argv.index("--json") + 1] == "out.json"


def test_the_refusal_is_lifted_when_the_run_starts(monkeypatch):
    assert bb.HELD_OUT_SEEDS  # refused until the entry runs
    monkeypatch.setattr(bb, "HELD_OUT_SEEDS", bb.HELD_OUT_SEEDS)  # restored on teardown
    seen = []
    monkeypatch.setattr(bb, "main", lambda argv: seen.append(bb.HELD_OUT_SEEDS) or 0)
    final.main(["--workdir", "w"])
    assert seen == [()]


def test_the_development_entry_still_refuses_held_out_seeds():
    with pytest.raises(SystemExit):
        bb.main(["--seeds", "101", "--workdir", str(Path("unused"))])
