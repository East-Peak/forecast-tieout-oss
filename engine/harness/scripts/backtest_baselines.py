"""The naive baselines for the development backtest, scored on the forecast backtest's own outcome.

    python -m engine.harness.scripts.backtest_baselines --seeds 1-20 --workdir <folder> --json out.json

For each variant, seed and as-of date (the plan date and the fiscal mid-year month end), three
forecasts of full-fiscal-year bookings that a revenue team might use instead of the model, each from
what the extracts held by the as-of date: `target` (the plan's annual bookings target), `run_rate`
(closed to date plus the trailing twelve months' monthly pace for the months left) and
`weighted_pipeline` (closed to date plus each open deal's amount times the win rate of resolved
deals that reached its stage; no pipeline not yet created). The outcome is `backtest_dev.score`'s.
Seeds 101 to 120 are held out and refused.
"""

import argparse
import json
import multiprocessing
import sys
import time
import traceback
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np

from engine.harness.catalog import load_catalog
from engine.harness.contract.keys import parse_lane_key
from engine.harness.contract.snapshot import LOST, WON
from engine.harness.evidence import load
from engine.harness.evidence.deal_observations import build_deal_observations
from engine.harness.evidence.plan_reader import read_plan_lines
from engine.harness.evidence.snapshot_builder import build_snapshot
from engine.harness.planning.incidence import effective_end
from engine.harness.planning.pipeline import open_book
from engine.harness.scripts.backtest_dev import (
    CATALOG_PATH,
    FY_MONTHS,
    HELD_OUT_SEEDS,
    MID_YEAR,
    VARIANTS,
    Forecasted,
    _estimate_options,
    generate_company,
    months_after,
    score,
)
from engine.harness.scripts.report_common import PLAN_DATE, PLAN_VERSION
from engine.harness.synth.truth import load_truth

BASELINES = ("target", "run_rate", "weighted_pipeline")
MAX_WORKERS = 4


# ---- the three baselines: plain inputs, no company -----------------------------------------------


def plan_target(lines, months) -> float:
    """Dollars of the plan's bookings target over `months`; within a month, nested lines count once."""
    by_month: dict[str, dict[str, int]] = {}
    for lane, period, cents in lines:
        if period[:7] in months:
            month = by_month.setdefault(period[:7], {})
            month[lane] = month.get(lane, 0) + round(cents)
    if not by_month:
        raise ValueError("the plan states no bookings target in the fiscal year")
    total = 0
    for totals in by_month.values():
        dims = {lane: set(parse_lane_key(lane).items()) for lane in totals}
        total += sum(
            cents
            for a, cents in totals.items()
            if not any(dims[b] < dims[a] for b in totals)
        )
    return total / 100.0


def run_rate(closed_to_date: float, trailing_12: float, months_left: int) -> float:
    """Closed to date plus the trailing twelve months' monthly pace for each month left."""
    return closed_to_date + trailing_12 / 12.0 * months_left


def stage_win_rates(resolved) -> tuple[dict[str, float], float]:
    """Win rate by stage over resolved deals (stages reached, won) that reached it, and overall."""
    reached: dict[str, list[int]] = {}
    for stages, won in resolved:
        for stage in set(stages):
            wins_and_n = reached.setdefault(stage, [0, 0])
            wins_and_n[0] += bool(won)
            wins_and_n[1] += 1
    overall = sum(bool(w) for _, w in resolved) / len(resolved) if resolved else 0.0
    return {s: w / n for s, (w, n) in reached.items()}, overall


def weighted_pipeline(
    closed_to_date: float, open_deals, by_stage, overall: float
) -> float:
    """Closed to date plus each open deal's known amount times its stage's historical win rate."""
    return closed_to_date + sum(
        amount * by_stage.get(stage, overall)
        for stage, amount in open_deals
        if not np.isnan(amount)
    )


# ---- what was known at the as-of date -------------------------------------------------------------


def deal_histories(spells) -> list[tuple[tuple[str, ...], bool]]:
    """One (stages reached, won) per deal from its (deal, seq, done, won, stages) spells.

    A reopened deal counts once, with its last spell's outcome and every stage it reached; a deal
    with a spell still open is not resolved and is left out.
    """
    by_deal: dict = {}
    for deal, seq, done, won, stages in spells:
        by_deal.setdefault(deal, []).append((seq, done, won, stages))
    out = []
    for rows in by_deal.values():
        rows.sort(key=lambda r: r[0])
        if all(done for _, done, _, _ in rows):
            reached = tuple(dict.fromkeys(s for *_, stages in rows for s in stages))
            out.append((reached, bool(rows[-1][2])))
    return out


def resolved_history(deals, as_of, known_at) -> list[tuple[tuple[str, ...], bool]]:
    """Stages reached and whether won, for each deal resolved by `as_of` as recorded by `known_at`."""
    T = np.datetime64(as_of, "D")
    K = np.datetime64(known_at.removesuffix("Z"), "s")
    closed = {i for i, s in enumerate(deals.stages) if s.startswith("Closed")}
    done = (
        np.isin(deals.spell_outcome, (WON, LOST))
        & ~np.isnat(deals.spell_end)
        & (deals.spell_end_recorded_at <= K)
        & (effective_end(deals) <= T)
    )
    transition_day = deals.transition_effective.astype("datetime64[D]")
    known = deals.transition_recorded <= K
    spells = []
    for r in np.flatnonzero(deals.spell_start <= T):
        d = deals.spell_deal[r]
        if not deals.stage_history_complete[d]:
            continue
        a, b = np.searchsorted(deals.transition_deal, [d, d + 1])
        window = known[a:b] & (transition_day[a:b] >= deals.spell_start[r])
        if done[r]:
            window &= transition_day[a:b] <= deals.spell_end[r]
        stages = tuple(
            deals.stages[s]
            for s in deals.transition_stage[a:b][window]
            if s not in closed
        )
        spells.append(
            (
                int(d),
                int(deals.spell_seq[r]),
                bool(done[r]),
                deals.spell_outcome[r] == WON,
                stages,
            )
        )
    return deal_histories(spells)


def _last_complete_month(as_of: date) -> str:
    """The as-of month when the as-of date ends it, else the month before."""
    end_of_month = (as_of + timedelta(days=1)).month != as_of.month
    month = as_of if end_of_month else as_of.replace(day=1) - timedelta(days=1)
    return f"{month.year}-{month.month:02d}"


def baselines_at(store, catalog, as_of: date) -> dict:
    """The three baselines and their inputs as of `as_of`, from the extracts known by then."""
    snap = build_snapshot(store, catalog, as_of, mode="contemporaneous")
    deals = build_deal_observations(
        store, catalog, as_of, mode="contemporaneous", lanes=snap.lanes
    )
    known = f"{as_of}T23:59:59Z"
    plan = read_plan_lines(
        store, PLAN_VERSION, datetime(as_of.year, as_of.month, as_of.day, 23, 59, 59)
    )
    target = plan_target(
        [
            (x.lane, x.period, x.value)
            for x in plan.by_role("target")
            if x.metric == "bookings"
        ],
        FY_MONTHS,
    )
    monthly = dict(zip(snap.months, snap.bookings_cents.values.sum(axis=0) / 100.0))
    last = _last_complete_month(as_of)
    so_far = [m for m in FY_MONTHS if m <= last]
    closed = sum(monthly.get(m, 0.0) for m in so_far)
    trailing = sorted(m for m in monthly if m <= last)[-12:]
    trailing_12 = sum(monthly[m] for m in trailing)
    book = open_book(deals, as_of, known, snap.lanes, _estimate_options().incidence)
    by_stage, overall = stage_win_rates(resolved_history(deals, as_of, known))
    return {
        "closed_to_date": closed,
        "trailing_12": trailing_12,
        "months_left": len(FY_MONTHS) - len(so_far),
        "open_ids": book.deal_id,
        "baselines": {
            "target": target,
            "run_rate": run_rate(closed, trailing_12, len(FY_MONTHS) - len(so_far)),
            "weighted_pipeline": weighted_pipeline(
                closed, list(zip(book.stage, book.amount)), by_stage, overall
            ),
        },
    }


# ---- one company: baselines from the evidence, the outcome from the truth ---------------------------


def analyze(root: Path, variant: str, seed: int) -> dict:
    """Score the baselines at the plan date and mid-year on one generated company."""
    folders = sorted(p for p in (root / "extracts").glob("extract_*/*") if p.is_dir())
    store, catalog = load(folders), load_catalog(CATALOG_PATH)
    last_extract = max(date.fromisoformat(p.parent.name[8:]) for p in folders)
    final = build_deal_observations(store, catalog, last_extract, mode="reconstructed")
    truth = load_truth(root / "truth" / "observable_snapshot.json")
    cells = []
    for label, as_of in {"plan": PLAN_DATE, "mid": MID_YEAR}.items():
        known = baselines_at(store, catalog, as_of)
        stub = Forecasted(
            variant, seed, label, as_of, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, {},
            known.pop("open_ids"), {}, "", 0, 0.0, series_months=months_after(as_of),
        )  # fmt: skip
        outcome = score(stub, truth, final).outcome
        cells.append({"label": label, "as_of": str(as_of), "outcome": outcome, **known})
    return {"variant": variant, "seed": seed, "cells": cells}


def _one(job) -> dict:
    variant, seed, workdir = job
    try:
        return analyze(generate_company(variant, seed, Path(workdir)), variant, seed)
    except Exception:  # noqa: BLE001 one company failing must not stop the run
        return {"variant": variant, "seed": seed, "error": traceback.format_exc()}


# ---- reporting -----------------------------------------------------------------------------------


def summarize(cells) -> tuple[float, float]:
    """Mean signed error as a share of the mean outcome, and mean absolute error share."""
    total = sum(c["outcome"] for c in cells)
    bias = sum(c["value"] - c["outcome"] for c in cells) / total
    mean_abs = float(
        np.mean([abs(c["value"] - c["outcome"]) / c["outcome"] for c in cells])
    )
    return bias, mean_abs


def summary_of(companies) -> dict:
    """variant -> label -> mean outcome and each baseline's bias and mean absolute error share."""
    out: dict = {}
    for variant in sorted({c["variant"] for c in companies}):
        for label in ("plan", "mid"):
            rows = [
                cell
                for c in companies
                if c["variant"] == variant
                for cell in c["cells"]
                if cell["label"] == label
            ]
            entry = {
                "seeds": len(rows),
                "mean_outcome": float(np.mean([r["outcome"] for r in rows])),
            }
            for name in BASELINES:
                bias, mean_abs = summarize(
                    [
                        {"outcome": r["outcome"], "value": r["baselines"][name]}
                        for r in rows
                    ]
                )
                entry[name] = {"bias_pct": 100 * bias, "mean_abs_pct": 100 * mean_abs}
            out.setdefault(variant, {})[label] = entry
    return out


def render(companies, summary) -> str:
    lines = []
    for variant, labels in summary.items():
        lines.append(f"\n=== {variant} ===")
        head = f"{'seed':>4} {'as of':>10} {'outcome':>10}" + "".join(
            f" {n:>17} {'err%':>7}" for n in BASELINES
        )
        lines.append(head)
        rows = sorted(
            (
                (c["seed"], cell)
                for c in companies
                if c["variant"] == variant
                for cell in c["cells"]
            ),
            key=lambda r: r[0],
        )
        for label in ("plan", "mid"):
            for seed, cell in (r for r in rows if r[1]["label"] == label):
                text = f"{seed:>4} {cell['as_of']:>10} {cell['outcome'] / 1e6:9.3f}M"
                for n in BASELINES:
                    v = cell["baselines"][n]
                    text += f" {v / 1e6:16.3f}M {100 * (v - cell['outcome']) / cell['outcome']:7.1f}"
                lines.append(text)
        for label, entry in labels.items():
            lines.append(
                f"  {label} ({entry['seeds']} seeds, mean outcome {entry['mean_outcome']:,.0f}):"
            )
            for n in BASELINES:
                e = entry[n]
                lines.append(
                    f"    {n:<18} mean error {e['bias_pct']:+6.1f}% of mean outcome, "
                    f"mean |err| {e['mean_abs_pct']:5.1f}%"
                )
    return "\n".join(lines)


def parse_seeds(tokens) -> list[int]:
    """Seeds from numbers and `a-b` ranges (both ends included), in the order given."""
    seeds: list[int] = []
    for token in tokens:
        first, dash, last = str(token).partition("-")
        seeds.extend(range(int(first), int(last) + 1) if dash else [int(first)])
    return seeds


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--variants", nargs="+", choices=VARIANTS, default=list(VARIANTS))
    ap.add_argument("--seeds", nargs="+", default=["1-20"])
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--workdir", type=Path, required=True)
    ap.add_argument("--json", type=Path, help="also write the numbers as JSON")
    args = ap.parse_args(argv)
    seeds = parse_seeds(args.seeds)
    if bad := sorted(s for s in seeds if s in HELD_OUT_SEEDS):
        ap.error(f"seeds {bad} are held out for scoring; development uses 1 to 20")
    if not 1 <= args.workers <= MAX_WORKERS:
        ap.error(f"--workers must be 1 to {MAX_WORKERS}")
    args.workdir.mkdir(parents=True, exist_ok=True)
    jobs = [(v, s, str(args.workdir)) for v in args.variants for s in seeds]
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
    summary = summary_of(ok) if ok else {}
    print(render(ok, summary))
    print(f"\n{len(ok)} companies in {time.time() - began:.0f}s")
    for c in failed:
        print(f"\nFAILED {c['variant']} seed {c['seed']}:\n{c['error']}")
    if args.json:
        args.json.write_text(
            json.dumps({"companies": done, "summary": summary}, indent=1, default=float)
        )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
