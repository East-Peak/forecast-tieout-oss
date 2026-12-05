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


def owner_table(ids, people) -> dict:
    """Every owner id the facts name, with the person's name, role and the day they left (a departed rep stays). An id with
    no person row stays an id with no name."""
    by_user = {p["user_id"]: p for p in people}
    table = {}
    for i in sorted(ids):
        if i == UNKNOWN:
            table[i] = {"name": NO_OWNER, "role": None, "left": None}
            continue
        p = by_user.get(i)
        left = p["end_date"] if p else None
        table[i] = {
            "name": p["name"] if p else None,
            "role": p["role"] if p else None,
            "left": None if left is None else str(left)[:10],
        }
    return table


def _people(store, as_of: date, known_at) -> list[dict]:
    """The roster rows that name a Salesforce user: user id, name, role and last day, from the evidence's person view."""
    asof = make_asof(store, as_of, known_at)
    rows = asof._rows(
        "SELECT user_id, name, role, end_date FROM asof_person(?, ?) WHERE user_id IS NOT NULL",
        asof.t,
        asof.k,
    )
    return [{"user_id": u, "name": n, "role": r, "end_date": e} for u, n, r, e in rows]


def _fallbacks(store, catalog, metric, window, as_of, known_at) -> int:
    """Rows the region fell back to the account's current country for, because it did not exist at creation."""
    cells = query(
        store, catalog, metric, ["region"], None, window, as_of, known_at=known_at
    )
    return sum(c.contract.counts.get("attribute_fallback_current", 0) for c in cells)


def _by_deal(store, catalog, metric, window, as_of, known_at) -> dict:
    """Each record the metric counts with its region and its booking owner: a coarse query, each of its few cells
    resolved to its records once."""
    out = {}
    for c in query(
        store,
        catalog,
        metric,
        ["region", "booking_owner"],
        None,
        window,
        as_of,
        known_at=known_at,
    ):
        if c.value:
            for r in records(store, catalog, c):
                out[r.id] = (c.key[0], c.key[1])
    return out


def read_facts(
    store, catalog, as_of: date, start: date, months, admission_records, admitted
) -> dict:
    """`block` (what the funnel carries as `facts`), `owners` (the name table) and `by_deal` (each won, lost and open
    deal's region and owner, for the Deals lists). `admission_records` are the opportunity records with their region and
    owner; `admitted` is the snapshot's admissions by lane and month, `{(segment, source): {month: count or None}}`."""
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
    by_deal = {
        "won": _by_deal(store, catalog, "won_deals", window, as_of, known_at),
        "lost": _by_deal(store, catalog, "lost_deals", window, as_of, known_at),
        "open": _by_deal(store, catalog, "open_pipeline_deals", None, as_of, known_at),
    }
    owners = (
        {k[3] for k in facts}
        | {k[3] for k in open_rows}
        | {o for d in by_deal.values() for _, o in d.values()}
        | {r["owner"] for r in admission_records}
    )
    return {
        "block": {
            "months": months,
            "owner_clocks": dict(CLOCKS),
            "actual": {
                "columns": ACTUAL_COLUMNS,
                "rows": [[*k, *v] for k, v in sorted(facts.items())],
            },
            "unattributed": {
                "columns": ["segment", "source", "month", "opportunities_created"],
                "rows": residual,
                "note": "admissions the snapshot counts for a lane and month that have no opportunity record to attribute to a region or owner",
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
        "owners": owner_table(owners, _people(store, as_of, known_at)),
        "by_deal": by_deal,
    }
