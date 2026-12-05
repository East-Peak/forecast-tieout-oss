"""The forecast-category draws come from new keyed streams: a new key cannot move an existing draw."""

import re
from pathlib import Path

from engine.harness.contract.schemas import FORECAST_CATEGORY
from engine.harness.synth.rng import FORECAST_CATEGORY_KEYS, SALES_ORG_KEYS, Streams

SYNTH = Path(__file__).resolve().parents[1] / "synth"


def test_the_keys_are_new_and_used_only_by_the_extension():
    assert FORECAST_CATEGORY_KEYS == ("fc_habit", "fc_stale")
    assert not set(FORECAST_CATEGORY_KEYS) & set(SALES_ORG_KEYS)
    for path in SYNTH.glob("*.py"):
        if path.name in ("forecast_category.py", "rng.py"):
            continue
        for key in FORECAST_CATEGORY_KEYS:
            assert not re.search(
                rf"""(rng|uniform)\(\s*["']{key}["']""", path.read_text()
            ), (path.name, key)


def test_every_extension_draw_is_keyed_by_one_of_them_and_the_per_deal_vector_is_untouched():
    text = (SYNTH / "forecast_category.py").read_text()
    used = set(re.findall(r"""(?:rng|uniform)\(\s*["'](\w+)["']""", text))
    assert used == set(FORECAST_CATEGORY_KEYS)
    assert "random(" not in text
    assert "random(28)" in (SYNTH / "sim.py").read_text()


def test_streams_are_reproducible_and_unrelated_to_each_other():
    s = Streams(1)
    draws = {k: s.uniform(k, 5) for k in FORECAST_CATEGORY_KEYS}
    assert len(set(draws.values())) == 2
    assert draws == {k: Streams(1).uniform(k, 5) for k in FORECAST_CATEGORY_KEYS}


def test_a_store_loads_the_category_objects_and_an_estate_without_them_loads_too(
    tmp_path,
):
    from datetime import UTC, date, datetime

    from engine.harness.contract.manifest import build_manifest, write_manifest
    from engine.harness.evidence import load
    from engine.harness.synth.records import write_extracts
    from engine.harness.tests.sales_org_support import small_company

    folders = write_extracts(small_company(), tmp_path, [date(2022, 8, 31)])
    systems = sorted(p for p in folders[0].iterdir() if p.is_dir())
    store = load(systems)
    got = {
        r[0]
        for r in store.con.execute(
            "SELECT DISTINCT object FROM extract_object"
        ).fetchall()
    }
    assert set(FORECAST_CATEGORY) <= got
    at = datetime(2022, 8, 31, 23, tzinfo=UTC)
    for (
        name
    ) in FORECAST_CATEGORY:  # a source without them: no file and no manifest entry
        for f in folders[0].glob(f"*/{name}.jsonl"):
            f.unlink()
    write_manifest(
        folders[0] / "salesforce",
        build_manifest(folders[0] / "salesforce", "salesforce", at),
    )
    again = load(systems)
    assert not {
        r[0]
        for r in again.con.execute(
            "SELECT DISTINCT object FROM extract_object"
        ).fetchall()
    } & set(FORECAST_CATEGORY)
