"""The deals behind the history block's figures: each cause of each bridge, the two ends, and each week's activity.

Hand-built deals only. The lists come out of the same pass as the counts and dollars, so these tests hold the two together:
a list that disagreed with its figure would fail here, and in the document's checks."""

from datetime import date

import pytest

from engine.harness.scripts import overview_data as od
from engine.harness.tests.test_overview_history import (
    AS_OF,
    FY_START,
    QUARTER,
    bridge_world,
    deal,
    latest,
    world,
)

D = date.fromisoformat


@pytest.fixture
def bridge():
    return od.quarter_bridge(bridge_world(), QUARTER, D("2025-05-01"), AS_OF)


def causes_with_unexplained(b):
    return [*b["causes"], {"cause": od.UNEXPLAINED, **b["unexplained"]}]


def test_every_cause_lists_exactly_its_deals_and_they_sum_to_its_cents(bridge):
    for c in causes_with_unexplained(bridge):
        assert len(c["items"]) == c["deals"], c["cause"]
        assert sum(i["cents"] for i in c["items"]) == c["cents"], c["cause"]


def test_a_deal_is_listed_under_exactly_one_cause_of_a_bridge(bridge):
    ids = [i["id"] for c in causes_with_unexplained(bridge) for i in c["items"]]
    assert len(ids) == len(set(ids)) > 0


def test_the_two_ends_list_the_priced_deals_that_make_up_their_count_and_face_value(
    bridge,
):
    for end in ("opening", "closing"):
        items = bridge[end]["items"]
        assert len(items) == bridge[end]["count"]
        assert sum(i["face_cents"] for i in items) == bridge[end]["face_cents"]


def test_opening_less_exits_plus_entries_is_closing(bridge):
    opening = {i["id"] for i in bridge["opening"]["items"]}
    closing = {i["id"] for i in bridge["closing"]["items"]}
    moved = {i["id"] for c in causes_with_unexplained(bridge) for i in c["items"]}
    exits, entries = opening - closing, closing - opening
    assert (exits | entries) <= moved
    assert (opening - exits) | entries == closing


def test_each_deals_signed_contribution_is_its_closing_less_its_opening_face_value(
    bridge,
):
    face = lambda end: {i["id"]: i["face_cents"] for i in bridge[end]["items"]}
    before, after = face("opening"), face("closing")
    for c in bridge["causes"]:
        for i in c["items"]:
            assert i["cents"] == after.get(i["id"], 0) - before.get(i["id"], 0)


def test_lists_are_ordered_by_largest_absolute_change_then_id(bridge):
    for c in bridge["causes"]:
        keys = [(-abs(i["cents"]), i["id"]) for i in c["items"]]
        assert keys == sorted(keys)
    for end in ("opening", "closing"):
        keys = [(-i["face_cents"], i["id"]) for i in bridge[end]["items"]]
        assert keys == sorted(keys)


def test_an_unexplained_change_lists_its_deals_too():
    class Odd(od.Deal):  # a status the rules do not know
        def status_on(self, day):
            return "mystery" if day >= D("2025-06-01") else "open"

    odd = Odd("odd", ((D("2025-03-01"), "admission"),), ((D("2025-03-01"), 100, D("2025-07-01")),), ((D("2025-01-01"), None),))  # fmt: skip
    b = od.quarter_bridge({"odd": odd}, QUARTER, D("2025-05-01"), AS_OF)
    assert b["unexplained"]["items"] == [{"id": "odd", "cents": -100}]


# ---- weeks ---------------------------------------------------------------------------------------


def weekly_block():
    deals = world(
        deal("A", [("2025-03-03", "admission")], [("2025-03-03", 100, "2025-04-01")]),
        deal("B", [("2025-03-03", "admission")], [("2025-03-03", None, "2025-04-01")]),
        deal("C", [("2025-03-04", "admission")], [("2025-03-05", 300, "2025-04-01")]),
    )
    return od.history_block(
        {
            "admitted": {"A": D("2025-03-03"), "B": D("2025-03-03"), "C": D("2025-03-04")},
            "latest": [latest("A", "Closed Won", "2025-03-05", 150), latest("B", "Closed Won", "2025-03-05", None),
                       latest("C", "Closed Lost", "2025-03-06", 300), latest("X", "Closed Won", "2025-01-15", 999)],
            "deals": deals,
        },
        FY_START, AS_OF,
    )  # fmt: skip


def test_each_weeks_lists_have_the_counts_and_the_dollars_of_the_week():
    block = weekly_block()
    for w in block["weeks"]:
        for series, count, cents, none in (
            (
                "admissions",
                "admissions",
                "admissions_cents",
                "admissions_without_amount",
            ),
            ("won", "won", "won_cents", "won_without_amount"),
            ("lost", "lost", "lost_cents", "lost_without_amount"),
        ):
            items = w["deals"][series]
            assert len(items) == w[count]
            assert sum(i["cents"] or 0 for i in items) == w[cents]
            assert sum(i["cents"] is None for i in items) == w[none]


def test_a_weeks_lists_name_the_deals_by_their_latest_outcome():
    week = {w["end"]: w for w in weekly_block()["weeks"]}["2025-03-09"]
    assert week["deals"]["admissions"] == [{"id": "A", "cents": 10000}, {"id": "B", "cents": None}, {"id": "C", "cents": None}]  # fmt: skip
    assert week["deals"]["won"] == [
        {"id": "A", "cents": 15000},
        {"id": "B", "cents": None},
    ]
    assert week["deals"]["lost"] == [{"id": "C", "cents": 30000}]


def test_months_do_not_carry_the_lists():
    assert all("deals" not in m for m in weekly_block()["monthly"])


# ---- the index -----------------------------------------------------------------------------------


def referenced(block):
    ids = {
        i["id"] for w in block["weeks"] for lists in w["deals"].values() for i in lists
    }
    for item in block["bridges"]:
        b = item["bridge"]
        ids |= {i["id"] for c in causes_with_unexplained(b) for i in c["items"]}
        ids |= {i["id"] for end in ("opening", "closing") for i in b[end]["items"]}
    return ids


def full_block(**kw):
    deals = bridge_world()
    return od.history_block({"admitted": {"new": D("2025-06-10")}, "latest": [latest("won", "Closed Won", "2025-06-20", 2000)], "deals": deals}, FY_START, AS_OF, **kw)  # fmt: skip


def test_every_referenced_deal_is_in_the_index_once_unless_the_document_already_describes_it():
    block = full_block()
    index = [r["id"] for r in block["deal_index"]]
    assert len(index) == len(set(index)) and set(index) == referenced(block)
    described = {"won", "lost", "up"}
    block = full_block(described=described)
    index = {r["id"] for r in block["deal_index"]}
    assert index == referenced(block) - described


def test_an_index_row_carries_what_a_drawer_row_needs_under_the_documents_names():
    lane = "Alpha;source=ABM"
    d = deal(
        "L",
        [("2025-03-01", "admission"), ("2025-06-20", "win")],
        [("2025-03-01", 1000, "2025-06-20")],
    )
    d = od.Deal(d.id, d.events, d.points, d.lane_intervals, lane)
    block = od.history_block({"admitted": {}, "latest": [latest("L", "Closed Won", "2025-06-20", 1000)], "deals": {"L": d}}, FY_START, AS_OF, segment=lambda s: s.split(";")[0])  # fmt: skip
    assert block["deal_index"] == [
        {"id": "L", "segment": "Alpha", "source_lane": lane, "status": "won", "created": "2025-03-01",
         "close_date": "2025-06-20", "amount_cents": 100000}
    ]  # fmt: skip


def test_an_unknown_lane_is_null_not_invented():
    row = {r["id"]: r for r in full_block()["deal_index"]}["new"]
    assert row["segment"] is None and row["source_lane"] is None


def test_the_open_deals_close_dates_as_known_at_the_as_of_date_are_readable_for_the_documents_rows():
    deals = bridge_world()
    assert od.close_dates(deals, AS_OF)["up"] == "2025-07-10"
    assert od.close_dates(deals, AS_OF)["unknown"] is None
    assert od.close_dates(deals, D("2025-03-02"))["known"] is None


def test_the_open_deals_with_a_close_date_next_quarter_are_the_next_quarters_closing_population():
    deals = bridge_world()
    block = full_block()
    ahead = block["bridges"][1]
    dates = od.close_dates(deals, AS_OF)
    rows = [
        {"id": i, "close_date": dates[i]}
        for i, d in deals.items()
        if d.status_on(AS_OF) == "open"
    ]
    wanted = {r["id"] for r in rows if r["close_date"] and ahead["quarter"]["start"] <= r["close_date"] <= ahead["quarter"]["end"]}  # fmt: skip
    assert wanted == {i["id"] for i in ahead["bridge"]["closing"]["items"]} | set(ahead["bridge"]["without_amount"]["deals"]) and wanted  # fmt: skip
    tie = {r["name"]: r for r in od.history_comparisons(block, None, set(), rows)}["history_open_deal_close_dates_give_the_next_quarters_closing_deals"]  # fmt: skip
    assert tie["left"] == 0 and tie["compared"] == len(rows)
    rows[0] = {**rows[0], "close_date": "2000-01-01"}
    rows.append({"id": "ghost", "close_date": ahead["quarter"]["start"]})
    broken = {r["name"]: r for r in od.history_comparisons(block, None, set(), rows)}["history_open_deal_close_dates_give_the_next_quarters_closing_deals"]  # fmt: skip
    assert broken["left"] > 0


def test_the_latest_lane_of_each_deal_is_the_last_row_of_its_lane_history():
    from types import SimpleNamespace

    import numpy as np

    obs = SimpleNamespace(
        deal_ids=np.array(["a", "b"]), lanes=("X;1", "Y;2"), lane_deal=np.array([0, 0, 1]), lane_index=np.array([0, 1, 0]),
        lane_valid_from=np.array(["2025-01-01", "2025-03-01", "2025-02-01"], dtype="datetime64[D]"),
    )  # fmt: skip
    assert od.latest_lanes(obs) == {"a": "Y;2", "b": "X;1"}


TIE = "history_open_deal_close_dates_give_the_next_quarters_closing_deals"


def lane_less_world():
    """The bridge world with two next-quarter deals that have no known lane: the open book would not list them."""
    deals = bridge_world()
    for oid in ("steady", "out"):
        d = deals[oid]
        deals[oid] = od.Deal(d.id, d.events, d.points, ())
    return deals


def next_quarter_rows(block, deals, skip=()):
    ahead = block["bridges"][1]
    dates = od.close_dates(deals, AS_OF)
    return [{"id": i, "close_date": dates[i]} for i, d in deals.items() if d.status_on(AS_OF) == "open" and i not in skip], ahead  # fmt: skip


def test_the_closing_population_names_the_deals_with_no_known_lane_by_id():
    deals = lane_less_world()
    block = od.history_block(
        {"admitted": {}, "latest": [], "deals": deals}, FY_START, AS_OF
    )
    for item in block["bridges"]:
        closing = item["population"]["closing"]
        assert len(closing["without_lane_ids"]) == closing["without_lane"]
    assert set(block["bridges"][0]["population"]["closing"]["without_lane_ids"]) == {
        "steady"
    }
    assert set(block["bridges"][1]["population"]["closing"]["without_lane_ids"]) == {
        "out"
    }


def test_the_close_date_check_is_exact_by_identity_the_closing_ids_are_the_rows_plus_the_lane_less_ids():
    deals = lane_less_world()
    block = od.history_block(
        {"admitted": {}, "latest": [], "deals": deals}, FY_START, AS_OF
    )
    rows, _ = next_quarter_rows(block, deals, skip={"steady", "out"})
    run = lambda b, r: {
        x["name"]: x for x in od.history_comparisons(b, None, set(), r)
    }[TIE]
    assert run(block, rows)["left"] == 0


def test_a_wrong_id_with_the_same_count_fails_the_close_date_check():
    deals = lane_less_world()
    block = od.history_block(
        {"admitted": {}, "latest": [], "deals": deals}, FY_START, AS_OF
    )
    rows, _ = next_quarter_rows(block, deals, skip={"steady", "out"})
    run = lambda b, r: {
        x["name"]: x for x in od.history_comparisons(b, None, set(), r)
    }[TIE]
    assert run(block, rows)["left"] == 0
    closing = block["bridges"][1]["population"]["closing"]
    assert closing["without_lane_ids"] == ["out"]
    closing["without_lane_ids"] = [
        "steady"
    ]  # one id, as the count says, but not the deal the book left out
    assert (
        closing["without_lane"] == len(closing["without_lane_ids"])
        and run(block, rows)["left"] > 0
    )
    closing["without_lane_ids"] = []  # fewer left out than the book dropped
    assert run(block, rows)["left"] > 0


def test_the_close_date_check_is_a_tie_only_on_the_id_population_and_says_so():
    block = full_block()
    row = {r["name"]: r for r in od.history_comparisons(block, None, set(), [])}[TIE]
    assert row["kind"] == "tie"
    assert "same call" in row["basis"] and "not independent" in row["basis"]


def test_the_index_status_is_the_commercial_status_so_a_closed_row_without_a_usable_close_date_is_open():
    no_date = od.Deal(
        "nd",
        ((D("2025-03-01"), "admission"),),
        ((D("2025-03-01"), 100, None),),
        (),
        "A;s",
    )
    late = od.Deal("late", ((D("2025-03-01"), "admission"),), ((D("2025-03-01"), 100, D("2025-09-01")),), (), "A;s")  # fmt: skip
    rows = [latest("nd", "Closed Won", "2025-03-01", 100)._replace(close_date=None), latest("late", "Closed Lost", "2025-09-01", 100)]  # fmt: skip
    got = {
        r["id"]: r
        for r in od.deal_index(
            ["nd", "late"], {"nd": no_date, "late": late}, rows, AS_OF
        )
    }
    assert got["nd"]["status"] == "open" and got["late"]["status"] == "open"
    assert (
        "commercial status" in od.DEAL_INDEX_BASIS
        and "not the latest recorded CRM stage" in od.DEAL_INDEX_BASIS
    )


def test_the_index_basis_says_the_lane_is_governed_attribution_and_null_means_unknown_or_outside_the_model():
    basis = od.DEAL_INDEX_BASIS
    assert (
        "governed attribution" in basis
        and "unknown or outside the model's coverage" in basis
    )
