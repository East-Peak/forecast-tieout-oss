"""The per-deal forecast of the screen document: monthly arrays for the open deals the model covers, and a stated status
for the ones it does not. Hand-built expectations only."""

from types import SimpleNamespace

import numpy as np

from engine.harness.planning.engine import OpenDealExpectation
from engine.harness.scripts import overview_data as od

MONTHS = ["2025-08", "2025-09", "2025-10"]


def expectation(**over):
    """Three open deals: one on its stage and age cell, one on the lane's creation curve with an imputed amount, one with no curve."""
    base = {
        "deal_id": ("A", "B", "C"),
        "lane": np.array([0, 0, 1]),
        "win_prob": np.array([[0.1, 0.2, 0.0], [0.05, 0.0, 0.0], [0.0, 0.0, 0.0]]),
        "expected_bookings": np.array(
            [[1000.0, 2000.0, 0.0], [250.0, 0.0, 0.0], [0.0, 0.0, 0.0]]
        ),
        "amount_imputed": np.array([False, True, False]),
        "win_prob_after_reopen": np.array(
            [[0.0, 0.01, 0.0], [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]]
        ),
        "expected_bookings_after_reopen": np.array(
            [[0.0, 100.0, 0.0], [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]]
        ),
        "curve_source": ("cell", "creation", "none"),
    }
    return OpenDealExpectation(**{**base, **over})


def by_id(block):
    return {d["id"]: d for d in block["deals"]}


def test_a_supported_deal_carries_its_monthly_chance_and_cents_and_the_basis_of_its_curve():
    block = od.deal_forecast_block(expectation(), MONTHS)
    a = by_id(block)["A"]
    assert block["months"] == MONTHS
    assert (
        a["status"] == "supported"
        and a["basis"] == "cell"
        and a["amount_imputed"] is False
    )
    assert a["win_probability"] == [0.1, 0.2, 0.0]
    assert a["expected_cents"] == [100000, 200000, 0]
    assert a["reopen_win_probability"] == [0.0, 0.01, 0.0]
    assert a["reopen_expected_cents"] == [0, 10000, 0]


def test_a_deal_on_the_creation_curve_with_an_imputed_amount_says_both():
    b = by_id(od.deal_forecast_block(expectation(), MONTHS))["B"]
    assert (
        b["basis"] == "creation"
        and b["amount_imputed"] is True
        and b["status"] == "supported"
    )
    assert "reopen_win_probability" not in b  # no reopening path: nothing to show


def test_a_deal_the_model_does_not_cover_is_listed_unsupported_with_no_arrays_and_a_reason():
    c = by_id(od.deal_forecast_block(expectation(), MONTHS))["C"]
    assert c["status"] == "unsupported" and c["basis"] is None
    assert "win_probability" not in c and "expected_cents" not in c
    assert "no incidence curve" in c["reason"]


def test_every_open_deal_is_listed_once_and_the_counts_say_how_many_of_each_kind():
    block = od.deal_forecast_block(expectation(), MONTHS)
    assert [d["id"] for d in block["deals"]] == ["A", "B", "C"]
    assert block["counts"] == {
        "deals": 3,
        "supported": 2,
        "unsupported": 1,
        "amount_imputed": 1,
    }
    assert set(block["bases"]) == {"cell", "creation"}


def test_cents_are_whole_numbers_rounded_from_dollars():
    exp = expectation(
        expected_bookings=np.array(
            [[0.004, 12.345, 0.0], [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]]
        )
    )
    assert by_id(od.deal_forecast_block(exp, MONTHS))["A"]["expected_cents"] == [
        0,
        1234,
        0,
    ]


def test_a_run_with_no_per_deal_expectation_has_none_to_export():
    block = od.deal_forecast_block(None, MONTHS)
    assert block["status"] == "unavailable" and "reason" in block


# ---- the document's checks -----------------------------------------------------------------------


def rows_for(block, fiscal=("2025-08", "2025-09")):
    """Deal rows as the deals block states them: the run's fiscal-year sums over the months in `fiscal`."""
    ahead = [i for i, m in enumerate(block["months"]) if m in fiscal]
    out = []
    for d in block["deals"]:
        row = {"id": d["id"]}
        if d["status"] == "supported":
            row["expected_cents_fiscal_year"] = sum(d["expected_cents"][i] + d.get("reopen_expected_cents", [0] * 3)[i] for i in ahead)  # fmt: skip
            row["win_probability_fiscal_year"] = sum(d["win_probability"][i] + d.get("reopen_win_probability", [0] * 3)[i] for i in ahead)  # fmt: skip
        else:
            row["expected_cents_fiscal_year"], row["win_probability_fiscal_year"] = (
                0,
                0.0,
            )
        out.append(row)
    return out


def failed(rows):
    return {
        r["name"]
        for r in rows
        if r["compared"] and abs(r["left"] - r["right"]) > r["tolerance"]
    }


def test_the_forecast_agrees_with_the_deal_rows_beside_it():
    block = od.deal_forecast_block(expectation(), MONTHS)
    rows = od.deal_forecast_comparisons(block, rows_for(block), ["2025-08", "2025-09"])
    assert failed(rows) == set()
    assert all(
        r["compared"] for r in rows if "open_book" not in r["name"]
    )  # no run's figure was given here


def test_a_month_missing_from_a_deal_or_a_deal_missing_from_the_rows_is_caught():
    block = od.deal_forecast_block(expectation(), MONTHS)
    block["deals"][0]["win_probability"].pop()
    assert "deal_forecast_every_supported_deal_has_a_value_for_every_month" in failed(od.deal_forecast_comparisons(block, rows_for(block), ["2025-08"]))  # fmt: skip
    block = od.deal_forecast_block(expectation(), MONTHS)
    assert "deal_forecast_lists_the_open_deal_rows" in failed(od.deal_forecast_comparisons(block, rows_for(block)[:2], ["2025-08"]))  # fmt: skip


def test_cents_that_do_not_sum_to_the_deal_row_and_a_chance_above_one_are_caught():
    block = od.deal_forecast_block(expectation(), MONTHS)
    rows = rows_for(block)
    rows[0]["expected_cents_fiscal_year"] += 50
    assert "deal_forecast_monthly_cents_sum_to_the_deal_rows_fiscal_year" in failed(od.deal_forecast_comparisons(block, rows, ["2025-08", "2025-09"]))  # fmt: skip
    block["deals"][0]["win_probability"][0] = 1.5
    assert "deal_forecast_chances_are_probabilities" in failed(
        od.deal_forecast_comparisons(block, None, [])
    )


def test_rounding_to_a_cent_a_month_is_within_tolerance():
    block = od.deal_forecast_block(expectation(), MONTHS)
    rows = rows_for(block)
    rows[0]["expected_cents_fiscal_year"] += 2  # two months, a cent each
    assert (
        failed(od.deal_forecast_comparisons(block, rows, ["2025-08", "2025-09"]))
        == set()
    )


def test_an_unavailable_block_has_nothing_to_compare():
    assert (
        od.deal_forecast_comparisons(od.deal_forecast_block(None, MONTHS), [], MONTHS)
        == []
    )


def test_each_forecast_comparison_says_whether_it_is_arithmetic_or_a_tie():
    block = od.deal_forecast_block(expectation(), MONTHS)
    rows = od.deal_forecast_comparisons(block, rows_for(block), ["2025-08", "2025-09"])
    assert {r["name"]: r["kind"] for r in rows} == {
        "deal_forecast_counts_add_up": "arithmetic",
        "deal_forecast_every_supported_deal_has_a_value_for_every_month": "arithmetic",
        "deal_forecast_chances_are_probabilities": "arithmetic",
        "deal_forecast_monthly_cents_equal_the_runs_open_book:current_spell": "tie",
        "deal_forecast_monthly_cents_equal_the_runs_open_book:after_reopen": "tie",
        "deal_forecast_lists_the_open_deal_rows": "tie",
        "deal_forecast_monthly_cents_sum_to_the_deal_rows_fiscal_year": "tie",
        "deal_forecast_monthly_chances_sum_to_the_deal_rows_fiscal_year": "tie",
    }
    assert all(r["basis"] for r in rows if r["kind"] == "tie")


# ---- the tie to the run's own open-book figure ---------------------------------------------------


def run_of(current, reopen):
    """A run's (lane, period) dollars of open-deal bookings, and the part from deals that are lost, reopen and win."""
    current, reopen = np.array(current, dtype=float), np.array(reopen, dtype=float)
    return SimpleNamespace(
        bookings_open=current + reopen, bookings_reopen_of_open=reopen
    )


# deals A and B on lane 0 and C on lane 1 in `expectation()`: current spell 1250, 2000, 0 and after reopening 0, 100, 0
RUN = run_of(
    [[1000.0, 1500.0, 0.0], [250.0, 500.0, 0.0]], [[0.0, 100.0, 0.0], [0.0, 0.0, 0.0]]
)


def test_the_runs_open_book_is_its_lane_figures_summed_in_cents_split_into_current_spell_and_reopening():
    assert od.open_book_months(RUN) == {
        "current_cents": [125000, 200000, 0],
        "reopen_cents": [0, 10000, 0],
    }


def test_a_run_with_no_open_book_or_a_figure_that_is_not_a_number_has_none_to_tie_to():
    assert (
        od.open_book_months(
            SimpleNamespace(bookings_open=None, bookings_reopen_of_open=None)
        )
        is None
    )
    assert od.open_book_months(run_of([[float("nan"), 1.0]], [[0.0, 0.0]])) is None


def test_the_monthly_cents_of_the_deals_equal_the_runs_open_book_by_month_current_spell_and_reopening_apart():
    block = od.deal_forecast_block(expectation(), MONTHS, od.open_book_months(RUN))
    assert (
        block["open_book"]["current_cents"] == [125000, 200000, 0]
        and block["open_book"]["basis"]
    )
    rows = od.deal_forecast_comparisons(block, None, [])
    ties = {r["name"]: r for r in rows if "open_book" in r["name"]}
    assert set(ties) == {
        "deal_forecast_monthly_cents_equal_the_runs_open_book:current_spell",
        "deal_forecast_monthly_cents_equal_the_runs_open_book:after_reopen",
    }
    assert all(
        r["kind"] == "tie" and r["basis"] and r["compared"] == 3 for r in ties.values()
    )
    assert failed(rows) == set()


def test_a_month_where_the_deals_and_the_open_book_differ_by_more_than_the_rounding_fails_the_tie():
    run = run_of(
        [[1000.0, 1500.0, 0.0], [250.0, 500.0, 0.0]],
        [[0.0, 100.0, 0.0], [0.0, 0.0, 0.0]],
    )
    run.bookings_open[0, 1] += 5.0  # five dollars the deals do not account for
    block = od.deal_forecast_block(expectation(), MONTHS, od.open_book_months(run))
    assert "deal_forecast_monthly_cents_equal_the_runs_open_book:current_spell" in failed(od.deal_forecast_comparisons(block, None, []))  # fmt: skip
    block = od.deal_forecast_block(expectation(), MONTHS, od.open_book_months(RUN))
    block["open_book"]["reopen_cents"][1] += 1
    assert (
        failed(od.deal_forecast_comparisons(block, None, [])) == set()
    )  # within the named rounding tolerance


def test_the_tolerance_is_half_a_cent_for_each_supported_deal_plus_one_cent_and_is_named():
    block = od.deal_forecast_block(expectation(), MONTHS, od.open_book_months(RUN))
    row = next(
        r
        for r in od.deal_forecast_comparisons(block, None, [])
        if r["name"].endswith("current_spell")
    )
    assert (
        row["tolerance"] == 2
    )  # two supported deals: one cent for them, one for the run's own rounding
    assert "half a cent" in block["open_book"]["tolerance"]


def test_without_the_runs_open_book_the_tie_is_not_compared_not_passed():
    block = od.deal_forecast_block(expectation(), MONTHS)
    ties = [
        r
        for r in od.deal_forecast_comparisons(block, None, [])
        if "open_book" in r["name"]
    ]
    assert ties and all(r["compared"] == 0 for r in ties)
