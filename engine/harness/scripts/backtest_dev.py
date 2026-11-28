"""Development backtest of the forward forecast, on development seeds only (1 to 20).

    python -m engine.harness.scripts.backtest_dev --seeds 1 2 3 4 5 --draws 20

For each variant, seed and as-of date (default: the plan date and the fiscal mid-year month end),
in CONTEMPORANEOUS mode only: build the Snapshot, the DealObservations and the roster from what
the extracts held by then, estimate (point and `--draws` bootstrap replicates), forecast and
simulate, then compare fiscal-year bookings with the generator's OBSERVABLE truth.

The truth is read in the scoring step only. `run_forecast` and everything it calls receive no
truth object and never touch the truth folder (a test reads this file's syntax tree to check);
`score` receives only the finished `Forecasted`. Seeds 101 to 120 are the held-out scoring set:
the script refuses them through the generator's own constant.

Predeclared thresholds (design section 3, "Backtest"): mean error at mid-year within 3% of the
mean outcome; the 10th to 90th range containing the outcome in 13 to 19 of 20 seeds (here
scaled to a share, 0.65 to 0.95 of the seeds run); hire benchmark within 0.5 to 2 times the
generator's expected effect when that effect exceeds three standard errors, else within three
standard errors in dollars.
"""

import argparse
import json
import multiprocessing
import sys
import tempfile
import time
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import numpy as np

from engine.harness.catalog import load_catalog
from engine.harness.contract.snapshot import WON
from engine.harness.evidence import load
from engine.harness.evidence.deal_observations import build_deal_observations
from engine.harness.evidence.roster_builder import build_roster_observations
from engine.harness.evidence.snapshot_builder import build_snapshot
from engine.harness.planning.assumptions import Heads
from engine.harness.planning.estimate import (
    SOURCE_ROLES,
    EstimateOptions,
    estimate,
    estimate_draws,
)
from engine.harness.planning.forecast import (
    default_horizon_months,
    fiscal_year_bookings,
    forecast,
)
from engine.harness.planning.pipeline import open_book
from engine.harness.planning.pooling import Hierarchy
from engine.harness.planning.simulate import simulate
from engine.harness.synth.cli import HELD_OUT_SEEDS, generate
from engine.harness.synth.counterfactual import expected_effects, slip_hire
from engine.harness.synth.params import VARIANTS, CompanyParams
from engine.harness.synth.truth import load_truth

CATALOG_PATH = (
    Path(__file__).resolve().parents[1] / "adapters" / "generated" / "catalog.yaml"
)
FISCAL_YEAR = 2025  # Feb 2025 to Jan 2026
FY_MONTHS = tuple(f"{2025 + (m + 1) // 12}-{(m + 1) % 12 + 1:02d}" for m in range(12))
MID_YEAR = date(2025, 7, 31)
SOURCES = {
    "BDR Outbound": "bdr",
    "AE Self-Sourced": "ae_self",
}  # the generator's names for two sources
BIAS_LIMIT = 0.03
COVERAGE_BAND = (0.65, 0.95)  # 13 to 19 of 20, as a share of the seeds run
SLIP_DAYS = 120


@dataclass
class Forecasted:
    """A finished forecast: all the scoring step ever sees of the forecasting path."""

    variant: str
    seed: int
    label: str  # "plan" or "mid"
    as_of: date
    point: float  # the deterministic forecast of fiscal-year bookings
    mean: float
    q10: float
    q50: float
    q90: float
    actual: float  # measured closed months inside the year
    open_pipeline: float
    new_production: float
    by_segment: dict[str, float]
    open_ids: tuple[str, ...]  # the deals open at (T, K), to attribute outcomes later
    unavailable: dict[str, str]
    run_id: str
    draws: int
    seconds: float
    hire: dict[str, tuple[str, float, float]] = field(
        default_factory=dict
    )  # team -> (req, base, slipped)


# ---- the forecasting path: no truth anywhere in here --------------------------------------------


def generate_company(variant: str, seed: int, workdir: Path) -> Path:
    root = workdir / f"{variant}_{seed}"
    if not (root / "extracts").exists():
        generate(CompanyParams.for_variant(variant), seed, root)
    return root


def segment_of(lane: str) -> str:
    return dict(part.split("=") for part in lane.split(";")).get("segment", "*")


def _hierarchy(lanes):
    return Hierarchy.by_dimensions(lanes, drop_order=("source", "segment"))


def _estimate_options():
    return EstimateOptions(source_roles=dict(SOURCE_ROLES, **SOURCES))


def slipped(evidence, req_id: str, days: int):
    """A scenario overlay moving one requisition's planned start `days` later."""
    from dataclasses import replace
    from datetime import timedelta

    old = evidence.get("heads", "*")
    reqs = tuple(
        replace(
            r,
            planned_start=str(
                date.fromisoformat(r.planned_start) + timedelta(days=days)
            ),
        )
        if r.req_id == req_id
        else r
        for r in old.payload.requisitions
    )
    return evidence.overlay((replace(old, payload=Heads(reqs), basis="scenario"),))


def run_forecast(
    store,
    catalog,
    as_of: date,
    label: str,
    variant: str,
    seed: int,
    draws: int,
    hires: dict[str, str],
) -> Forecasted:
    """Forecast fiscal-year bookings as of `as_of`, from the extracts known by then. No truth object."""
    started = time.time()
    snap = build_snapshot(store, catalog, as_of, mode="contemporaneous")
    deals = build_deal_observations(
        store, catalog, as_of, mode="contemporaneous", lanes=snap.lanes
    )
    roster = build_roster_observations(store, catalog, as_of, mode="contemporaneous")
    known = f"{as_of}T23:59:59Z"
    h, options = _hierarchy(snap.lanes), _estimate_options()
    evidence = estimate(snap, deals, roster, h, as_of, known, options)
    horizon = default_horizon_months(as_of)
    fc = forecast(snap, deals, roster, evidence, as_of, horizon)
    fy = fiscal_year_bookings(fc, FISCAL_YEAR)
    replicates = estimate_draws(
        snap,
        deals,
        roster,
        h,
        as_of,
        known,
        options,
        np.random.default_rng(seed),
        draws,
    )
    dist = simulate(
        snap, deals, roster, replicates, as_of, horizon, np.random.default_rng(1000 + seed),
        fiscal_year=FISCAL_YEAR,
    )  # fmt: skip
    by_segment: dict[str, float] = {}
    cols = [i for i, m in enumerate(fc.actual_months) if m in FY_MONTHS]
    rows = [i for i, m in enumerate(fc.months) if m in FY_MONTHS]
    for i, lane in enumerate(fc.lanes):
        total = fc.actual_bookings_cents[i, cols].sum() / 100.0 + np.nansum(
            fc.bookings[i, rows]
        )
        by_segment[segment_of(lane)] = by_segment.get(segment_of(lane), 0.0) + float(
            total
        )
    hire = {}
    for team, req in hires.items():
        if any(
            r.req_id == req for r in evidence.get("heads", "*").payload.requisitions
        ):
            late = forecast(
                snap, deals, roster, slipped(evidence, req, SLIP_DAYS), as_of, horizon
            )
            hire[team] = (req, fy.total, fiscal_year_bookings(late, FISCAL_YEAR).total)
    book = open_book(deals, as_of, known, snap.lanes, options.incidence)
    return Forecasted(
        variant, seed, label, as_of, fy.total, dist.mean, dist.quantiles[0.1], dist.quantiles[0.5],
        dist.quantiles[0.9], fy.actual, fy.open_pipeline, fy.new_production, by_segment,
        book.deal_id, dict(fc.unavailable), dist.manifest.run_id, draws, time.time() - started, hire,
    )  # fmt: skip


def run_unit(job) -> list[Forecasted]:
    """One (variant, seed): generate the company, load its extracts, forecast at each date."""
    variant, seed, workdir, dates, draws, hires = job
    root = generate_company(variant, seed, Path(workdir))
    folders = sorted(p for p in (root / "extracts").glob("extract_*/*") if p.is_dir())
    store, catalog = load(folders), load_catalog(CATALOG_PATH)
    return [
        run_forecast(
            store,
            catalog,
            d,
            label,
            variant,
            seed,
            draws,
            hires if label == "plan" else {},
        )
        for label, d in dates.items()
    ]


# ---- the scoring step: the only place the truth is read ------------------------------------------


@dataclass
class Row:
    f: Forecasted
    outcome: float
    open_truth: float  # realized from the deals that were open at T
    new_truth: float  # the rest of what was booked after T
    actual_truth: float  # booked inside the year up to T
    by_segment: dict[str, float]

    @property
    def error(self) -> float:
        return (self.f.mean - self.outcome) / self.outcome

    @property
    def inside(self) -> bool:
        return self.f.q10 <= self.outcome <= self.f.q90


def won_dollars_by_deal(final, ids: set[str], first: str, last: str) -> float:
    """What the deals in `ids` were won for, closing within [first, last] months, as the final extract shows."""
    total = 0.0
    index = {d: i for i, d in enumerate(final.deal_ids)}
    for d in ids & set(index):
        i = index[d]
        for r in np.flatnonzero((final.spell_deal == i) & (final.spell_outcome == WON)):
            close = str(final.spell_close_date[r])[:7]
            if first <= close <= last:
                a0, a1 = np.searchsorted(final.amount_deal, [i, i + 1])
                seen = np.flatnonzero(
                    final.amount_effective[a0:a1]
                    < (final.spell_close_date[r] + np.timedelta64(1, "D")).astype(
                        "datetime64[s]"
                    )
                )
                if len(seen):
                    total += final.amount_cents[a0 + seen[-1]] / 100.0
    return total


def score(f: Forecasted, truth, final_deals) -> Row:
    cols = [i for i, m in enumerate(truth.months) if m in FY_MONTHS]
    by_segment: dict[str, float] = {}
    for i, lane in enumerate(truth.lanes):
        by_segment[segment_of(lane)] = by_segment.get(segment_of(lane), 0.0) + float(
            truth.bookings_cents.values[i, cols].sum() / 100.0
        )
    outcome = sum(by_segment.values())
    after = [
        i for i, m in enumerate(truth.months) if m in FY_MONTHS and m > str(f.as_of)[:7]
    ]
    forecast_part = float(truth.bookings_cents.values[:, after].sum() / 100.0)
    opened = won_dollars_by_deal(
        final_deals, set(f.open_ids), FY_MONTHS[0], FY_MONTHS[-1]
    )
    opened = min(
        opened, forecast_part
    )  # a deal's win booked before T would be in the actual part
    return Row(
        f, outcome, opened, forecast_part - opened, outcome - forecast_part, by_segment
    )


def coverage_ok(k: int, n: int) -> bool:
    return COVERAGE_BAND[0] <= k / n <= COVERAGE_BAND[1]


def hire_verdict(forecast_effect: float, mean: float, se: float) -> tuple[str, str]:
    if abs(mean) > 3 * se:
        ratio = forecast_effect / mean
        return f"{ratio:.2f}x", "pass" if 0.5 <= ratio <= 2.0 else "MISS"
    gap = abs(forecast_effect - mean)
    return f"{gap / se:.1f} se off", "pass" if gap <= 3 * se else "MISS"


# ---- reporting -----------------------------------------------------------------------------------


def money(x: float) -> str:
    return f"{x / 1e6:8.3f}M"


def print_variant(variant: str, rows: list[Row]) -> None:
    print(f"\n=== {variant} ===")
    print(
        f"{'seed':>4} {'as of':>10} {'mean':>10} {'p10':>10} {'p90':>10} {'outcome':>10} {'err%':>7} inside"
    )
    for r in sorted(rows, key=lambda r: (r.f.label, r.f.seed)):
        print(
            f"{r.f.seed:>4} {r.f.as_of!s:>10} {money(r.f.mean)} {money(r.f.q10)} {money(r.f.q90)} "
            f"{money(r.outcome)} {100 * r.error:7.1f} {'yes' if r.inside else 'no'}"
        )
    for label in ("plan", "mid"):
        sel = [r for r in rows if r.f.label == label]
        if not sel:
            continue
        n, k = len(sel), sum(r.inside for r in sel)
        bias = sum(r.f.mean - r.outcome for r in sel) / sum(r.outcome for r in sel)
        mean_abs = np.mean([abs(r.error) for r in sel])
        verdict = "within" if abs(bias) <= BIAS_LIMIT else "OUTSIDE"
        print(
            f"  {label}: mean error {100 * bias:+.1f}% of mean outcome ({verdict} +-3%), mean |err| {100 * mean_abs:.1f}%, "
            f"coverage {k}/{n} ({'pass' if coverage_ok(k, n) else 'MISS'} at 0.65 to 0.95 of seeds)"
        )
        comp = np.array(
            [
                [
                    r.f.open_pipeline - r.open_truth,
                    r.f.new_production - r.new_truth,
                    r.f.actual - r.actual_truth,
                ]
                for r in sel
            ]
        )
        print(
            f"      error by component (mean $): open pipeline {comp[:, 0].mean():+,.0f}, "
            f"future production {comp[:, 1].mean():+,.0f}, measured closed months {comp[:, 2].mean():+,.0f}"
        )
        segs = sorted({s for r in sel for s in r.by_segment})
        cells = []
        for s in segs:
            e = np.mean(
                [r.f.by_segment.get(s, 0.0) - r.by_segment.get(s, 0.0) for r in sel]
            )
            cells.append(f"{s} {e:+,.0f}")
        print("      error by segment (mean $): " + ", ".join(cells))
        gone = sorted({lane for r in sel for lane in r.f.unavailable})
        print(f"      lanes with no future forecast: {len(gone)}")


def hire_table(variant: str, rows: list[Row], effects: dict) -> None:
    print(
        f"\n=== hire benchmark: {variant}, a {SLIP_DAYS}-day slip of the predeclared AE hire ==="
    )
    print(
        f"{'seed':>4} {'team':>13} {'req':>8} {'forecast':>12} {'generator':>12} {'se':>10}  verdict"
    )
    for (seed, team), (req, fc_effect, eff) in sorted(effects.items()):
        mean, se = eff.mean / 100.0, eff.se / 100.0  # cents to dollars
        text, ok = hire_verdict(fc_effect, mean, se)
        print(
            f"{seed:>4} {team:>13} {req:>8} {fc_effect:12,.0f} {mean:12,.0f} {se:10,.0f}  {text} {ok}"
        )


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--variants", nargs="+", choices=VARIANTS, default=list(VARIANTS))
    ap.add_argument("--seeds", nargs="+", type=int, default=[1, 2, 3, 4, 5])
    ap.add_argument(
        "--dates", nargs="+", choices=("plan", "mid"), default=["plan", "mid"]
    )
    ap.add_argument(
        "--draws", type=int, default=20, help="bootstrap replicates per forecast"
    )
    ap.add_argument("--hire-variants", nargs="*", default=["capacity_constrained"])
    ap.add_argument("--hire-seeds", nargs="*", type=int, default=[1, 2, 3])
    ap.add_argument("--hire-replicates", type=int, default=20)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--workdir", type=Path)
    args = ap.parse_args(argv)
    bad = [s for s in [*args.seeds, *args.hire_seeds] if s in HELD_OUT_SEEDS]
    if bad:
        ap.error(f"seeds {bad} are held out for scoring; development uses 1 to 20")
    workdir = args.workdir or Path(tempfile.mkdtemp(prefix="backtest_dev_"))
    dates = {"plan": CompanyParams().plan_date, "mid": MID_YEAR}
    dates = {k: v for k, v in dates.items() if k in args.dates}

    jobs, hires = [], {}
    for variant in args.variants:
        for seed in args.seeds:
            named = {}
            if variant in args.hire_variants and seed in args.hire_seeds:
                root = generate_company(
                    variant, seed, workdir
                )  # the predeclared names only
                named = {
                    t: h["req_id"]
                    for t, h in json.loads(
                        (root / "truth" / "manifest.json").read_text()
                    )["named_cases"]["benchmark_hires"].items()
                }
            hires[(variant, seed)] = named
            jobs.append((variant, seed, str(workdir), dates, args.draws, named))
    began = time.time()
    if args.workers > 1:
        with multiprocessing.get_context("fork").Pool(args.workers) as pool:
            done = pool.map(run_unit, jobs, chunksize=1)
    else:
        done = [run_unit(j) for j in jobs]
    forecasted = [f for unit in done for f in unit]
    print(
        f"forecasts done in {time.time() - began:.0f}s ({len(forecasted)} runs, {args.draws} replicates each)"
    )

    # ---- scoring: the truth is read from here on -------------------------------------------------
    scored: dict[str, list[Row]] = {v: [] for v in args.variants}
    effects: dict[str, dict] = {}
    for f in forecasted:
        root = workdir / f"{f.variant}_{f.seed}"
        truth = load_truth(root / "truth" / "observable_snapshot.json")
        folders = sorted(
            p for p in (root / "extracts").glob("extract_*/*") if p.is_dir()
        )
        final = build_deal_observations(
            load(folders),
            load_catalog(CATALOG_PATH),
            max(date.fromisoformat(p.parent.name[8:]) for p in folders),
            mode="reconstructed",
        )
        scored[f.variant].append(score(f, truth, final))
    for variant, rows in scored.items():
        print_variant(variant, rows)
        plan_rows = [r for r in rows if r.f.hire]
        if plan_rows:
            table = {}
            params = CompanyParams.for_variant(variant)
            for r in plan_rows:
                inter = {
                    team: slip_hire(req, SLIP_DAYS)
                    for team, (req, _, _) in r.f.hire.items()
                }
                eff = expected_effects(
                    params,
                    r.f.seed,
                    inter,
                    replicates=args.hire_replicates,
                    workers=args.workers,
                )
                for team, (req, base, late) in r.f.hire.items():
                    table[(r.f.seed, team)] = (
                        req,
                        (late - base),
                        eff[team],
                    )  # the generator's effect is in cents
            hire_table(variant, rows, table)
    return 0


if __name__ == "__main__":
    sys.exit(main())
