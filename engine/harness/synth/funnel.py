"""Realized funnel rates of one simulated company, read from the simulation's own records.

This is a measurement for the manifest and the realism tests, never an input to anything: it
counts what the mechanism produced in one fiscal year (named by its starting year, Feb to Jan).
"""

from collections import Counter, defaultdict
from datetime import date

from .people import day_of
from .run import Company


def _last(lead, field: str):
    values = [r[3] for r in lead.rows if r[2] == field and r[3]]
    return values[-1] if values else None


def realized_funnel(company: Company, fiscal_year: int = 2025) -> dict:
    sim, p = company.sim, company.params
    d0, d1 = day_of(date(fiscal_year, 2, 1)), day_of(date(fiscal_year + 1, 2, 1))
    p0 = day_of(date(fiscal_year - 1, 2, 1))
    created = lambda lead: date.fromisoformat(lead.created[:10]).toordinal()
    leads = [x for x in sim.leads if d0 <= created(x) < d1]
    mqls = [x for x in sim.leads if x.kind == "mql" and d0 <= x.mql_day < d1]
    converted = [x for x in mqls if x.conv]

    def rate(group):
        stats = defaultdict(lambda: [0, 0])
        for x in mqls:
            key = group(x)
            stats[key][0] += 1
            stats[key][1] += bool(x.conv)
        return {
            k: {"mqls": a, "rate": round(b / a, 4)}
            for k, (a, b) in sorted(stats.items())
        }

    outcomes = Counter()
    for x in mqls:
        if not x.conv:
            outcomes[
                f"{_last(x, 'Disposition__c')}:{_last(x, 'Disposition_Reason__c')}"
            ] += 1
    decided = defaultdict(lambda: [0, 0])
    for o in sim.opps:
        if p0 <= o.created_day < d0 and o.status in ("won", "lost"):
            decided[o.seg][0] += 1
            decided[o.seg][1] += o.status == "won"
    first = company.truth.months.index(f"{fiscal_year}-02")
    last = company.truth.months.index(f"{fiscal_year + 1}-01") + 1
    by_campaign_mqls, by_campaign_opps = Counter(), Counter()
    for x in mqls:
        if x.campaign is not None:
            by_campaign_mqls[x.campaign] += 1
    for o in sim.opps:
        if o.campaign is not None and d0 <= o.created_day < d1:
            by_campaign_opps[o.campaign] += 1
    programs = {}
    for ci, c in enumerate(p.campaigns):
        spend = sum(sim.campaign_spend[ci][first:last])
        programs[c.name] = {
            "source": c.source,
            "spend_cents": spend,
            "mqls": by_campaign_mqls[ci],
            "cost_per_mql_cents": round(spend / by_campaign_mqls[ci])
            if by_campaign_mqls[ci]
            else None,
            "opportunities": by_campaign_opps[ci],
            "cost_per_opportunity_cents": round(spend / by_campaign_opps[ci])
            if by_campaign_opps[ci]
            else None,
        }
    bdr_opps = sum(
        1
        for o in sim.opps
        if o.sourcing is not None
        and o.sourcing.role == "BDR"
        and d0 <= o.created_day < d1
    )
    bdr_months = (
        sum(
            1
            for person in sim.people
            if person.role == "BDR"
            for day in range(d0, d1)
            if person.ramp_factor(day) >= 1.0
        )
        / 30.4375
    )
    return {
        "fiscal_year": fiscal_year,
        "leads": len(leads),
        "mqls": len(mqls),
        "lead_to_mql": round(len(mqls) / len(leads), 4),
        "mql_to_opportunity": round(len(converted) / len(mqls), 4),
        "mql_to_opportunity_by_source": rate(lambda x: sim.lane_defs[x.lane][1]),
        "mql_to_opportunity_by_segment": rate(lambda x: sim.lane_defs[x.lane][0]),
        "unconverted_mql_outcomes": dict(sorted(outcomes.items())),
        "win_rate_by_segment": {
            seg: {"decided": n, "rate": round(w / n, 4)}
            for seg, (n, w) in sorted(decided.items())
        },
        "programs": programs,
        "bdr_opportunities": bdr_opps,
        "bdr_opportunities_per_ramped_month": round(bdr_opps / bdr_months, 2)
        if bdr_months
        else None,
        "bookings_cents": int(company.truth.bookings_cents.values[:, first:last].sum()),
    }
