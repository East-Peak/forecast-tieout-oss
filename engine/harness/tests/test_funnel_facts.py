"""The additive facts of the funnel block: actuals by segment, source, region, owner and month, and the open balance by
the same, read from the governed queries. Hand-derived on a small estate; every expected value is written by hand."""

from datetime import date, datetime

import pytest

from engine.harness.evidence import load
from engine.harness.query import query
from engine.harness.scripts import funnel_data, funnel_facts
from engine.harness.tests.test_evidence_support import ofh, ohist, opp, write_extract
from engine.harness.tests.test_query_dimensions import account

AS_OF = date(2025, 6, 30)
START = date(2025, 2, 1)
MONTHS = ["2025-02", "2025-03", "2025-04", "2025-05", "2025-06"]
WEB = {"LeadSource": "Web"}  # every deal here is Inbound


def estate(root, rich=False, extras=False):
    """Five deals and four accounts (Tier 1 Enterprise US, Tier 2 Mid-Market Germany, Tier 3 in Atlantis so no region,
    Platinum so no segment):
    P1 Enterprise: owner 005X1 until 03-05, then 005X2, won 04-10 for 100,000.00.
    P2 Mid-Market: owner 005X3, lost 05-20.
    P3 SMB: no region, owner 005X2, still open with 200,000.00.
    P4 no segment (no known lane): owner 005X1, won 06-15 for 300,000.00.
    P5 Enterprise: owner 005X4, lost 06-02.
    `rich` adds campaigns, sourcing reps and their people (see the people tests).
    `extras` (with `rich`) adds P6 to P8 (see `extra_deals`)."""
    p1 = opp(
        "006X1",
        AccountId="001X1",
        OwnerId="005X2",
        CreatedDate="2025-02-10T09:00:00Z",
        StageName="Closed Won",
        Amount=1000.0,
        CloseDate="2025-04-10",
        IsClosed=True,
        IsWon=True,
        **WEB,
    )
    p2 = opp(
        "006X2",
        AccountId="001X2",
        OwnerId="005X3",
        CreatedDate="2025-03-02T09:00:00Z",
        StageName="Closed Lost",
        Amount=500.0,
        CloseDate="2025-05-20",
        IsClosed=True,
        IsWon=False,
        **WEB,
    )
    p3 = opp(
        "006X3",
        AccountId="001X3",
        OwnerId="005X2",
        CreatedDate="2025-04-01T09:00:00Z",
        StageName="Discovery",
        Amount=2000.0,
        CloseDate="2025-12-31",
        **WEB,
    )
    p4 = opp(
        "006X4",
        AccountId="001X4",
        OwnerId="005X1",
        CreatedDate="2025-05-03T09:00:00Z",
        StageName="Closed Won",
        Amount=3000.0,
        CloseDate="2025-06-15",
        IsClosed=True,
        IsWon=True,
        **WEB,
    )
    p5 = opp(
        "006X5",
        AccountId="001X1",
        OwnerId="005X4",
        CreatedDate="2025-05-12T09:00:00Z",
        StageName="Closed Lost",
        Amount=700.0,
        CloseDate="2025-06-02",
        IsClosed=True,
        IsWon=False,
        **WEB,
    )
    campaigns, extra_users, extra_people = [], [], []
    if rich:
        for o, campaign, rep in (
            (p1, "701X1", None),
            (p3, "701X2", "005X5"),
            (p4, "701X1", "005X5"),
            (p5, None, "005X6"),
        ):
            o.update(CampaignId=campaign, Sourcing_User__c=rep)
        stamp = "2025-01-01T09:00:00Z"
        campaigns = [
            {"Id": "701X1", "Name": "Spring Web Series", "Type": "Web Inbound", "StartDate": None, "EndDate": None, "IsActive": True, "CreatedDate": stamp, "SystemModstamp": stamp},
            {"Id": "701X2", "Name": "Newsletter", "Type": "Email", "StartDate": None, "EndDate": None, "IsActive": True, "CreatedDate": stamp, "SystemModstamp": stamp},
        ]  # fmt: skip
        extra_users = [
            {"Id": "005X5", "Name": "Mia Marketing", "Email": "mia@example.com", "Title": "Marketer", "IsActive": True, "CreatedDate": stamp, "SystemModstamp": stamp},
            {"Id": "005X6", "Name": "Bo Outbound", "Email": "bo@example.com", "Title": "Business Development Rep", "IsActive": True, "CreatedDate": stamp, "SystemModstamp": stamp},
        ]  # fmt: skip
        extra_people = [
            {"person_id": "P-5", "name": "Mia Marketing", "email": "mia@example.com", "role": "Marketing", "team": "Marketing", "segment": None, "region": "NA", "start_date": "2024-02-01", "end_date": None},
            {"person_id": "P-6", "name": "Bo Outbound", "email": "bo@example.com", "role": "BDR", "team": "BDR", "segment": None, "region": "NA", "start_date": "2024-03-01", "end_date": None},
        ]  # fmt: skip
    history = [
        ohist(
            "008X1", "006X1", "Discovery", 1000.0, "2025-04-30", "2025-02-10T09:00:00Z"
        ),
        ohist(
            "008X2", "006X1", "Closed Won", 1000.0, "2025-04-10", "2025-04-10T09:00:00Z"
        ),
        ohist(
            "008X3", "006X2", "Discovery", 500.0, "2025-05-30", "2025-03-02T09:00:00Z"
        ),
        ohist(
            "008X4", "006X2", "Closed Lost", 500.0, "2025-05-20", "2025-05-20T09:00:00Z"
        ),
        ohist(
            "008X5", "006X3", "Discovery", 2000.0, "2025-12-31", "2025-04-01T09:00:00Z"
        ),
        ohist(
            "008X6", "006X4", "Discovery", 3000.0, "2025-06-30", "2025-05-03T09:00:00Z"
        ),
        ohist(
            "008X7", "006X4", "Closed Won", 3000.0, "2025-06-15", "2025-06-15T09:00:00Z"
        ),
        ohist(
            "008X8", "006X5", "Discovery", 700.0, "2025-06-30", "2025-05-12T09:00:00Z"
        ),
        ohist(
            "008X9", "006X5", "Closed Lost", 700.0, "2025-06-02", "2025-06-02T09:00:00Z"
        ),
    ]
    reassigned = [ofh("017X1", "006X1", "005X1", "005X2", "2025-03-05T09:00:00Z")]
    extra_opps = []
    if extras:
        extra_opps, more_history, more_moves = extra_deals()
        history += more_history
        reassigned += more_moves
    created = "2025-01-01T09:00:00Z"
    accounts = [
        account("001X1", "Tier 1", created),
        account("001X2", "Tier 2", created, "Germany", "DE"),
        account("001X3", "Tier 3", created, "Atlantis"),
        account("001X4", "Platinum", created),
    ]
    users = [
        {
            "Id": "005X1",
            "Name": "Ann Active",
            "Email": "ann@example.com",
            "Title": "Account Executive",
            "IsActive": True,
            "CreatedDate": created,
            "SystemModstamp": created,
        },
        {
            "Id": "005X3",
            "Name": "Dee Departed",
            "Email": "dee@example.com",
            "Title": "Account Executive",
            "IsActive": False,
            "CreatedDate": created,
            "SystemModstamp": created,
        },
    ]
    people = [
        {
            "person_id": "P-1",
            "name": "Ann Active",
            "email": "ann@example.com",
            "role": "AE",
            "team": "AE-Enterprise",
            "segment": "Enterprise",
            "region": "NA",
            "start_date": "2024-01-10",
            "end_date": None,
        },
        {
            "person_id": "P-3",
            "name": "Dee Departed",
            "email": "dee@example.com",
            "role": "AE",
            "team": "AE-MidMarket",
            "segment": "Mid-Market",
            "region": "EMEA",
            "start_date": "2024-01-10",
            "end_date": "2025-05-25",
        },
    ]
    return [
        write_extract(
            root,
            "2025-06-30T23:00:00Z",
            "people_system",
            {"people": people + extra_people},
        ),
        write_extract(
            root,
            "2025-06-30T23:00:00Z",
            "salesforce",
            {
                "Opportunity": [p1, p2, p3, p4, p5, *extra_opps],
                "OpportunityHistory": history,
                "OpportunityFieldHistory": reassigned,
                "Lead": [],
                "LeadHistory": [],
                "Account": accounts,
                "Campaign": campaigns,
                "CampaignMember": [],
                "User": users + extra_users,
            },
        ),
    ]


def extra_deals():
    """P6: Enterprise, open and overdue (close date 05-01, before the as-of date), owner 005X3 until 06-10, then 005X4.
    P7: Mid-Market won 04-20 for 0.00 (a zero total in its bookings cell), sourced by Bo (so BDR Outbound), campaign Newsletter.
    P8: Mid-Market, open, owner 005X3, no amount (a zero total in its open-cents cell)."""
    p6 = opp("006X6", AccountId="001X1", OwnerId="005X4", CreatedDate="2025-04-20T09:00:00Z", StageName="Discovery", Amount=400.0, CloseDate="2025-05-01", **WEB)  # fmt: skip
    p7 = opp("006X7", AccountId="001X2", OwnerId="005X3", CreatedDate="2025-03-10T09:00:00Z", StageName="Closed Won", Amount=0.0, CloseDate="2025-04-20", IsClosed=True, IsWon=True, CampaignId="701X2", Sourcing_User__c="005X6", **WEB)  # fmt: skip
    p8 = opp("006X8", AccountId="001X2", OwnerId="005X3", CreatedDate="2025-05-05T09:00:00Z", StageName="Discovery", Amount=None, CloseDate="2025-12-31", **WEB)  # fmt: skip
    history = [
        ohist("008X10", "006X6", "Discovery", 400.0, "2025-05-01", "2025-04-20T09:00:00Z"),
        ohist("008X11", "006X7", "Discovery", 0.0, "2025-04-20", "2025-03-10T09:00:00Z"),
        ohist("008X12", "006X7", "Closed Won", 0.0, "2025-04-20", "2025-04-20T09:00:00Z"),
        ohist("008X13", "006X8", "Discovery", None, "2025-12-31", "2025-05-05T09:00:00Z"),
    ]  # fmt: skip
    return (
        [p6, p7, p8],
        history,
        [ofh("017X2", "006X6", "005X3", "005X4", "2025-06-10T09:00:00Z")],
    )


ADMITTED = {  # what the snapshot admits by lane and month: Mid-Market March has two, but only one has an opportunity record
    ("Enterprise", "Inbound"): {
        "2025-02": 1,
        "2025-03": 0,
        "2025-04": 0,
        "2025-05": 1,
        "2025-06": 0,
    },
    ("Mid-Market", "Inbound"): {
        "2025-02": 0,
        "2025-03": 2,
        "2025-04": 0,
        "2025-05": 0,
        "2025-06": 0,
    },
    ("SMB", "Inbound"): {
        "2025-02": 0,
        "2025-03": 0,
        "2025-04": 1,
        "2025-05": 0,
        "2025-06": 0,
    },
}


@pytest.fixture(scope="module")
def world(tmp_path_factory, cat):
    store = load(estate(tmp_path_factory.mktemp("facts")))
    records = funnel_data.admission_records(store, cat, AS_OF, START)
    return records, funnel_facts.read_facts(
        store, cat, AS_OF, START, MONTHS, records, ADMITTED
    )


@pytest.fixture(scope="module")
def found(world):
    return world[1]["block"]


def rows(block):
    return [tuple(r) for r in block["rows"]]


def test_each_actual_fact_is_one_segment_source_region_owner_month_with_its_four_measures(
    found,
):
    block = found["actual"]
    assert block["columns"] == [
        "segment",
        "source",
        "region",
        "owner",
        "month",
        "opportunities_created",
        "won_deals",
        "bookings_cents",
        "lost_deals",
    ]
    assert rows(block) == [
        (
            "Enterprise",
            "Inbound",
            "North America",
            "005X1",
            "2025-02",
            1,
            0,
            0,
            0,
        ),  # P1's admission: its owner then
        (
            "Enterprise",
            "Inbound",
            "North America",
            "005X2",
            "2025-04",
            0,
            1,
            100_000,
            0,
        ),  # P1's win: its owner at the close
        (
            "Enterprise",
            "Inbound",
            "North America",
            "005X4",
            "2025-05",
            1,
            0,
            0,
            0,
        ),  # P5 admitted
        (
            "Enterprise",
            "Inbound",
            "North America",
            "005X4",
            "2025-06",
            0,
            0,
            0,
            1,
        ),  # P5 lost
        ("Mid-Market", "Inbound", "EMEA", "005X3", "2025-03", 1, 0, 0, 0),
        ("Mid-Market", "Inbound", "EMEA", "005X3", "2025-05", 0, 0, 0, 1),
        (
            "SMB",
            "Inbound",
            "Unknown",
            "005X2",
            "2025-04",
            1,
            0,
            0,
            0,
        ),  # no region: its own bucket
        (
            "Unknown",
            "Inbound",
            "North America",
            "005X1",
            "2025-05",
            1,
            0,
            0,
            0,
        ),  # no segment: no known lane
        ("Unknown", "Inbound", "North America", "005X1", "2025-06", 0, 1, 300_000, 0),
    ]


def test_an_admission_with_no_opportunity_record_is_an_explicit_residual_so_the_lane_still_adds_up(
    found,
):
    block = found["unattributed"]
    assert block["columns"] == ["segment", "source", "month", "opportunities_created"]
    assert rows(block) == [
        ("Mid-Market", "Inbound", "2025-03", 1)
    ]  # two admitted, one with a record


def test_the_open_balance_is_a_stock_at_the_as_of_date_by_segment_source_region_owner(
    found,
):
    block = found["open"]
    assert block["as_of"] == "2025-06-30"
    assert block["columns"] == [
        "segment",
        "source",
        "region",
        "owner",
        "deals",
        "amount_cents",
        "deals_without_amount",
    ]
    assert rows(block) == [("SMB", "Inbound", "Unknown", "005X2", 1, 200_000, 0)]


def test_each_measure_names_its_owner_clock(found):
    clocks = found["owner_clocks"]
    assert set(clocks) == {
        "opportunities_created",
        "won_deals",
        "bookings_cents",
        "lost_deals",
        "open",
    }
    assert "admitted" in clocks["opportunities_created"]
    assert all(
        "close" in clocks[k] for k in ("won_deals", "bookings_cents", "lost_deals")
    )
    assert "as-of" in clocks["open"]


def test_owners_are_stable_ids_with_names_a_departed_rep_kept(world):
    people = world[1]["people"]
    assert people["005X1"] == {
        "name": "Ann Active",
        "role": "AE",
        "team": "AE-Enterprise",
        "start": "2024-01-10",
        "end": None,
    }
    assert people["005X3"] == {
        "name": "Dee Departed",
        "role": "AE",
        "team": "AE-MidMarket",
        "start": "2024-01-10",
        "end": "2025-05-25",
    }
    assert people["005X2"] == {
        "name": None,
        "role": None,
        "team": None,
        "start": None,
        "end": None,
    }  # an id with no person row stays an id
    assert set(people) == {
        "005X1",
        "005X2",
        "005X3",
        "005X4",
        "Unknown",
    }  # every owner the facts name; Unknown is the bucket of a deal with no rep


def test_buckets_and_fallbacks_are_counted_per_family(found):
    zero = {"region_fallback_current": 0, "owner_fallback": 0}
    # no deal here has a sourcing rep or a campaign, so every one is in those buckets
    nobody = lambda n: {"sourcing_rep_unknown": n, "campaign_none": n}
    assert found["attribution"] == {
        "opportunities_created": {
            "facts": 5,
            "no_known_lane": 1,
            "region_unknown": 1,
            "owner_unknown": 0,
            "unattributed": 1,
            "outside_months": 0,
            **zero,
            **nobody(5),
        },
        "won_deals": {
            "facts": 2,
            "no_known_lane": 1,
            "region_unknown": 0,
            "owner_unknown": 0,
            "unattributed": 0,
            "outside_months": 0,
            **zero,
            **nobody(2),
        },
        "lost_deals": {
            "facts": 2,
            "no_known_lane": 0,
            "region_unknown": 0,
            "owner_unknown": 0,
            "unattributed": 0,
            "outside_months": 0,
            **zero,
            **nobody(2),
        },
        "open": {
            "facts": 1,
            "no_known_lane": 0,
            "region_unknown": 1,
            "owner_unknown": 0,
            "unattributed": 0,
            **zero,
            **nobody(1),
        },
    }


def test_each_record_gets_its_region_and_its_owner_on_the_right_clock(world):
    records, facts = world
    by = {r["id"]: r for r in records}
    assert (by["006X1"]["region"], by["006X1"]["owner"]) == (
        "North America",
        "005X1",
    )  # owner when admitted
    assert (by["006X3"]["region"], by["006X3"]["owner"]) == ("Unknown", "005X2")
    assert by["006X5"]["owner"] == "005X4"
    assert facts["by_deal"]["won"] == {
        "006X1": ("North America", "005X2", "Unknown", "None"),
        "006X4": ("North America", "005X1", "Unknown", "None"),
    }
    assert facts["by_deal"]["open"] == {
        "006X3": ("Unknown", "005X2", "Unknown", "None")
    }
    assert facts["by_deal"]["lost"] == {
        "006X2": ("EMEA", "005X3", "Unknown", "None"),
        "006X5": ("North America", "005X4", "Unknown", "None"),
    }


def test_a_deal_no_owner_was_ever_recorded_for_is_the_unknown_bucket_and_counted(
    world, tmp_path_factory, cat
):
    records, _ = world
    store = load(estate(tmp_path_factory.mktemp("unknown")))
    blank = [{**r, "owner": "Unknown"} if r["id"] == "006X5" else r for r in records]
    facts = funnel_facts.read_facts(store, cat, AS_OF, START, MONTHS, blank, ADMITTED)
    assert facts["block"]["attribution"]["opportunities_created"]["owner_unknown"] == 1
    assert [
        "Enterprise",
        "Inbound",
        "North America",
        "Unknown",
        "2025-05",
        1,
        0,
        0,
        0,
    ] in facts["block"]["actual"]["rows"]
    assert facts["people"]["Unknown"]["name"] == "No owner recorded"


@pytest.fixture(scope="module")
def extras_world(tmp_path_factory, cat):
    store = load(estate(tmp_path_factory.mktemp("extras"), rich=True, extras=True))
    records = funnel_data.admission_records(store, cat, AS_OF, START)
    return funnel_facts.read_facts(store, cat, AS_OF, START, MONTHS, records, ADMITTED)


def test_an_open_deals_owner_is_the_owner_on_the_as_of_date_not_at_its_overdue_close_date(
    extras_world,
):
    # P6 closed (by its CRM close date) on 05-01 under 005X3, and was handed to 005X4 on 06-10
    assert extras_world["by_deal"]["open"]["006X6"][1] == "005X4"
    open_rows = {tuple(r[:4]): r[4:] for r in extras_world["block"]["open"]["rows"]}
    assert open_rows[("Enterprise", "Inbound", "North America", "005X4")] == [
        1,
        40_000,
        0,
    ]
    assert ("Enterprise", "Inbound", "North America", "005X3") not in open_rows


def test_the_open_table_still_ties_to_the_governed_totals(
    extras_world, cat, tmp_path_factory
):
    store = load(estate(tmp_path_factory.mktemp("tie"), rich=True, extras=True))
    totals = {
        m: sum(
            c.value or 0
            for c in query(
                store,
                cat,
                m,
                ["segment"],
                None,
                None,
                AS_OF,
                known_at=datetime(2025, 6, 30, 23, 59, 59),
            )
        )
        for m in ("open_pipeline_deals", "open_pipeline_cents")
    }
    rows = extras_world["block"]["open"]["rows"]
    assert (sum(r[4] for r in rows), sum(r[5] for r in rows)) == (
        totals["open_pipeline_deals"],
        totals["open_pipeline_cents"],
    )


def test_an_open_deal_with_no_amount_is_counted_even_when_its_cell_totals_zero(
    extras_world,
):
    open_rows = {tuple(r[:4]): r[4:] for r in extras_world["block"]["open"]["rows"]}
    assert open_rows[("Mid-Market", "Inbound", "EMEA", "005X3")] == [1, 0, 1]
    assert extras_world["by_deal"]["open"]["006X8"][1] == "005X3"


def test_a_won_deal_in_a_zero_bookings_cell_stays_in_the_deal_and_people_tables(
    extras_world,
):
    assert extras_world["by_deal"]["won"]["006X7"] == (
        "EMEA",
        "005X3",
        "005X6",
        "701X2",
    )
    block = extras_world["block"]
    assert ["Mid-Market", "BDR Outbound", "005X6", "2025-04", 0, 1, 0, 0] in block[
        "by_sourcing_rep"
    ]["rows"]
    assert ["Mid-Market", "BDR Outbound", "701X2", "2025-04", 0, 1, 0, 0] in block[
        "by_campaign"
    ]["rows"]


def test_the_sourcing_tables_use_the_governed_month_and_count_a_deal_it_does_not_place(
    world, tmp_path_factory, cat
):
    records, _ = world
    store = load(estate(tmp_path_factory.mktemp("narrow")))
    months = [
        m for m in MONTHS if m != "2025-04"
    ]  # P1 is won on 04-10, outside these months
    facts = funnel_facts.read_facts(store, cat, AS_OF, START, months, records, ADMITTED)
    attribution = facts["block"]["attribution"]
    assert attribution["won_deals"]["outside_months"] == 1
    assert attribution["lost_deals"]["outside_months"] == 0
    won = lambda t: sum(r[5] for r in facts["block"][t]["rows"])
    assert (
        won("by_sourcing_rep")
        == won("by_campaign")
        == sum(r[6] for r in facts["block"]["actual"]["rows"])
        == 1
    )


def test_the_notes_say_what_each_label_means(extras_world):
    block = extras_world["block"]
    assert "different owner clocks" in block["owner_clocks_note"]
    assert "as of the as-of date" in block["people_note"]
    assert "not the governed source attribution" in block["by_campaign"]["note"]
    assert "as known at the as-of date" in block["by_campaign"]["note"]
