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
import subprocess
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
    ForecastOptions,
    default_horizon_months,
    fiscal_year_bookings,
    forecast,
)
from engine.harness.planning.pipeline import open_book
from engine.harness.planning.pooling import Hierarchy
from engine.harness.planning.simulate import simulate
from engine.harness.synth import cli as synth_cli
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
STEP_DAYS = 7  # admission in weekly steps; --step-days 0 runs the monthly rounds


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
    mean_open: float = (
        0.0  # the replicate means of the two forecast parts (they sum to mean - actual)
    )
    mean_new: float = 0.0
    supported: float = 0.0  # the evidence-supported subtotal (point) beside `point`
    supported_mean: float = 0.0
    by_segment_mean: dict[str, float] = field(default_factory=dict)
    fills: tuple[
        tuple[str, str, str], ...
    ] = ()  # (input kind, lane, fallback source), any replicate
    series_months: tuple[str, ...] = ()  # the forecast months of the fiscal year
    series: dict[str, np.ndarray] = field(
        default_factory=dict
    )  # the point forecast's chain, by month
    teams: tuple[str, ...] = ()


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
    step_days: int = STEP_DAYS,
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
    stepped = ForecastOptions(step_days=step_days)
    fc = forecast(snap, deals, roster, evidence, as_of, horizon, stepped)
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
        stepped, fiscal_year=FISCAL_YEAR,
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
                snap,
                deals,
                roster,
                slipped(evidence, req, SLIP_DAYS),
                as_of,
                horizon,
                stepped,
            )
            hire[team] = (req, fy.total, fiscal_year_bookings(late, FISCAL_YEAR).total)
    book = open_book(deals, as_of, known, snap.lanes, options.incidence)
    mean_seg: dict[str, float] = {}
    mean_lane = dist.bookings.mean(axis=0)  # (lane, period)
    for i, lane in enumerate(fc.lanes):
        total = fc.actual_bookings_cents[i, cols].sum() / 100.0 + np.nansum(
            mean_lane[i, rows]
        )
        mean_seg[segment_of(lane)] = mean_seg.get(segment_of(lane), 0.0) + float(total)
    series = {
        "mqls": np.nansum(fc.mqls[:, rows], axis=0),
        "offers": np.nansum(fc.arrivals[:, rows], axis=0),
        "admissions": np.nansum(fc.admissions[:, rows], axis=0),
        "wins": fc.wins[:, rows].sum(axis=0),
        "wins_new": np.nansum(fc.wins_new[:, rows], axis=0),
        "bookings": fc.bookings[:, rows].sum(axis=0),
        "ramped": fc.ramped_heads[:, rows],
        "heads": fc.heads[:, rows],
    }
    return Forecasted(
        variant, seed, label, as_of, fy.total, dist.mean, dist.quantiles[0.1], dist.quantiles[0.5],
        dist.quantiles[0.9], fy.actual, fy.open_pipeline, fy.new_production, by_segment,
        book.deal_id, dict(fc.unavailable), dist.manifest.run_id, draws, time.time() - started, hire,
        float(dist.fy_open.mean()), float(dist.fy_new.mean()), fy.supported,
        float(dist.fy_supported.mean()), mean_seg,
        tuple(sorted({(x.kind, x.lane, x.source) for x in (*fc.fills, *dist.fills)})),
        tuple(fc.months[i] for i in rows), series, tuple(fc.teams),
    )  # fmt: skip


def run_unit(job) -> list[Forecasted]:
    """One (variant, seed): generate the company, load its extracts, forecast at each date."""
    variant, seed, workdir, dates, draws, hires, step_days = job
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
            step_days,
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
    series: dict[str, np.ndarray] = field(
        default_factory=dict
    )  # realized chain, same months
    late_recorded: float = 0.0  # won before the as-of month ended, still open at (T, K)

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


def months_after(as_of) -> tuple[str, ...]:
    """The fiscal-year months after the as-of date's own month: what a forecast made then is for.
    The as-of month's bookings are in the measured closed months, however late they were recorded."""
    return tuple(m for m in FY_MONTHS if m > str(as_of)[:7])


def score(f: Forecasted, truth, final_deals) -> Row:
    cols = [i for i, m in enumerate(truth.months) if m in FY_MONTHS]
    by_segment: dict[str, float] = {}
    for i, lane in enumerate(truth.lanes):
        by_segment[segment_of(lane)] = by_segment.get(segment_of(lane), 0.0) + float(
            truth.bookings_cents.values[i, cols].sum() / 100.0
        )
    outcome = sum(by_segment.values())
    ahead = months_after(f.as_of)
    after = [i for i, m in enumerate(truth.months) if m in ahead]
    forecast_part = float(truth.bookings_cents.values[:, after].sum() / 100.0)
    # a deal still open at (T, K) whose win took effect before T was recorded late: those dollars
    # are in the closed months, so counting them here would count them twice
    opened = won_dollars_by_deal(final_deals, set(f.open_ids), ahead[0], ahead[-1])
    behind = tuple(m for m in FY_MONTHS if m not in ahead)
    late = (
        won_dollars_by_deal(final_deals, set(f.open_ids), behind[0], behind[-1])
        if behind
        else 0.0
    )
    opened = min(
        opened, forecast_part
    )  # a deal's win booked before T would be in the actual part
    where = [truth.months.index(m) for m in f.series_months]
    realized = {
        name: getattr(truth, name).values[:, where].sum(axis=0)
        for name in ("mqls", "admissions", "wins")
    }
    realized["offers"] = truth.arrivals.values[:, where].sum(axis=0)
    realized["bookings"] = truth.bookings_cents.values[:, where].sum(axis=0) / 100.0
    team_rows = [truth.teams.index(t) for t in f.teams]
    realized["heads"] = truth.heads.values[team_rows][:, where].astype(float)
    return Row(
        f, outcome, opened, forecast_part - opened, outcome - forecast_part, by_segment,
        realized, late_recorded=late,
    )  # fmt: skip


def realized_ramped(f: Forecasted, omniscient) -> np.ndarray:
    """Ramped heads by team and forecast month: latent, so read from the omniscient snapshot (scoring only)."""
    where = [omniscient.months.index(m) for m in f.series_months]
    rows = [omniscient.teams.index(t) for t in f.teams]
    return omniscient.ramped_heads.values[rows][:, where].astype(float)


def coverage_ok(k: int, n: int) -> bool:
    return COVERAGE_BAND[0] <= k / n <= COVERAGE_BAND[1]


def uses_held_out_seeds(seeds) -> bool:
    """Whether any seed is in the generator's reserved set (read from the generator, so the final run's
    lifting of this script's own guard does not change the answer)."""
    return any(s in synth_cli.HELD_OUT_SEEDS for s in seeds)


def row_to_json(row: Row) -> dict:
    """One scored company and date as a JSON-ready row. Dollars stay as floats; a segment carries only
    the fields the scoring step holds for it."""
    f = row.f
    segments = {}
    for name in sorted({*row.by_segment, *f.by_segment, *f.by_segment_mean}):
        seg = {
            key: value
            for key, value in (
                ("point", f.by_segment.get(name)),
                ("mean", f.by_segment_mean.get(name)),
                ("outcome", row.by_segment.get(name)),
            )
            if value is not None
        }
        segments[name] = seg
    return {
        "variant": f.variant, "seed": f.seed, "label": f.label, "as_of": f.as_of.isoformat(),
        "outcome": row.outcome, "point": f.point, "mean": f.mean, "q10": f.q10, "q90": f.q90,
        "segments": segments,
    }  # fmt: skip


def backtest_document(
    rows, *, draws, seeds, dates, variants, held_out, commit=None
) -> dict:
    """The run's rows and what the run was, for the scorecard."""
    meta = {
        "draws": draws,
        "seeds": list(seeds),
        "dates": list(dates),
        "variants": list(variants),
        "bias_limit": BIAS_LIMIT,
        "coverage_band": list(COVERAGE_BAND),
        "held_out": held_out,
    }
    if commit:
        meta["commit"] = commit
    ordered = sorted(rows, key=lambda r: (r.f.variant, r.f.label, r.f.seed))
    return {"meta": meta, "rows": [row_to_json(r) for r in ordered]}


def git_commit() -> str | None:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=Path(__file__).resolve().parent,
            capture_output=True,
            text=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    return out.stdout.strip() or None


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
                    r.f.mean_open - r.open_truth,
                    r.f.mean_new - r.new_truth,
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
                [
                    r.f.by_segment_mean.get(s, 0.0) - r.by_segment.get(s, 0.0)
                    for r in sel
                ]
            )
            cells.append(f"{s} {e:+,.0f}")
        print("      error by segment (mean $): " + ", ".join(cells))
        gone = sorted({lane for r in sel for lane in r.f.unavailable})
        print(f"      lanes with no future forecast: {len(gone)}")


def print_diagnosis(variant: str, rows: list[Row]) -> None:
    """Where the error sits: the remaining bookings, the chain month by month, the fallbacks."""
    for label in ("plan", "mid"):
        sel = [r for r in rows if r.f.label == label]
        if not sel:
            continue
        print(
            f"\n--- diagnosis: {variant}, {label} ({sel[0].f.as_of}), seeds {[r.f.seed for r in sel]} ---"
        )
        remaining_truth = sum(r.outcome - r.actual_truth for r in sel)
        remaining_fc = sum(r.f.mean - r.f.actual for r in sel)
        print(
            f"error on remaining bookings (excluding closed at as-of): {100 * (remaining_fc - remaining_truth) / remaining_truth:+.1f}% "
            f"({(remaining_fc - remaining_truth) / len(sel):+,.0f} per seed over a realized {remaining_truth / len(sel):,.0f})"
        )
        point_err = sum(r.f.point - r.outcome for r in sel) / sum(
            r.outcome for r in sel
        )
        print(
            f"point forecast (deterministic, no bootstrap) error {100 * point_err:+.1f}% of mean outcome"
        )
        parts = {
            "actuals/revisions": np.mean([r.f.actual - r.actual_truth for r in sel]),
            "open pipeline": np.mean([r.f.mean_open - r.open_truth for r in sel]),
            "future production": np.mean([r.f.mean_new - r.new_truth for r in sel]),
        }
        total = np.mean([r.f.mean - r.outcome for r in sel])
        print(
            "mean error dollars: "
            + ", ".join(f"{k} {v:+,.0f}" for k, v in parts.items())
            + f" = {total:+,.0f}"
        )
        print(
            "  (deals open at (T, K) that had already won, recorded late and counted in the closed months, not in the open pipeline: "
            f"{np.mean([r.late_recorded for r in sel]):,.0f} a seed; the earlier basis counted them in the open pipeline's realized)"
        )
        print(
            "open pipeline: forecast "
            f"{np.mean([r.f.mean_open for r in sel]):,.0f} vs realized {np.mean([r.open_truth for r in sel]):,.0f}; "
            "future production: forecast "
            f"{np.mean([r.f.mean_new for r in sel]):,.0f} vs realized {np.mean([r.new_truth for r in sel]):,.0f}"
        )
        print(
            f"completed total (point) {np.mean([r.f.point for r in sel]):,.0f} vs evidence-supported subtotal "
            f"{np.mean([r.f.supported for r in sel]):,.0f} (replicate means {np.mean([r.f.mean for r in sel]):,.0f} / "
            f"{np.mean([r.f.supported_mean for r in sel]):,.0f}); realized {np.mean([r.outcome for r in sel]):,.0f}"
        )
        for seg in sorted({s for r in sel for s in r.by_segment}):
            fc_v = np.mean([r.f.by_segment_mean.get(seg, 0.0) for r in sel])
            tr_v = np.mean([r.by_segment.get(seg, 0.0) for r in sel])
            print(
                f"  segment {seg:<11} forecast {fc_v:12,.0f} realized {tr_v:12,.0f} error {fc_v - tr_v:+12,.0f} ({100 * (fc_v - tr_v) / tr_v:+.1f}%)"
            )
        months = sel[0].f.series_months
        print(
            f"  chain, summed over seeds, forecast / realized, by month ({'  '.join(m[2:] for m in months)}):"
        )
        for name in ("mqls", "offers", "admissions", "wins", "bookings"):
            fc_s = sum(r.f.series[name] for r in sel)
            tr_s = sum(r.series[name] for r in sel)
            cells = "  ".join(f"{a:,.0f}/{b:,.0f}" for a, b in zip(fc_s, tr_s))
            print(
                f"    {name:<10} {cells}   total {fc_s.sum():,.0f}/{tr_s.sum():,.0f} ({100 * (fc_s.sum() - tr_s.sum()) / max(tr_s.sum(), 1e-9):+.1f}%)"
            )
        fc_d = sum(r.f.series["bookings"] for r in sel) / np.maximum(
            sum(r.f.series["wins"] for r in sel), 1e-9
        )
        tr_d = sum(r.series["bookings"] for r in sel) / np.maximum(
            sum(r.series["wins"] for r in sel), 1e-9
        )
        print(
            "    $ per win  "
            + "  ".join(f"{a:,.0f}/{b:,.0f}" for a, b in zip(fc_d, tr_d))
        )
        fc_w = sum(r.f.series["wins_new"] for r in sel)
        print(
            f"    (forecast wins from new production alone: {fc_w.sum():,.0f} of {sum(r.f.series['wins'].sum() for r in sel):,.0f})"
        )
        for name in ("ramped", "heads"):
            for t, team in enumerate(sel[0].f.teams):
                fc_s = sum(r.f.series[name][t] for r in sel)
                tr_s = sum(r.series[name][t] for r in sel)
                cells = "  ".join(f"{a:.0f}/{b:.0f}" for a, b in zip(fc_s, tr_s))
                print(f"    {name} {team:<14} {cells}")
        tally: dict[tuple[str, str], list] = {}
        for r in sel:
            for kind, lane, source in r.f.fills:
                tally.setdefault((kind, source), []).append((r.f.seed, lane))
        if not tally:
            print("  fallback fills: none")
        for (kind, source), hits in sorted(tally.items()):
            seeds = sorted({s for s, _ in hits})
            print(
                f"  fallback fill: {kind} from {source}: {len(hits)} lane-fills over {len(seeds)} of {len(sel)} seeds"
            )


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
    ap.add_argument(
        "--step-days",
        type=int,
        default=STEP_DAYS,
        help="admission sub-step in days (0: one round a month)",
    )
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--workdir", type=Path)
    ap.add_argument("--json", type=Path, help="also write the scored rows as JSON")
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
            jobs.append(
                (variant, seed, str(workdir), dates, args.draws, named, args.step_days)
            )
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
        row = score(f, truth, final)
        omniscient = load_truth(root / "truth" / "omniscient_snapshot.json")
        row.series["ramped"] = realized_ramped(f, omniscient)
        scored[f.variant].append(row)
    for variant, rows in scored.items():
        print_variant(variant, rows)
        print_diagnosis(variant, rows)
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
    if args.json:
        document = backtest_document(
            [r for rows in scored.values() for r in rows],
            draws=args.draws,
            seeds=args.seeds,
            dates=list(dates),
            variants=args.variants,
            held_out=uses_held_out_seeds(args.seeds),
            commit=git_commit(),
        )
        args.json.write_text(json.dumps(document, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
