"""build_deal_observations on golden estate A, against hand-derived answers (see expected.yaml).

Estate A at T = 2025-06-30, K = the last extract: eight new-business deals. O1, O2, O4 and O7 won,
O3 lost, O5 was deleted (it vanished from the 06-30 extract while still in Discovery), O6 is open, and O8
lost on 04-22 and was reopened on 05-14 (a second selling spell). Wins and losses are dated by the
observed closing transition; the CloseDate field is kept apart (O2 closed 05-06 with CloseDate 04-25).
"""

from datetime import date

import numpy as np
import pytest

from engine.harness.contract.snapshot import DELETED, LOST, OPEN, WON
from engine.harness.evidence.deal_observations import build_deal_observations

T = date(2025, 6, 30)
D = np.datetime64


@pytest.fixture(scope="module")
def deals(estate, cat):
    return build_deal_observations(estate, cat, T, mode="reconstructed")


def spells_of(deals, n):
    i = list(deals.deal_ids).index(f"006FX000000000{n}")
    return [
        (
            int(s),
            str(a),
            None if np.isnat(b) else str(b),
            int(o),
            None if np.isnat(c) else str(c),
        )
        for s, a, b, o, c in deals.spells(i)
    ]


def test_every_new_business_deal_is_a_row_in_id_order(deals):
    assert list(deals.deal_ids) == [
        f"006FX000000000{n}" for n in (1, 2, 3, 4, 5, 6, 7, 8)
    ]


@pytest.mark.parametrize(
    "n,expected",
    [
        (1, [(1, "2025-01-20", "2025-03-14", WON, "2025-03-14")]),
        (
            2,
            [(1, "2025-02-03", "2025-05-06", WON, "2025-04-25")],
        ),  # closed 05-06, CloseDate 04-25
        (3, [(1, "2025-03-12", "2025-05-12", LOST, "2025-05-12")]),
        (
            4,
            [(1, "2025-04-10", "2025-05-20", WON, "2025-06-02")],
        ),  # CloseDate corrected later
        (
            5,
            [(1, "2025-04-08", "2025-06-30", DELETED, None)],
        ),  # censored at the first extract lacking it
        (6, [(1, "2025-05-08", None, OPEN, None)]),
        (7, [(1, "2025-05-02", "2025-06-05", WON, "2025-05-25")]),
        (
            8,
            [
                (1, "2025-03-20", "2025-04-22", LOST, "2025-04-22"),
                (2, "2025-05-14", None, OPEN, None),  # the reopening starts spell 2
            ],
        ),
    ],
)
def test_selling_spells_have_the_hand_derived_outcomes_and_dates(deals, n, expected):
    assert spells_of(deals, n) == expected


def test_the_end_of_a_closed_spell_is_when_it_was_recorded(deals):
    i = list(deals.deal_ids).index("006FX0000000002")
    row = np.flatnonzero(deals.spell_deal == i)[0]
    assert deals.spell_end_recorded_at[row] == D("2025-05-06T16:00:00")


def test_transitions_carry_effective_and_recorded_clocks(deals):
    i = list(deals.deal_ids).index("006FX0000000001")
    stages, effective = deals.transitions(i)
    assert [deals.stages[s] for s in stages] == [
        "Discovery",
        "Proposal",
        "Negotiation",
        "Closed Won",
    ]
    assert str(effective[-1]) == "2025-03-14T16:00:00"
    rows = deals.transition_deal == i
    assert (deals.transition_recorded[rows] >= deals.transition_effective[rows]).all()


def test_the_stages_run_in_pipeline_order_with_closed_stages_last(deals):
    assert deals.stages == (
        "Discovery",
        "Proposal",
        "Negotiation",
        "Closed Lost",
        "Closed Won",
    )


def test_an_amended_amount_is_a_second_amount_with_its_own_recorded_time(deals):
    i = list(deals.deal_ids).index("006FX0000000001")
    _, cents = deals.amounts(i)
    assert list(cents) == [2_000_000, 2_400_000]
    rows = np.flatnonzero(deals.amount_deal == i)
    assert str(deals.amount_recorded[rows[-1]]) == "2025-05-20T10:00:00"


def test_a_fit_at_a_past_landmark_sees_only_what_was_known_then(deals):
    i = list(deals.deal_ids).index("006FX0000000001")
    _, cents = deals.amounts(i, known_at="2025-04-01T00:00:00")
    assert list(cents) == [2_000_000]
    stages, _ = deals.transitions(i, known_at="2025-03-02T00:00:00")
    assert [deals.stages[s] for s in stages] == ["Discovery", "Proposal", "Negotiation"]


def test_lane_at_creation_follows_the_catalog(deals):
    lanes = {
        "006FX0000000001": "segment=SMB;source=BDR Outbound",
        "006FX0000000002": "segment=Mid-Market;source=Paid",
        "006FX0000000004": "segment=SMB;source=Paid",
        "006FX0000000007": "segment=Mid-Market;source=Paid",
    }
    for opp, lane in lanes.items():
        i = list(deals.deal_ids).index(opp)
        assert deals.lanes[deals.lane_at(i, deals.created[i])] == lane, opp


def test_observation_coverage(deals):
    i = list(deals.deal_ids).index("006FX0000000005")
    assert (
        str(deals.observed_to[i]) == "2025-06-30"
    )  # censored where the deletion shows
    j = list(deals.deal_ids).index("006FX0000000006")
    assert str(deals.observed_from[j]) == "2025-05-08"
    assert deals.stage_history_complete.all()


def test_a_contemporaneous_build_has_not_closed_what_was_closed_later(estate, cat):
    early = build_deal_observations(
        estate, cat, date(2025, 4, 30), mode="contemporaneous"
    )
    assert "006FX0000000006" not in list(early.deal_ids)  # created in May
    i = list(early.deal_ids).index("006FX0000000002")
    assert early.spells(i)[0][3] == OPEN  # its closing was entered on 05-06
