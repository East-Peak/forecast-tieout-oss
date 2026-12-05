"""The sales-org draws come from new keyed streams: a new key cannot move an existing draw."""

import re
from pathlib import Path

from engine.harness.contract.schemas import SALES_ORG
from engine.harness.synth.rng import SALES_ORG_KEYS, Streams

SYNTH = Path(__file__).resolve().parents[1] / "synth"


def test_the_extension_keys_are_new_and_used_only_by_the_extension():
    assert SALES_ORG_KEYS == ("industry", "loss_reason", "loss_blank")
    for path in SYNTH.glob("*.py"):
        if path.name in ("sales_org.py", "rng.py"):
            continue
        for key in SALES_ORG_KEYS:
            assert not re.search(
                rf"""(rng|uniform)\(\s*["']{key}["']""", path.read_text()
            ), (
                path.name,
                key,
            )


def test_every_extension_draw_is_keyed_by_one_of_them_and_the_per_deal_vector_is_untouched():
    text = (SYNTH / "sales_org.py").read_text()
    used = set(re.findall(r"""(?:rng|uniform)\(\s*["'](\w+)["']""", text))
    assert used == set(SALES_ORG_KEYS)
    assert "random(" not in text  # nothing extends the per-deal random(28) vector
    assert "random(28)" in (SYNTH / "sim.py").read_text()


def test_streams_under_different_keys_are_unrelated_and_each_is_reproducible():
    s = Streams(1)
    draws = {k: s.uniform(k, 5) for k in SALES_ORG_KEYS}
    assert len(set(draws.values())) == 3
    assert draws == {k: Streams(1).uniform(k, 5) for k in SALES_ORG_KEYS}


def test_a_store_loads_the_extension_objects_and_an_estate_without_them_loads_too(
    tmp_path,
):
    from datetime import date

    from engine.harness.evidence import load
    from engine.harness.synth.records import write_extracts
    from engine.harness.tests.sales_org_support import small_company

    folders = write_extracts(small_company(), tmp_path, [date(2022, 8, 31)])
    store = load(sorted(p for p in folders[0].iterdir() if p.is_dir()))
    got = {
        r[0]
        for r in store.con.execute(
            "SELECT DISTINCT object FROM extract_object"
        ).fetchall()
    }
    assert {
        "PersonManager",
        "AccountIndustry",
        "OpportunityLossReason",
    } <= got  # the quotas are in the plan file
    from datetime import UTC, datetime

    from engine.harness.contract.manifest import build_manifest, write_manifest

    at = datetime(2022, 8, 31, 23, tzinfo=UTC)
    for name in SALES_ORG:  # a source without them: no file and no manifest entry
        for f in folders[0].glob(f"*/{name}.jsonl"):
            f.unlink()
    for system in ("salesforce", "people_system"):
        write_manifest(
            folders[0] / system, build_manifest(folders[0] / system, system, at)
        )
    again = load(sorted(p for p in folders[0].iterdir() if p.is_dir()))
    assert not {
        r[0]
        for r in again.con.execute(
            "SELECT DISTINCT object FROM extract_object"
        ).fetchall()
    } & set(SALES_ORG)
