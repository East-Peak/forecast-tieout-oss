"""A small quota fixture for the gate 3 tests (not a test module).

The small development company (fourteen months of seed 1) with a plan date in the middle of it, so
it has employees, an open requisition, departures, a backfill and hires the plan could not know.
Targets are made up here: the tests are about the ledger and the revisions, not the plan."""

from dataclasses import replace
from datetime import date
from functools import cache

from engine.harness.synth.quotas import Quarter, build_quotas
from engine.harness.tests.sales_org_support import small_company

PLAN_DATE = date(2022, 6, 30)
QUARTERS = (
    Quarter("FY22-Q3", date(2022, 8, 1), date(2022, 10, 31)),
    Quarter("FY22-Q4", date(2022, 11, 1), date(2023, 1, 31)),
    Quarter("FY23-Q1", date(2023, 2, 1), date(2023, 4, 30)),
)
TARGETS = {
    (seg, q.label): cents
    for q in QUARTERS
    for seg, cents in (
        ("SMB", 30_000_000),
        ("Mid-Market", 60_000_000),
        ("Enterprise", 90_000_000),
    )
}
ADDED = [{"role": "AE", "segment": "SMB", "planned_start": "2022-09-01"}]


def build(people=None, over=20):
    company = small_company()
    return build_quotas(
        company.sim.people if people is None else people,
        company.params,
        PLAN_DATE,
        QUARTERS,
        TARGETS,
        ADDED,
        over,
    )


@cache
def small_quotas():
    return build()


def people_with(**changes_by_pid):
    """The company's people with some fields changed, by person id: a counterfactual roster."""
    return [
        replace(x, **changes_by_pid[x.pid]) if x.pid in changes_by_pid else x
        for x in small_company().sim.people
    ]
