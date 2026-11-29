"""The required-demand solve at the plan date of a generated company (seed 1), both variants.

The target is the plan's own: the bookings lines the planning team wrote with role `target`, read from
the plan file of the plan-date extract. Nothing here pins dollars: it checks that the status is one of
the three, that it is consistent with what a rerun at the solution gives, and (in the capacity-bound
variant) says whether the plan's target is reachable under capacity."""

import json
from datetime import date
from functools import cache

import numpy as np
import pytest

from engine.harness.catalog import load_catalog
from engine.harness.evidence import load
from engine.harness.evidence.deal_observations import build_deal_observations
from engine.harness.evidence.roster_builder import build_roster_observations
from engine.harness.evidence.snapshot_builder import build_snapshot
from engine.harness.planning.estimate import estimate
from engine.harness.planning.forecast import (
    ForecastOptions,
    check_flow,
    default_horizon_months,
    fiscal_year_bookings,
    forecast,
)
from engine.harness.planning.solve import solve_required_demand
from engine.harness.scripts.backtest_dev import (
    CATALOG_PATH,
    FISCAL_YEAR,
    _estimate_options,
    _hierarchy,
)
from engine.harness.synth.params import CompanyParams
from engine.harness.synth.records import extract_folder
from engine.harness.tests.generated_support import generated_dir

PLAN_DATE = date(2025, 1, 24)
TOLERANCE = 1.0
OPTIONS = ForecastOptions(step_days=7)


@cache
def plan_case(variant: str):
    """(snapshot, deals, roster, assumptions, target in cents) at the plan date, built once per process."""
    out = generated_dir(CompanyParams.for_variant(variant), 1)
    path = extract_folder(out, PLAN_DATE) / "plan_file" / "plan_lines.jsonl"
    lines = [json.loads(x) for x in path.read_text().splitlines()]
    target = sum(
        x["value"] for x in lines if x["metric"] == "bookings" and x["role"] == "target"
    )
    folders = sorted(p for p in (out / "extracts").glob("extract_*/*") if p.is_dir())
    store, catalog = load(folders), load_catalog(CATALOG_PATH)
    snap = build_snapshot(store, catalog, PLAN_DATE, mode="contemporaneous")
    deals = build_deal_observations(
        store, catalog, PLAN_DATE, mode="contemporaneous", lanes=snap.lanes
    )
    roster = build_roster_observations(
        store, catalog, PLAN_DATE, mode="contemporaneous"
    )
    evidence = estimate(snap, deals, roster, _hierarchy(snap.lanes), PLAN_DATE, f"{PLAN_DATE}T23:59:59Z", _estimate_options())  # fmt: skip
    return snap, deals, roster, evidence, int(target)


@cache
def plan_solve(variant: str):
    snap, deals, roster, evidence, target = plan_case(variant)
    return solve_required_demand(
        snap, deals, roster, evidence, PLAN_DATE, target, OPTIONS, fiscal_year=FISCAL_YEAR
    )  # fmt: skip


def rerun(variant: str, s: float):
    snap, deals, roster, evidence, _ = plan_case(variant)
    lanes = {lane: s for lane in snap.lanes}
    options = ForecastOptions(step_days=7, demand_scale=lanes)
    horizon = default_horizon_months(PLAN_DATE)
    return forecast(snap, deals, roster, evidence, PLAN_DATE, horizon, options)


@pytest.mark.parametrize("variant", ["capacity_constrained", "demand_limited"])
def test_the_plan_target_has_a_status_and_the_status_is_consistent_with_a_rerun(
    variant,
):
    got = plan_solve(variant)
    assert got.status in ("feasible", "infeasible", "not_found")
    assert got.fiscal_year == FISCAL_YEAR and len(got.evaluations) >= 2
    assert got.target == pytest.approx(plan_case(variant)[4] / 100.0)
    assert got.floor < got.forecast_bookings
    assert all(e.bookings <= got.upper_bound for e in got.evaluations)
    assert got.base.manifest.as_of == str(PLAN_DATE)
    if got.status == "feasible":
        assert got.s >= 0 and abs(got.bookings - got.target) <= TOLERANCE
        fy = fiscal_year_bookings(rerun(variant, got.s), FISCAL_YEAR).total
        assert fy == pytest.approx(got.target, abs=TOLERANCE)
        assert got.already_met == (got.s <= 1.0)
        need = got.required
        assert np.nansum(need.mqls.delta) * (1 if got.s >= 1 else -1) >= 0
        assert check_flow(got.solution)["capacity"] < 1e-6
    elif got.status == "not_found":
        assert (
            got.reason and got.s is None and got.ceiling is None
        )  # never passed off as infeasible
    else:
        assert got.ceiling < got.target and got.shortfall > 0 and got.binding
        assert got.ceiling == got.upper_bound
        unlimited = fiscal_year_bookings(rerun(variant, 1e6), FISCAL_YEAR).total
        assert (
            unlimited <= got.upper_bound
        )  # the bound holds at every s, this one included


def test_in_the_capacity_constrained_variant_the_solution_says_which_teams_are_full_and_when_demand_counts():
    got = plan_solve("capacity_constrained")
    verdict = {
        "feasible": "reachable",
        "infeasible": "not reachable",
        "not_found": "not found",
    }
    print(f"capacity_constrained seed 1: the plan's target is {verdict[got.status]} under capacity: {got.reason}")  # fmt: skip
    if got.status == "feasible":
        assert got.s > 1.0  # the plan reaches beyond the forecast
        assert got.binding  # and in doing so fills a team
        months, marginal = got.required.months, got.required.marginal
        last = max(
            i for i, m in enumerate(months) if m <= "2026-01"
        )  # the fiscal year's last month
        assert all(marginal[i] == 0.0 for i in range(last + 1, len(months)))
        assert (
            marginal[months.index("2025-03")] > marginal[last]
        )  # early demand counts more than late
