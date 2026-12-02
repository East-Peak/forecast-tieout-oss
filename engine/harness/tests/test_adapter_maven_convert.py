"""The Maven CRM adapter turns the CSV folder into contract extracts that know only what T knew."""

import json
from datetime import date

from engine.harness.adapters.maven_crm.convert import write_extract
from engine.harness.contract.manifest import validate_extract

from .maven_support import write_dataset

T = date(2017, 6, 30)


def rows(folder, name):
    path = folder / f"{name}.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()]


def opportunities(folder):
    return {r["Id"]: r for r in rows(folder / "salesforce", "Opportunity")}


def extract(tmp_path, as_of=T):
    data = write_dataset(tmp_path / "data")
    return write_extract(data, tmp_path / "out", as_of)


def test_both_systems_validate(tmp_path):
    base = extract(tmp_path)
    for system in ("salesforce", "people_system"):
        assert validate_extract(base / system) == []


def test_a_deal_engaged_after_t_does_not_exist_yet(tmp_path):
    opps = opportunities(extract(tmp_path))
    assert "E3" not in opps and "W6" not in opps


def test_prospecting_rows_have_no_date_and_are_left_out(tmp_path):
    assert "P1" not in opportunities(extract(tmp_path))


def test_a_deal_closed_after_t_is_open_at_t_at_list_price(tmp_path):
    w5 = opportunities(extract(tmp_path))["W5"]
    assert (w5["StageName"], w5["IsClosed"], w5["IsWon"]) == ("Engaging", False, False)
    assert (
        w5["Amount"] == 1200
    )  # Gadget One list price, not the 1000 it later closed at


def test_a_deal_closed_by_t_carries_its_outcome(tmp_path):
    opps = opportunities(extract(tmp_path))
    assert (opps["W4"]["StageName"], opps["W4"]["Amount"]) == ("Closed Won", 4000)
    assert opps["W4"]["CloseDate"] == "2017-06-30"
    assert (opps["L2"]["StageName"], opps["L2"]["IsWon"]) == ("Closed Lost", False)


def test_a_lost_deal_keeps_its_list_price(tmp_path):
    assert opportunities(extract(tmp_path))["L2"]["Amount"] == 500


def test_a_product_spelled_without_its_space_gets_the_list_price(tmp_path):
    opps = opportunities(extract(tmp_path))
    assert opps["W2"]["Amount"] == 3900  # won at 3900; its list price is 4000
    history = {
        r["Amount"]
        for r in rows(extract(tmp_path) / "salesforce", "OpportunityHistory")
        if r["OpportunityId"] == "W2"
    }
    assert history == {4000, 3900}


def test_history_rows_are_dated_by_engage_and_close(tmp_path):
    history = [
        r
        for r in rows(extract(tmp_path) / "salesforce", "OpportunityHistory")
        if r["OpportunityId"] == "W1"
    ]
    assert [(r["StageName"], r["CreatedDate"]) for r in history] == [
        ("Engaging", "2017-01-10T09:00:00Z"),
        ("Closed Won", "2017-02-15T17:00:00Z"),
    ]


def test_a_deal_with_no_account_gets_the_placeholder_account(tmp_path):
    base = extract(tmp_path)
    names = {r["Id"]: r["Name"] for r in rows(base / "salesforce", "Account")}
    assert names[opportunities(base)["E2"]["AccountId"]] == "(no account recorded)"
    assert "Dune Inc" in names.values()


def test_a_later_engaged_account_is_not_known_yet(tmp_path):
    base = extract(tmp_path, date(2017, 2, 28))
    names = {r["Name"] for r in rows(base / "salesforce", "Account")}
    assert names == {"Acme Pond", "Brook Ltd", "Cedar Co", "Dune Inc"}
    assert set(opportunities(base)) == {"W1", "W2", "W3", "L1", "L2", "E1"}
    assert opportunities(base)["W1"]["StageName"] == "Closed Won"
    assert opportunities(base)["W3"]["StageName"] == "Engaging"


def test_the_roster_has_every_agent_on_its_office_team_with_the_assumed_start(tmp_path):
    people = rows(extract(tmp_path) / "people_system", "people")
    assert {(p["name"], p["team"], p["segment"], p["start_date"]) for p in people} == {
        ("Ada Quill", "East", "East", "2016-01-01"),
        ("Bo Marlowe", "East", "East", "2016-01-01"),
        ("Cy Tarn", "West", "West", "2016-01-01"),
    }
    assert {p["role"] for p in people} == {"AE"}


def test_opportunity_owners_are_users_whose_email_matches_the_roster(tmp_path):
    base = extract(tmp_path)
    users = {u["Id"]: u["Email"] for u in rows(base / "salesforce", "User")}
    emails = {p["email"] for p in rows(base / "people_system", "people")}
    assert {users[o["OwnerId"]] for o in opportunities(base).values()} <= emails


def test_extract_time_is_the_as_of_evening(tmp_path):
    base = extract(tmp_path)
    manifest = json.loads((base / "salesforce" / "manifest.json").read_text())
    assert manifest["extracted_at"] == "2017-06-30T23:00:00Z"
    assert base.name == "extract_2017-06-30"
