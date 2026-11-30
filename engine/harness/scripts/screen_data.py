"""The one JSON document the segment screen binds to: grid, gap bridge, evidence, one what-if and the checks.

Run `python -m engine.harness.scripts.screen_data --variant demand_limited --seed 1 --workdir DIR --out screen.json`.
Money is integer cents. A cell the engine cannot supply is `{"status": "unavailable", "reason": ...}`, never
zero. The file is written only when every reconciliation check holds; seeds 101 to 120 are refused.
"""

import argparse
import json
import shutil
import subprocess
import sys
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

import numpy as np

from engine.harness.planning.bridge import GapBridge, Item, gap_bridge
from engine.harness.planning.clock import add_months
from engine.harness.planning.forecast import ForecastOptions
from engine.harness.planning.incidence import CREATION, observe
from engine.harness.planning.pipeline import open_book
from engine.harness.scripts import report_common as rc
from engine.harness.scripts.backtest_dev import (
    HELD_OUT_SEEDS,
    VARIANTS,
    _estimate_options,
    generate_company,
)

SCHEMA_VERSION = 1
FISCAL_YEAR_START_MONTH = 2
ROUNDING_TOLERANCE_CENTS = 100
PARTS = (
    "plan_never_tied",
    "state_against_phasing",
    "evidence_refresh_of_unstated_inputs",
    "assumptions_not_holding",
)
OUTCOMES = ("won", "lost", "open")
FORECAST_RANGE_REASON = "the forecast is an expectation run; the engine's simulation quantiles are not part of the bridge"


def unavailable(reason: str) -> dict:
    return {"status": "unavailable", "reason": reason}


def fiscal_quarter(day: date) -> str:
    """The fiscal quarter label of `day`, the fiscal year named by the calendar year it starts in."""
    months = (day.month - FISCAL_YEAR_START_MONTH) % 12
    year = day.year if day.month >= FISCAL_YEAR_START_MONTH else day.year - 1
    return f"FY{year} Q{months // 3 + 1}"


def _name(lane: str) -> str:
    return lane.split("=", 1)[1]


def _plan_segment(plan_lane: str) -> str | None:
    return dict(p.split("=", 1) for p in plan_lane.split(";") if "=" in p).get(
        "segment"
    )


# ---- the bridge ----------------------------------------------------------------------------------


def _applies(item: Item, lane: str) -> bool:
    """An item belongs to a segment by its plan lane, or, with none, by dollars it moved there."""
    seg = _plan_segment(item.plan_lane)
    if seg is not None:
        return f"segment={seg}" == lane
    return any(
        dict(w.by_lane).get(lane, 0)
        for w in (item.removal_dollars, item.add_back_dollars)
    )


def _dollars(what, lane: str | None):
    if what.cents is None:
        return unavailable(what.reason or "the run could not be built")
    return what.cents if lane is None else dict(what.by_lane).get(lane, 0)


def _item_entry(item: Item, lane: str | None) -> dict:
    return {
        "metric": item.metric,
        "plan_lane": item.plan_lane,
        "unit": item.unit,
        "plan_value": item.plan_value,
        "evidence_value": item.evidence_value,
        "evidence_note": item.evidence_note or None,
        "evidence_count": item.evidence_count,
        "evidence_exposure": item.evidence_exposure,
        "owner": item.owner,
        "funnel_link": item.funnel_link,
        "removal_cents": _dollars(item.removal_dollars, lane),
        "add_back_cents": _dollars(item.add_back_dollars, lane),
    }


def _without_dollars(item: Item) -> dict | None:
    missing = [
        (m, w.reason)
        for m, w in (
            ("removal", item.removal_dollars),
            ("add_back", item.add_back_dollars),
        )
        if w.cents is None
    ]
    if not missing:
        return None
    return {
        "metric": item.metric,
        "plan_lane": item.plan_lane,
        "measures": [m for m, _ in missing],
        "reason": "; ".join(dict.fromkeys(r for _, r in missing if r))
        or "the run could not be built",
    }


def _assumptions(b: GapBridge, lane: str | None) -> dict:
    mine = [i for i in b.items if lane is None or _applies(i, lane)]
    return {
        "items": [
            _item_entry(i, lane)
            for i in mine
            if i.removal_dollars.cents is not None
            or i.add_back_dollars.cents is not None
        ],
        "items_without_dollars": [d for i in mine if (d := _without_dollars(i))],
        "removal_remainder_cents": _remainder(b.unattributed, lane),
        "add_back_remainder_cents": _remainder(b.add_back_unattributed, lane),
    }


def _remainder(rests, lane: str | None) -> int:
    return sum(r for _, r in rests) if lane is None else dict(rests).get(lane, 0)


def _status_entry(s) -> dict:
    return {
        "run": s.run,
        "supported_cents": s.supported_cents,
        "total_cents": s.total_cents,
        "filled_cents": s.filled_cents,
        "unavailable_model_lanes": [
            {"lane": ln, "reason": why} for ln, why in s.unavailable
        ],
        "fallback_filled_model_lanes": list(s.filled),
        "flags": list(s.flags),
    }


def bridge_blocks(b: GapBridge) -> dict:
    """Per segment and Total: the four parts, the runs, comparability, run statuses and assumptions."""
    out = {}
    for x, lane in [*((x, x.lane) for x in b.by_lane), (b.total, None)]:
        out["Total" if lane is None else _name(lane)] = {
            "runs": {
                "A": x.target_cents,
                "B": x.freeze_implied_cents,
                "C0": x.freeze_evidence_from_today_cents,
                "C": x.plan_from_today_cents,
                "D": x.forecast_cents,
            },
            "parts": {p: getattr(x, p) for p in PARTS},
            "comparable": x.comparable,
            "not_comparable": x.not_comparable or None,
            "run_status": [
                _status_entry(s) for s in b.run_status if lane is None or s.lane == lane
            ],
            "assumptions": _assumptions(b, lane),
        }
    return out


# ---- the grid ------------------------------------------------------------------------------------


def grid_blocks(b: GapBridge, book: dict) -> dict:
    """Per segment and Total: target, plan-implied, forecast, gap, closed to date and the open book."""
    keys = ("closed_cents", "open_count", "open_amount_cents")
    rows = {x.lane: book[x.lane] for x in b.by_lane}
    rows["*"] = book.get("Total") or {k: sum(r[k] for r in rows.values()) for k in keys}
    out = {}
    for x in [*b.by_lane, b.total]:
        r = rows[x.lane]
        out["Total" if x.lane == "*" else _name(x.lane)] = {
            "target_cents": x.target_cents,
            "plan_implied_cents": x.freeze_implied_cents,
            "forecast_cents": x.forecast_cents,
            "forecast_range": unavailable(FORECAST_RANGE_REASON),
            "gap_cents": x.target_cents - x.forecast_cents,
            "closed_to_date_cents": r["closed_cents"],
            "open_deal_count": r["open_count"],
            "open_amount_cents": r["open_amount_cents"],
            "comparable": x.comparable,
        }
    return out


# ---- the item behind the screen ------------------------------------------------------------------


def focus_lane(b: GapBridge) -> str | None:
    """The segment with the largest gap between target and forecast."""
    return max(b.by_lane, key=lambda x: x.gap_cents).lane if b.by_lane else None


def pick_item(b: GapBridge, lane: str) -> Item | None:
    """The item with the largest absolute removal dollars on `lane`."""
    priced = [
        i for i in b.items if i.removal_dollars.cents is not None and _applies(i, lane)
    ]
    return max(
        priced,
        key=lambda i: abs(dict(i.removal_dollars.by_lane).get(lane, 0)),
        default=None,
    )


def evidence_block(item: Item | None, rows: list[dict] | None, window: dict) -> dict:
    """The win rate's plan value, evidence value, counts and the resolved deals behind it."""
    if item is None or item.metric != "win_rate" or rows is None:
        return unavailable(
            "deals are traced for a win rate item only, and the segment's largest item is not one"
        )
    by_quarter: dict[str, Counter] = {}
    by_lane: dict[str, Counter] = {}
    for r in rows:
        by_quarter.setdefault(
            fiscal_quarter(date.fromisoformat(r["created"])), Counter()
        )[r["outcome"]] += 1
        by_lane.setdefault(r["source_lane"], Counter())[r["outcome"]] += 1
    counts = Counter(r["outcome"] for r in rows)
    deals = sorted(
        (r for r in rows if r["outcome"] != "open"),
        key=lambda r: (r["closed"], r["id"]),
        reverse=True,
    )
    return {
        "metric": item.metric,
        "plan_lane": item.plan_lane,
        "plan_value": item.plan_value,
        "evidence_value": item.evidence_value,
        "estimation_window": window,
        "counts": {o: counts[o] for o in OUTCOMES},
        "by_fiscal_quarter_of_creation": [
            {"quarter": q, **{o: c[o] for o in OUTCOMES}}
            for q, c in sorted(by_quarter.items())
        ],
        "by_source_lane": [
            {"source_lane": ln, **{o: c[o] for o in OUTCOMES}}
            for ln, c in sorted(by_lane.items())
        ],
        "deals": [
            {
                "id": r["id"],
                "source_lane": r["source_lane"],
                "created": r["created"],
                "closed": r["closed"],
                "outcome": r["outcome"],
                "amount_cents": r["amount"],
            }
            for r in deals
        ],
    }


def scenario_block(b: GapBridge, item: Item | None) -> dict:
    """The evidence forecast with only `item` set back to the plan's value."""
    if item is None or item.add_back_dollars.cents is None:
        return unavailable("the segment's largest item has no add-back run")
    by_lane = dict(item.add_back_dollars.by_lane)
    base, forecast, gap = {}, {}, {}
    for x in b.by_lane:
        name = _name(x.lane)
        base[name] = x.forecast_cents
        forecast[name] = x.forecast_cents + by_lane.get(x.lane, 0)
        gap[name] = x.target_cents - forecast[name]
    base["Total"] = b.total.forecast_cents
    forecast["Total"] = b.total.forecast_cents + item.add_back_dollars.cents
    gap["Total"] = b.total.target_cents - forecast["Total"]
    return {
        "label": "conditional what-if: this assumption set to the plan's value, everything else held at the evidence",
        "holds_everything_else_at_evidence": True,
        "item": {
            "metric": item.metric,
            "plan_lane": item.plan_lane,
            "plan_value": item.plan_value,
            "evidence_value": item.evidence_value,
        },
        "add_back_cents": item.add_back_dollars.cents,
        "forecast_cents": forecast,
        "gap_cents": gap,
        "reset_forecast_cents": base,
    }


# ---- the checks ----------------------------------------------------------------------------------


def _check(
    name: str, left: int, right: int, tolerance: int = 0, unit: str = "cents"
) -> dict:
    difference = left - right
    return {"name": name, "ok": abs(difference) <= tolerance, "difference_cents": difference,
            "tolerance_cents": tolerance, "unit": unit}  # fmt: skip


def _usable(cell) -> bool:
    return isinstance(cell, dict) and cell.get("status") != "unavailable"


def run_checks(doc: dict) -> list[dict]:
    """Every reconciliation of the document, integer arithmetic exact, rounded amounts within a dollar."""
    grid, bridge, checks = doc["grid"], doc["bridge"], []
    segments = [s for s in grid if s != "Total"]
    for s, g in grid.items():
        parts = sum(bridge[s]["parts"].values())
        checks.append(_check(f"parts_sum_to_target_less_forecast:{s}", parts,
                             bridge[s]["runs"]["A"] - bridge[s]["runs"]["D"]))  # fmt: skip
        checks.append(
            _check(f"grid_gap_equals_bridge_parts:{s}", g["gap_cents"], parts)
        )
    for field, label, tol in (
        ("target_cents", "target", 0), ("plan_implied_cents", "plan_implied", 0),
        ("forecast_cents", "forecast", 0), ("closed_to_date_cents", "closed_to_date", 0),
        ("open_deal_count", "open_deal_count", 0), ("open_amount_cents", "open_amount", ROUNDING_TOLERANCE_CENTS),
    ):  # fmt: skip
        checks.append(_check(f"segments_sum_to_total:{label}", sum(grid[s][field] for s in segments),
                             grid["Total"][field], tol, "count" if "count" in field else "cents"))  # fmt: skip
    sc = doc["scenario"]
    if _usable(sc):
        checks.append(_check("scenario_less_base_equals_add_back",
                             sc["forecast_cents"]["Total"] - sc["reset_forecast_cents"]["Total"],
                             sc["add_back_cents"]))  # fmt: skip
        for s in grid:
            checks.append(_check(f"scenario_gap_equals_target_less_forecast:{s}", sc["gap_cents"][s],
                                 grid[s]["target_cents"] - sc["forecast_cents"][s]))  # fmt: skip
            checks.append(_check(f"scenario_base_equals_grid_forecast:{s}", sc["reset_forecast_cents"][s],
                                 grid[s]["forecast_cents"]))  # fmt: skip
    ev = doc["evidence"]
    if _usable(ev):
        resolved = ev["counts"]["won"] + ev["counts"]["lost"]
        checks.append(
            _check(
                "evidence_counts_equal_deal_rows",
                resolved,
                len(ev["deals"]),
                unit="count",
            )
        )
        for key in ("by_fiscal_quarter_of_creation", "by_source_lane"):
            for o in OUTCOMES:
                checks.append(_check(f"evidence_{key}_sum_to_counts:{o}", sum(r[o] for r in ev[key]),
                                     ev["counts"][o], unit="count"))  # fmt: skip
    return checks


def list_unavailable(node, path: str = "") -> list[dict]:
    """Every unavailable cell in the document, with where it is."""
    if isinstance(node, dict):
        if node.get("status") == "unavailable":
            return [{"path": path, "reason": node["reason"]}]
        return [
            u
            for k, v in node.items()
            for u in list_unavailable(v, f"{path}.{k}" if path else k)
        ]
    if isinstance(node, list):
        return [
            u for i, v in enumerate(node) for u in list_unavailable(v, f"{path}.{i}")
        ]
    return []


# ---- the document --------------------------------------------------------------------------------


def assemble(
    meta: dict, b: GapBridge, book: dict, rows: list[dict] | None, window: dict
) -> dict:
    """The document from the computed bridge, the open book by lane and the item's cohort deals."""
    focus = focus_lane(b)
    item = pick_item(b, focus) if focus else None
    doc = {
        "schema_version": SCHEMA_VERSION,
        "meta": {
            "variant": meta["variant"],
            "seed": meta["seed"],
            "as_of": b.as_of,
            "freeze_date": b.freeze,
            "plan_version": b.plan_version,
            "fiscal_year": b.fiscal_year,
            "commit": meta.get("commit"),
            "synthetic": True,
            "focus_segment": _name(focus) if focus else None,
        },
        "grid": grid_blocks(b, book),
        "bridge": bridge_blocks(b),
        "evidence": evidence_block(item, rows, window),
        "scenario": scenario_block(b, item),
    }
    doc["checks"] = run_checks(doc)
    doc["unavailable"] = list_unavailable(doc)
    return doc


# ---- from a generated company --------------------------------------------------------------------


def _commit() -> str | None:
    try:
        return subprocess.check_output(
            ["git", "-C", str(Path(__file__).parent), "rev-parse", "HEAD"],
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def _book_by_lane(b: GapBridge, mid) -> dict:
    """Closed bookings and the open book (count and recorded amount) of each top lane and in total."""
    lanes = mid.snapshot.lanes
    book = open_book(
        mid.deals, rc.MID_YEAR, mid.known_at, lanes, _estimate_options().incidence
    )
    closed = {p.lane: p.closed_cents for p in b.phasing}
    out = {}
    for x in b.by_lane:
        sel = np.array(
            [lanes[i].split(";")[0] == x.lane for i in book.lane], dtype=bool
        )
        out[x.lane] = _book_row(closed[x.lane], book.amount[sel])
    out["Total"] = _book_row(sum(closed.values()), book.amount)
    return out


def _book_row(closed: int, amounts) -> dict:
    return {
        "closed_cents": closed,
        "open_count": len(amounts),
        "open_amount_cents": round(float(np.nansum(amounts)) * 100),
    }


def _recorded_amount_cents(deals, deal: int, known_at: str) -> int | None:
    seen = np.flatnonzero(
        (deals.amount_deal == deal)
        & (deals.amount_recorded <= np.datetime64(known_at.rstrip("Z")))
    )
    return int(deals.amount_cents[seen[-1]]) if len(seen) else None


def _cohort(mid, item: Item) -> tuple[list[dict], dict]:
    """The created-in-window deals behind a win rate item, resolved or not, and the window they sit in."""
    options = _estimate_options().incidence
    obs = observe(mid.deals, rc.MID_YEAR, mid.known_at, options)
    index = {ln: i for i, ln in enumerate(obs.lanes)}
    creation = obs.stage_labels.index(CREATION)
    lanes = [index[ln] for ln in item.model_lanes if ln in index]
    ids = list(mid.deals.deal_ids)
    rows = []
    for r in np.flatnonzero((obs.stage == creation) & np.isin(obs.lane, lanes)):
        deal, event = int(obs.deal[r]), int(obs.event[r])
        created = date.fromisoformat(str(mid.deals.created[deal]))
        rows.append(
            {
                "id": str(ids[deal]),
                "source_lane": obs.lanes[obs.lane[r]],
                "created": str(created),
                "closed": str(created + timedelta(days=int(obs.time[r])))
                if event
                else None,
                "outcome": OUTCOMES[event - 1] if event else "open",
                "amount": _recorded_amount_cents(mid.deals, deal, mid.known_at),
            }
        )
    window = {
        "created_after": str(
            add_months(np.datetime64(rc.MID_YEAR, "D"), -options.recency_months)
        ),
        "created_through": str(obs.censor_date),
        "recency_months": options.recency_months,
    }
    return rows, window


def build(root: Path, variant: str, seed: int) -> dict:
    """The screen document for the generated company at `root`."""
    freeze, mid, plan = (
        rc.build_state(root, rc.PLAN_DATE),
        rc.build_state(root, rc.MID_YEAR),
        rc.read_plan(root),
    )
    b = gap_bridge(freeze, mid, plan, rc.MID_YEAR, ForecastOptions())
    focus = focus_lane(b)
    item = pick_item(b, focus) if focus else None
    rows, window = (
        _cohort(mid, item) if item and item.metric == "win_rate" else (None, {})
    )
    return assemble(
        {"variant": variant, "seed": seed, "commit": _commit()},
        b,
        _book_by_lane(b, mid),
        rows,
        window,
    )


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--variant", choices=VARIANTS, required=True)
    ap.add_argument("--seed", type=int, required=True)
    ap.add_argument("--workdir", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument(
        "--keep", action="store_true", help="keep the generated company's folder"
    )
    args = ap.parse_args(argv)
    if args.seed in HELD_OUT_SEEDS:
        ap.error(f"seed {args.seed} is held out for scoring; development uses 1 to 20")
    args.workdir.mkdir(parents=True, exist_ok=True)
    root = generate_company(args.variant, args.seed, args.workdir)
    try:
        doc = build(root, args.variant, args.seed)
    finally:
        if not args.keep:
            shutil.rmtree(root, ignore_errors=True)
    failed = [c for c in doc["checks"] if not c["ok"]]
    if failed:
        for c in failed:
            print(
                f"CHECK FAILED {c['name']}: difference {c['difference_cents']} ({c['unit']}), tolerance {c['tolerance_cents']}"
            )
        print(
            f"!!! {len(failed)} of {len(doc['checks'])} checks failed; {args.out} not written !!!"
        )
        return 1
    args.out.write_text(json.dumps(doc, indent=1))
    print(
        f"wrote {args.out}: {len(doc['checks'])} checks ok, {len(doc['unavailable'])} unavailable cells"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
