"""Contemporaneous mode: what the business believed at T, knowing only what was recorded by K = end of T.

1. No future leakage: at an extract date, the Snapshot is unchanged when every later extract is
   removed from the store's inputs. (Off an extract date, rows whose own timestamp precedes K but
   that arrive in a later extract are knowledge at K by design, so the test is made at extract dates.)
2. Month-over-month: for months closed before both dates, a later Snapshot differs from an earlier
   one only through restatements the evidence engine can name: MQL dates entered in arrears and
   bookings amended or re-dated after the close (the as-of API's own counts say by how much), and,
   off an extract date, records the earlier K could not yet see.
"""

import calendar
from datetime import date

import pytest

from engine.harness.evidence import AsOf, bookings_by_month, load, mql_count
from engine.harness.evidence.snapshot_builder import build_snapshot
from engine.harness.tests.test_snapshot_builder_support import (
    catalog,
    company,
    same_snapshot,
)

CASES = [("demand_limited", 1), ("capacity_constrained", 2)]
EXTRACT_DAYS = [date(2025, 1, 24), date(2025, 2, 28), date(2025, 3, 31)]
RESTATED = {"mqls", "bookings_cents"}


def day_of(folder) -> date:
    return date.fromisoformat(folder.parent.name[len("extract_") :])


_BUILT: dict = {}


def contemporaneous(co, t):
    key = (co.variant, co.seed, t)
    if key not in _BUILT:
        _BUILT[key] = build_snapshot(co.store, catalog(), t, mode="contemporaneous")
    return _BUILT[key]


def test_removing_every_extract_after_k_changes_nothing_at_an_extract_date():
    co = company("capacity_constrained", 2, True)
    for t in EXTRACT_DAYS[1:]:
        until = load([f for f in co.folders if day_of(f) <= t])
        full, cut = (
            contemporaneous(co, t),
            build_snapshot(until, catalog(), t, mode="contemporaneous"),
        )
        assert same_snapshot(full, cut) == [], t


def test_the_leakage_test_would_notice_a_leak():
    """A read that used the later extracts (K = the last one, "reconstructed") is not the cut store's."""
    co = company("capacity_constrained", 2, True)
    t = EXTRACT_DAYS[1]
    until = load([f for f in co.folders if day_of(f) <= t])
    leaky = build_snapshot(co.store, catalog(), t, mode="reconstructed")
    assert (
        same_snapshot(
            leaky, build_snapshot(until, catalog(), t, mode="contemporaneous")
        )
        != []
    )


def closed_months(a, first: date, second: date):
    """Months whose last day is on or before both dates."""
    both = min(first, second)
    return [
        m
        for m in a.months
        if date(int(m[:4]), int(m[5:]), calendar.monthrange(int(m[:4]), int(m[5:]))[1])
        <= both
    ]


def lane_totals(snapshot, name, month):
    return int(getattr(snapshot, name).values[:, snapshot.months.index(month)].sum())


@pytest.mark.parametrize("variant,seed", CASES)
def test_closed_months_restate_only_through_named_arrears_and_amendments(variant, seed):
    co = company(variant, seed, True)
    early, late = EXTRACT_DAYS[1], EXTRACT_DAYS[2]
    a, b = contemporaneous(co, early), contemporaneous(co, late)
    months = closed_months(a, early, late)
    assert len(months) >= 12
    differing = set()
    for name in (
        "leads",
        "arrivals",
        "admissions",
        "queue_end",
        "opportunities_created",
        "wins",
        "losses",
        "deleted",
        "reopened",
        "open_end",
        "mqls",
        "bookings_cents",
    ):
        for lane in a.lanes:
            if lane not in b.lanes:
                continue
            for m in months:
                x = getattr(a, name).values[a.lanes.index(lane), a.months.index(m)]
                y = getattr(b, name).values[b.lanes.index(lane), b.months.index(m)]
                if x != y:
                    differing.add(name)
    assert differing <= RESTATED, differing
    first, second = (
        AsOf.contemporaneous(co.store, early),
        AsOf.contemporaneous(co.store, late),
    )
    for m in months:
        want_bookings = (
            bookings_by_month(second, m).total_cents
            - bookings_by_month(first, m).total_cents
        )
        want_mqls = mql_count(second, m) - mql_count(first, m)
        assert (
            lane_totals(b, "bookings_cents", m) - lane_totals(a, "bookings_cents", m)
            == want_bookings
        ), m
        assert lane_totals(b, "mqls", m) - lane_totals(a, "mqls", m) == want_mqls, m
    assert differing, "this seed should restate something"


def test_off_an_extract_date_the_difference_is_records_the_earlier_k_could_not_see():
    co = company("capacity_constrained", 2, True)
    early, late = date(2025, 1, 31), EXTRACT_DAYS[1]
    a, b = contemporaneous(co, early), contemporaneous(co, late)
    months = closed_months(a, early, late)
    arrived = co.store.con.execute(
        """SELECT count(*) FROM records_known('Lead', 'CreatedDate', ?)
           WHERE created_at <= ? AND known_since > ?""",
        [
            AsOf.contemporaneous(co.store, late).k,
            AsOf.contemporaneous(co.store, early).day_end,
            AsOf.contemporaneous(co.store, early).k,
        ],
    ).fetchone()[0]
    assert arrived > 0
    restated = sum(
        lane_totals(b, "leads", m) - lane_totals(a, "leads", m) for m in months
    )
    assert restated == arrived


def test_a_known_at_instant_is_the_same_as_the_end_of_the_day_in_contemporaneous_mode():
    from datetime import datetime

    co = company("demand_limited", 1, True)
    t = EXTRACT_DAYS[1]
    by_mode = contemporaneous(co, t)
    by_instant = build_snapshot(
        co.store, catalog(), t, known_at=datetime(2025, 2, 28, 23, 59, 59)
    )
    assert same_snapshot(by_mode, by_instant) == []
    with pytest.raises(ValueError, match="known_at or mode"):
        build_snapshot(
            co.store, catalog(), t, known_at=datetime(2025, 2, 28), mode="reconstructed"
        )
