"""What the report scripts share: arguments, the held-out refusal, one company at a time in worker
processes, failure handling and cleanup of the generated folders (not a script to run itself)."""

import argparse
import json
import multiprocessing
import shutil
import tempfile
import time
import traceback
from datetime import date, datetime
from pathlib import Path

from engine.harness.catalog import load_catalog
from engine.harness.evidence import load
from engine.harness.evidence.deal_observations import build_deal_observations
from engine.harness.evidence.plan_reader import read_plan_lines
from engine.harness.evidence.roster_builder import build_roster_observations
from engine.harness.evidence.snapshot_builder import build_snapshot
from engine.harness.planning.bridge import State
from engine.harness.planning.estimate import estimate
from engine.harness.scripts.backtest_dev import (
    CATALOG_PATH,
    FISCAL_YEAR,
    HELD_OUT_SEEDS,
    VARIANTS,
    _estimate_options,
    _hierarchy,
    generate_company,
)
from engine.harness.synth.params import CompanyParams
from engine.harness.synth.records import extract_folder

PLAN_DATE = CompanyParams().plan_date
MID_YEAR = date(2025, 7, 31)
PLAN_VERSION = "FY25-v1"

__all__ = [
    "FISCAL_YEAR",
    "MID_YEAR",
    "PLAN_DATE",
    "build_state",
    "dollars",
    "drive",
    "extract_dates",
    "generate_company",
    "read_plan",
]


def dollars(cents) -> int:
    """Whole dollars from cents."""
    return round(cents / 100)


def extract_dates(root: Path) -> list[date]:
    """The dates of the company's extracts, oldest first, as its manifest lists them."""
    dates = json.loads((root / "truth" / "manifest.json").read_text())["extract_dates"]
    return sorted(map(date.fromisoformat, dates))


def _folders_through(root: Path, when: date) -> list[Path]:
    """The system folders of every extract made on or before `when`."""
    return sorted(
        p
        for d in extract_dates(root)
        if d <= when
        for p in extract_folder(root, d).iterdir()
        if p.is_dir()
    )


def build_state(root: Path, when: date, fit_log: dict | None = None) -> State:
    """The snapshot, deals, roster and evidence as of `when`, from the extracts known by then.
    `fit_log`, when given, receives the strength fits the evidence estimate made, by pooling family."""
    store, catalog = load(_folders_through(root, when)), load_catalog(CATALOG_PATH)
    snap = build_snapshot(store, catalog, when, mode="contemporaneous")
    deals = build_deal_observations(
        store, catalog, when, mode="contemporaneous", lanes=snap.lanes
    )
    roster = build_roster_observations(store, catalog, when, mode="contemporaneous")
    known = f"{when}T23:59:59Z"
    evidence = estimate(
        snap, deals, roster, _hierarchy(snap.lanes), when, known, _estimate_options(),
        fit_log=fit_log,
    )  # fmt: skip
    return State(snap, deals, roster, evidence, when, known)


def read_plan(root: Path):
    """The plan's lines as the plan-date extract held them."""
    store = load(_folders_through(root, PLAN_DATE))
    return read_plan_lines(store, PLAN_VERSION, _end_of(PLAN_DATE))


def _end_of(when: date):
    return datetime(when.year, when.month, when.day, 23, 59, 59)


# ---- the command line and the run ----------------------------------------------------------------


def parse(description: str, argv) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=description)
    ap.add_argument("--variants", nargs="+", choices=VARIANTS, default=list(VARIANTS))
    ap.add_argument("--seeds", nargs="+", type=int, default=[1, 2, 3, 4, 5])
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--workdir", type=Path)
    ap.add_argument("--out", type=Path, help="also write the report as JSON")
    ap.add_argument(
        "--keep", action="store_true", help="keep each company's generated folder"
    )
    args = ap.parse_args(argv)
    if bad := [s for s in args.seeds if s in HELD_OUT_SEEDS]:
        ap.error(f"seeds {bad} are held out for scoring; development uses 1 to 20")
    return args


def _one(job) -> dict:
    """One company: generate, analyze, and delete the folder (unless kept), whatever happens."""
    analyze, variant, seed, workdir, keep = job
    result = {"variant": variant, "seed": seed}
    root = None
    try:
        root = generate_company(variant, seed, Path(workdir))
        result.update(analyze(root, variant, seed))
    except Exception:  # noqa: BLE001 one company failing must not stop the run
        result["error"] = traceback.format_exc()
    finally:
        if root is not None and not keep:
            shutil.rmtree(root, ignore_errors=True)
    return result


def drive(description: str, argv, analyze, render, summarize, *, name: str) -> int:
    """Run `analyze(root, variant, seed)` over the companies, print `render` of those that worked
    and then the failures, write JSON when asked; non-zero when any company failed."""
    args = parse(description, argv)
    workdir = args.workdir or Path(tempfile.mkdtemp(prefix=f"{name}_"))
    workdir.mkdir(parents=True, exist_ok=True)
    jobs = [
        (analyze, v, s, str(workdir), args.keep)
        for v in args.variants
        for s in args.seeds
    ]
    began = time.time()
    if args.workers > 1:
        with multiprocessing.get_context("fork").Pool(
            args.workers, maxtasksperchild=1
        ) as pool:
            done = pool.map(_one, jobs, chunksize=1)
    else:
        done = [_one(j) for j in jobs]
    ok = [c for c in done if "error" not in c]
    failed = [c for c in done if "error" in c]
    print(render(ok))
    print(f"\n{len(ok)} companies in {time.time() - began:.0f}s")
    for c in failed:
        print(f"\nFAILED {c['variant']} seed {c['seed']}:\n{c['error']}")
    if failed:
        print(f"\n!!! {len(failed)} of {len(done)} companies FAILED !!!")
    if args.out:
        report = {"companies": done, "summary": summarize(ok)}
        args.out.write_text(json.dumps(report, indent=1, default=float))
    return 1 if failed else 0
