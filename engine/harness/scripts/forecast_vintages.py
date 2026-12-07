"""The forecast by vintage: the full-year forecast as it would have run on each earlier date.

Each vintage builds its own state (extracts through its date, evidence estimated then, cutoff at its end of day),
runs the plain evidence forecast for the document's fiscal year and aggregates it with the document's own
`_cell_cents` and `_cell_split`, so the vintage at the as-of date equals the grid and the composition to the cent.
Reads only: nothing here writes or generates (not a script to run itself)."""

from datetime import date, timedelta
from itertools import pairwise
from pathlib import Path

from engine.harness.planning.bridge import GapBridge
from engine.harness.planning.forecast import default_horizon_months
from engine.harness.planning.tieout import _cell_cents, _months_after
from engine.harness.scripts import report_common as rc
from engine.harness.scripts import screen_data as sd

PARTS = (
    "booked_cents",
    "open_deals_cents",
    "lost_reopening_cents",
    "future_pipeline_cents",
)
BASIS = (
    "Each vintage is the forecast as it would have run on its date, from the state known then and estimates "
    "fitted then, so the change between vintages mixes new data with re-estimation, and the parts are "
    "composition, not a cause. A vintage marked incomplete has lanes with no future-production estimate on its date, "
    "named per segment: those lanes are missing from its totals."
)


def vintage_dates(
    extracts: list[date], freeze: date, fiscal_start: date, as_of: date
) -> list[date]:
    """The plan-freeze date, then each month-end extract from the fiscal year's start through `as_of`."""
    month_ends = {
        d
        for d in extracts
        if fiscal_start <= d <= as_of and (d + timedelta(days=1)).day == 1
    }
    return sorted({freeze, *month_ends})


def _horizon(when: date, months: list[str]) -> int:
    """The bridge's horizon rule: through the fiscal year the date's next month falls in, plus four quarters,
    and at least to the last fiscal month."""
    return max(
        default_horizon_months(when, sd.FISCAL_YEAR_START_MONTH),
        _months_after(when, months[-1]),
    )


def vintage(root: Path, when: date, b: GapBridge, state=None) -> dict:
    """The full-year forecast as of `when`, in cents: in total and by segment, with the plan's target and the
    four parts (booked, open deals, lost deals reopening, future pipeline). `b` names the fiscal year and the
    segments. `state` is for a caller that already holds the state of `when`."""
    state = state or rc.build_state(root, when)
    months = sd._fiscal_months(b)
    fc = sd._second_d_run(b, state, when, _horizon(when, months))
    composition = sd._composition(b, fc, when)
    segments = {}
    for x in b.by_lane:
        rows = sd._segment_rows(fc.lanes, x.lane)
        parts = composition[sd._name(x.lane)]
        booked = sum(
            int(fc.actual_bookings_cents[rows, fc.actual_months.index(m)].sum())
            for m in months
            if m in fc.actual_months
        )
        segments[sd._name(x.lane)] = {
            "forecast_cents": sum(_cell_cents(fc, rows, m) for m in months),
            "booked_cents": booked,
            "open_deals_cents": parts["open_cents"],
            "lost_reopening_cents": parts["lost_reopening_cents"],
            "future_pipeline_cents": parts["not_yet_created_cents"],
            "target_cents": x.target_cents,
            "lanes_without_future": sorted(parts["lanes_without_future"]),
        }
    keys = ("forecast_cents", *PARTS, "target_cents")
    total = {k: sum(s[k] for s in segments.values()) for k in keys}
    without = sorted(x for s in segments.values() for x in s["lanes_without_future"])
    return {
        "as_of": str(when),
        "total": total,
        "segments": segments,
        "lanes_without_future": without,
        "complete": not without,
    }


def forecast_vintages_block(root: Path, b: GapBridge) -> dict:
    """The block: one vintage per date, oldest first, for the bridge's fiscal year."""
    start = date(b.fiscal_year, sd.FISCAL_YEAR_START_MONTH, 1)
    dates = vintage_dates(
        rc.extract_dates(root),
        date.fromisoformat(b.freeze),
        start,
        date.fromisoformat(b.as_of),
    )
    return {
        "basis": BASIS,
        "fiscal_year": b.fiscal_year,
        "vintages": [vintage(root, d, b) for d in dates],
    }


# ---- the checks (`run_checks` runs them when the document holds the block) -------------------------------


def vintage_checks(block: dict, doc: dict, as_of: str | None = None) -> list[dict]:
    """The block's reconciliations: parts to total, segments to total, the last vintage against the document's
    own grid and composition, and the dates. `as_of` defaults to the last vintage's date."""
    vintages = block["vintages"]
    if not vintages:
        return [
            sd._check(
                "vintages_present", 0, 0, compared=0, reason="no vintage was computed"
            )
        ]
    as_of = as_of or vintages[-1]["as_of"]
    checks = []
    for v in vintages:
        for name, row in (*v["segments"].items(), ("Total", v["total"])):
            checks.append(
                sd._check(
                    f"vintage_parts_sum_to_forecast:{v['as_of']}:{name}",
                    sum(row[p] for p in PARTS),
                    row["forecast_cents"],
                )
            )
        listed = sorted(
            x for s in v["segments"].values() for x in s["lanes_without_future"]
        )
        checks.append(
            sd._check(
                f"vintage_complete_matches_lanes:{v['as_of']}",
                (v["complete"] != (not listed)) + (v["lanes_without_future"] != listed),
                0,
                unit="count",
            )
        )
        for k in ("forecast_cents", *PARTS, "target_cents"):
            checks.append(
                sd._check(
                    f"vintage_segments_sum_to_total:{v['as_of']}:{k}",
                    sum(s[k] for s in v["segments"].values()),
                    v["total"][k],
                )
            )
    last, grid, comp = vintages[-1], doc["grid"], doc["forecast_composition"]
    rows = (*last["segments"].items(), ("Total", last["total"]))
    if not sd._usable(comp):
        checks.append(sd._skipped("last_vintage_equals_main_run", "the document has no forecast composition to compare", sd.INDEPENDENT))  # fmt: skip
        rows = ()
    for name, row in rows:
        c = comp[name]
        main = {
            "forecast_cents": grid[name]["forecast_cents"],
            "target_cents": grid[name]["target_cents"],
            "booked_cents": c["closed_to_date_cents"] + c["part_month_actual_cents"],
            "open_deals_cents": c["from_open_deals_cents"],
            "lost_reopening_cents": c["from_lost_deals_reopening_cents"],
            "future_pipeline_cents": c["from_future_pipeline_not_yet_created_cents"],
        }
        checks += [
            sd._check(
                f"last_vintage_equals_main_run:{name}:{k}",
                row[k],
                v,
                basis="the last vintage's own state and run against the document's grid and composition",
            )
            for k, v in main.items()
        ]
    days = [v["as_of"] for v in vintages]
    checks += [
        sd._check(
            "vintage_dates_strictly_increase",
            sum(a >= b for a, b in pairwise(days)),
            0,
            unit="count",
        ),
        sd._check(
            "last_vintage_is_as_of_date", int(days[-1] != as_of), 0, unit="count"
        ),
        sd._check(
            "vintage_dates_never_pass_as_of",
            sum(d > as_of for d in days),
            0,
            unit="count",
        ),
    ]
    return checks
