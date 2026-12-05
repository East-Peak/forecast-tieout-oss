"""The generator writes the quota objects beside the plan lines, from the plan date on."""

import json
from datetime import date

import pytest

from engine.harness.contract.manifest import validate_extract
from engine.harness.synth.cli import generate, small_params
from engine.harness.synth.records import extract_folder

DATES = [date(2025, 1, 24), date(2025, 2, 28), date(2025, 3, 31)]
OBJECTS = {"plan_lines", "QuotaSeat", "QuotaPlan", "QuotaAssignment"}


@pytest.fixture(scope="module")
def out(tmp_path_factory):
    out = tmp_path_factory.mktemp("generate")
    generate(small_params("demand_limited"), 1, out, DATES)
    return out


def rows(out, when, name):
    path = extract_folder(out, when) / "plan_file" / f"{name}.jsonl"
    return [json.loads(x) for x in path.read_text().splitlines()]


def test_every_plan_file_lists_the_plan_lines_and_the_quota_objects_and_validates(out):
    for when in DATES:
        folder = extract_folder(out, when) / "plan_file"
        assert validate_extract(folder) == []
        assert (
            set(json.loads((folder / "manifest.json").read_text())["objects"])
            == OBJECTS
        )


def test_the_plan_date_extract_holds_revision_one_and_it_never_changes_later(out):
    first = rows(out, DATES[0], "QuotaAssignment")
    assert first and {r["Revision"] for r in first} == {1}
    assert {r["RecordedAt"] for r in first} == {"2025-01-24T18:00:00Z"}
    for when in DATES[1:]:
        later = rows(out, when, "QuotaAssignment")
        assert [r for r in later if r["Revision"] == 1] == first
        assert all(r["RecordedAt"] <= f"{when.isoformat()}T23:00:00Z" for r in later)
        assert rows(out, when, "QuotaSeat") == rows(out, DATES[0], "QuotaSeat")


def test_the_plan_row_reports_the_assigned_total_beside_the_target(out):
    for p in rows(out, DATES[0], "QuotaPlan"):
        assert p["PlanTargetCents"] > 0 and 10 <= p["OverAssignmentPct"] <= 30
        assert p["BaseQuotaCents"] is None or p["BaseQuotaCents"] % 500_000 == 0
