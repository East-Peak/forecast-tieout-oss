"""The invariance tool compares every pre-existing object and ignores the sales-org extension by
design: the extension objects are new files, never part of the reference side's projection."""

import json
from datetime import date

from engine.harness.contract.schemas import (
    CONTRACT_LAYER,
    FORECAST_CATEGORY,
    SALES_ORG,
    SCHEMAS,
)
from engine.harness.tests.contract_layer_baseline import (
    comparable_manifest,
    default_objects,
    extract_digests,
    load_baseline,
)
from engine.harness.tests.sales_org_support import small_company


def test_the_default_projection_is_the_reference_objects_and_fields_without_the_extension():
    """No existing object gained or lost a field: the frozen baseline (main before the contract
    layer) names every older object's fields, and the contract layer's objects are the only others."""
    objects = default_objects()
    older = {k: v for k, v in objects.items() if k not in CONTRACT_LAYER}
    assert older == load_baseline()["objects"]
    assert set(objects) == set(SCHEMAS) - set(SALES_ORG) - set(FORECAST_CATEGORY)


def test_extract_digests_cover_old_objects_and_skip_the_extension(tmp_path):
    from engine.harness.synth.records import write_extracts

    write_extracts(small_company(), tmp_path, [date(2022, 8, 31)])
    folder = tmp_path / "extracts" / "extract_2022-08-31"
    assert (
        folder / "people_system" / "PersonManager.jsonl"
    ).exists()  # written, and ignored
    digests = extract_digests(tmp_path)
    assert digests == extract_digests(tmp_path, default_objects())
    names = {k.rsplit("/", 1)[1] for k in digests}
    assert not names & (set(SALES_ORG) | set(FORECAST_CATEGORY))
    assert {
        "Opportunity",
        "Account",
        "User",
        "people",
        "OpportunityFieldHistory",
    } <= names
    # an extension file changing leaves every digest as it was; an old object changing does not
    (folder / "salesforce" / "AccountIndustry.jsonl").write_text("")
    for (
        name
    ) in FORECAST_CATEGORY:  # the forecast-category files are written, and ignored too
        path = folder / "salesforce" / f"{name}.jsonl"
        assert path.exists()
        path.write_text("")
    assert extract_digests(tmp_path) == digests
    accounts = folder / "salesforce" / "Account.jsonl"
    rows = [json.loads(x) for x in accounts.read_text().splitlines()]
    rows[0]["Name"] = "changed"
    accounts.write_text("".join(json.dumps(r) + "\n" for r in rows))
    assert extract_digests(tmp_path) != digests


def test_the_manifest_comparison_leaves_out_the_extension_parameters_and_nothing_else():
    base = {"params": {"contracts": {"a": 1}, "x": 1}, "seed": 1}
    one = comparable_manifest(
        {"params": {**base["params"], "sales_org": {"b": 2}}, "seed": 1}
    )
    assert one == comparable_manifest(base) == {"params": {"x": 1}, "seed": 1}
    assert comparable_manifest({"params": {"x": 2}, "seed": 1}) != one


def test_the_quota_objects_are_ignored_by_the_projection_and_the_digests(tmp_path):
    """Gate 3: the quota objects are new files of the plan file, never part of the reference side."""
    from engine.harness.synth.cli import generate, small_params

    quota = {"QuotaSeat", "QuotaPlan", "QuotaAssignment"}
    assert not quota & set(default_objects())
    generate(small_params("demand_limited"), 1, tmp_path, [date(2025, 1, 24)])
    plan_file = tmp_path / "extracts" / "extract_2025-01-24" / "plan_file"
    assert all(
        (plan_file / f"{n}.jsonl").exists() for n in quota
    )  # written, and ignored
    digests = extract_digests(tmp_path)
    assert not {k.rsplit("/", 1)[1] for k in digests} & quota
    (plan_file / "QuotaAssignment.jsonl").write_text("")
    assert extract_digests(tmp_path) == digests
    assert any(
        k.endswith("/plan_file/plan_lines") for k in digests
    )  # the plan lines are compared


def test_the_truth_digests_skip_the_extension_diagnostic_and_nothing_else(tmp_path):
    from engine.harness.tests.contract_layer_baseline import truth_digests

    truth = tmp_path / "truth"
    truth.mkdir()
    (truth / "manifest.json").write_text('{"seed": 1, "params": {"sales_org": {}}}')
    (truth / "plan_summary.md").write_text("plan")
    before = truth_digests(tmp_path)
    (truth / "quota_diagnostics.json").write_text("{}")
    assert truth_digests(tmp_path) == before
    (truth / "other.json").write_text("{}")
    assert set(truth_digests(tmp_path)) - set(before) == {"other.json"}


def test_a_field_added_after_the_baseline_is_new_not_moved_and_nothing_else_is_excused():
    from engine.harness.tests.contract_layer_baseline import differences

    same = {"bookings": {"e": "a"}}
    added = {
        "open_deal_expectation/curve_source#len": {"e": "b"},
        "open_deal_expectation/curve_source/*": {"e": "c"},
    }
    assert differences(same, {**same, **added}) == []
    assert differences(same, {**same, "open_deal_expectation/other": {"e": "d"}}) == [
        "open_deal_expectation/other"
    ]
    moved = {k: {"e": "z"} for k in added}
    assert differences({**same, **added}, {**same, **moved}) == sorted(added)
