"""Reading the history block's sources from an evidence store (estate A, a tiny fixture company), and the document's checks."""

import shutil
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import numpy as np
import pytest

from engine.harness.evidence import AsOf, load
from engine.harness.scripts import overview_data as od
from engine.harness.tests.test_evidence_support import ROOT, estate_dirs

D = date.fromisoformat
AS_OF = date(2025, 6, 30)
KNOWN = datetime(2025, 6, 30, 23, 59, 59)


@pytest.fixture(scope="module")
def store():
    return load(estate_dirs())


@pytest.fixture(scope="module")
def sources(store):
    return od.read_sources(store, AS_OF, KNOWN, {})


# ---- finding the extracts without the truth folder -----------------------------------------------


def test_extract_folders_come_from_the_extract_manifests_and_never_touch_the_truth_folder(
    tmp_path,
):
    shutil.copytree(ROOT, tmp_path / "extracts")
    (tmp_path / "truth").mkdir()
    (tmp_path / "truth" / "manifest.json").write_text(
        "not json: reading this would fail"
    )
    (tmp_path / "truth" / "secret.json").write_text("{}")
    found = od.extract_folders(tmp_path, D("2025-05-31"))
    assert [p.parent.name for p in found] == ["extract_2025-04-30"] * len(
        found
    ) and len(found) == 2
    assert {p.name for p in found} == {"salesforce", "people_system"}
    assert len(od.extract_folders(tmp_path, AS_OF)) == 7
    assert od.extract_folders(tmp_path, D("2025-03-01")) == []


# ---- the sources ---------------------------------------------------------------------------------


def test_the_latest_rows_are_the_new_business_opportunities_as_the_record_now_stands(
    sources,
):
    latest = {r.opp: r for r in sources["latest"]}
    assert len(latest) == 8  # the deleted one is in the record too
    assert latest["006FX0000000004"] == od.Latest(
        "006FX0000000004", "Closed Won", D("2025-06-02"), 800000
    )
    assert (
        latest["006FX0000000003"].stage == "Closed Lost"
        and latest["006FX0000000006"].stage == "Proposal"
    )


def test_a_deal_is_open_from_its_creation_until_its_effective_close_date_and_its_amount_is_the_one_on_record_that_day(
    sources,
):
    deals = sources["deals"]
    o4 = deals[
        "006FX0000000004"
    ]  # closed on 05-20 in the CRM, corrected to a 06-02 close date later
    assert o4.status_on(D("2025-04-09")) is None
    assert o4.status_on(D("2025-04-10")) == "open"
    assert o4.status_on(D("2025-06-01")) == "open"
    assert o4.status_on(D("2025-06-02")) == "won"
    assert o4.amount_on(D("2025-05-01")) == 800000
    assert o4.close_on(D("2025-05-01")) == D(
        "2025-06-30"
    )  # the date it was expected to close on then
    assert deals["006FX0000000005"].status_on(D("2025-06-30")) == "deleted"


def test_the_statuses_agree_with_the_evidence_layers_own_open_ids_on_every_day(
    store, sources
):
    day, found = D("2025-04-01"), 0
    while day <= AS_OF:
        asof = AsOf(store, day, KNOWN)
        mine = {i for i, d in sources["deals"].items() if d.status_on(day) == "open"}
        assert mine == set(asof.open_ids()) & set(sources["deals"]), day
        found += len(mine)
        day += timedelta(days=1)
    assert found > 0


def test_the_lane_coverage_a_deal_had_is_the_caller_s_and_missing_means_never_known(
    store,
):
    got = od.read_sources(
        store, AS_OF, KNOWN, {"006FX0000000004": ((D("2025-04-10"), None),)}
    )["deals"]
    assert got["006FX0000000004"].lane_intervals == ((D("2025-04-10"), None),)
    assert got["006FX0000000001"].lane_intervals == ()
    assert not got["006FX0000000001"].lane_known_on(AS_OF)


def days(*xs):
    return np.array(xs, dtype="datetime64[D]")


def test_a_deals_lane_coverage_is_every_interval_in_which_its_lane_was_one_the_model_covers():
    deals = SimpleNamespace(
        lanes=("covered", "also", "other"),
        deal_ids=np.array(["A", "B", "C"]),
        lane_deal=np.array([0, 0, 0, 0, 1, 1, 2]),
        lane_index=np.array([0, 1, 2, 0, 2, 0, 2]),
        lane_valid_from=days(
            "2025-01-01", "2025-02-01", "2025-03-01", "2025-04-01",
            "2025-01-05", "2025-03-01", "2025-01-01",
        ),
    )  # fmt: skip
    got = od.lane_coverage(deals, ["covered", "also"])
    assert got == {
        # covered, then another covered lane (one run), then uncovered, then covered again to the end
        "A": ((D("2025-01-01"), D("2025-03-01")), (D("2025-04-01"), None)),
        "B": ((D("2025-03-01"), None),),
    }  # C never had one


def test_a_deal_that_lost_its_covered_lane_is_with_one_before_and_without_one_after():
    deals = SimpleNamespace(
        lanes=("covered", "other"), deal_ids=np.array(["A"]), lane_deal=np.array([0, 0]),
        lane_index=np.array([0, 1]), lane_valid_from=days("2025-01-01", "2025-03-01"),
    )  # fmt: skip
    got = od.lane_coverage(deals, ["covered"])
    assert got == {"A": ((D("2025-01-01"), D("2025-03-01")),)}
    deal = od.index_deals([("A", D("2025-01-01"), "admission")], [], got)[0]
    assert deal.lane_known_on(D("2025-02-28")) and not deal.lane_known_on(
        D("2025-03-01")
    )
    assert not deal.lane_known_on(D("2024-12-31"))


# ---- the document's checks -----------------------------------------------------------------------


def funnel_of(history):
    """A funnel block whose total row states exactly what the history's days sum to, month by month."""
    months = [m["month"] for m in history["monthly"]]
    total = {
        "admissions": "opportunities_created",
        "won": "won_deals",
        "won_cents": "bookings",
    }
    cells = {}
    for field, stage in total.items():
        by = {m["month"]: m[field] for m in history["monthly"]}
        cells[stage] = {
            "actual": sum(by.values()),
            "monthly": [{"month": m, "actual": by[m]} for m in months],
        }
    return {"window": history["window"], "rows": [{"id": "total", "cells": cells}]}


@pytest.fixture
def block():
    deals = {x.id: x for x in od.index_deals(
        [("a", D("2025-03-01"), "admission"), ("a", D("2025-06-10"), "win"), ("b", D("2025-05-02"), "admission")],
        [("a", D("2025-03-01"), 10000, D("2025-06-10")), ("b", D("2025-05-02"), None, D("2025-07-15"))],
        {"a": ((D("2025-01-01"), None),)},
    )}  # fmt: skip
    return od.history_block(
        {"deals": deals, "admitted": {"a": D("2025-03-01"), "b": D("2025-05-02")},
         "latest": [od.Latest("a", "Closed Won", D("2025-06-10"), 10000)]},
        D("2025-02-01"), D("2025-07-31"),
    )  # fmt: skip


def failing(rows):
    return {r["name"] for r in rows if r["compared"] != 0 and r["left"] != r["right"]}


def test_a_consistent_block_ties_to_the_funnel_and_closes(block):
    rows = od.history_comparisons(block, funnel_of(block))
    assert failing(rows) == set()
    names = {r["name"] for r in rows}
    assert {"history_months_equal_funnel_actual:won_deals", "history_months_equal_funnel_actual:bookings",
            "history_months_equal_funnel_actual:opportunities_created",
            "history_bridge_closes:FY2025 Q2", "history_bridge_endpoints_equal_open_balances:FY2025 Q3"} <= names  # fmt: skip


@pytest.mark.parametrize(
    ("edit", "name"),
    [
        (lambda h, f: h["monthly"][2].update(won=5), "history_months_equal_funnel_actual:won_deals"),
        (lambda h, f: h["weeks"][3].update(admissions=9), "history_weeks_are_sums_of_days:admissions"),
        (lambda h, f: h["monthly"][1].update(admissions=7), "history_months_are_sums_of_days:admissions"),
        (lambda h, f: f["rows"][0]["cells"]["bookings"]["monthly"][3].update(actual=1), "history_months_equal_funnel_actual:bookings"),
        (lambda h, f: h["bridges"][0]["bridge"].update(residual_cents=1), "history_bridge_closes:FY2025 Q2"),
        (lambda h, f: h["bridges"][0]["bridge"]["unexplained"].update(deals=1), "history_bridge_has_no_unexplained_change:FY2025 Q2"),
        (lambda h, f: h["bridges"][1]["bridge"]["closing"].update(face_cents=1), "history_bridge_endpoints_equal_open_balances:FY2025 Q3"),
        (lambda h, f: h["open_balance"]["as_of"].update(count=99), "history_open_balance_at_as_of_equals_last_week_end"),
    ],
)  # fmt: skip
def test_a_broken_block_fails_the_named_check(block, edit, name):
    funnel = funnel_of(block)
    edit(block, funnel)
    assert name in failing(od.history_comparisons(block, funnel))


def test_without_a_funnel_the_funnel_ties_are_not_compared_not_passed(block):
    rows = od.history_comparisons(block, None)
    ties = [r for r in rows if "funnel" in r["name"]]
    assert ties and all(r["compared"] == 0 for r in ties)


def test_a_month_not_yet_closed_is_left_out_of_the_funnel_tie(block):
    funnel = funnel_of(block)
    funnel["rows"][0]["cells"]["won_deals"]["monthly"][-1]["actual"] = (
        None  # July is the part month: the funnel has none
    )
    assert failing(od.history_comparisons(block, funnel)) == set()


def test_history_sources_load_one_store_from_the_extract_folders_and_take_admissions_from_the_funnel_records(
    tmp_path,
):
    shutil.copytree(ROOT, tmp_path / "extracts")
    (tmp_path / "truth").mkdir()
    (tmp_path / "truth" / "manifest.json").write_text("unreadable")
    no_lanes = SimpleNamespace(
        lanes=(), deal_ids=np.array([]), lane_deal=np.array([], dtype=int), lane_index=np.array([], dtype=int),
        lane_valid_from=np.array([], dtype="datetime64[D]"),
    )  # fmt: skip
    records = [{"id": "006FX0000000004", "counted": "2025-04-10", "created": "2025-04-11"},
               {"id": "006FX0000000006", "counted": None, "created": "2025-05-08"}]  # fmt: skip
    got = od.history_sources(tmp_path, AS_OF, records, no_lanes, [])
    assert got["admitted"] == {
        "006FX0000000004": D("2025-04-10"),
        "006FX0000000006": D("2025-05-08"),
    }
    assert (
        len(got["deals"]) == 8 and got["deals"]["006FX0000000004"].lane_intervals == ()
    )
    block = od.history_block(got, D("2025-04-01"), AS_OF)
    assert (
        block["open_balance"]["as_of"]["without_lane"]
        == block["open_balance"]["as_of"]["count"]
    )  # no lanes were given


def kinds(rows):
    return {r["name"].split(":")[0]: r["kind"] for r in rows}


def test_each_history_comparison_says_whether_it_is_arithmetic_or_a_tie_to_a_figure_from_another_path(
    block,
):
    got = kinds(od.history_comparisons(block, funnel_of(block)))
    assert got == {
        "history_weeks_are_sums_of_days": "arithmetic",
        "history_months_are_sums_of_days": "arithmetic",
        "history_months_equal_funnel_actual": "tie",
        "history_year_to_date_equals_funnel_actual": "tie",
        "history_bridge_closes": "arithmetic",
        "history_bridge_has_no_unexplained_change": "arithmetic",
        "history_bridge_endpoints_equal_open_balances": "arithmetic",
        "history_open_balance_at_as_of_equals_last_week_end": "arithmetic",
        "history_open_balance_equals_evidence_open_deals_at_week_end": "tie",
        "history_bridge_deal_lists_equal_their_causes": "arithmetic",
        "history_bridge_each_deal_has_one_cause": "arithmetic",
        "history_bridge_deal_lists_reconcile_entries_and_exits": "arithmetic",
        "history_week_deal_lists_equal_the_weeks_figures": "arithmetic",
        "history_deal_index_resolves_every_listed_deal_once": "arithmetic",
        "history_open_deal_close_dates_give_the_next_quarters_closing_deals": "tie",
    }
    rows = od.history_comparisons(block, funnel_of(block))
    assert all(r["basis"] for r in rows if r["kind"] == "tie")
    assert not any(r["basis"] for r in rows if r["kind"] == "arithmetic")


# ---- the tie to a direct evidence query of the open deals ----------------------------------------


def week_ends(start, end):
    return [b for _, b in od.weeks(start, end)]


def test_the_evidence_open_balances_are_the_evidence_layers_own_open_deals_with_their_amounts_on_that_day(
    store, sources
):
    day = D("2025-06-13")
    got = od.evidence_open_balances(store, [day], KNOWN, set(sources["deals"]))[0]
    asof = AsOf(store, day, KNOWN)
    ids = set(asof.open_ids()) & set(sources["deals"])
    amounts = [asof.field_at("Opportunity", i, "Amount").value for i in sorted(ids)]
    assert got == {"date": "2025-06-13", "count": len(ids), "face_cents": sum(round(float(a) * 100) for a in amounts if a is not None)}  # fmt: skip
    assert got["count"] > 0


def test_this_modules_weekly_open_balance_ties_to_the_evidence_query_on_the_same_population(
    store, sources
):
    start = D("2025-03-01")
    evidence = od.evidence_open_balances(
        store, week_ends(start, AS_OF), KNOWN, set(sources["deals"])
    )
    block = od.history_block(
        {**sources, "admitted": {}, "evidence_open": evidence}, start, AS_OF
    )
    rows = od.history_comparisons(block, None)
    ties = [
        r
        for r in rows
        if r["name"].startswith(
            "history_open_balance_equals_evidence_open_deals_at_week_end"
        )
    ]
    assert {r["name"].split(":")[1] for r in ties} == {"count", "face_cents"}
    assert all(r["kind"] == "tie" and r["basis"] and r["compared"] == len(block["open_balance"]["weeks"]) for r in ties)  # fmt: skip
    assert failing(rows) == set()
    assert max(w["count"] for w in block["open_balance"]["weeks"]) > 0


def test_a_week_whose_open_deals_differ_from_the_evidence_query_fails_the_tie(
    store, sources
):
    start = D("2025-03-01")
    evidence = od.evidence_open_balances(
        store, week_ends(start, AS_OF), KNOWN, set(sources["deals"])
    )
    evidence[3]["count"] += 1
    block = od.history_block(
        {**sources, "admitted": {}, "evidence_open": evidence}, start, AS_OF
    )
    assert "history_open_balance_equals_evidence_open_deals_at_week_end:count" in failing(od.history_comparisons(block, None))  # fmt: skip


def test_without_the_evidence_query_the_tie_is_not_compared_not_passed(block):
    rows = [
        r
        for r in od.history_comparisons(block, None)
        if "evidence_open_deals" in r["name"]
    ]
    assert rows and all(r["compared"] == 0 for r in rows)


def test_history_sources_read_the_evidence_open_balances_of_every_week_end_when_given_the_window_start(
    tmp_path,
):
    shutil.copytree(ROOT, tmp_path / "extracts")
    no_lanes = SimpleNamespace(
        lanes=(), deal_ids=np.array([]), lane_deal=np.array([], dtype=int), lane_index=np.array([], dtype=int),
        lane_valid_from=np.array([], dtype="datetime64[D]"),
    )  # fmt: skip
    start = D("2025-04-01")
    got = od.history_sources(tmp_path, AS_OF, [], no_lanes, [], start)
    assert [w["date"] for w in got["evidence_open"]] == [
        b.isoformat() for b in week_ends(start, AS_OF)
    ]
    assert (
        od.history_sources(tmp_path, AS_OF, [], no_lanes, [])["evidence_open"] is None
    )
