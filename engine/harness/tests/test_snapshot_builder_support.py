"""Shared helpers for the snapshot builder tests (no tests live here).

A generated company is written once per process into a temp folder; its evidence store, its
extract folders and its observable truth are cached by (variant, seed, small). The truth is
loaded only to compare: no builder code reads it.
"""

import tempfile
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import numpy as np

from engine.harness.catalog import load_catalog
from engine.harness.contract.snapshot import Snapshot
from engine.harness.evidence import load
from engine.harness.synth.cli import generate, small_params
from engine.harness.synth.params import CompanyParams
from engine.harness.synth.truth import load_truth
from engine.harness.tests.test_query_support import CATALOG_PATH

# the generator names two lanes' sources differently from the catalog's members
SOURCE_NAME = {"Outbound": "BDR Outbound", "SelfSourced": "AE Self-Sourced"}
LANE_MEASURES = (
    "leads",
    "mqls",
    "arrivals",
    "queue_start",
    "admissions",
    "reopened",
    "queue_end",
    "opportunities_created",
    "open_start",
    "wins",
    "losses",
    "deleted",
    "open_end",
    "bookings_cents",
)
TEAM_MEASURES = ("heads",)
MASKED = (
    "spend_cents",
    "bdr_exposure",
    "ramped_heads",
    "ramp_exposure",
    "carrying_capacity",
)


@dataclass
class Company:
    store: object
    folders: list
    truth: Snapshot
    root: Path
    seed: int
    variant: str
    sim: object = None


_ROOT = Path(tempfile.mkdtemp(prefix="snapshot_builder_"))


@cache
def catalog():
    return load_catalog(CATALOG_PATH)


@cache
def company(variant: str, seed: int, small: bool) -> Company:
    out = _ROOT / f"{variant}_{seed}_{'small' if small else 'default'}"
    params = small_params(variant) if small else CompanyParams.for_variant(variant)
    made = generate(params, seed, out)
    folders = sorted(p for p in (out / "extracts").glob("extract_*/*") if p.is_dir())
    truth = load_truth(out / "truth" / "observable_snapshot.json")
    return Company(load(folders), folders, truth, out, seed, variant, made.sim)


@cache
def snapshot_for(variant: str, seed: int, small: bool):
    """(company, its Snapshot at the final extract in reconstructed mode), built once per process."""
    from engine.harness.evidence.snapshot_builder import build_snapshot

    co = company(variant, seed, small)
    return co, build_snapshot(co.store, catalog(), end_of(co), mode="reconstructed")


def lane_name(truth_lane: str) -> str:
    """A generator lane key in the catalog's vocabulary."""
    parts = dict(p.split("=") for p in truth_lane.split(";"))
    parts["source"] = SOURCE_NAME.get(parts["source"], parts["source"])
    return ";".join(f"{d}={m}" for d, m in sorted(parts.items()))


def _fill(snapshot: Snapshot, measure: str, truth_lanes, months, reasons=None):
    """`measure` of `snapshot` on the truth's lanes and months (zeros where absent); exits by `reasons`."""
    m = getattr(snapshot, measure)
    mine_lanes = {lane: i for i, lane in enumerate(snapshot.lanes)}
    mine_months = {mo: i for i, mo in enumerate(snapshot.months)}
    shape = (len(truth_lanes), len(months)) + ((len(reasons),) if reasons else ())
    out = np.zeros(shape, dtype=m.values.dtype)
    for i, lane in enumerate(truth_lanes):
        for j, month in enumerate(months):
            if lane in mine_lanes and month in mine_months:
                cell = m.values[mine_lanes[lane], mine_months[month]]
                out[i, j] = (
                    [cell[snapshot.exit_reasons.index(r)] for r in reasons]
                    if reasons
                    else cell
                )
    return out


def compare(mine: Snapshot, truth: Snapshot) -> dict[str, list]:
    """Cell differences per measure, over the truth's unmasked cells; plus mass in lanes the truth lacks."""
    diffs: dict[str, list] = {}
    t_lanes = [lane_name(x) for x in truth.lanes]
    for name in (*LANE_MEASURES, "exits"):
        t = getattr(truth, name)
        if t.missing.any():
            continue
        reasons = truth.exit_reasons if name == "exits" else None
        got = _fill(mine, name, t_lanes, truth.months, reasons)
        diffs[name] = [
            (t_lanes[i[0]], truth.months[i[1]], *i[2:], int(got[i]), int(t.values[i]))
            for i in map(tuple, np.argwhere(got != t.values))
        ]
        extra = [
            lane
            for i, lane in enumerate(mine.lanes)
            if lane not in set(t_lanes) and getattr(mine, name).values[i].any()
        ]
        if extra:
            diffs[name].append(("lanes the truth lacks", tuple(extra)))
    teams = {x: i for i, x in enumerate(mine.teams)}
    diffs["heads"] = [
        (
            team,
            month,
            int(mine.heads.values[teams[team], mine.months.index(month)]),
            int(v),
        )
        for i, team in enumerate(truth.teams)
        for j, month in enumerate(truth.months)
        if team in teams
        and month in mine.months
        and mine.heads.values[teams[team], mine.months.index(month)]
        != (v := truth.heads.values[i, j])
    ]
    return diffs


def end_of(co: Company):
    """The business date of the final extract: the Snapshot's T."""
    from datetime import date

    return date.fromisoformat(max(p.parent.name[len("extract_") :] for p in co.folders))


def unseen_lane_records(co: Company, snapshot_lanes=None) -> dict[str, str]:
    """Opportunities the catalog puts in a lane the generator does not have, with the lane the generator
    gave them (in the catalog's vocabulary): the records the truth places by information no extract shows."""
    from engine.harness.evidence.lanes import make_asof, record_lanes
    from engine.harness.synth.sim import sfid

    asof = make_asof(co.store, end_of(co), None, "reconstructed")
    mine = record_lanes(co.store, catalog(), asof, "opportunities_created")
    have = {lane_name(x) for x in co.truth.lanes}
    original = {
        sfid("opp", o.n): lane_name(co.sim.lane_keys[o.lane]) for o in co.sim.opps
    }
    return {opp: original[opp] for opp, lane in mine.items() if lane not in have}


def same_snapshot(a: Snapshot, b: Snapshot) -> list[str]:
    """What differs between two Snapshots: field names (empty when they are the same)."""
    from engine.harness.contract.snapshot import _MEASURES

    out = [
        name
        for name in (
            "lanes",
            "teams",
            "months",
            "exit_reasons",
            "lane_team",
            "persons",
            "roster",
            "outstanding_episodes",
            "pending_requisitions",
        )
        if getattr(a, name) != getattr(b, name)
    ]
    for name in _MEASURES:
        x, y = getattr(a, name), getattr(b, name)
        if not (
            np.array_equal(x.values, y.values)
            and np.array_equal(x.missing, y.missing)
            and x.bound == y.bound
        ):
            out.append(name)
    return out
