"""Second-shape proof: forecast a dataset the generator did not write, then score it on the file.

    python -m engine.harness.scripts.second_shape <dataset folder> --as-of 2017-06-30 2017-09-30

The folder is the Maven Analytics "CRM Sales Opportunities" CSVs (never in this repository). For each
as-of date T the script builds the extract of what was known at T (adapters/maven_crm), runs the evidence
engine and the planning forecast, and prints the forecast of bookings from T to the end of the year in
total and by segment, the actual from the whole file, the error, a trailing run-rate baseline, and every
flag and unavailable reason the engine raised. `--draws N` adds a range from N bootstrap replicates.
The actual is read after the forecast is finished, from the full file, in its own function.
"""

import argparse
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

import numpy as np

from engine.harness.adapters.maven_crm.convert import (
    read_deals,
    read_offices,
    write_extract,
)
from engine.harness.catalog import load_catalog
from engine.harness.contract.keys import parse_lane_key
from engine.harness.evidence import load
from engine.harness.evidence.deal_observations import build_deal_observations
from engine.harness.evidence.roster_builder import build_roster_observations
from engine.harness.evidence.snapshot_builder import build_snapshot
from engine.harness.planning.estimate import (
    SOURCE_ROLES,
    EstimateOptions,
    estimate,
    estimate_draws,
)
from engine.harness.planning.forecast import (
    ForecastOptions,
    default_horizon_months,
    fiscal_year_bookings,
    forecast,
)
from engine.harness.planning.pooling import Hierarchy
from engine.harness.planning.simulate import simulate

CATALOG_PATH = (
    Path(__file__).resolve().parents[1] / "adapters" / "maven_crm" / "catalog.yaml"
)
YEAR_END = date(2017, 12, 31)
FISCAL_START_MONTH = 1  # the company's year is the calendar year
TRAILING_MONTHS = 12


def segment_of(lane: str) -> str:
    return parse_lane_key(lane).get("segment", "*")


def month_label(day: date) -> str:
    return day.isoformat()[:7]


# ---- the actual: the only place the full file is read for scoring ----------------------------------


def actual_bookings(folder: Path, after: date, until: date) -> dict[str, float]:
    """Won dollars by regional office for deals closing after `after` and by `until`, from the full file."""
    offices = read_offices(folder)
    out: dict[str, float] = {}
    for d in read_deals(folder):
        if d.stage == "Won" and after < date.fromisoformat(d.closed) <= until:
            out[offices[d.agent]] = out.get(offices[d.agent], 0.0) + float(d.value)
    return out


# ---- the baseline ------------------------------------------------------------------------------------


def run_rate(monthly: np.ndarray, months_left: int) -> np.ndarray:
    """Per lane: the mean month of the trailing history times the months left.

    `monthly` is dollars by (lane, month). History starts at the first month in which any lane booked
    anything (a file that begins closing mid-stream has no earlier months to average) and is cut to
    the last twelve."""
    booked = np.flatnonzero(monthly.sum(axis=0) > 0)
    if not len(booked):
        return np.zeros(len(monthly))
    history = monthly[:, booked[0] :][:, -TRAILING_MONTHS:]
    return history.mean(axis=1) * months_left


# ---- the forecast: no actual in here --------------------------------------------------------------------


def forecast_from(extract: Path, as_of: date, draws: int, seed: int):
    """Everything the engine says at `as_of` from the extract alone."""
    store = load([extract / "salesforce", extract / "people_system"])
    catalog = load_catalog(CATALOG_PATH)
    snap = build_snapshot(store, catalog, as_of, mode="contemporaneous")
    deals = build_deal_observations(
        store, catalog, as_of, mode="contemporaneous", lanes=snap.lanes
    )
    roster = build_roster_observations(store, catalog, as_of, mode="contemporaneous")
    known = f"{as_of}T23:59:59Z"
    hierarchy = Hierarchy.by_dimensions(snap.lanes, drop_order=("source", "segment"))
    options = EstimateOptions(source_roles=dict(SOURCE_ROLES))
    evidence = estimate(snap, deals, roster, hierarchy, as_of, known, options)
    horizon = default_horizon_months(as_of, FISCAL_START_MONTH)
    stepped = ForecastOptions(fiscal_year_start_month=FISCAL_START_MONTH)
    fc = forecast(snap, deals, roster, evidence, as_of, horizon, stepped)
    dist = None
    if draws:
        replicates = estimate_draws(
            snap, deals, roster, hierarchy, as_of, known, options,
            np.random.default_rng(seed), draws,
        )  # fmt: skip
        dist = simulate(
            snap, deals, roster, replicates, as_of, horizon,
            np.random.default_rng(seed + 1000), stepped, fiscal_year=as_of.year,
        )  # fmt: skip
    return snap, fc, dist


def months_ahead(fc, as_of: date, until: date) -> list[int]:
    """Indexes of the forecast months after T's month through `until`'s month."""
    first, last = month_label(as_of), month_label(until)
    return [i for i, m in enumerate(fc.months) if first < m <= last]


def by_segment(lanes, values) -> dict[str, float]:
    out: dict[str, float] = {}
    for lane, v in zip(lanes, values, strict=True):
        out[segment_of(lane)] = out.get(segment_of(lane), 0.0) + float(v)
    return out


# ---- the report ------------------------------------------------------------------------------------------


def money(x: float) -> str:
    return f"${x:,.0f}"


def error(forecast_total: float, actual: float) -> str:
    return f"{(forecast_total - actual) / actual:+.1%}" if actual else "n/a"


def print_comparison(name: str, forecasted: dict, actual: dict) -> None:
    keys = sorted(set(forecasted) | set(actual))
    print(f"  {name:<22}{'forecast':>14}{'actual':>14}{'error':>9}")
    for k in [*keys, "TOTAL"]:
        f = sum(forecasted.values()) if k == "TOTAL" else forecasted.get(k, 0.0)
        a = sum(actual.values()) if k == "TOTAL" else actual.get(k, 0.0)
        print(f"  {k:<22}{money(f):>14}{money(a):>14}{error(f, a):>9}")


def report(folder: Path, as_of: date, workdir: Path, draws: int, seed: int) -> None:
    extract = write_extract(folder, workdir, as_of)
    snap, fc, dist = forecast_from(extract, as_of, draws, seed)
    ahead = months_ahead(fc, as_of, YEAR_END)
    model = by_segment(fc.lanes, fc.bookings[:, ahead].sum(axis=1))
    monthly = snap.bookings_cents.values / 100.0
    pace = by_segment(snap.lanes, run_rate(monthly, len(ahead)))
    actual = actual_bookings(folder, as_of, YEAR_END)
    print(
        f"\n=== as of {as_of}: bookings {as_of} to {YEAR_END} ({len(ahead)} months) ==="
    )
    print_comparison("model", model, actual)
    print_comparison("trailing run rate", pace, actual)
    if dist is not None:
        done = fiscal_year_bookings(fc, as_of.year, FISCAL_START_MONTH).actual
        q = {k: v - done for k, v in dist.quantiles.items()}
        low, mid, high = (money(q[p]) for p in (0.1, 0.5, 0.9))
        print(
            f"  model range from {draws} replicates: 10th {low}, median {mid}, 90th {high}"
        )
    print(
        f"  closed to date in {as_of.year}: {money(fiscal_year_bookings(fc, as_of.year, FISCAL_START_MONTH).actual)}"
    )
    print(f"  unavailable lanes: {dict(fc.unavailable) or 'none'}")
    print(f"  fallbacks: {len(fc.fills)}")
    for f in fc.fills:
        print(f"    fill {f.kind} {f.lane}: {f.source}")
    print(f"  flags ({len(fc.flags)}):")
    for f in fc.flags:
        print(f"    [{f.code}] {f.scope}: {f.message}")


def month_end(text: str) -> date:
    """An as-of date that closes its month: the forecast, the actual and the baseline all start
    with the next month, so a mid-month date would compare different periods."""
    day = date.fromisoformat(text)
    if (day + timedelta(days=1)).day != 1:
        raise argparse.ArgumentTypeError(
            f"{text} is not a month end: the forecast covers whole months after T's month,"
            " so a mid-month as-of date would compare different periods"
        )
    return day


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("folder", type=Path, help="the dataset folder (CSV files)")
    p.add_argument(
        "--as-of", nargs="+", type=month_end,
        default=[date(2017, 6, 30), date(2017, 9, 30)],
        help="month-end dates",
    )  # fmt: skip
    p.add_argument(
        "--draws", type=int, default=0, help="bootstrap replicates (0: point only)"
    )
    p.add_argument("--seed", type=int, default=7)
    p.add_argument(
        "--workdir",
        type=Path,
        help="where the extracts go (default: a temporary folder)",
    )
    args = p.parse_args(argv)
    with tempfile.TemporaryDirectory() as scratch:
        work = args.workdir or Path(scratch)
        for as_of in args.as_of:
            report(args.folder, as_of, work, args.draws, args.seed)
    return 0


if __name__ == "__main__":
    sys.exit(main())
