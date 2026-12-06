"""The per-deal forecast of the screen document: monthly arrays for the open deals the model covers, and a stated status
for the ones it does not. Hand-built expectations only."""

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
