"""Fiscal-year bookings against demand scale: where they fall, and whether the load stretch, the weekly
admission stepping or queue crowding makes them fall.

    python -m engine.harness.scripts.demand_response --variants demand_limited --seeds 1 2 3 \\
        --workers 4 --workdir <folder> [--out report.json] [--keep]

For each company, at the plan date, expected fiscal-year bookings at demand scales 0 to 4 under four
configurations: as built (weekly admission steps, load stretch on); the stretch off; monthly admission
(`step_days=0`); monthly with the stretch off. The stretch is switched off by a scenario overlay on the
evidence that keeps the `load_stretch` assumption and sets its slope to zero (the same flat copy the
solve's upper bound uses): no model code changes. Per configuration: bookings by s, the peak and where
it is, the fall from the peak to the last scale, and each team's peak load at each s against its highest
load in the estimation history. Seeds 101 to 120 are held out and refused."""

import argparse
import dataclasses
import sys

from engine.harness.planning.assumptions import LoadStretch
from engine.harness.planning.engine import run
from engine.harness.planning.forecast import (
    ForecastOptions,
    _known_at,
    assemble,
    default_horizon_months,
    fiscal_year_bookings,
)
from engine.harness.planning.inputs import prepare
from engine.harness.planning.manifest import (
    MODEL_VERSION,
    RunManifest,
    fingerprint,
    options_fingerprint,
)
from engine.harness.planning.projection import make_periods
from engine.harness.planning.solve import peak_loads
from engine.harness.scripts import report_common as rc

GRID = [0, 0.5, 0.75, 1, 1.25, 1.5, 1.75, 2, 2.5, 3, 4]
CONFIGS = {  # name: (admission step days, stretch on)
    "as_built": (7, True),
    "stretch_off": (7, False),
    "monthly": (0, True),
    "monthly_stretch_off": (0, False),
}
STRETCH_BEYOND_OBSERVED = (
    "extrapolate"  # set from --stretch-beyond-observed before the companies run
)
FLAT = "load stretch off: slope set to zero in a scenario overlay"


def stretch_off(evidence):
    """The evidence with its load stretch flat; the set itself when no stretch was identified."""
    old = evidence.get("load_stretch", "*")
    if not isinstance(old.payload, LoadStretch):
        return evidence, "no load stretch was identified, so it is already off"
    flat = dataclasses.replace(
        old.payload, slope=0.0, slope_low95=0.0, slope_high95=0.0
    )
    return evidence.overlay(
        (dataclasses.replace(old, payload=flat, basis="scenario"),)
    ), FLAT


def horizon_for(as_of, fiscal_year: int, options: ForecastOptions) -> int:
    """Through the fiscal year's end and the year the forecast looks to past it, as the solve does."""
    k = options.fiscal_year_start_month
    ahead = fiscal_year * 12 + k + 10 - (as_of.year * 12 + as_of.month - 1)
    return max(default_horizon_months(as_of, k), ahead + 12)


def sweep(
    state,
    assumptions,
    step_days: int,
    horizon: int,
    stretch_beyond_observed="extrapolate",
):
    """(bookings by s, peak load by team and s, highest historical load by team)."""
    options = ForecastOptions(
        step_days=step_days, stretch_beyond_observed=stretch_beyond_observed
    )
    known = _known_at(assumptions, state.as_of, options)
    periods = make_periods(state.as_of, horizon)
    prep = prepare(
        state.snapshot, state.deals, state.roster, state.as_of, known, periods, options
    )
    bookings, load = [], {}
    for s in GRID:
        scaled = dataclasses.replace(
            options, demand_scale={x: s for x in state.snapshot.lanes}
        )
        p = dataclasses.replace(prep, options=scaled)
        manifest = RunManifest(
            "forecast", str(state.as_of), known, MODEL_VERSION, fingerprint(assumptions),
            repr(scaled), options_fingerprint(scaled), scaled.seed, horizon,
        )  # fmt: skip
        fc = assemble(p, run(p, assumptions), manifest, state.snapshot)
        bookings.append(fiscal_year_bookings(fc, rc.FISCAL_YEAR).total)
        for team, x in peak_loads(fc).items():
            load.setdefault(team, []).append(x)
    history = {t: float(h.max()) for t, h in prep.hist_load.items() if len(h)}
    return bookings, load, history


def config_block(bookings, load) -> dict:
    best = max(range(len(GRID)), key=lambda i: bookings[i])
    return {
        "bookings": [round(b) for b in bookings],
        "peak": {"s": GRID[best], "bookings": max(round(b) for b in bookings)},
        "drop_to_s4": max(round(b) for b in bookings) - round(bookings[-1]),
        "peak_load": {t: [round(x, 3) for x in xs] for t, xs in load.items()},
    }


def analyze(root, variant, seed) -> dict:
    state = rc.build_state(root, rc.PLAN_DATE)
    horizon = horizon_for(state.as_of, rc.FISCAL_YEAR, ForecastOptions())
    flat, note = stretch_off(state.evidence)
    configs, history = {}, {}
    for name, (step, on) in CONFIGS.items():
        bookings, load, history = sweep(
            state,
            state.evidence if on else flat,
            step,
            horizon,
            STRETCH_BEYOND_OBSERVED,
        )
        configs[name] = config_block(bookings, load)
    return {
        "as_of": str(state.as_of),
        "fiscal_year": rc.FISCAL_YEAR,
        "grid": GRID,
        "stretch_note": note,
        "history_peak_load": {t: round(x, 3) for t, x in history.items()},
        "configs": configs,
    }


# ---- the report ----------------------------------------------------------------------------------


def verdict(c: dict) -> str:
    """Which switch removes the fall from the peak to the last scale, from the four drops alone."""
    drop = {n: v["drop_to_s4"] for n, v in c["configs"].items()}
    base = drop["as_built"]
    if base <= 0:
        return "bookings do not fall from their peak by the last scale: nothing to attribute"
    cut = {n: 1 - d / base for n, d in drop.items()}
    parts = [
        f"stretch off removes {cut['stretch_off']:.0%}",
        f"monthly admission removes {cut['monthly']:.0%}",
        f"both remove {cut['monthly_stretch_off']:.0%}",
    ]
    left = drop["monthly_stretch_off"]
    tail = (
        f"; with both off ${left:,} of the fall remains (queue crowding or what neither switch reaches)"
        if left > 0
        else ""
    )
    return "fall of $" + f"{base:,}: " + ", ".join(parts) + tail


def render_company(c: dict) -> str:
    lines = [
        f"\n=== {c['variant']} seed {c['seed']}: demand_response, FY{c['fiscal_year']} at {c['as_of']} ==="
    ]
    lines.append(f"({c['stretch_note']})")
    lines.append("bookings by s ($M):")
    lines.append(
        f"  {'config':<20}"
        + "".join(f"{s:>8}" for s in c["grid"])
        + "   peak at   drop to s=4"
    )
    for name, v in c["configs"].items():
        lines.append(
            f"  {name:<20}"
            + "".join(f"{b / 1e6:8.2f}" for b in v["bookings"])
            + f"   s={v['peak']['s']:<6} {v['drop_to_s4']:>12,}"
        )
    lines.append(f"  {verdict(c)}")
    hist = c["history_peak_load"]
    lines.append(
        "peak load by team (open deals per ramped head), by s, as built; highest in history in brackets:"
    )
    for team, xs in c["configs"]["as_built"]["peak_load"].items():
        ref = f"{hist[team]:.2f}" if team in hist else "n/a"
        lines.append(f"  {team:<14}[{ref}] " + " ".join(f"{x:6.2f}" for x in xs))
    return "\n".join(lines)


def summarize(companies: list[dict]) -> dict:
    out = {}
    for variant in dict.fromkeys(c["variant"] for c in companies):
        mine = [c for c in companies if c["variant"] == variant]
        out[variant] = {
            "companies": len(mine),
            "mean_drop_to_s4": {
                n: sum(c["configs"][n]["drop_to_s4"] for c in mine) / len(mine)
                for n in CONFIGS
            },
            "peak_s": {
                n: [c["configs"][n]["peak"]["s"] for c in mine] for n in CONFIGS
            },
        }
    return out


def render(companies: list[dict]) -> str:
    if not companies:
        return "no companies"
    lines = [render_company(c) for c in companies]
    lines.append("\n=== SUMMARY across seeds ===")
    for variant, s in summarize(companies).items():
        lines.append(
            f"\n{variant} ({s['companies']} companies), mean fall from the peak to s=4 ($):"
        )
        for n in CONFIGS:
            lines.append(
                f"  {n:<20}{s['mean_drop_to_s4'][n]:>14,.0f}   peaks at s = {s['peak_s'][n]}"
            )
    return "\n".join(lines)


def main(argv=None) -> int:
    global STRETCH_BEYOND_OBSERVED
    own = argparse.ArgumentParser(add_help=False)
    own.add_argument(
        "--stretch-beyond-observed",
        choices=("extrapolate", "hold"),
        default="extrapolate",
    )
    mine, rest = own.parse_known_args(sys.argv[1:] if argv is None else argv)
    STRETCH_BEYOND_OBSERVED = mine.stretch_beyond_observed
    return rc.drive(
        __doc__.split("\n")[0], rest, analyze, render, summarize, name="demand_response"
    )


if __name__ == "__main__":
    sys.exit(main())
