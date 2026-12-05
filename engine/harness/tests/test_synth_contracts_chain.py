"""Decisions 4 and 5 of the contract layer, on hand-computed customers.

The fixture customer: a $12,000.00 new-business win signed 2024-03-01 for 20 seats ($600 a seat).
Term one is [2024-03-01, 2025-03-01): 365 days.
- An upsell of 5 seats closes 2024-12-16, 75 days before the boundary: annual $3,000.00
  (5 x $600), booking round_half_up(300000 x 75 / 365) = 61644 cents.
- The renewal opportunity opens 2024-11-15 (106 days early) at $12,000.00 and is refreshed to
  $15,000.00 when the upsell is entered. What is due is 25 seats, $15,000.00.
"""

from datetime import date

import pytest

from engine.harness.contract.schema import validate_record
from engine.harness.contract.schemas import SCHEMAS
from engine.harness.synth.contracts import (
    Ids,
    Renewal,
    TermFate,
    Upsell,
    Win,
    book_rows,
    build_customer,
    resolve_renewal,
)

SIGNED = date(2024, 3, 1)
WIN = Win("001SY0000000007", "006SY0000000042", "SMB", SIGNED, "2024-03-01T15:00:00Z",
          (("2024-03-01T15:00:00Z", 1_200_000),))  # fmt: skip
UPSELL = Upsell(date(2024, 12, 16), 5, date(2024, 11, 20), "2024-12-16T15:00:00Z")


def owner(day: date) -> str:
    return "005SY0000000099"


def renewal(outcome="flat", seats=0, signed=date(2025, 2, 20), entered=None):
    entered = entered or f"{signed}T15:00:00Z"
    return Renewal(date(2024, 11, 15), outcome, seats, signed, entered)


def build(*fates, win=WIN, quantity=20):
    return build_customer(win, quantity, list(fates), owner, Ids())


def only(rows, **match):
    hits = [r for r in rows if all(r[k] == v for k, v in match.items())]
    assert len(hits) == 1, hits
    return hits[0]


def rows_at(book, at="2026-07-31T23:00:00Z"):
    return book_rows(book, at)


# ---- decision 4: co-termed upsell -------------------------------------------------------


def test_a_co_termed_upsell_prorates_its_booking_and_adds_its_full_annual_value():
    rows = rows_at(build(TermFate(UPSELL, renewal())))
    expansion = only(rows["Opportunity"], Type="Expansion")
    assert expansion["Amount"] == 616.44
    assert expansion["CloseDate"] == "2024-12-16"
    line = only(rows["OpportunityLineItem"], OpportunityId=expansion["Id"])
    assert (line["Movement"], line["Quantity"]) == ("expansion", 5)
    assert (line["Annual_Value"], line["Booking_Amount"]) == (300_000, 61_644)
    assert (line["Start"], line["Boundary"]) == ("2024-12-16", "2025-03-01")
    sub = only(rows["Subscription"], Opportunity_Line=line["Id"])
    assert (sub["Quantity"], sub["Annual_Value"]) == (5, 300_000)
    assert (sub["Start"], sub["Boundary"]) == ("2024-12-16", "2025-03-01")


def test_an_upsell_co_termed_on_the_last_day_books_one_day():
    last = Upsell(date(2025, 2, 28), 5, date(2025, 2, 1), "2025-02-28T15:00:00Z")
    rows = rows_at(build(TermFate(last, None)))
    line = only(rows["OpportunityLineItem"], Movement="expansion")
    assert line["Booking_Amount"] == 822  # round_half_up(300000 x 1 / 365) = 821.9
    assert (line["Start"], line["Boundary"]) == ("2025-02-28", "2025-03-01")


def test_an_upsell_before_the_new_business_amendments_are_settled_is_refused():
    early = Upsell(date(2024, 5, 1), 5, date(2024, 4, 1), "2024-05-01T15:00:00Z")
    with pytest.raises(ValueError, match="upsell"):
        build(TermFate(early, None))


# ---- decision 4: renewal ----------------------------------------------------------------


def test_the_renewal_opportunity_opens_at_what_is_due_and_is_refreshed_by_the_upsell():
    rows = rows_at(build(TermFate(UPSELL, renewal())))
    opp = only(rows["Opportunity"], Type="Renewal")
    images = [
        (h["CreatedDate"], h["StageName"], h["Amount"])
        for h in rows["OpportunityHistory"]
        if h["OpportunityId"] == opp["Id"]
    ]
    assert images == [
        ("2024-11-15T11:00:00Z", "Discovery", 12_000.0),
        ("2024-12-16T15:00:00Z", "Discovery", 15_000.0),
        ("2025-02-20T15:00:00Z", "Closed Won", 15_000.0),
    ]
    assert opp["CreatedDate"] == "2024-11-15T11:00:00Z"


def test_a_flat_renewal_after_an_upsell_is_one_renewal_line_and_no_new_expansion():
    rows = rows_at(build(TermFate(UPSELL, renewal())))
    opp = only(rows["Opportunity"], Type="Renewal")
    lines = [r for r in rows["OpportunityLineItem"] if r["OpportunityId"] == opp["Id"]]
    assert [(r["Movement"], r["Quantity"], r["Annual_Value"], r["Booking_Amount"]) for r in lines] == [
        ("renewal", 25, 1_500_000, 1_500_000)
    ]  # fmt: skip
    assert (lines[0]["Start"], lines[0]["Boundary"]) == ("2025-03-01", "2026-03-01")
    assert opp["Amount"] == 15_000.0 and opp["CloseDate"] == "2025-02-20"


def test_a_renewal_starts_on_the_boundary_and_links_its_predecessor_and_opportunity():
    rows = rows_at(build(TermFate(UPSELL, renewal())))
    first = only(rows["Contract"], Prior_Contract=None)
    second = only(rows["Contract"], Prior_Contract=first["Id"])
    assert (first["Start"], first["Boundary"]) == ("2024-03-01", "2025-03-01")
    assert (second["Start"], second["Boundary"]) == ("2025-03-01", "2026-03-01")
    assert first["Originating_Opportunity"] == WIN.opp_id
    assert (
        second["Originating_Opportunity"]
        == only(rows["Opportunity"], Type="Renewal")["Id"]
    )
    assert (
        second["Term_Months"] == 12 and second["CreatedDate"] == "2025-02-20T15:00:00Z"
    )
    renewed = [r for r in rows["Subscription"] if r["ContractId"] == second["Id"]]
    assert [(r["Quantity"], r["Annual_Value"]) for r in renewed] == [(25, 1_500_000)]


def test_a_renewal_for_more_seats_splits_retained_and_added_seats_into_exclusive_lines():
    rows = rows_at(build(TermFate(UPSELL, renewal("more", 3))))
    opp = only(rows["Opportunity"], Type="Renewal")
    lines = sorted(
        (r["Movement"], r["Quantity"], r["Annual_Value"], r["Booking_Amount"])
        for r in rows["OpportunityLineItem"]
        if r["OpportunityId"] == opp["Id"]
    )
    assert lines == [
        ("expansion", 3, 180_000, 180_000),
        ("renewal", 25, 1_500_000, 1_500_000),
    ]
    assert opp["Amount"] == 16_800.0


def test_a_renewal_for_fewer_seats_is_one_smaller_renewal_line_and_contraction_is_never_a_line():
    rows = rows_at(build(TermFate(UPSELL, renewal("fewer", 5))))
    opp = only(rows["Opportunity"], Type="Renewal")
    lines = [r for r in rows["OpportunityLineItem"] if r["OpportunityId"] == opp["Id"]]
    assert [(r["Movement"], r["Quantity"], r["Annual_Value"]) for r in lines] == [
        ("renewal", 20, 1_200_000)
    ]
    assert opp["Amount"] == 12_000.0


def test_a_lost_renewal_closes_lost_at_what_was_due_with_no_lines_and_no_successor():
    lost = renewal("lost", signed=date(2025, 3, 31), entered="2025-03-31T15:00:00Z")
    rows = rows_at(build(TermFate(UPSELL, lost)))
    opp = only(rows["Opportunity"], Type="Renewal")
    assert (opp["StageName"], opp["Amount"], opp["IsWon"]) == (
        "Closed Lost",
        15_000.0,
        False,
    )
    assert not [
        r for r in rows["OpportunityLineItem"] if r["OpportunityId"] == opp["Id"]
    ]
    assert len(rows["Contract"]) == 1


def test_chains_continue_term_after_term():
    second = Renewal(
        date(2025, 11, 10), "flat", 0, date(2026, 2, 25), "2026-02-25T15:00:00Z"
    )
    rows = rows_at(build(TermFate(UPSELL, renewal()), TermFate(None, second)))
    starts = sorted(r["Start"] for r in rows["Contract"])
    assert starts == ["2024-03-01", "2025-03-01", "2026-03-01"]


# ---- decision 4: late renewals ----------------------------------------------------------


def test_a_renewal_signed_30_days_late_still_starts_on_the_boundary():
    boundary = date(2025, 3, 1)
    assert resolve_renewal(boundary, "flat", date(2025, 3, 31), 30) == (
        "flat",
        date(2025, 3, 31),
    )
    rows = rows_at(build(TermFate(None, renewal(signed=date(2025, 3, 31)))))
    second = only(rows["Contract"], Start="2025-03-01")
    assert second["Boundary"] == "2026-03-01"
    assert only(rows["Opportunity"], Type="Renewal")["CloseDate"] == "2025-03-31"


def test_a_renewal_unsigned_31_days_after_the_boundary_is_lost_on_day_31():
    boundary = date(2025, 3, 1)
    assert resolve_renewal(boundary, "flat", date(2025, 4, 1), 30) == (
        "lost",
        date(2025, 4, 1),
    )
    assert resolve_renewal(boundary, "more", date(2025, 5, 1), 30) == (
        "lost",
        date(2025, 4, 1),
    )
    assert resolve_renewal(boundary, "fewer", date(2025, 2, 1), 30) == (
        "fewer",
        date(2025, 2, 1),
    )


def test_a_signed_renewal_entered_late_is_unknown_until_it_is_entered():
    late = renewal(signed=date(2025, 2, 20), entered="2025-03-10T15:00:00Z")
    book = build(TermFate(None, late))
    before = book_rows(book, "2025-03-05T23:00:00Z")
    assert only(before["Opportunity"], Type="Renewal")["StageName"] == "Discovery"
    assert len(before["Contract"]) == 1
    after = book_rows(book, "2025-03-10T23:00:00Z")
    assert len(after["Contract"]) == 2
    assert only(after["Opportunity"], Type="Renewal")["CloseDate"] == "2025-02-20"


# ---- decision 2 through a chain: February 29 --------------------------------------------


def test_a_february_29_customer_renews_on_february_28_and_returns_to_february_29():
    win = Win(WIN.account_id, WIN.opp_id, "SMB", date(2024, 2, 29), "2024-02-29T15:00:00Z",
              (("2024-02-29T15:00:00Z", 1_200_000),))  # fmt: skip
    fates = [
        TermFate(None, Renewal(date(b.year - 1, 11, 15), "flat", 0, date(b.year, 2, 1), f"{b.year}-02-01T15:00:00Z"))
        for b in (date(2025, 2, 28), date(2026, 2, 28), date(2027, 2, 28), date(2028, 2, 29))
    ]  # fmt: skip
    rows = book_rows(build(*fates, win=win), "2028-12-31T23:00:00Z")
    spans = sorted((r["Start"], r["Boundary"]) for r in rows["Contract"])
    assert spans == [
        ("2024-02-29", "2025-02-28"),
        ("2025-02-28", "2026-02-28"),
        ("2026-02-28", "2027-02-28"),
        ("2027-02-28", "2028-02-29"),
        ("2028-02-29", "2029-02-28"),
    ]


# ---- decision 5: records and knowledge time ---------------------------------------------


def test_the_new_business_contract_exists_only_once_its_win_is_recorded():
    book = build(TermFate(UPSELL, renewal()))
    assert book_rows(book, "2024-03-01T14:59:59Z")["Contract"] == []
    rows = book_rows(book, "2024-03-01T15:00:00Z")
    assert len(rows["Contract"]) == 1
    line = only(rows["OpportunityLineItem"], OpportunityId=WIN.opp_id)
    assert (line["Movement"], line["Quantity"], line["Annual_Value"], line["Booking_Amount"]) == (
        "new", 20, 1_200_000, 1_200_000)  # fmt: skip


def test_an_amended_new_business_amount_restates_its_subscription_as_a_new_version():
    amended = Win(WIN.account_id, WIN.opp_id, "SMB", SIGNED, "2024-03-01T15:00:00Z",
                  (("2024-03-01T15:00:00Z", 1_200_000), ("2024-04-10T10:00:00Z", 1_100_000)))  # fmt: skip
    book = build(TermFate(None, None), win=amended)
    before = book_rows(book, "2024-04-01T23:00:00Z")
    assert [(r["Version"], r["Annual_Value"]) for r in before["Subscription"]] == [
        (1, 1_200_000)
    ]
    after = book_rows(book, "2024-04-10T23:00:00Z")
    subs = sorted(
        (r["Version"], r["Annual_Value"], r["Quantity"], r["RecordedDate"])
        for r in after["Subscription"]
    )
    assert subs == [(1, 1_200_000, 20, "2024-03-01T15:00:00Z"), (2, 1_100_000, 20, "2024-04-10T10:00:00Z")]  # fmt: skip
    assert len({r["Id"] for r in after["Subscription"]}) == 1
    line = only(after["OpportunityLineItem"], OpportunityId=WIN.opp_id)
    assert (line["Annual_Value"], line["SystemModstamp"]) == (
        1_100_000,
        "2024-04-10T10:00:00Z",
    )
    assert len(after["Contract"]) == 1


def test_upsells_are_priced_at_the_corrected_first_contract_price():
    amended = Win(WIN.account_id, WIN.opp_id, "SMB", SIGNED, "2024-03-01T15:00:00Z",
                  (("2024-03-01T15:00:00Z", 1_200_000), ("2024-04-10T10:00:00Z", 1_100_000)))  # fmt: skip
    rows = rows_at(build(TermFate(UPSELL, None), win=amended))
    assert (
        only(rows["OpportunityLineItem"], Movement="expansion")["Annual_Value"]
        == 275_000
    )


def test_won_opportunities_amount_to_their_lines_and_open_ones_have_no_lines():
    book = build(TermFate(UPSELL, renewal("more", 3)))
    for at in ("2024-12-01T23:00:00Z", "2025-01-31T23:00:00Z", "2026-07-31T23:00:00Z"):
        rows = book_rows(book, at)
        for opp in rows["Opportunity"]:
            lines = [
                r
                for r in rows["OpportunityLineItem"]
                if r["OpportunityId"] == opp["Id"]
            ]
            if opp["IsWon"]:
                assert round(opp["Amount"] * 100) == sum(
                    r["Booking_Amount"] for r in lines
                )
            else:
                assert lines == []


def test_every_row_conforms_to_its_registered_schema_and_ids_are_in_their_own_ranges():
    rows = rows_at(build(TermFate(UPSELL, renewal("more", 3))))
    for name in (
        "Contract",
        "Subscription",
        "OpportunityLineItem",
        "Opportunity",
        "OpportunityHistory",
    ):
        assert rows[name], name
        for row in rows[name]:
            assert validate_record(SCHEMAS[name], row) == [], (name, row)
    for name in (
        "Contract",
        "Subscription",
        "OpportunityLineItem",
        "Opportunity",
        "OpportunityHistory",
    ):
        for row in rows[name]:
            assert row["Id"][3:5] == "SC", row["Id"]
    assert {r["OwnerId"] for r in rows["Opportunity"]} == {"005SY0000000099"}


def test_movements_are_exactly_new_renewal_and_expansion():
    assert SCHEMAS["OpportunityLineItem"].field("Movement").choices == (
        "new",
        "renewal",
        "expansion",
    )


# ---- Astra pass, 2026-12-05 -------------------------------------------------------------


def test_an_upsell_entered_after_its_renewal_is_entered_is_refused():
    late = Upsell(date(2025, 2, 10), 5, date(2025, 1, 20), "2025-02-28T15:00:00Z")
    with pytest.raises(ValueError, match="upsell"):
        build(TermFate(late, renewal(signed=date(2025, 2, 20))))


def test_an_expansion_is_priced_at_what_was_known_when_each_image_was_recorded():
    amended = Win(WIN.account_id, WIN.opp_id, "SMB", SIGNED, "2024-03-20T15:00:00Z",
                  (("2024-03-20T15:00:00Z", 1_200_000), ("2024-05-28T10:00:00Z", 1_100_000)))  # fmt: skip
    upsell = Upsell(date(2024, 6, 29), 5, date(2024, 5, 15), "2024-06-29T15:00:00Z")
    rows = rows_at(build(TermFate(upsell, None), win=amended))
    opp = only(rows["Opportunity"], Type="Expansion")
    images = [(h["CreatedDate"], h["StageName"], h["Amount"])
              for h in rows["OpportunityHistory"] if h["OpportunityId"] == opp["Id"]]  # fmt: skip
    # 245 days active of 365: $3,000.00 x 245 / 365, then $2,750.00 x 245 / 365 after the amendment
    assert images == [
        ("2024-05-15T11:00:00Z", "Discovery", 2013.70),
        ("2024-05-28T10:00:00Z", "Discovery", 1845.89),
        ("2024-06-29T15:00:00Z", "Closed Won", 1845.89),
    ]


def test_a_loss_drawn_later_than_the_grace_is_effective_on_day_31():
    boundary = date(2025, 3, 1)
    assert resolve_renewal(boundary, "lost", date(2025, 4, 15), 30) == (
        "lost",
        date(2025, 4, 1),
    )
    assert resolve_renewal(boundary, "lost", date(2025, 3, 20), 30) == (
        "lost",
        date(2025, 3, 20),
    )


def test_ids_are_keyed_by_customer_term_and_role_not_by_traversal_order():
    a, b = Ids(7), Ids(7)
    assert a.key("opp", 1, 2) == b.key("opp", 1, 2) == "006SC0000070102"
    assert Ids(8).key("opp", 1, 2) != a.key("opp", 1, 2)
