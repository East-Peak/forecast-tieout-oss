"""A generated company with its plan, shared by the plan tie-out tests (not a test module).

The company, its extracts and its plan file come from the shared cache (`generated_support`); the
evidence set, snapshot, deal observations and roster are built once per process as of the plan date,
in contemporaneous mode.
"""

from dataclasses import dataclass
from functools import cache

from engine.harness.catalog import load_catalog
from engine.harness.evidence import load
from engine.harness.evidence.deal_observations import build_deal_observations
from engine.harness.evidence.roster_builder import build_roster_observations
from engine.harness.evidence.snapshot_builder import build_snapshot
from engine.harness.planning.estimate import SOURCE_ROLES, EstimateOptions, estimate
from engine.harness.planning.pooling import Hierarchy
from engine.harness.synth.plan import plan_extract_folders
from engine.harness.synth.records import extract_folder
from engine.harness.tests.test_query_support import CATALOG_PATH
from engine.harness.tests.test_synth_plan import DATES, PLAN_DATE, company

SOURCES = {"BDR Outbound": "bdr", "AE Self-Sourced": "ae_self"}
KNOWN = f"{PLAN_DATE}T23:59:59Z"


@dataclass
class World:
    store: object
    snapshot: object
    deals: object
    roster: object
    evidence: object
    out: object


def plan_folders(out, through_end: bool = False):
    """Every system folder of the extracts at or before the plan date, and the plan file of the plan
    date's extract; with `through_end`, every extract of the company (later evidence and later plan files)."""
    if through_end:
        return sorted(
            p
            for when in DATES
            for p in extract_folder(out, when).iterdir()
            if p.is_dir()
        )
    return [
        *plan_extract_folders(out, DATES, PLAN_DATE),
        extract_folder(out, PLAN_DATE) / "plan_file",
    ]


@cache
def world(variant: str = "demand_limited", seed: int = 1, through_end: bool = False):
    out = company(variant, seed)
    store = load(plan_folders(out, through_end))
    cat = load_catalog(CATALOG_PATH)
    snap = build_snapshot(store, cat, PLAN_DATE, mode="contemporaneous")
    deals = build_deal_observations(
        store, cat, PLAN_DATE, mode="contemporaneous", lanes=snap.lanes
    )
    roster = build_roster_observations(store, cat, PLAN_DATE, mode="contemporaneous")
    hierarchy = Hierarchy.by_dimensions(snap.lanes, drop_order=("source", "segment"))
    options = EstimateOptions(source_roles=dict(SOURCE_ROLES, **SOURCES))
    evidence = estimate(snap, deals, roster, hierarchy, PLAN_DATE, KNOWN, options)
    return World(store, snap, deals, roster, evidence, out)
