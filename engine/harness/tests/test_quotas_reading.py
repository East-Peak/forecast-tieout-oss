"""The reading rule: the latest revision recorded at or before the cutoff, per seat-quarter."""

from engine.harness.synth.quotas import (
    holder_quota_cents,
    latest_revision_rows,
    planned_quota_cents,
)
from engine.harness.tests.quotas_support import small_quotas

ROWS = [
    {
        "SeatId": "S1",
        "FiscalQuarter": "Q",
        "Revision": 1,
        "RecordedAt": "2022-06-30T18:00:00Z",
        "PlannedQuotaCents": 100,
        "HolderQuotaCents": 100,
    },
    {
        "SeatId": "S1",
        "FiscalQuarter": "Q",
        "Revision": 2,
        "RecordedAt": "2022-10-14T17:00:00Z",
        "PlannedQuotaCents": 60,
        "HolderQuotaCents": 30,
    },
    {
        "SeatId": "S1",
        "FiscalQuarter": "Q",
        "Revision": 2,
        "RecordedAt": "2022-10-14T17:00:00Z",
        "PlannedQuotaCents": 40,
        "HolderQuotaCents": 0,
    },
    {
        "SeatId": "S2",
        "FiscalQuarter": "Q",
        "Revision": 1,
        "RecordedAt": "2022-06-30T18:00:00Z",
        "PlannedQuotaCents": 7,
        "HolderQuotaCents": 7,
    },
]


def test_the_latest_revision_at_or_before_the_cutoff_is_read_whole():
    got = latest_revision_rows(ROWS, "2022-10-14T17:00:00Z")
    assert [(r["SeatId"], r["Revision"]) for r in got] == [
        ("S1", 2),
        ("S1", 2),
        ("S2", 1),
    ]
    got = latest_revision_rows(ROWS, "2022-10-14T16:59:59Z")
    assert [(r["SeatId"], r["Revision"]) for r in got] == [("S1", 1), ("S2", 1)]


def test_nothing_is_read_before_anything_was_recorded():
    assert latest_revision_rows(ROWS, "2022-06-30T17:59:59Z") == []
    assert planned_quota_cents(ROWS, "2022-06-30T17:59:59Z") == 0
    assert holder_quota_cents(ROWS, "2022-06-30T17:59:59Z") == 0


def test_each_reading_sums_its_own_field_over_the_selected_revisions():
    assert planned_quota_cents(ROWS, "2022-07-01T00:00:00Z") == 107
    assert holder_quota_cents(ROWS, "2022-07-01T00:00:00Z") == 107
    assert (
        planned_quota_cents(ROWS, "2022-11-01T00:00:00Z") == 107
    )  # constant in the year
    assert holder_quota_cents(ROWS, "2022-11-01T00:00:00Z") == 37


def test_at_any_cutoff_each_seat_quarter_has_exactly_one_selected_revision():
    b = small_quotas()
    cutoffs = sorted({r["RecordedAt"] for r in b.assignments})
    cutoffs += ["2022-06-30T23:00:00Z", "2022-09-30T23:00:00Z", "2023-12-31T23:00:00Z"]
    for cutoff in cutoffs:
        got = latest_revision_rows(b.assignments, cutoff)
        pairs = {(r["SeatId"], r["FiscalQuarter"]) for r in got}
        assert pairs == {
            (r["SeatId"], r["FiscalQuarter"])
            for r in b.assignments
            if r["RecordedAt"] <= cutoff
        }
        revs = {(r["SeatId"], r["FiscalQuarter"], r["Revision"]) for r in got}
        assert len(revs) == len(pairs)  # one revision per seat-quarter
        assert all(
            r["Revision"]
            == max(
                x["Revision"]
                for x in b.assignments
                if (x["SeatId"], x["FiscalQuarter"])
                == (r["SeatId"], r["FiscalQuarter"])
                and x["RecordedAt"] <= cutoff
            )
            for r in got
        )
