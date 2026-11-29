"""A generated development company (seed 1) with its plan, as the gap bridge reads it (not a test module).

The freeze state is the plan date's; the state of a later date is built from the extracts known by
then. Both come from the shared cache of generated companies; the evidence sets are built once per
process, in contemporaneous mode, as the plan tie-out tests build theirs.
"""

import json
from datetime import date, datetime
from functools import cache

from engine.harness.catalog import load_catalog
from engine.harness.evidence import load
from engine.harness.evidence.deal_observations import build_deal_observations
from engine.harness.evidence.plan_reader import read_plan_lines
from engine.harness.evidence.roster_builder import build_roster_observations
from engine.harness.evidence.snapshot_builder import build_snapshot
from engine.harness.planning.bridge import State
from engine.harness.planning.estimate import SOURCE_ROLES, EstimateOptions, estimate
from engine.harness.planning.pooling import Hierarchy
from engine.harness.synth.params import CompanyParams
from engine.harness.synth.records import extract_folder
from engine.harness.tests.generated_support import generated_dir
from engine.harness.tests.test_query_support import CATALOG_PATH
from engine.harness.tests.test_synth_plan import PLAN_DATE

SOURCES = {"BDR Outbound": "bdr", "AE Self-Sourced": "ae_self"}
FREEZE_END = datetime(2025, 1, 24, 23, 59, 59)
MID_YEAR = date(2025, 7, 31)


@cache
def company(variant: str, seed: int = 1):
    return generated_dir(CompanyParams.for_variant(variant), seed)


def folders_through(out, when: date):
    dates = json.loads((out / "truth" / "manifest.json").read_text())["extract_dates"]
    return sorted(
        p
        for d in map(date.fromisoformat, dates)
        if d <= when
        for p in extract_folder(out, d).iterdir()
        if p.is_dir()
    )


@cache
def state(variant: str, when: date, seed: int = 1) -> State:
    out = company(variant, seed)
    store, catalog = load(folders_through(out, when)), load_catalog(CATALOG_PATH)
    snap = build_snapshot(store, catalog, when, mode="contemporaneous")
    deals = build_deal_observations(
        store, catalog, when, mode="contemporaneous", lanes=snap.lanes
    )
    roster = build_roster_observations(store, catalog, when, mode="contemporaneous")
    hierarchy = Hierarchy.by_dimensions(snap.lanes, drop_order=("source", "segment"))
    options = EstimateOptions(source_roles=dict(SOURCE_ROLES, **SOURCES))
    evidence = estimate(
        snap, deals, roster, hierarchy, when, f"{when}T23:59:59Z", options
    )
    return State(snap, deals, roster, evidence, when, f"{when}T23:59:59Z")


@cache
def plan(variant: str, seed: int = 1):
    store = load(folders_through(company(variant, seed), PLAN_DATE))
    return read_plan_lines(store, "FY25-v1", FREEZE_END)
