"""Realism diagnostics of the contract layer (spec decision 11): checked, not tuned.

By segment, at a business date and with what was known by a knowledge date (the business date's
23:00 extract by default): active customers and recurring revenue, renewal obligations due,
matured and unresolved, dollar and logo renewal rates, upsells per customer-year, customer age and
the largest customer's share. Renewal cohorts by fiscal year say when they are startup years or
incomplete. Small samples are reported as they are; a zero denominator is "not applicable" (None).

    python -m engine.harness.synth.contract_diagnostics --variant demand_limited --seed 1
"""

import argparse
import json
import sys
from collections import defaultdict
from datetime import date, timedelta
from statistics import median

from .contracts import Book, book_rows
from .params import SEGMENTS

WINDOW_DAYS = (
    30  # a renewal signed this late still counts; the obligation matures the day after
)


def fiscal_year(d: date) -> int:
    """Fiscal years start February 1 and are named by their starting year."""
    return d.year if d.month >= 2 else d.year - 1


def _ratio(numerator, denominator):
    return numerator / denominator if denominator else None


def _obligation_stats(obligations: list[dict]) -> dict:
    """Rates over obligations whose window has closed and whose outcome is known; every obligation
    with no known outcome is unresolved and shown beside the rates, never inside them."""
    unresolved = [o for o in obligations if o["outcome"] is None]
    matured = [o for o in obligations if o["matured"]]
    resolved = [o for o in matured if o["outcome"] is not None]
    renewed = [o for o in resolved if o["outcome"] == "renewed"]
    due = sum(o["due"] for o in resolved)
    retained = sum(o["retained"] for o in resolved)
    return {
        "obligations_due": len(obligations),
        "matured": len(matured),
        "unresolved": len(unresolved),
        "due_matured_cents": due,
        "retained_cents": retained,
        "unresolved_cents": sum(o["due"] for o in unresolved),
        "dollar_renewal_rate": _ratio(retained, due),
        "logo_renewal_rate": _ratio(len(renewed), len(resolved)),
    }


def diagnose(
    book: Book, as_of: date, company_start: date, known_at: str | None = None
) -> dict:
    rows = book_rows(book, known_at or f"{as_of.isoformat()}T23:00:00Z")
    day = as_of.isoformat()
    latest: dict[str, dict] = {}
    for s in rows["Subscription"]:
        if s["Id"] not in latest or s["Version"] > latest[s["Id"]]["Version"]:
            latest[s["Id"]] = s
    revenue: dict[str, int] = defaultdict(int)
    due: dict[str, int] = defaultdict(int)
    for s in latest.values():
        due[s["ContractId"]] += s["Annual_Value"]
        if s["Start"] <= day < s["Boundary"]:
            revenue[s["AccountId"]] += s["Annual_Value"]
    contracts = rows["Contract"]
    successor = {c["Prior_Contract"]: c for c in contracts if c["Prior_Contract"]}
    retained: dict[str, int] = defaultdict(int)
    for line in rows["OpportunityLineItem"]:
        if line["Movement"] == "renewal":
            retained[line["OpportunityId"]] += line["Annual_Value"]
    kinds = {o["Id"]: o["Type"] for o in rows["Opportunity"]}
    stage = {o["Id"]: o["StageName"] for o in rows["Opportunity"]}
    lost = {
        o.renews for o in book.opps if o.renews and stage.get(o.id) == "Closed Lost"
    }

    first_start: dict[str, date] = {}
    exposure: dict[str, int] = defaultdict(
        int
    )  # customer-days in force before the business date
    obligations = []
    for c in contracts:
        start, boundary = (
            date.fromisoformat(c["Start"]),
            date.fromisoformat(c["Boundary"]),
        )
        account = c["AccountId"]
        first_start[account] = min(first_start.get(account, start), start)
        exposure[account] += max(0, (min(boundary, as_of) - start).days)
        if boundary <= as_of:
            nxt = successor.get(c["Id"])
            obligations.append({
                "account": account, "boundary": boundary, "due": due[c["Id"]],
                "matured": as_of > boundary + timedelta(days=WINDOW_DAYS),
                "outcome": "renewed" if nxt else "lost" if c["Id"] in lost else None,
                "retained": retained[nxt["Originating_Opportunity"]] if nxt else 0,
            })  # fmt: skip
    upsells: dict[str, int] = defaultdict(int)
    for line in rows["OpportunityLineItem"]:
        if kinds.get(line["OpportunityId"]) == "Expansion" and line["Start"] <= day:
            account = next(
                o["AccountId"]
                for o in rows["Opportunity"]
                if o["Id"] == line["OpportunityId"]
            )
            upsells[account] += 1

    segments = {}
    for seg in SEGMENTS:
        mine = {a for a, s in book.segments.items() if s == seg}
        active = {a: v for a, v in revenue.items() if a in mine and v > 0}
        total = sum(active.values())
        ages = sorted((as_of - first_start[a]).days / 365 for a in active)
        years = sum(exposure[a] for a in mine) / 365
        n_upsells = sum(upsells[a] for a in mine)
        segments[seg] = {
            "active_customers": len(active),
            "active_revenue_cents": total,
            **_obligation_stats([o for o in obligations if o["account"] in mine]),
            "upsells": n_upsells,
            "upsells_per_customer_year": _ratio(n_upsells, years),
            "customer_age_years": {"median": median(ages), "max": ages[-1]}
            if ages
            else None,
            "largest_customer_share": _ratio(max(active.values(), default=0), total),
        }
    cohorts = []
    first_fy = fiscal_year(company_start)
    for fy in sorted({fiscal_year(o["boundary"]) for o in obligations}):
        mine = [o for o in obligations if fiscal_year(o["boundary"]) == fy]
        closes = date(fy + 1, 2, 1) + timedelta(days=WINDOW_DAYS)
        labels = [label for label, on in (("startup", fy <= first_fy + 1),
                                          ("incomplete", as_of <= closes)) if on]  # fmt: skip
        cohorts.append({"fiscal_year": fy, "labels": labels, **_obligation_stats(mine)})
    return {"as_of": day, "segments": segments, "cohorts": cohorts}


def main(argv: list[str] | None = None) -> int:
    from .cli import HELD_OUT_SEEDS
    from .contracts import build_book
    from .params import VARIANTS, CompanyParams, Intervention
    from .sim import Simulation

    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--variant", choices=VARIANTS, default="demand_limited")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--as-of", type=date.fromisoformat, default=None)
    args = ap.parse_args(argv)
    if args.seed in HELD_OUT_SEEDS:
        ap.error("seeds 101 to 120 are held out for scoring; development uses 1 to 20")
    params = CompanyParams.for_variant(args.variant)
    sim = Simulation(params, args.seed, Intervention()).run()
    as_of = args.as_of or params.end
    print(json.dumps(diagnose(build_book(sim), as_of, params.start), indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
