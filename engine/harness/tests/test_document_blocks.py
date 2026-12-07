"""The two optional document blocks (forecast by vintage, deal registry) are checked by the document's own `run_checks`,
through `assemble`, with the document's real as-of date and the state's ids read apart from the block."""

import copy
from types import SimpleNamespace

from engine.harness.scripts import deal_registry as dr
from engine.harness.scripts import screen_data as sd
from engine.harness.tests import test_screen_data as t


def failing(doc):
    return sorted(c["name"] for c in doc["checks"] if c["status"] == "failed")


def assembled(**blocks):
    return sd.assemble(
        t.meta(),
        t.small_bridge(),
        t.BOOK,
        t.evidence_input(),
        t.SOURCES,
        t.explore_input(),
        **blocks,
    )


def vintages_matching(doc):
    """A block whose only vintage is the document's own grid and composition, dated its as-of date."""

    def row(name):
        g, c = doc["grid"][name], doc["forecast_composition"][name]
        return {
            "forecast_cents": g["forecast_cents"],
            "target_cents": g["target_cents"],
            "booked_cents": c["closed_to_date_cents"] + c["part_month_actual_cents"],
            "open_deals_cents": c["from_open_deals_cents"],
            "lost_reopening_cents": c["from_lost_deals_reopening_cents"],
            "future_pipeline_cents": c["from_future_pipeline_not_yet_created_cents"],
        }

    names = [s for s in doc["grid"] if s != "Total"]
    vintage = {
        "as_of": doc["meta"]["as_of"],
        "total": row("Total"),
        "segments": {n: {**row(n), "lanes_without_future": []} for n in names},
        "lanes_without_future": [],
        "complete": True,
    }
    return {"basis": "x", "fiscal_year": 2025, "vintages": [vintage]}


def registry_matching(doc):
    """A block with a row for every deal the document's deals block names and no cohort."""
    ids = sorted(sd._described(doc["deals"]))
    row = lambda i: [i, None, "open", "Open", 0, "2025-01-01", None, None, None, None, None, [], []]  # fmt: skip
    return {
        "as_of": doc["meta"]["as_of"],
        "columns": list(dr.COLUMNS),
        "lanes": [],
        "cohort": {"deals": 0, "deals_by_lane": {}},
        "deals": [row(i) for i in ids],
    }


def test_the_blocks_are_checked_only_when_present():
    doc = assembled()
    assert not any(
        c["name"].startswith(("vintage_", "last_vintage", "registry_"))
        for c in doc["checks"]
    )


def test_the_vintage_checks_are_independent_only_against_the_main_run():
    base = assembled()
    kinds = {
        c["name"]: c["kind"]
        for c in assembled(vintages=vintages_matching(base))["checks"]
        if c["name"].startswith(("vintage_", "last_vintage"))
    }
    independent = {n for n, k in kinds.items() if k == sd.INDEPENDENT}
    assert independent and all(n.startswith("last_vintage_equals_main_run") for n in independent)  # fmt: skip
    assert kinds["last_vintage_is_as_of_date"] == sd.CONSISTENCY
    assert kinds["vintage_dates_never_pass_as_of"] == sd.CONSISTENCY


def test_a_consistent_vintage_block_passes_through_assemble():
    base = assembled()
    doc = assembled(vintages=vintages_matching(base))
    names = [c["name"] for c in doc["checks"]]
    assert (
        "last_vintage_is_as_of_date" in names
        and "vintage_dates_never_pass_as_of" in names
    )
    assert failing(doc) == failing(base) == []


def test_a_future_dated_vintage_fails_through_assemble_against_the_documents_own_as_of_date():
    base = assembled()
    block = vintages_matching(base)
    block["vintages"][0]["as_of"] = (
        "2025-08-31"  # past the document's as-of date, 2025-07-31
    )
    names = failing(assembled(vintages=block))
    assert "vintage_dates_never_pass_as_of" in names
    assert "last_vintage_is_as_of_date" in names


def test_vintage_parts_that_do_not_sum_fail_through_assemble():
    base = assembled()
    block = vintages_matching(base)
    block["vintages"][0]["segments"]["Alpha"]["open_deals_cents"] += 1
    names = failing(assembled(vintages=block))
    assert any(
        n.startswith("vintage_parts_sum_to_forecast") and n.endswith(":Alpha")
        for n in names
    )


def test_a_vintage_block_beside_an_unavailable_composition_is_skipped_not_passed_or_crashed():
    explore = t.explore_input()
    explore["composition"] = None
    doc = sd.assemble(
        t.meta(), t.small_bridge(), t.BOOK, t.evidence_input(), t.SOURCES, explore,
        vintages=vintages_matching(assembled()),
    )  # fmt: skip
    skipped = [c for c in doc["checks"] if c["name"] == "last_vintage_equals_main_run"]
    assert skipped and skipped[0]["status"] == "skipped"


def test_a_registry_that_misses_a_deal_of_the_document_fails_through_assemble():
    base = assembled()
    block = registry_matching(base)
    assert failing(assembled(registry=block)) == []
    block["deals"].pop()
    names = failing(assembled(registry=block))
    assert "registry_has_every_deal_block_deal" in names


def test_the_state_ids_come_from_the_documents_own_history_read_not_from_the_registry():
    base = assembled()
    block = registry_matching(base)
    state = [r[0] for r in block["deals"]]
    doc = copy.deepcopy(base)
    doc["deal_registry"] = block
    by = {c["name"]: c for c in sd.run_checks(doc, state_ids=state)}
    assert by["registry_has_every_state_deal_once"]["status"] == "ok"
    by = {c["name"]: c for c in sd.run_checks(doc, state_ids=[*state, "ghost"])}
    assert by["registry_has_every_state_deal_once"]["status"] == "failed"
    by = {c["name"]: c for c in sd.run_checks(doc)}
    assert by["registry_has_every_state_deal_once"]["status"] == "skipped"


def test_assemble_reads_the_state_ids_from_the_history_sources_latest_rows():
    rows = [SimpleNamespace(opp="b"), SimpleNamespace(opp="a")]
    assert sd.state_ids({"history": {"latest": rows}}) == ["a", "b"]
    assert sd.state_ids({"history": None}) is None
    assert sd.state_ids({}) is None


# ---- the file ---------------------------------------------------------------------------------------


def test_the_written_document_keeps_one_registry_deal_on_each_line_and_round_trips():
    import json

    doc = assembled()
    doc["deal_registry"] = {
        "basis": "x",
        "columns": ["id", "images"],
        "deals": [
            ["d1", [["2025-01-01T00:00:00", 1, "Open"]]],
            ["d2", []],
            ["d3", None],
        ],
    }
    text = sd.dumps_document(doc)
    assert json.loads(text) == doc
    lines = text.splitlines()
    assert [ln.strip().rstrip(",") for ln in lines if ln.strip().startswith('["d')] == [
        '["d1",[["2025-01-01T00:00:00",1,"Open"]]]',
        '["d2",[]]',
        '["d3",null]',
    ]
    assert text == sd.dumps_document(copy.deepcopy(doc))


def test_a_document_without_a_registry_is_written_exactly_as_before():
    import json

    doc = assembled()
    assert sd.dumps_document(doc) == json.dumps(doc, indent=1)
