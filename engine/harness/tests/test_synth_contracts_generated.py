"""The contract layer as a development company's extracts show it (decisions 2 to 5 at scale)."""

import itertools
import json
from collections import defaultdict
from datetime import date

import pytest

from engine.harness.tests.bridge_generated_support import company

VARIANTS = ("capacity_constrained", "demand_limited")


def _rows(path):
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()]


@pytest.fixture(scope="module", params=VARIANTS)
def extracts(request):
    out = company(request.param, 1)
    folders = sorted((out / "extracts").iterdir())
    return {
        f.name[len("extract_") :]: {
            name: _rows(f / "salesforce" / f"{name}.jsonl")
            for name in (
                "Opportunity",
                "OpportunityHistory",
                "Contract",
                "Subscription",
                "OpportunityLineItem",
                "User",
                "Account",
            )
        }
        for f in folders
    }


def last(extracts):
    return extracts[max(extracts)]


def test_every_won_opportunity_amounts_to_its_lines_and_others_have_none(extracts):
    for when, x in extracts.items():
        lines = defaultdict(list)
        for line in x["OpportunityLineItem"]:
            lines[line["OpportunityId"]].append(line)
        for o in x["Opportunity"]:
            mine = lines.pop(o["Id"], [])
            if o["IsWon"]:
                assert round(o["Amount"] * 100) == sum(
                    r["Booking_Amount"] for r in mine
                ), (when, o)
            else:
                assert mine == [], (when, o["Id"])
        assert not lines, f"{when}: lines without a won opportunity"


def test_new_business_lines_are_one_per_won_new_business_deal_at_its_amount(extracts):
    for when, x in extracts.items():
        nb = {
            o["Id"]: o
            for o in x["Opportunity"]
            if o["Type"] == "New Business" and o["IsWon"]
        }
        new = {
            r["OpportunityId"]: r
            for r in x["OpportunityLineItem"]
            if r["Movement"] == "new"
        }
        assert set(new) == set(nb), when
        for opp_id, line in new.items():
            assert (
                line["Annual_Value"]
                == line["Booking_Amount"]
                == round(nb[opp_id]["Amount"] * 100)
            )


def test_first_contracts_start_when_the_win_was_first_recorded_and_renewals_on_the_boundary(
    extracts,
):
    x = last(extracts)
    history = defaultdict(list)
    for h in sorted(x["OpportunityHistory"], key=lambda h: (h["CreatedDate"], h["Id"])):
        history[h["OpportunityId"]].append(h)
    by_id = {c["Id"]: c for c in x["Contract"]}
    for c in x["Contract"]:
        start, boundary = (
            date.fromisoformat(c["Start"]),
            date.fromisoformat(c["Boundary"]),
        )
        assert 365 <= (boundary - start).days <= 366
        if c["Prior_Contract"] is None:
            won = next(
                h
                for h in history[c["Originating_Opportunity"]]
                if h["StageName"] == "Closed Won"
            )
            assert (
                c["Start"] == won["CloseDate"]
                and c["CreatedDate"] == won["CreatedDate"]
            )
        else:
            assert c["Start"] == by_id[c["Prior_Contract"]]["Boundary"]


def test_no_account_has_two_versions_of_the_same_seats_in_force_at_once(extracts):
    x = last(extracts)
    latest = {}
    for s in x["Subscription"]:
        if s["Id"] not in latest or s["Version"] > latest[s["Id"]]["Version"]:
            latest[s["Id"]] = s
    contracts = defaultdict(list)
    for c in x["Contract"]:
        contracts[c["AccountId"]].append((c["Start"], c["Boundary"]))
    for spans in contracts.values():
        spans.sort()
        for (_, end), (start, _) in itertools.pairwise(spans):
            assert end <= start  # half-open terms never overlap
    for s in latest.values():
        assert s["Start"] < s["Boundary"]


def test_the_contract_layer_is_owned_by_customer_success_and_creates_no_account(
    extracts,
):
    x = last(extracts)
    cs = {u["Id"] for u in x["User"]}
    accounts = {a["Id"] for a in x["Account"]}
    layer = [o for o in x["Opportunity"] if o["Type"] != "New Business"]
    assert {o["Type"] for o in layer} == {"Renewal", "Expansion"}
    assert all(o["Id"][3:5] == "SC" and o["OwnerId"] in cs for o in layer)
    assert {o["AccountId"] for o in layer} <= accounts
    assert all(c["AccountId"] in accounts for c in x["Contract"])


def test_records_created_by_the_horizon_are_written_including_open_renewals(extracts):
    x = last(extracts)
    stages = defaultdict(int)
    for o in x["Opportunity"]:
        if o["Type"] == "Renewal":
            stages[
                "open" if not o["IsClosed"] else "won" if o["IsWon"] else "lost"
            ] += 1
    assert stages["open"] > 0 and stages["won"] > 0 and stages["lost"] > 0


def test_a_corrected_new_business_amount_shows_as_a_second_subscription_version(
    extracts,
):
    x = last(extracts)
    assert any(s["Version"] > 1 for s in x["Subscription"])
    assert any(
        r["Movement"] == "expansion" and r["Start"] != r["Boundary"]
        for r in x["OpportunityLineItem"]
    )


def test_extracts_only_ever_add_contracts_and_subscription_versions(extracts):
    seen_contracts, seen_versions = set(), set()
    for when in sorted(extracts):
        x = extracts[when]
        contracts = {c["Id"] for c in x["Contract"]}
        versions = {(s["Id"], s["Version"]) for s in x["Subscription"]}
        assert seen_contracts <= contracts and seen_versions <= versions, when
        assert all(c["CreatedDate"] <= f"{when}T23:00:00Z" for c in x["Contract"])
        seen_contracts, seen_versions = contracts, versions


def test_a_renewal_of_every_seat_renews_every_dollar_due(extracts):
    x = last(extracts)
    latest = {}
    for s in x["Subscription"]:
        if s["Id"] not in latest or s["Version"] > latest[s["Id"]]["Version"]:
            latest[s["Id"]] = s
    seats, due = defaultdict(int), defaultdict(int)
    for s in latest.values():
        seats[s["ContractId"]] += s["Quantity"]
        due[s["ContractId"]] += s["Annual_Value"]
    lines = defaultdict(list)
    for line in x["OpportunityLineItem"]:
        lines[line["OpportunityId"]].append(line)
    for c in x["Contract"]:
        if c["Prior_Contract"] is None:
            continue
        kept = [
            r for r in lines[c["Originating_Opportunity"]] if r["Movement"] == "renewal"
        ]
        assert len(kept) == 1
        assert kept[0]["Quantity"] <= seats[c["Prior_Contract"]]
        if kept[0]["Quantity"] == seats[c["Prior_Contract"]]:
            assert kept[0]["Annual_Value"] == due[c["Prior_Contract"]], c["Id"]


def test_losses_are_effective_by_day_31_and_entered_within_the_entry_lag(extracts):
    x = last(extracts)
    history = defaultdict(list)
    for h in sorted(x["OpportunityHistory"], key=lambda h: (h["CreatedDate"], h["Id"])):
        history[h["OpportunityId"]].append(h)
    lost = [
        o
        for o in x["Opportunity"]
        if o["Type"] == "Renewal" and o["StageName"] == "Closed Lost"
    ]
    assert lost
    for o in lost:
        boundary = date.fromisoformat(history[o["Id"]][0]["CloseDate"])
        close = date.fromisoformat(o["CloseDate"])
        entered = date.fromisoformat(history[o["Id"]][-1]["CreatedDate"][:10])
        assert (close - boundary).days <= 31, o["Id"]
        assert 0 <= (entered - close).days <= 20, o["Id"]


def test_records_before_a_fork_are_identical_whatever_is_drawn_after_it():
    from engine.harness.synth.contracts import book_rows, build_book
    from engine.harness.synth.params import CompanyParams, Intervention
    from engine.harness.synth.sim import Simulation

    params = CompanyParams.for_variant("demand_limited")
    fork = date(2025, 1, 1).toordinal()
    books = [
        build_book(Simulation(params, 1, Intervention(), replicate, fork).run())
        for replicate in (1, 2)
    ]
    at = "2024-12-31T23:00:00Z"
    before = [book_rows(b, at) for b in books]
    assert before[0] == before[1]
    assert book_rows(books[0], "2026-07-31T23:00:00Z") != book_rows(
        books[1], "2026-07-31T23:00:00Z"
    )
