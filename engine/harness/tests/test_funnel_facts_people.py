"""Sourcing rep and campaign facts, and the people table, on the small estate with campaigns and sourcing reps added.
Hand-derived: the deals are those of `test_funnel_facts` (P1 won, P2 lost, P3 open, P4 won with no segment, P5 lost).

Sourcing: P1 none, P2 none, P3 Mia (role Marketing), P4 Mia, P5 Bo (role BDR, so P5 is a BDR Outbound deal).
Campaign: P1 and P4 Spring Web Series, P3 Newsletter, P2 and P5 none."""

import pytest

from engine.harness.evidence import load
from engine.harness.query import query
from engine.harness.scripts import funnel_data, funnel_facts
from engine.harness.tests.test_funnel_facts import AS_OF, MONTHS, START, estate, rows

ADMITTED = {
    ("Enterprise", "Inbound"): {"2025-02": 1},
    ("Enterprise", "BDR Outbound"): {"2025-05": 1},
    ("Mid-Market", "Inbound"): {"2025-03": 2},
    ("SMB", "Inbound"): {"2025-04": 1},
}
COLUMNS = ["opportunities_created", "won_deals", "bookings_cents", "lost_deals"]


@pytest.fixture(scope="module")
def world(tmp_path_factory, cat):
    store = load(estate(tmp_path_factory.mktemp("people"), rich=True))
    records = funnel_data.admission_records(store, cat, AS_OF, START)
    return (
        store,
        records,
        funnel_facts.read_facts(store, cat, AS_OF, START, MONTHS, records, ADMITTED),
    )


def test_sourcing_rep_facts_are_segment_source_rep_month_with_the_four_measures(world):
    block = world[2]["block"]["by_sourcing_rep"]
    assert block["columns"] == ["segment", "source", "sourcing_rep", "month", *COLUMNS]
    assert rows(block) == [
        ("Enterprise", "BDR Outbound", "005X6", "2025-05", 1, 0, 0, 0),
        ("Enterprise", "BDR Outbound", "005X6", "2025-06", 0, 0, 0, 1),
        ("Enterprise", "Inbound", "Unknown", "2025-02", 1, 0, 0, 0),
        ("Enterprise", "Inbound", "Unknown", "2025-04", 0, 1, 100_000, 0),
        ("Mid-Market", "Inbound", "Unknown", "2025-03", 1, 0, 0, 0),
        ("Mid-Market", "Inbound", "Unknown", "2025-05", 0, 0, 0, 1),
        ("SMB", "Inbound", "005X5", "2025-04", 1, 0, 0, 0),
        ("Unknown", "Inbound", "005X5", "2025-05", 1, 0, 0, 0),
        ("Unknown", "Inbound", "005X5", "2025-06", 0, 1, 300_000, 0),
    ]


def test_campaign_facts_are_segment_source_campaign_month_with_none_its_own_bucket(
    world,
):
    block = world[2]["block"]["by_campaign"]
    assert block["columns"] == ["segment", "source", "campaign", "month", *COLUMNS]
    assert rows(block) == [
        ("Enterprise", "BDR Outbound", "None", "2025-05", 1, 0, 0, 0),
        ("Enterprise", "BDR Outbound", "None", "2025-06", 0, 0, 0, 1),
        ("Enterprise", "Inbound", "701X1", "2025-02", 1, 0, 0, 0),
        ("Enterprise", "Inbound", "701X1", "2025-04", 0, 1, 100_000, 0),
        ("Mid-Market", "Inbound", "None", "2025-03", 1, 0, 0, 0),
        ("Mid-Market", "Inbound", "None", "2025-05", 0, 0, 0, 1),
        ("SMB", "Inbound", "701X2", "2025-04", 1, 0, 0, 0),
        ("Unknown", "Inbound", "701X1", "2025-05", 1, 0, 0, 0),
        ("Unknown", "Inbound", "701X1", "2025-06", 0, 1, 300_000, 0),
    ]


def test_each_table_adds_to_the_region_owner_table_in_every_lane_and_month(world):
    block = world[2]["block"]
    totals = {}
    for name in ("actual", "by_sourcing_rep", "by_campaign"):
        table = block[name]
        month = table["columns"].index("month")
        got = {}
        for r in table["rows"]:
            for i, measure in enumerate(COLUMNS):
                key = (r[0], r[1], r[month], measure)
                got[key] = got.get(key, 0) + r[month + 1 + i]
        totals[name] = {k: v for k, v in got.items() if v}
    assert totals["actual"] == totals["by_sourcing_rep"] == totals["by_campaign"]


def test_the_people_table_has_name_role_team_start_end_for_owners_and_sourcing_reps(
    world,
):
    people = world[2]["people"]
    assert set(people) == {
        "005X1",
        "005X2",
        "005X3",
        "005X4",
        "005X5",
        "005X6",
        "Unknown",
    }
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
    assert (
        people["005X5"]["role"] == "Marketing"
        and people["005X6"]["role"] == "BDR"
        and people["005X6"]["team"] == "BDR"
    )
    assert people["005X2"] == {
        "name": None,
        "role": None,
        "team": None,
        "start": None,
        "end": None,
    }  # an id with no person row


def test_the_campaigns_table_names_each_campaign_and_the_none_bucket(world):
    campaigns = world[2]["campaigns"]
    assert campaigns["701X1"] == {"name": "Spring Web Series", "type": "Web Inbound"}
    assert campaigns["701X2"] == {"name": "Newsletter", "type": "Email"}
    assert campaigns["None"] == {"name": "No campaign recorded", "type": None}


def test_each_record_carries_its_sourcing_rep_and_campaign(world):
    _, records, facts = world
    by = {r["id"]: r for r in records}
    assert [
        (by[i]["sourcing_rep"], by[i]["campaign"])
        for i in ("006X1", "006X2", "006X3", "006X4", "006X5")
    ] == [
        ("Unknown", "701X1"),
        ("Unknown", "None"),
        ("005X5", "701X2"),
        ("005X5", "701X1"),
        ("005X6", "None"),
    ]
    assert facts["by_deal"]["won"]["006X1"] == (
        "North America",
        "005X2",
        "Unknown",
        "701X1",
    )
    assert facts["by_deal"]["open"]["006X3"] == ("Unknown", "005X2", "005X5", "701X2")


def test_the_sourcing_rep_table_agrees_with_the_catalogs_own_sourcing_person_dimension(
    world, cat
):
    store = world[0]
    for metric, column in (
        ("won_deals", "won_deals"),
        ("lost_deals", "lost_deals"),
        ("bookings", "bookings_cents"),
    ):
        queried = {}
        for c in query(
            store,
            cat,
            metric,
            ["segment", "source", "sourcing_person", "month"],
            None,
            (START, AS_OF),
            AS_OF,
            known_at=funnel_facts._known_at(AS_OF),
        ):
            if c.value:
                queried[c.key] = c.value
        table = world[2]["block"]["by_sourcing_rep"]
        i = table["columns"].index(column)
        mine = {(r[0], r[1], r[2], r[3]): r[i] for r in table["rows"] if r[i]}
        assert mine == queried, metric


def test_unknown_and_none_buckets_are_counted_per_family(world):
    attribution = world[2]["block"]["attribution"]
    got = {
        f: (a["sourcing_rep_unknown"], a["campaign_none"])
        for f, a in attribution.items()
    }
    assert got == {
        "opportunities_created": (
            2,
            2,
        ),  # P1 and P2 have no sourcing rep; P2 and P5 have no campaign
        "won_deals": (1, 0),  # P1
        "lost_deals": (1, 2),  # P2; P2 and P5
        "open": (0, 0),
    }
