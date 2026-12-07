"""The history and per-deal forecast blocks as the screen document carries them: wiring, checks and the schema version."""

import copy
from datetime import date
from types import SimpleNamespace

import numpy as np
import pytest

from engine.harness.planning.engine import OpenDealExpectation
from engine.harness.scripts import overview_data as od
from engine.harness.scripts import screen_data
from engine.harness.tests.test_screen_data import (
    BOOK,
    SOURCES,
    evidence_input,
    explore_input,
    meta,
    small_bridge,
)

D = date.fromisoformat


def sources():
    adm = [
        ("a", D("2025-03-01"), "admission"),
        ("b", D("2025-05-02"), "admission"),
        ("a", D("2025-06-10"), "win"),
    ]
    points = [
        ("a", D("2025-03-01"), 10000, D("2025-06-10")),
        ("b", D("2025-05-02"), 5000, D("2025-09-15")),
    ]
    return {
        "deals": {
            x.id: x
            for x in od.index_deals(adm, points, {"a": ((D("2025-01-01"), None),)})
        },
        "admitted": {"a": D("2025-03-01"), "b": D("2025-05-02")},
        "latest": [od.Latest("a", "Closed Won", D("2025-06-10"), 10000)],
    }


def expectation():
    zero = np.zeros((2, 3))
    return OpenDealExpectation(
        ("p1", "p2"), np.array([0, 0]), np.array([[0.1, 0.2, 0.0], [0.0] * 3]), np.array([[100.0, 200.0, 0.0], [0.0] * 3]),
        np.array([False, False]), zero, zero, ("cell", "none"),
    )  # fmt: skip


def doc(**over):
    explore = explore_input(history=sources(), deal_forecast=od.deal_forecast_block(expectation(), ["2025-08", "2025-09", "2025-10"]), **over)  # fmt: skip
    return screen_data.assemble(
        meta(), small_bridge(), BOOK, evidence_input(), SOURCES, explore
    )


def test_the_document_carries_the_history_and_the_per_deal_forecast_at_schema_nine():
    d = doc()
    assert d["schema_version"] == screen_data.SCHEMA_VERSION == 11
    assert (
        d["history"]["scope"] == "new-business"
        and d["history"]["window"]["as_of"] == d["meta"]["as_of"]
    )
    assert d["history"]["window"]["start"] == f"{d['meta']['fiscal_year']}-02-01"
    assert d["deal_forecast"]["counts"] == {
        "deals": 2,
        "supported": 1,
        "unsupported": 1,
        "amount_imputed": 0,
    }


def test_the_history_checks_run_and_pass_and_the_funnel_ties_are_skipped_when_there_is_no_funnel():
    d = doc()
    names = {c["name"]: c for c in d["checks"]}
    assert names["history_bridge_closes:FY2025 Q2"]["status"] == "ok"
    assert names["history_weeks_are_sums_of_days:won"]["status"] == "ok"
    assert names["history_months_equal_funnel_actual:won_deals"]["status"] == "skipped"
    assert names["deal_forecast_chances_are_probabilities"]["status"] == "ok"
    assert not screen_data.blocking(d["checks"]), screen_data.blocking(d["checks"])


def test_a_broken_history_fails_its_check_by_name():
    d = doc()
    d["history"]["bridges"][0]["bridge"]["residual_cents"] = 7
    failed = [
        c["name"]
        for c in screen_data.blocking(screen_data.run_checks(copy.deepcopy(d)))
    ]
    assert failed == ["history_bridge_closes:FY2025 Q2"]


def test_without_the_sources_the_new_blocks_are_unavailable_not_empty():
    d = screen_data.assemble(
        meta(), small_bridge(), BOOK, evidence_input(), SOURCES, explore_input()
    )
    assert (
        d["history"]["status"] == "unavailable"
        and d["deal_forecast"]["status"] == "unavailable"
    )
    assert not [
        c for c in d["checks"] if c["name"].startswith(("history_", "deal_forecast_"))
    ]


def test_a_tie_is_an_independent_check_and_an_arithmetic_check_is_document_consistency():
    names = {c["name"]: c for c in doc()["checks"]}
    assert names["history_bridge_closes:FY2025 Q2"]["kind"] == screen_data.CONSISTENCY
    assert (
        names["history_weeks_are_sums_of_days:won"]["kind"] == screen_data.CONSISTENCY
    )
    assert (
        names["history_months_equal_funnel_actual:won_deals"]["kind"]
        == screen_data.INDEPENDENT
    )
    assert (
        names["deal_forecast_chances_are_probabilities"]["kind"]
        == screen_data.CONSISTENCY
    )


def test_the_runs_open_book_tie_runs_in_the_document_and_a_wrong_figure_fails_it_by_name():
    run = SimpleNamespace(
        bookings_open=np.array([[100.0, 200.0, 0.0]]),
        bookings_reopen_of_open=np.zeros((1, 3)),
    )
    months = ["2025-08", "2025-09", "2025-10"]
    forecast = od.deal_forecast_block(expectation(), months, od.open_book_months(run))
    d = screen_data.assemble(
        meta(), small_bridge(), BOOK, evidence_input(), SOURCES,
        explore_input(history=sources(), deal_forecast=forecast),
    )  # fmt: skip
    tie = {c["name"]: c for c in d["checks"]}[
        "deal_forecast_monthly_cents_equal_the_runs_open_book:current_spell"
    ]
    assert tie["status"] == "ok" and tie["kind"] == screen_data.INDEPENDENT
    d["deal_forecast"]["open_book"]["current_cents"][0] += 500
    failed = [
        c["name"]
        for c in screen_data.blocking(screen_data.run_checks(copy.deepcopy(d)))
    ]
    assert failed == [
        "deal_forecast_monthly_cents_equal_the_runs_open_book:current_spell"
    ]


# ---- the deals behind the figures ----------------------------------------------------------------


def test_the_open_deal_rows_carry_the_crm_close_date_as_known_at_the_as_of_date():
    deals = od.index_deals(
        [("p1", D("2025-03-01"), "admission"), ("p2", D("2025-03-01"), "admission")],
        [("p1", D("2025-03-01"), 1500, D("2025-09-15")), ("p2", D("2025-03-01"), 2500, None)],
        {},
    )  # fmt: skip
    d = doc_with({x.id: x for x in deals})
    rows = {r["id"]: r for r in d["deals"]["open"]}
    assert rows["p1"]["close_date"] == "2025-09-15" and rows["p2"]["close_date"] is None
    assert "close_date" in d["deals"]["definitions"]
    assert "close_date" not in d["deals"]["closed_won"][0]


def doc_with(deals):
    history = {**sources(), "deals": {**sources()["deals"], **deals}}
    return screen_data.assemble(meta(), small_bridge(), BOOK, evidence_input(), SOURCES, explore_input(history=history))  # fmt: skip


def deal_list_checks(d):
    return {
        c["name"]: c
        for c in d["checks"]
        if "deal_list" in c["name"]
        or "deal_index" in c["name"]
        or "one_cause" in c["name"]
        or "open_deal_close" in c["name"]
    }


def test_the_deal_list_checks_run_and_pass_with_the_right_kinds():
    d = doc()
    checks = deal_list_checks(d)
    assert {
        "history_bridge_deal_lists_equal_their_causes:FY2025 Q2",
        "history_bridge_each_deal_has_one_cause:FY2025 Q2",
        "history_bridge_deal_lists_reconcile_entries_and_exits:FY2025 Q2",
        "history_week_deal_lists_equal_the_weeks_figures",
        "history_deal_index_resolves_every_listed_deal_once",
        "history_open_deal_close_dates_give_the_next_quarters_closing_deals",
    } <= set(checks)
    assert all(c["status"] == "ok" for c in checks.values()), checks
    tie = checks["history_open_deal_close_dates_give_the_next_quarters_closing_deals"]
    assert tie["kind"] == screen_data.INDEPENDENT
    assert (
        checks["history_week_deal_lists_equal_the_weeks_figures"]["kind"]
        == screen_data.CONSISTENCY
    )


@pytest.mark.parametrize(
    ("edit", "name"),
    [
        (lambda h: h["bridges"][0]["bridge"]["causes"][0]["items"].pop(), "history_bridge_deal_lists_equal_their_causes:FY2025 Q2"),
        (lambda h: next(w for w in h["weeks"] if w["deals"]["admissions"])["deals"]["admissions"].pop(), "history_week_deal_lists_equal_the_weeks_figures"),
        (lambda h: h.update(deal_index=[]), "history_deal_index_resolves_every_listed_deal_once"),
    ],
)  # fmt: skip
def test_a_list_that_disagrees_with_its_figure_fails_its_check_by_name(edit, name):
    d = doc()
    edit(d["history"])
    failed = {
        c["name"]
        for c in screen_data.blocking(screen_data.run_checks(copy.deepcopy(d)))
    }
    assert name in failed
