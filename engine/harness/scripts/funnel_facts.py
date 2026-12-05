"""The funnel block's additive facts: actuals by segment, source, region, owner and month, and the open balance by the
same without the month, read from the governed queries (never from the Deals lists).

Each measure has its own owner clock, named in the block: opportunities created are the snapshot's admissions, owned by
whoever held the deal on the day it was admitted; won deals, bookings and lost deals by the catalog's `booking_owner` (the
owner at the close); the open balance by the owner on the as-of date. Region is the catalog's, at creation. An unknown
region or owner is its own bucket, a deal outside the model's lanes keeps its own segment and source, and an admission
with no opportunity record to attribute is an explicit residual, so every family adds to the figure the grid states.
"""

from collections import defaultdict
from datetime import date, datetime

from engine.harness.evidence.lanes import make_asof
from engine.harness.query import query, records

UNKNOWN = "Unknown"
NO_CAMPAIGN = "None"
NO_OWNER = "No owner recorded"
ACTUAL_COLUMNS = [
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
MEASURES = {
    "won_deals": 6,
    "bookings": 7,
    "lost_deals": 8,
}  # the query's metric, and its column of an actual row
CLOCKS = {
    "opportunities_created": "owner on the day the opportunity was admitted (its creation day when none was recorded yet)",
    "won_deals": "owner at the close (the catalog's booking_owner)",
    "bookings_cents": "owner at the close (the catalog's booking_owner)",
    "lost_deals": "owner at the close (the catalog's booking_owner)",
    "open": "owner on the as-of date",
}
FAMILIES = ("opportunities_created", "won_deals", "lost_deals", "open")


def _known_at(as_of: date) -> datetime:
    return datetime(as_of.year, as_of.month, as_of.day, 23, 59, 59)


def people_table(ids, people) -> dict:
    """Every person id the facts name (an owner or a sourcing rep): name, role, team, first and last day (a departed rep
    stays). An id with no person row stays an id with no name; `Unknown` reads "No owner recorded"."""
    by_user = {p["user_id"]: p for p in people}
    day = lambda d: None if d is None else str(d)[:10]
    table = {}
    for i in sorted(ids):
        if i == UNKNOWN:
            table[i] = {
                "name": NO_OWNER,
                "role": None,
                "team": None,
                "start": None,
                "end": None,
            }
            continue
        p = by_user.get(i)
        table[i] = {
            "name": p["name"] if p else None,
            "role": p["role"] if p else None,
            "team": p["team"] if p else None,
            "start": day(p["start_date"]) if p else None,
            "end": day(p["end_date"]) if p else None,
        }
    return table


def _people(store, as_of: date, known_at) -> list[dict]:
    """The roster rows that name a Salesforce user, from the evidence's person view as of the as-of date (a team never
    changes in the data; were it to, this is the team on the as-of date)."""
    asof = make_asof(store, as_of, known_at)
    rows = asof._rows(
        "SELECT user_id, name, role, team, start_date, end_date FROM asof_person(?, ?) WHERE user_id IS NOT NULL",
        asof.t,
        asof.k,
    )
    keys = ("user_id", "name", "role", "team", "start_date", "end_date")
    return [dict(zip(keys, r, strict=True)) for r in rows]


def opportunity_attributes(store, as_of: date, known_at) -> dict:
    """Per new-business opportunity: its sourcing rep (the catalog's `sourcing_person`: the Salesforce user id, `Unknown`
    where none), its campaign (the opportunity's own, else its converted lead's first touch, by the attribution policy's
    order; `None` where neither) and the month it closed. The lead is the earliest conversion, the touch the earliest
    response, as the catalog's relationships choose them."""
    asof = make_asof(store, as_of, known_at)
    found = asof._rows(
        """WITH conv AS (SELECT converted_opportunity_id AS oid, arg_min(lead_id, (converted_date, lead_id)) AS lead_id
                           FROM asof_lead(?, ?) WHERE converted_opportunity_id IS NOT NULL GROUP BY 1),
                first AS (SELECT lead_id, arg_min(campaign_id, (first_responded_date, touch_id)) AS campaign_id
                            FROM asof_touch(?, ?) GROUP BY lead_id)
           SELECT o.opportunity_id, o.sourcing_user_id, o.campaign_id, f.campaign_id, o.stage, o.close_date
             FROM asof_opportunity(?, ?) o LEFT JOIN conv c ON c.oid = o.opportunity_id
             LEFT JOIN first f ON f.lead_id = c.lead_id WHERE o.type = 'New Business'""",
        *[asof.t, asof.k] * 3,
    )
    return {
        opp: {
            "sourcing_rep": rep or UNKNOWN,
            "campaign": own or lead or NO_CAMPAIGN,
            "closed_month": str(close)[:7]
            if stage in ("Closed Won", "Closed Lost") and close
            else None,
        }
        for opp, rep, own, lead, stage, close in found
    }


def _campaigns(store, as_of: date, known_at, ids) -> dict:
    asof = make_asof(store, as_of, known_at)
    named = {
        c: (n, t)
        for c, n, t in asof._rows(
            "SELECT campaign_id, name, type FROM asof_campaign(?, ?)", asof.t, asof.k
        )
    }
    table = {}
    for i in sorted(ids):
        name, kind = (None, None) if i == NO_CAMPAIGN else named.get(i, (None, None))
        table[i] = {
            "name": "No campaign recorded" if i == NO_CAMPAIGN else name,
            "type": kind,
        }
    return table


def _fallbacks(store, catalog, metric, window, as_of, known_at) -> int:
    """Rows the region fell back to the account's current country for, because it did not exist at creation."""
    cells = query(
        store, catalog, metric, ["region"], None, window, as_of, known_at=known_at
    )
    return sum(c.contract.counts.get("attribute_fallback_current", 0) for c in cells)


def _index(store, catalog, metric, by, window, as_of, known_at) -> dict:
    """Each record the metric counts, with the key of the coarse cell it falls in and the cell's per-record value: a
    few cells, each resolved to its records once."""
    out = {}
    for c in query(store, catalog, metric, by, None, window, as_of, known_at=known_at):
        if c.value:
            for r in records(store, catalog, c):
                out[r.id] = (tuple(c.key), r.value)
    return out


def _deals(store, catalog, metric, window, as_of, known_at) -> dict:
    """`{id: (segment, source, region, owner, value)}` for the records of a metric: its lane from one coarse query, its
    region and booking owner from another."""
    lane = _index(
        store, catalog, metric, ["segment", "source"], window, as_of, known_at
    )
    who = _index(
        store, catalog, metric, ["region", "booking_owner"], window, as_of, known_at
    )
    return {i: (*lane[i][0], *who[i][0], lane[i][1]) for i in lane if i in who}


def read_facts(
    store, catalog, as_of: date, start: date, months, admission_records, admitted
) -> dict:
    """`block` (what the funnel carries as `facts`), `people` and `campaigns` (the name tables) and `by_deal` (each won,
    lost and open deal's region, owner, sourcing rep and campaign, for the Deals lists). `admission_records` are the
    opportunity records with their region, owner, sourcing rep and campaign; `admitted` is the snapshot's admissions by
    lane and month, `{(segment, source): {month: count or None}}`."""
    known_at, window, months = _known_at(as_of), (start, as_of), list(months)
    lanes = set(admitted)
    facts = defaultdict(lambda: [0, 0, 0, 0])
    attribution = {
        f: dict.fromkeys(
            (
                "facts",
                "no_known_lane",
                "region_unknown",
                "owner_unknown",
                "unattributed",
            ),
            0,
        )
        for f in FAMILIES
    }

    def note(family, segment, source, region, owner, count=1):
        a = attribution[family]
        a["facts"] += count
        a["no_known_lane"] += count * ((segment, source) not in lanes)
        a["region_unknown"] += count * (region == UNKNOWN)
        a["owner_unknown"] += count * (owner == UNKNOWN)

    attributed = defaultdict(int)
    outside = 0
    for r in admission_records:
        month = (r.get("counted") or "")[:7]
        if month not in months:
            outside += 1
            continue
        facts[r["segment"], r["source"], r["region"], r["owner"], month][0] += 1
        attributed[r["segment"], r["source"], month] += 1
        note(
            "opportunities_created", r["segment"], r["source"], r["region"], r["owner"]
        )
    attribution["opportunities_created"]["outside_months"] = outside
    attribution["opportunities_created"]["owner_fallback"] = sum(
        1 for r in admission_records if r.get("owner_fallback")
    )
    residual = []
    for (segment, source), by_month in sorted(admitted.items()):
        for month in months:
            left = by_month.get(month)
            if left is not None and left - attributed[segment, source, month]:
                residual.append(
                    [segment, source, month, left - attributed[segment, source, month]]
                )
                attribution["opportunities_created"]["unattributed"] += (
                    left - attributed[segment, source, month]
                )

    for metric, column in MEASURES.items():
        family = "lost_deals" if metric == "lost_deals" else "won_deals"
        for c in query(
            store,
            catalog,
            metric,
            ["segment", "source", "region", "booking_owner", "month"],
            None,
            window,
            as_of,
            known_at=known_at,
        ):
            segment, source, region, owner, month = c.key
            if not c.value or month not in months:
                continue
            facts[segment, source, region, owner, month][column - 5] += c.value
            if metric != "bookings":
                note(family, segment, source, region, owner, c.value)

    open_rows = {}
    for metric, slot in (("open_pipeline_deals", 0), ("open_pipeline_cents", 1)):
        for c in query(
            store,
            catalog,
            metric,
            ["segment", "source", "region", "booking_owner"],
            None,
            None,
            as_of,
            known_at=known_at,
        ):
            if not c.value:
                continue
            row = open_rows.setdefault(c.key, [0, 0, 0])
            row[slot] = c.value
            if slot:
                row[2] = sum(c.contract.incomplete.values())
    for (segment, source, region, owner), (deals, _, _) in open_rows.items():
        note("open", segment, source, region, owner, deals)

    for family, metric, win in (
        ("opportunities_created", "opportunities_created", window),
        ("won_deals", "won_deals", window),
        ("lost_deals", "lost_deals", window),
        ("open", "open_pipeline_deals", None),
    ):
        attribution[family]["region_fallback_current"] = _fallbacks(
            store, catalog, metric, win, as_of, known_at
        )
        attribution[family].setdefault("owner_fallback", 0)
    attrs = opportunity_attributes(store, as_of, known_at)
    who = lambda i: attrs.get(i, {"sourcing_rep": UNKNOWN, "campaign": NO_CAMPAIGN})
    deals = {
        "won": _deals(store, catalog, "bookings", window, as_of, known_at),
        "lost": _deals(store, catalog, "lost_deals", window, as_of, known_at),
        "open": _deals(store, catalog, "open_pipeline_deals", None, as_of, known_at),
    }
    by_deal = {
        kind: {
            i: (d[2], d[3], who(i)["sourcing_rep"], who(i)["campaign"])
            for i, d in found.items()
        }
        for kind, found in deals.items()
    }
    # the sourcing rep and campaign tables: the same events, record by record, keyed by the dimension and not by region or owner
    tables = {
        "sourcing_rep": defaultdict(lambda: [0, 0, 0, 0]),
        "campaign": defaultdict(lambda: [0, 0, 0, 0]),
    }

    def event(family, segment, source, month, rep, campaign, column, cents=0):
        for name, key in (("sourcing_rep", rep), ("campaign", campaign)):
            row = tables[name][segment, source, key, month]
            row[column] += 1
            if column == 1:
                row[2] += cents
        a = attribution[family]
        a["sourcing_rep_unknown"] += rep == UNKNOWN
        a["campaign_none"] += campaign == NO_CAMPAIGN

    for family in FAMILIES:
        attribution[family]["sourcing_rep_unknown"] = attribution[family][
            "campaign_none"
        ] = 0
    for r in admission_records:
        month = (r.get("counted") or "")[:7]
        if month in months:
            event(
                "opportunities_created",
                r["segment"],
                r["source"],
                month,
                r["sourcing_rep"],
                r["campaign"],
                0,
            )
    for kind, family, column in (("won", "won_deals", 1), ("lost", "lost_deals", 3)):
        for i, (segment, source, _, _, cents) in deals[kind].items():
            month = who(i).get("closed_month")
            if month in months:
                event(
                    family,
                    segment,
                    source,
                    month,
                    who(i)["sourcing_rep"],
                    who(i)["campaign"],
                    column,
                    cents or 0,
                )
    for i in deals["open"]:
        attribution["open"]["sourcing_rep_unknown"] += who(i)["sourcing_rep"] == UNKNOWN
        attribution["open"]["campaign_none"] += who(i)["campaign"] == NO_CAMPAIGN
    owners = (
        {k[3] for k in facts}
        | {k[3] for k in open_rows}
        | {v[1] for d in by_deal.values() for v in d.values()}
        | {r["owner"] for r in admission_records}
    )
    reps = {k[2] for k in tables["sourcing_rep"]} | {
        v[2] for d in by_deal.values() for v in d.values()
    }
    campaigns = {k[2] for k in tables["campaign"]} | {
        v[3] for d in by_deal.values() for v in d.values()
    }
    campaigns |= {r["campaign"] for r in admission_records}
    measures = ["opportunities_created", "won_deals", "bookings_cents", "lost_deals"]
    return {
        "block": {
            "months": months,
            "owner_clocks": dict(CLOCKS),
            "actual": {
                "columns": ACTUAL_COLUMNS,
                "rows": [[*k, *v] for k, v in sorted(facts.items())],
            },
            "by_sourcing_rep": {
                "columns": ["segment", "source", "sourcing_rep", "month", *measures],
                "rows": [[*k, *v] for k, v in sorted(tables["sourcing_rep"].items())],
            },
            "by_campaign": {
                "columns": ["segment", "source", "campaign", "month", *measures],
                "rows": [[*k, *v] for k, v in sorted(tables["campaign"].items())],
            },
            "unattributed": {
                "columns": ["segment", "source", "month", "opportunities_created"],
                "rows": residual,
                "note": "admissions the snapshot counts for a lane and month that have no opportunity record to attribute to a region, owner, sourcing rep or campaign",
            },
            "open": {
                "as_of": as_of.isoformat(),
                "columns": [
                    "segment",
                    "source",
                    "region",
                    "owner",
                    "deals",
                    "amount_cents",
                    "deals_without_amount",
                ],
                "rows": [[*k, *v] for k, v in sorted(open_rows.items())],
            },
            "attribution": attribution,
        },
        "people": people_table(owners | reps, _people(store, as_of, known_at)),
        "campaigns": _campaigns(store, as_of, known_at, campaigns),
        "by_deal": by_deal,
    }
