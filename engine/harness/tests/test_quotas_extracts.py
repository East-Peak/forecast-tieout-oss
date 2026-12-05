"""Quota files in the plan file of an extract: only what was recorded by the extract's date."""

import json
from datetime import UTC, date, datetime

import pytest

from engine.harness.contract.manifest import validate_extract
from engine.harness.evidence import load
from engine.harness.synth.quotas import quota_rows, write_quota_files
from engine.harness.tests.quotas_support import PLAN_DATE, small_quotas

DATES = [
    PLAN_DATE,
    date(2022, 7, 31),
    date(2022, 10, 13),
    date(2022, 10, 14),
    date(2022, 12, 14),
    date(2022, 12, 15),
    date(2023, 3, 31),
]


@pytest.fixture(scope="module")
def written(tmp_path_factory):
    out = tmp_path_factory.mktemp("quotas")
    write_quota_files(out, DATES + [date(2022, 6, 29)], PLAN_DATE, small_quotas())
    return out


def folder(out, when):
    return out / "extracts" / f"extract_{when.isoformat()}" / "plan_file"


def read(out, when, name):
    path = folder(out, when) / f"{name}.jsonl"
    return [json.loads(x) for x in path.read_text().splitlines()]


def test_an_extract_holds_only_rows_recorded_by_its_date():
    b = small_quotas()
    for when in DATES:
        cutoff = f"{when.isoformat()}T23:00:00Z"
        rows = quota_rows(b, when)
        assert all(
            r["RecordedAt"] <= cutoff
            for r in rows["QuotaAssignment"] + rows["QuotaPlan"]
        )
        assert len(rows["QuotaAssignment"]) == sum(
            r["RecordedAt"] <= cutoff for r in b.assignments
        )


def test_a_departure_is_absent_the_day_before_its_last_day_and_present_on_it():
    def departures(when):
        return [
            r
            for r in quota_rows(small_quotas(), when)["QuotaAssignment"]
            if r["RecordedAt"] == "2022-10-14T17:00:00Z"
        ]

    assert departures(date(2022, 10, 13)) == []
    assert departures(date(2022, 10, 14))


def test_revision_one_is_identical_at_every_later_extract(written):
    first = [
        r for r in read(written, DATES[0], "QuotaAssignment") if r["Revision"] == 1
    ]
    assert first and len(first) == len(
        [
            r
            for r in small_quotas().assignments
            if r["Revision"] == 1 and r["RecordedAt"][:10] == "2022-06-30"
        ]
    )
    for when in DATES[1:]:
        later = [
            r
            for r in read(written, when, "QuotaAssignment")
            if r["RecordedAt"][:10] == "2022-06-30"
        ]
        assert later == first
    for when in DATES[1:]:  # the ledger and the plan rows are frozen as well
        assert read(written, when, "QuotaSeat") == read(written, DATES[0], "QuotaSeat")
        assert read(written, when, "QuotaPlan") == read(written, DATES[0], "QuotaPlan")


def test_extracts_grow_by_appending_and_none_is_written_before_the_plan_date(written):
    counts = [len(read(written, w, "QuotaAssignment")) for w in DATES]
    assert counts == sorted(counts) and counts[-1] > counts[0]
    assert not folder(written, date(2022, 6, 29)).exists()


def test_every_written_folder_validates_and_lists_the_quota_objects(written):
    for when in DATES:
        assert validate_extract(folder(written, when)) == []
        listed = json.loads((folder(written, when) / "manifest.json").read_text())[
            "objects"
        ]
        assert set(listed) == {"QuotaSeat", "QuotaPlan", "QuotaAssignment"}
        assert json.loads((folder(written, when) / "manifest.json").read_text())[
            "extracted_at"
        ] == datetime(when.year, when.month, when.day, 23, tzinfo=UTC).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )


def test_the_store_loads_the_quota_objects_across_extracts(written):
    store = load([folder(written, w) for w in DATES])
    got = dict(
        store.con.execute(
            "SELECT object, count(*) FROM extract_object GROUP BY 1"
        ).fetchall()
    )
    assert {"QuotaSeat", "QuotaPlan", "QuotaAssignment"} <= set(got)
