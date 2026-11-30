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

from engine.harness.planning.bridge import GapBridge, Item, _Runs, gap_bridge
from engine.harness.planning.clock import add_months
from engine.harness.planning.forecast import ForecastOptions
from engine.harness.planning.incidence import CREATION, observe
from engine.harness.planning.pipeline import open_book
from engine.harness.planning.tieout import TARGET_METRIC, _cell_cents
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
OUTCOMES = ("won", "lost", "censored")
STATUSES = ("unavailable", "substituted")
SUBSTITUTED_MARK = "the freeze-evidence run could not run from today's state"
ROW_BASIS = "each row is one deal's first spell, from the creation date, in a model lane beneath the plan lane"
DEFINITIONS = {
    "won": "closed Won, with the closing recorded by the as-of knowledge time and on or before the censor date",
    "lost": "closed Lost, on the same terms as won",
    "censored": "not resolved within the observation window (still open, deleted, or closed after the censor date); not necessarily open at the as-of date",
    "raw_resolved_rate": "won over won plus lost among the rows; a count, not the model's estimate",
    "modeled_rate": "the exposure-weighted average over the model lanes of each lane's pooled cumulative-incidence win rate; compare with the raw rate only through the estimator block",
}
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


def c0_substituted(b: GapBridge) -> bool:
    """True when the bridge ran today's evidence in place of a freeze-evidence run that failed."""
    return any(SUBSTITUTED_MARK in n for n in b.notes)


def _parts(x, substituted: bool) -> dict:
    parts = {p: getattr(x, p) for p in PARTS}
    if substituted:
        why = {
            "state_against_phasing": "the freeze-evidence run was replaced by today's evidence, so this part also holds the refresh of unstated inputs",
            "evidence_refresh_of_unstated_inputs": "the freeze-evidence run was replaced by today's evidence; the refresh is zero by construction, not measured",
        }
        for name, reason in why.items():
            parts[name] = {
                "status": "substituted",
                "cents": parts[name],
                "reason": reason,
            }
    return parts


def _notes_for(b: GapBridge, lane: str | None) -> list[str]:
    """The bridge's notes: all of them in total, and for a segment those naming it or no segment."""
    if lane is None:
        return list(b.notes)
    named = {x.lane for x in b.by_lane}
    return [n for n in b.notes if lane in n or not any(other in n for other in named)]


def bridge_blocks(b: GapBridge) -> dict:
    """Per segment and Total: the four parts, the runs, comparability, run statuses and assumptions."""
    out, substituted = {}, c0_substituted(b)
    for x, lane in [*((x, x.lane) for x in b.by_lane), (b.total, None)]:
        out["Total" if lane is None else _name(lane)] = {
            "runs": {
                "A": x.target_cents,
                "B": x.freeze_implied_cents,
                "C0": x.freeze_evidence_from_today_cents,
                "C": x.plan_from_today_cents,
                "D": x.forecast_cents,
            },
            "parts": _parts(x, substituted),
            "comparable": x.comparable,
            "not_comparable": x.not_comparable or None,
            "notes": _notes_for(b, lane),
            "run_status": [
                _status_entry(s) for s in b.run_status if lane is None or s.lane == lane
            ],
            "assumptions": _assumptions(b, lane),
        }
    return out


def unused_blocks(b: GapBridge) -> list[dict]:
    """The plan's input series the engine could not use, at the as-of date and at the freeze."""
    return [
        {
            "status": "unavailable",
            "reason": u.reason,
            "metric": u.metric,
            "lane": u.lane,
            "lines": u.lines,
            "when": when,
        }
        for when, unused in (("as_of", b.unused), ("freeze", b.unused_at_freeze))
        for u in unused
    ]


# ---- the grid ------------------------------------------------------------------------------------


def grid_blocks(b: GapBridge, book: dict) -> dict:
    """Per segment and Total: target, plan-implied, forecast, gap, closed to date and the open book."""
    keys = (
        "closed_cents",
        "open_count",
        "open_amount_known_cents",
        "open_missing_amount",
    )
    rows = {x.lane: book[x.lane] for x in b.by_lane}
    rows["*"] = book.get("Total") or {k: sum(r[k] for r in rows.values()) for k in keys}
    out = {}
    for x in [*b.by_lane, b.total]:
        r = rows[x.lane]
        missing = r["open_missing_amount"]
        out["Total" if x.lane == "*" else _name(x.lane)] = {
            "target_cents": x.target_cents,
            "plan_implied_cents": x.freeze_implied_cents,
            "forecast_cents": x.forecast_cents,
            "forecast_range": unavailable(FORECAST_RANGE_REASON),
            "gap_cents": x.target_cents - x.forecast_cents,
            "closed_to_date_cents": r["closed_cents"],
            "open_deal_count": r["open_count"],
            "open_amount_cents": r["open_amount_known_cents"]
            if not missing
            else unavailable(
                f"{missing} open deal(s) have no recorded amount; the known amounts are in open_amount_known_cents"
            ),
            "open_amount_known_cents": r["open_amount_known_cents"],
            "open_deals_missing_amount": missing,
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


def estimator_block(lanes: list[dict] | None) -> dict:
    """How the modeled rate comes about: the method and, per model lane, its rate and exposure weight."""
    if lanes is None:
        return unavailable("the engine's estimates were not read for this item")
    have = [x for x in lanes if "unavailable" not in x]
    total = sum(x["exposure"] for x in have)
    by_lane = [
        {"lane": x["lane"], "status": "unavailable", "reason": x["unavailable"]}
        if "unavailable" in x
        else {
            **x,
            "exposure_weight": x["exposure"] / total if total > 0 else 1 / len(have),
        }
        for x in lanes
    ]
    return {
        "method": "aalen_johansen_cumulative_incidence",
        "pools_toward_parent": True,
        "rate": "win incidence over win plus loss incidence at the last supported day, from creation",
        "aggregation": "exposure-weighted average over the model lanes",
        "by_model_lane": by_lane,
    }


def evidence_block(
    item: Item | None,
    rows: list[dict] | None,
    window: dict,
    estimator_lanes: list[dict] | None = None,
) -> dict:
    """The win rate's plan value, modeled and raw rates, counts and the resolved deals behind them."""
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
    resolved = counts["won"] + counts["lost"]
    deals = sorted(
        (r for r in rows if r["outcome"] != "censored"),
        key=lambda r: (r["closed"], r["id"]),
        reverse=True,
    )
    return {
        "metric": item.metric,
        "plan_lane": item.plan_lane,
        "plan_value": item.plan_value,
        "modeled_rate": item.evidence_value,
        "raw_resolved_rate": {
            "won": counts["won"],
            "lost": counts["lost"],
            "value": counts["won"] / resolved if resolved else None,
        },
        "estimator": estimator_block(estimator_lanes),
        "row_basis": ROW_BASIS,
        "definitions": DEFINITIONS,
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
    if absent := [x.lane for x in b.by_lane if x.lane not in by_lane]:
        return unavailable(f"the add-back run has no entry for {', '.join(absent)}")
    base, forecast, gap = {}, {}, {}
    for x in b.by_lane:
        name = _name(x.lane)
        base[name] = x.forecast_cents
        forecast[name] = x.forecast_cents + by_lane[x.lane]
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
            "modeled_rate": item.evidence_value,
        },
        "add_back_cents": item.add_back_dollars.cents,
        "forecast_cents": forecast,
        "gap_cents": gap,
        "reset_forecast_cents": base,
    }


# ---- the checks ----------------------------------------------------------------------------------

INDEPENDENT = "independent"
CONSISTENCY = "document_consistency"


def _check(
    name: str,
    left: int,
    right: int,
    tolerance: int = 0,
    unit: str = "cents",
    basis: str | None = None,
) -> dict:
    """One check: `independent` when `basis` names two separately computed sources, else arithmetic within the document."""
    difference = left - right
    return {"name": name, "ok": abs(difference) <= tolerance, "kind": INDEPENDENT if basis else CONSISTENCY,
            "basis": basis, "difference_cents": difference, "tolerance_cents": tolerance, "unit": unit}  # fmt: skip


def _usable(cell) -> bool:
    return isinstance(cell, dict) and cell.get("status") != "unavailable"


def _cents(part) -> int:
    return part["cents"] if isinstance(part, dict) else part


def _independent_checks(doc: dict) -> list[dict]:
    """The document set against sources computed apart from the bridge; a source that is absent skips its check."""
    grid, src, checks = doc["grid"], doc.get("reconciliation_sources") or {}, []
    for key, field, label, basis, tol in (
        ("forecast_run_cents", "forecast_cents", "forecast_equals_d_run_lane_totals",
         "the bridge's D by target lane against a second D run's cells summed over the segment's model lanes", ROUNDING_TOLERANCE_CENTS),
        ("plan_target_cents", "target_cents", "target_equals_plan_lines",
         "the bridge's target against the plan's target lines read directly", 0),
        ("snapshot_closed_cents", "closed_to_date_cents", "closed_to_date_equals_snapshot_bookings",
         "bookings of closed months from the bridge's phasing against the snapshot's bookings summed directly", 0),
    ):  # fmt: skip
        checks += [
            _check(f"{label}:{s}", grid[s][field], src[key][s], tol, basis=basis)
            for s in grid
            if s in src.get(key, {})
        ]
    if "forecast_open_book_deals" in src:
        checks.append(_check("open_deal_count_equals_forecast_open_book", grid["Total"]["open_deal_count"],
                             src["forecast_open_book_deals"], unit="count",
                             basis="open deals counted from the open book against the forecast's own count"))  # fmt: skip
    ev = doc["evidence"]
    lanes = ev.get("estimator", {}).get("by_model_lane") if _usable(ev) else None
    if lanes and all("status" not in x for x in lanes):
        checks.append(_check("evidence_cohort_equals_estimator_input_count", sum(ev["counts"].values()),
                             sum(x["wins"] + x["losses"] + x["censored"] for x in lanes), unit="count",
                             basis="deal rows traced from the observations against the counts the estimator itself used"))  # fmt: skip
    return checks


def run_checks(doc: dict) -> list[dict]:
    """Every reconciliation of the document: arithmetic within it, and its figures against separate sources."""
    grid, bridge, checks = doc["grid"], doc["bridge"], []
    segments = [s for s in grid if s != "Total"]
    for s, g in grid.items():
        parts = sum(_cents(v) for v in bridge[s]["parts"].values())
        checks.append(_check(f"parts_sum_to_target_less_forecast:{s}", parts,
                             bridge[s]["runs"]["A"] - bridge[s]["runs"]["D"]))  # fmt: skip
        checks.append(
            _check(f"grid_gap_equals_bridge_parts:{s}", g["gap_cents"], parts)
        )
    for field, label in (
        ("target_cents", "target"), ("plan_implied_cents", "plan_implied"), ("forecast_cents", "forecast"),
        ("closed_to_date_cents", "closed_to_date"), ("open_deal_count", "open_deal_count"),
        ("open_amount_known_cents", "open_amount_known"), ("open_deals_missing_amount", "open_deals_missing_amount"),
    ):  # fmt: skip
        checks.append(_check(f"segments_sum_to_total:{label}", sum(grid[s][field] for s in segments),
                             grid["Total"][field], unit="count" if "count" in field or "missing" in field else "cents"))  # fmt: skip
    sc = doc["scenario"]
    if _usable(sc):
        checks.append(_check("scenario_less_base_equals_add_back",
                             sc["forecast_cents"]["Total"] - sc["reset_forecast_cents"]["Total"],
                             sc["add_back_cents"]))  # fmt: skip
        for field in ("forecast_cents", "gap_cents"):
            checks.append(_check(f"scenario_segments_sum_to_total:{field.removesuffix('_cents')}",
                                 sum(sc[field][s] for s in segments), sc[field]["Total"]))  # fmt: skip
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
    return checks + _independent_checks(doc)


def list_unavailable(node, path: str = "") -> list[dict]:
    """Every cell the engine could not supply or only substituted, with where it is."""
    if isinstance(node, dict):
        if node.get("status") in STATUSES:
            return [{"path": path, "status": node["status"], "reason": node["reason"]}]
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
    meta: dict, b: GapBridge, book: dict, evidence: dict | None, sources: dict
) -> dict:
    """The document from the computed bridge, the open book by lane, the item's cohort and the separate sources."""
    focus = focus_lane(b)
    item = pick_item(b, focus) if focus else None
    ev = evidence or {}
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
        "notes": list(b.notes),
        "unused_plan_inputs": unused_blocks(b),
        "open_deals_without_known_lane": sources.get("open_deals_without_known_lane"),
        "grid": grid_blocks(b, book),
        "bridge": bridge_blocks(b),
        "evidence": evidence_block(
            item, ev.get("rows"), ev.get("window", {}), ev.get("estimator_lanes")
        ),
        "scenario": scenario_block(b, item),
        "reconciliation_sources": sources,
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


def _segment_rows(lanes, wanted: str | None) -> list[int]:
    """Indexes of the model lanes beneath a top lane (all of them for None)."""
    return [
        i for i, ln in enumerate(lanes) if wanted is None or ln.split(";")[0] == wanted
    ]


def _book_by_lane(b: GapBridge, mid, book) -> dict:
    """Closed bookings and the open book (count, known amount, deals without one) of each top lane and in total."""
    lanes = mid.snapshot.lanes
    closed = {p.lane: p.closed_cents for p in b.phasing}
    out = {}
    for x in [*b.by_lane, None]:
        wanted = x.lane if x else None
        sel = np.isin(book.lane, _segment_rows(lanes, wanted))
        out[wanted or "Total"] = _book_row(
            sum(closed.values()) if x is None else closed[x.lane], book.amount[sel]
        )
    return out


def _book_row(closed: int, amounts) -> dict:
    """The open book keeps whole cents per deal: the engine holds each amount as cents over 100, so
    rounding it back recovers the integer; a deal with no amount is counted apart, never as zero."""
    known = amounts[~np.isnan(amounts)]
    return {
        "closed_cents": closed,
        "open_count": len(amounts),
        "open_amount_known_cents": int(np.rint(known * 100).astype(np.int64).sum()),
        "open_missing_amount": int(np.isnan(amounts).sum()),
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
                "outcome": OUTCOMES[event - 1] if event else "censored",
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


def _estimator_lanes(mid, item: Item) -> list[dict]:
    """Each model lane's pooled win rate, exposure and counts from the evidence the bridge read."""
    estimates = mid.evidence.resolve().assumptions
    out = []
    for lane in item.model_lanes:
        found = estimates.get(("win_probability", lane))
        creation = getattr(getattr(found, "payload", None), "creation", None)
        if creation is None or not creation.incidence:
            out.append(
                {
                    "lane": lane,
                    "unavailable": "the evidence has no win estimate for the lane",
                }
            )
            continue
        inc, prov = creation.incidence, found.provenance
        out.append(
            {
                "lane": lane,
                "modeled_rate": float(inc.win[-1] / (inc.win[-1] + inc.loss[-1])),
                "exposure": float(prov.exposure),
                "count": float(prov.count),
                "parent": prov.parent,
                "weight_on_parent": prov.weight,
                "wins": int(creation.wins),
                "losses": int(creation.losses),
                "censored": int(creation.censored),
            }
        )
    return out


def month_closed_by(label: str, as_of: date) -> bool:
    """True when the month `label` (YYYY-MM) ended on or before `as_of`."""
    year, month = int(label[:4]), int(label[5:7])
    return date(year + month // 12, month % 12 + 1, 1) <= as_of + timedelta(days=1)


def _fiscal_months(b: GapBridge) -> list[str]:
    start = FISCAL_YEAR_START_MONTH - 1
    return [
        f"{b.fiscal_year + (start + k) // 12}-{(start + k) % 12 + 1:02d}"
        for k in range(12)
    ]


def _sources(b: GapBridge, mid, plan, book) -> dict:
    """Figures read apart from the bridge: a second D run, the plan's target lines, the snapshot's bookings."""
    months, snap = _fiscal_months(b), mid.snapshot
    fc = _Runs(
        mid, rc.MID_YEAR, dict(b.runs)["D"].horizon_months, mid.known_at
    ).forecast(mid.evidence, ForecastOptions())
    closed_months = [
        i
        for i, m in enumerate(snap.months)
        if m in months and month_closed_by(m, rc.MID_YEAR)
    ]
    end = f"{b.freeze}T23:59:59Z"
    targets = [
        x
        for x in plan.by_role("target")
        if x.metric == TARGET_METRIC and x.recorded_at <= end
    ]
    forecast, target, closed = {}, {}, {}
    for x in [*b.by_lane, None]:
        wanted, name = (x.lane, _name(x.lane)) if x else (None, "Total")
        forecast[name] = sum(
            _cell_cents(fc, _segment_rows(fc.lanes, wanted), m) for m in months
        )
        target[name] = sum(
            round(t.value) for t in targets if x is None or t.lane == wanted
        )
        rows = _segment_rows(snap.lanes, wanted)
        closed[name] = int(
            snap.bookings_cents.values[np.ix_(rows, closed_months)].sum()
        )
    return {
        "forecast_run_cents": forecast,
        "plan_target_cents": target,
        "snapshot_closed_cents": closed,
        "forecast_open_book_deals": int(fc.open_book_deals),
        "open_deals_without_known_lane": int(book.dropped_lane),
    }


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
    evidence = None
    if item and item.metric == "win_rate":
        rows, window = _cohort(mid, item)
        evidence = {
            "rows": rows,
            "window": window,
            "estimator_lanes": _estimator_lanes(mid, item),
        }
    book = open_book(
        mid.deals,
        rc.MID_YEAR,
        mid.known_at,
        mid.snapshot.lanes,
        _estimate_options().incidence,
    )
    return assemble(
        {"variant": variant, "seed": seed, "commit": _commit()},
        b,
        _book_by_lane(b, mid, book),
        evidence,
        _sources(b, mid, plan, book),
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
