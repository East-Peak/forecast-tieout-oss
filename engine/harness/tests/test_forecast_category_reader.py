"""The knowledge-time reader of the category history: a row is known from its own CreatedDate, not
from the extract that first carried it."""

from datetime import UTC, date, datetime, timedelta

import pytest

from engine.harness.evidence import load
from engine.harness.evidence.forecast_category_reader import read_categories
from engine.harness.synth.records import write_extracts
from engine.harness.tests.sales_org_support import small_company

DATES = [date(2022, 8, 31), date(2022, 9, 30), date(2022, 10, 31)]


def stamp(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    out = tmp_path_factory.mktemp("category_reader")
    folders = write_extracts(small_company(), out, DATES)
    store = load([s for f in folders for s in sorted(f.iterdir()) if s.is_dir()])
    return store


def test_an_event_between_two_extracts_is_known_after_the_event_not_after_the_extract(
    world,
):
    first, second = (
        datetime(d.year, d.month, d.day, 23, tzinfo=UTC) for d in DATES[:2]
    )
    rows = world.con.execute(
        """SELECT h."OpportunityId", h."NewValue", strftime(h."CreatedDate", '%Y-%m-%dT%H:%M:%SZ')
           FROM "raw_OpportunityForecastCategoryHistory" h
           JOIN extract e USING (extract_id)
           WHERE h."CreatedDate" > ? AND h."CreatedDate" < ? AND e.extracted_at = ?""",
        [
            first.replace(tzinfo=None),
            second.replace(tzinfo=None),
            second.replace(tzinfo=None),
        ],
    ).fetchall()
    assert rows
    opp, new, created = rows[0]
    cutoff = stamp(created)
    assert first < cutoff < second
    assert read_categories(world, cutoff)[opp] == new


def test_the_replay_at_each_extract_date_equals_the_current_object_of_that_extract(
    world,
):
    for d in DATES:
        at = datetime(d.year, d.month, d.day, 23, tzinfo=UTC)
        current = dict(
            world.con.execute(
                """SELECT c."OpportunityId", c."Category"
                   FROM "raw_OpportunityForecastCategory" c JOIN extract e USING (extract_id)
                   WHERE e.extracted_at = ?""",
                [at.replace(tzinfo=None)],
            ).fetchall()
        )
        assert current
        replay = read_categories(world, at)
        assert {k: replay[k] for k in current} == current


def test_a_cutoff_before_an_event_does_not_see_it(world):
    first = datetime(2022, 8, 31, 23, tzinfo=UTC)
    assert all(
        v in {"Pipeline", "Best Case", "Commit", "Closed", "Omitted"}
        for v in read_categories(world, first).values()
    )
    assert read_categories(world, datetime(2000, 1, 1, tzinfo=UTC)) == {}


def test_just_before_an_event_the_earlier_category_stands(world):
    row = world.con.execute(
        """SELECT "OpportunityId", "OldValue", "CreatedDate" FROM "raw_OpportunityForecastCategoryHistory"
           WHERE "OldValue" IS NOT NULL LIMIT 1"""
    ).fetchone()
    opp, old, created = row
    just_before = created.replace(tzinfo=UTC) - timedelta(seconds=1)
    assert read_categories(world, just_before)[opp] == old
