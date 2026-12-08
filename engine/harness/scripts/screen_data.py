"""The one JSON document the segment screen binds to: grid, gap bridge, evidence, one what-if and the checks.

Run `python -m engine.harness.scripts.screen_data --variant demand_limited --seed 1 --workdir DIR --out screen.json`.
Money is integer cents. A cell the engine cannot supply is `{"status": "unavailable", "reason": ...}`, never
zero. The file is written only when every reconciliation check holds; seeds 101 to 120 are refused.
Schema 2 adds the rows behind every number: the monthly series, the forecast's composition, the deals,
and evidence and a what-if for every item the engine can trace.
Schema 3 adds `sensitivity`: the bridge's forecast and every item's dollars three ways, with each fitted
prior strength at its best and at either end of its own 95% interval (not a confidence interval).
Schema 4 adds `funnel`: segments down, the eight funnel stages across, each cell's actual, forecast and plan
(see `funnel_data.py`).
Schema 5 adds to `funnel` a monthly series on every volume and money cell (`cell.monthly`), the opportunity
records behind Opportunities created (`funnel.records`), and a second row order (source group first; `hierarchy`
on every row).
Schema 6 carries five row orders in `funnel` (segment, source group, source group > source > segment,
source > segment, segment > source), so the page can split by any order of its dimensions.
Schema 12 adds `assumptions.overall` to every bridge name: the plan and the evidence of win rate (lane rates at the plan's mix), average deal
(the funnel row's own) and MQL to opportunity (input conversion at the plan's MQL mix), each on its stated definition, with the sums of
its dollar items' isolated what-ifs, and `overall_omitted` for what cannot be built (see `overall_assumptions.py`).
"""

import argparse
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from datetime import date, timedelta
from pathlib import Path

import numpy as np

from engine.harness.contract.keys import parse_lane_key
from engine.harness.contract.snapshot import WON
from engine.harness.planning.amounts import _amount_at
from engine.harness.planning.assumptions import (
    AeSelfSourcing,
    BdrOutput,
    CarryingCeiling,
    DealSize,
    Heads,
    OffersPerMql,
    Ramp,
)
from engine.harness.planning.bridge import (
    GapBridge,
    Item,
    _plan_series,
    _Runs,
    gap_bridge,
)
from engine.harness.planning.clock import add_months, check_clocks
from engine.harness.planning.estimate import FAMILIES, estimate, won_amounts
from engine.harness.planning.forecast import ForecastOptions
from engine.harness.planning.incidence import CREATION, observe, recording_lag_days
from engine.harness.planning.inputs import THIN_ADMISSIONS, _ended, _offer_ratio
from engine.harness.planning.pipeline import open_book
from engine.harness.planning.plan_assumptions import (
    MAPPING,
    MONTH_DAYS,
    _median_day,
    model_shape,
)
from engine.harness.planning.roster import (
    DAYS_PER_MONTH,
    MaskedSourcing,
    RampCurve,
    _km,
    assignments_at,
    month_bounds,
    person_months,
    survival_median,
    tenured_rate,
)
from engine.harness.planning.sensitivity import (
    ALTERNATES,
    CHOICES,
    BridgeSensitivity,
    bridge_sensitivity,
)
from engine.harness.planning.tieout import TARGET_METRIC, _cell_cents, tie_out
from engine.harness.planning.workload import (
    DEFAULT_CARRY_RAMP,
    NEEDED,
    estimate_ceilings,
    ramped_heads_by_month,
)
from engine.harness.scripts import funnel_data, overview_data
from engine.harness.scripts import report_common as rc
from engine.harness.scripts.backtest_dev import (
    HELD_OUT_SEEDS,
    VARIANTS,
    _estimate_options,
    _hierarchy,
    generate_company,
)

SCHEMA_VERSION = 12
FISCAL_YEAR_START_MONTH = 2
ROUNDING_TOLERANCE_CENTS = 100
RATE_TOLERANCE = 1e-9
CENTS_TOLERANCE = 1e-6
MONTHS_IN_YEAR = 12
DAY = np.timedelta64(1, "D")
PARTS = (
    "plan_never_tied",
    "state_against_phasing",
    "evidence_refresh_of_unstated_inputs",
    "assumptions_not_holding",
)
OUTCOMES = ("won", "lost", "censored")
STATUSES = ("unavailable", "substituted")
SUBSTITUTED_MARK = "the freeze-evidence run could not run from today's state"
ROW_BASIS = "each row is one deal's first sales attempt, counted from its creation date, in a modeled segment and source beneath the one the plan states"
DEFINITIONS = {
    "won": "closed Won, with the close recorded as of the as-of date and on or before the censor date",
    "lost": "closed Lost, on the same terms as won",
    "censored": "unresolved within the observation window because the deal is still open, deleted, or closed after the censor date. It is not necessarily open at the as-of date",
    "raw_resolved_rate": "won deals divided by won plus lost deals among the rows. This is observed history, not the model's estimate",
    "modeled_rate": "the model's estimated win rate: an exposure-weighted average, across the segments and sources the model covers, of each one's pooled cumulative-incidence win rate. Compare it with the observed rate only through the estimator details",
}
EVIDENCE_METRICS = {
    "win_rate": ("modeled_rate", "rate"),
    "sales_cycle_median": ("modeled_days", "days"),
    "average_deal": ("modeled_cents", "cents"),
}
WEIGHT_TOLERANCE = {
    "rate": RATE_TOLERANCE,
    "days": RATE_TOLERANCE,
    "cents": CENTS_TOLERANCE,
}
MONTHLY_REASONS = {
    "target": "the plan states no bookings target for the month",
    "plan_implied": "the plan run covers neither measured nor forecast bookings for the month",
    "forecast": "the forecast covers neither measured nor forecast bookings for the month",
    "total": "a segment has no figure for the month",
}
COMPOSITION_DEFINITIONS = {
    "closed_to_date_cents": "bookings measured for the fiscal year's months closed by the as-of date",
    "from_open_deals_cents": "expected bookings this fiscal year from deals open at the as-of date. This covers deals that win in their current sales attempt and deals that are lost, reopen and win later in the forecast, both of which the forecast books in the open pipeline. Deals already lost before the as-of date are not included",
    "from_open_deals_current_spell_cents": "the part of the open-deal expectation from deals open at the as-of date that win in their current sales attempt. It is the sum of the open deal rows' expected bookings on the current attempt",
    "from_open_deals_after_reopen_cents": "the part of the open-deal expectation from deals open at the as-of date that the forecast loses, reopens and wins. It is the sum of the open deal rows' expected bookings after reopening",
    "from_future_pipeline_cents": "expected bookings this fiscal year that the forecast books as new production: deals not yet created at the as-of date, plus deals lost before the as-of date and not back by it that reopen and win",
    "from_future_pipeline_not_yet_created_cents": "the part of the new-production expectation from deals not yet created at the as-of date",
    "from_lost_deals_reopening_cents": "the part of the new-production expectation from deals lost before the as-of date and not back by it that reopen and win. The open deal rows do not include them",
    "from_open_deals_currently_open_cents": "older name for the open-deal part expected in the current sales attempt, kept for one release",
    "from_reopen_expectation_cents": "older name for the open-deal part expected after reopening, kept for one release. It does not cover deals lost before the as-of date, which are in the lost-deals-reopening part",
    "part_month_actual_cents": "measured bookings of a month still open at the as-of date, zero when the as-of date is a month end",
}
CYCLE_DEFINITIONS = {
    "modeled_days": "the model's estimated median time to win: an exposure-weighted average, across the segments and sources the model covers, of each one's median day of supported win incidence. That is the first day from creation by which half of the win incidence at the support limit has accrued. The forecast's tail beyond the limit is not included",
    "raw_won_cycle_days": "median and mean days from creation to close of the won deals in the cohort. Resolved wins only, so this is observed history, not the model's estimate",
}
PLAN_CYCLE_BASIS = "synthetic plan: the prior fiscal year's median days from creation to close of closed-won deals, by segment and source group. Groups with fewer than 4 wins use the segment median"
MODELED_CYCLE_BASIS = "estimated median time to win: each modeled segment and source takes the median of its pooled win incidence up to its support limit, and the results are exposure-weighted"
CYCLE_NOT_COMPARABLE = "the plan's figure is the median days of closed-won deals. The modeled figure is a median over supported win incidence by segment and source, so the two are different statistics"
ADDITIVE_REASON = "each what-if is computed alone on the model-estimate forecast, so two cannot be summed"
COMPOUND_LABELS = {
    "provisional_ramp_days": "the plan's {role} ramp schedule",
    "provisional_planned_heads": "the plan's monthly headcount",
}
SCALAR_LABEL = "what-if: this assumption set to the plan's value, with everything else at the model's estimate"
SIZE_DEFINITIONS = {
    "modeled_cents": "the model's estimated average deal size: an exposure-weighted average, across the segments and sources the model covers, of each one's expected booked dollars per win (ordinary mean and large-deal share, pooled along the hierarchy)",
    "raw_won_amount_cents": "mean and median amount booked at the close, over the won deals in the estimator's trailing window. This is observed history, not the model's estimate",
}
SIZE_ROW_BASIS = "each row is one deal won in the window, in the segment and source it was in at the close, at the amount in effect at the close, as known at the as-of date"
EXPECTED_BY_DEAL_BASIS = "each open deal's chance of winning in the months of the fiscal year still ahead, and the expected bookings from it. Expected bookings are that chance in each month times the amount the forecast books, which is the recorded amount at the booked-to-recorded ratio of the deal's segment and source. Both are split into the current sales attempt and the path where the deal is lost, reopens and wins. A chance of ever winning is left out because the forecast's horizon ends before every deal has resolved, so it would rest on the assumed tail"
DEAL_DEFINITIONS = {
    "closed_won": "every deal won in the fiscal year to the as-of date, in the segment and source it held at the close. Amount (amount_cents) is the latest amount recorded by the as-of date, which the snapshot counts. Amount at close (amount_at_close_cents) is the amount in effect at the close, which the deal size estimate books. Recorded amount (recorded_amount_cents) is the amount on record at the last monthly landmark before the close, null when the deal was not open at one",
    "open": "every deal open at the as-of date. Amount (amount_cents) is the amount on record by the as-of date, null (with amount: unavailable) when none is recorded. The fiscal-year win probability and expected cents are the forecast's chance that the deal books a win in the months of the fiscal year still ahead, and the cents that books. They are given for the current sales attempt (the current-spell keys) and for the path where the forecast loses the deal, it reopens and wins (the after-reopen keys), and the total is their sum. The lane-average-size flag is true where the engine books the expected deal size of the deal's segment and source because no amount is recorded",
    "reconciliation": "the closed-won rows total (closed_won_rows_cents) counts wins in months closed by the as-of date and reconciles to the grid's closed to date. Wins in the open month are reported apart",
}
FORECAST_RANGE_REASON = "the forecast is an expected value, so the engine's simulation quantiles are not part of the bridge"


def unavailable(reason: str) -> dict:
    return {"status": "unavailable", "reason": reason}


def fiscal_quarter(day: date) -> str:
    """The fiscal quarter label of `day`, the fiscal year named by the calendar year it starts in."""
    months = (day.month - FISCAL_YEAR_START_MONTH) % 12
    year = day.year if day.month >= FISCAL_YEAR_START_MONTH else day.year - 1
    return f"FY{year} Q{months // 3 + 1}"


def _name(lane: str) -> str:
    return lane.split("=", 1)[1]


def item_id(item: Item) -> str:
    """A stable id of an item: its metric and plan lane, which name one plan input series."""
    return f"{item.metric}|{item.plan_lane or '*'}"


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
        "item_id": item_id(item),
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
        "item_id": item_id(item),
        "metric": item.metric,
        "plan_lane": item.plan_lane,
        "measures": [m for m, _ in missing],
        "reason": ". ".join(dict.fromkeys(r for _, r in missing if r))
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
            "evidence_refresh_of_unstated_inputs": "the freeze run was replaced by today's estimates, so the refresh is zero by construction and was not measured",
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


SENSITIVITY_NOTE = (
    "sensitivity tests vary one pooling family at a time. Each figure comes from complete bridge runs in which every "
    "fitted prior strength of that family is moved to an end of its own 95% profile interval (the least-influence "
    "run uses the low end, so a thin segment and source leans less on its parent; the most-influence run uses the "
    "high end), with everything else at its best. Within a family the choice is "
    "applied top down, so a segment and source beneath an already-moved parent is refitted around that parent's moved value, and "
    "its endpoint is that of the interval fitted given the moved parent, not the endpoint its best run recorded. "
    "An item's three values come from the family that feeds its own estimate. An item whose own estimate has no "
    "fitted strength to move is marked not varied. The three values are not a confidence interval or a bound, because an "
    "item's dollars need not move in one direction with the strength. An end where no strength of the family "
    "moved is unchanged: it equals the best run and is not a second estimate. An end that is the open end of the interval is "
    "the search bound, not an estimate (0.5 or 100,000). Such a strength leans wholly on its parent (the high "
    "end) or on its own history alone (the low end), and the at-bound counts give, "
    "over the family's strengths that moved, how many sat on that bound. A triple whose runs could forecast "
    "different segments and sources says what differs in its coverage note"
)


def _triple_cell(value: int | None):
    return unavailable("this run gave no figure") if value is None else value


def _triple(t) -> dict:
    def end(name):
        if name in t.unchanged:
            return {
                "status": "unchanged",
                "reason": "no strength of the family moved at this end, so the run is the best run",
            }
        return _triple_cell(getattr(t, name))

    return {
        "best": _triple_cell(t.best),
        "borrow_least": end("borrow_least"),
        "borrow_most": end("borrow_most"),
        "coverage_differs": t.coverage_differs or None,
    }  # fmt: skip


def _witness_block(w) -> dict:
    return {
        "state": w.state,
        "requested": dict(w.requested),
        "observed": {family: list(choices) for family, choices in w.observed},
        "reused": w.reused,
    }


def _lane_status(b: GapBridge) -> dict:
    """Per top lane: whether the runs are comparable, and the status of runs C and D (lanes with no future, fallback fills)."""
    return {
        _name(x.lane): {
            "comparable": x.comparable,
            "not_comparable": x.not_comparable or None,
            "run_status": [
                _status_entry(s) for s in b.run_status if s.lane == x.lane and s.run in ("C", "D")
            ],
        }
        for x in b.by_lane
    }  # fmt: skip


def _family_block(f) -> dict:
    return {
        "family": f.family,
        "skipped": f.skipped or None,
        "not_run": f.not_run or None,
        "feeds_items": [m for m, (kind, _) in MAPPING.items() if kind == f.family],
        "counts": f.counts,
        "runs": {
            name: {
                "strength_choice": CHOICES[name],
                "unchanged": name in f.unchanged,
                "witnesses": [_witness_block(w) for w in f.witnesses.get(name, ())],
                "lane_status": _lane_status(f.bridges[name]) if name in f.bridges else None,
            }
            for name in ALTERNATES
        },
    }  # fmt: skip


def sensitivity_block(runs: BridgeSensitivity | None) -> dict:  # None: not run
    """The family-by-family figures, the families (with counts of fitted and moved strengths), what each
    run's estimates reported, and each run's lane status."""
    if runs is None:
        return {"status": "not_run"}
    items = {}
    for (metric, lane), got in runs.items().items():
        entry = {"family": got.family, "not_varied": got.not_varied or None}
        if not got.not_varied:
            entry |= {
                "removal_cents": _triple(got.removal),
                "add_back_cents": _triple(got.add_back),
            }
            entry |= {
                f"{name}_at_bound": {"at_bound": at, "moved": moved}
                for name, (at, moved) in got.bound_counts.items()
            }
        items[f"{metric}|{lane or '*'}"] = entry
    return {
        "note": SENSITIVITY_NOTE,
        "families": [_family_block(f) for f in runs.families.values()],
        "best_witnesses": None if runs.best_witnesses is None else [_witness_block(w) for w in runs.best_witnesses],
        "best_lane_status": _lane_status(runs.best),
        "forecast_cents": {
            family: {"Total": _triple(total)} | {
                _name(lane): _triple(t) for lane, t in runs.forecast_by_lane()[family].items()
            }
            for family, total in runs.forecast_total().items()
        },
        "items": items,
    }  # fmt: skip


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
                f"{missing} open deal(s) have no recorded amount. The known amounts are in open_amount_known_cents"
            ),
            "open_amount_known_cents": r["open_amount_known_cents"],
            "open_deals_missing_amount": missing,
            "comparable": x.comparable,
        }
    return out


def funnel_blocks(raw: dict | None, b: GapBridge | None, by_item: dict) -> dict:
    """The funnel: every row's cells across the eight stages, from the supplied sources and the bridge's items."""
    if raw is None:
        return unavailable("the funnel's inputs were not supplied")
    items = [_item_entry(i, None) for i in b.items]
    return funnel_data.funnel_block(raw, items, by_item)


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


def estimator_block(lanes: list[dict] | None, **described) -> dict:
    """How the modeled value comes about: the method and, per model lane, its value and exposure weight."""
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
        "rate": "win incidence divided by win plus loss incidence at the last supported day, counted from creation",
        "aggregation": "exposure-weighted average over the segments and sources the model covers",
        **described,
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
    counts, by_quarter, by_lane = _tables(rows, OUTCOMES)
    resolved = counts["won"] + counts["lost"]
    return {
        "metric": item.metric,
        "plan_lane": item.plan_lane,
        "plan_value": item.plan_value,
        "modeled_rate": item.evidence_value,
        "unit": "rate",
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
        "by_fiscal_quarter_of_creation": by_quarter,
        "by_source_lane": by_lane,
        "deals": _deal_rows(rows, lambda r: r["outcome"] != "censored"),
    }


def _tables(rows: list[dict], outcomes: tuple[str, ...]):
    """Counts of the cohort by outcome, and by fiscal quarter of creation and by source lane."""
    by_quarter: dict[str, Counter] = {}
    by_lane: dict[str, Counter] = {}
    for r in rows:
        by_quarter.setdefault(
            fiscal_quarter(date.fromisoformat(r["created"])), Counter()
        )[r["outcome"]] += 1
        by_lane.setdefault(r["source_lane"], Counter())[r["outcome"]] += 1
    return (
        Counter(r["outcome"] for r in rows),
        [
            {"quarter": q, **{o: c[o] for o in outcomes}}
            for q, c in sorted(by_quarter.items())
        ],
        [
            {"source_lane": ln, **{o: c[o] for o in outcomes}}
            for ln, c in sorted(by_lane.items())
        ],
    )


def _deal_rows(rows: list[dict], keep, cycle_days: bool = False) -> list[dict]:
    """The cohort's rows that `keep` selects, newest close first, in the compact row shape."""
    out = []
    for r in sorted(
        (r for r in rows if keep(r)),
        key=lambda r: (r["closed"] or "", r["id"]),
        reverse=True,
    ):
        row = {
            "id": r["id"],
            "source_lane": r["source_lane"],
            "created": r["created"],
            "closed": r["closed"],
            "outcome": r["outcome"],
            "amount_cents": r["amount"],
        }
        if cycle_days:
            row["cycle_days"] = _days(r)
        out.append(row)
    return out


def _days(row: dict) -> int:
    return (date.fromisoformat(row["closed"]) - date.fromisoformat(row["created"])).days


def _spread(values: list, label: str) -> dict:
    """The count, median and mean of a plain list of figures; no median or mean for an empty list."""
    if not values:
        return {label: 0, "median": None, "mean": None}
    return {
        label: len(values),
        "median": statistics.median(values),
        "mean": sum(values) / len(values),
    }


def _support_limits(lanes: list[dict] | None):
    """Each model lane's support limit in days, or why the estimator lanes do not give them."""
    if lanes and all("support_end_days" in x for x in lanes):
        return [{"lane": x["lane"], "days": x["support_end_days"]} for x in lanes]
    return unavailable("the estimator lanes do not report their support limits")


def _cycle_block(item: Item, rows, window, lanes) -> dict:
    counts, by_quarter, by_lane = _tables(rows, OUTCOMES)
    return {
        "metric": item.metric,
        "plan_lane": item.plan_lane,
        "plan_value": item.plan_value,
        "modeled_days": item.evidence_value,
        "evidence_value": item.evidence_value,
        "unit": "days",
        "plan_basis": PLAN_CYCLE_BASIS,
        "modeled_basis": MODELED_CYCLE_BASIS,
        "support_limit_days_by_lane": _support_limits(lanes),
        "comparable": False,
        "comparable_reason": CYCLE_NOT_COMPARABLE,
        "raw_won_cycle_days": _spread(
            [_days(r) for r in rows if r["outcome"] == "won"], "won"
        ),
        "estimator": estimator_block(
            lanes,
            rate="median day of the cumulative win incidence, counted from creation",
        ),
        "row_basis": ROW_BASIS,
        "definitions": {**DEFINITIONS, **CYCLE_DEFINITIONS},
        "estimation_window": window,
        "counts": {o: counts[o] for o in OUTCOMES},
        "by_fiscal_quarter_of_creation": by_quarter,
        "by_source_lane": by_lane,
        "deals": _deal_rows(rows, lambda r: r["outcome"] == "won", cycle_days=True),
    }


def _size_block(item: Item, rows, window, lanes) -> dict:
    counts, by_quarter, by_lane = _tables(rows, ("won",))
    return {
        "metric": item.metric,
        "plan_lane": item.plan_lane,
        "plan_value": item.plan_value,
        "modeled_cents": item.evidence_value,
        "evidence_value": item.evidence_value,
        "unit": "cents",
        "raw_won_amount_cents": _spread(
            [r["amount"] for r in rows if r["amount"] is not None], "won"
        ),
        "estimator": estimator_block(
            lanes,
            rate="expected booked dollars per win, in cents",
            method="ordinary_mean_plus_large_deal_share",
        ),
        "row_basis": SIZE_ROW_BASIS,
        "definitions": SIZE_DEFINITIONS,
        "estimation_window": window,
        "counts": {"won": counts["won"]},
        "by_fiscal_quarter_of_creation": by_quarter,
        "by_source_lane": by_lane,
        "deals": _deal_rows(rows, lambda r: True),
    }


def item_evidence_block(item: Item, supplied: dict | None) -> dict:
    """The evidence of one item: its cohort and estimator as the metric defines them, or why there is none."""
    if supplied is None:
        return unavailable("the item's cohort was not read")
    if "unavailable" in supplied:
        return unavailable(supplied["unavailable"])
    if item.metric in NONDEAL_BLOCKS:
        return NONDEAL_BLOCKS[item.metric](item, supplied)
    rows, window, lanes = (
        supplied["rows"],
        supplied.get("window", {}),
        supplied.get("estimator_lanes"),
    )
    if item.metric == "win_rate":
        return evidence_block(item, rows, window, lanes)
    return (_cycle_block if item.metric == "sales_cycle_median" else _size_block)(
        item, rows, window, lanes
    )


def evidence_by_item(b: GapBridge, supplied: dict) -> dict:
    """Evidence for every item whose metric has a cohort the engine can trace, keyed by item id."""
    return {
        item_id(i): item_evidence_block(i, supplied.get(item_id(i)))
        for i in b.items
        if i.metric in EVIDENCE_METRICS or i.metric in NONDEAL_BLOCKS
    }


# ---- the evidence of items whose evidence is not deals -------------------------------------------

MQL_BASIS = {
    "plan": "opportunities created per MQL, as the plan states it for the source, over no stated window",
    "modeled": "estimated opportunities per MQL, built from flow ratios that do not follow MQL cohorts. Per segment and source, it takes offers (demand episodes offered to sales) per MQL of the same months, pooled toward the segment and across sources by gamma-Poisson, over the 12 months ending two months before the newest closed month. It divides that by the segment and source's offers per admission over the newest 12 closed months, then weights the result by exposure. The ratio is same-month, not lagged or cohorted, so an MQL is not followed to its opportunity",
    "not_comparable": "the plan and the model measure this differently. The plan states opportunities per MQL. The model's figure is a same-month offers-per-MQL flow ratio, brought down to opportunities by a second ratio over a different window and pooled, so it does not follow an opportunity cohort from its MQLs",
}
SOURCING_BASIS = {
    "plan": "opportunities sourced per ramped {role} person-month in the segment, as the plan states it, ramped under the plan's own ramp",
    "modeled": "estimated opportunities sourced per ramped {role} person-month, from the newest 12 closed months. It counts only {role} person-months lying wholly past tenure month 12 (tenure month 13 on), divides the opportunities sourced by those person-months, then pools the segment toward the other segments by gamma-Poisson (the aggregate rate)",
    "not_comparable": "the plan's rate is per ramped person-month under its own ramp curve. The model's counts only months wholly past tenure month 12 and pools the segment toward the others",
}
HEADS_BASIS = {
    "plan": "the plan's stated headcount for the role and segment by month: the value of the latest plan line on or before the month's end. The item's plan value is the last month's",
    "modeled": "headcount at each month's last day: from the roster for months closed by the as-of date, and for later months the forecast's expected headcount at period end (AE teams only)",
    "not_comparable": "the estimate has no single headcount to set beside the plan's. The monthly rows set planned headcount beside employed headcount",
}


def _ratio(formula: str, numerator, denominator) -> dict:
    return {
        "formula": formula,
        "numerator": numerator,
        "denominator": denominator,
        "value": numerator / denominator if denominator else None,
    }


def _nondeal(item: Item, kind: str, rows: list, raw, window, basis: dict, **more):
    comparable = more.pop("comparable", False)
    return {
        "metric": item.metric,
        "plan_lane": item.plan_lane,
        "unit": item.unit,
        "plan_value": item.plan_value,
        "evidence_value": item.evidence_value,
        "evidence_note": item.evidence_note or None,
        "plan_basis": basis["plan"],
        "modeled_basis": basis["modeled"],
        "comparable": comparable,
        "comparable_reason": None if comparable else basis["not_comparable"],
        "raw": raw,
        "estimation_window": window,
        "rows_kind": kind,
        "rows": rows,
        **more,
    }


def _sum(rows: list[dict], key: str):
    return sum(r[key] for r in rows)


def _lane_coverage(lanes: list[dict], reason_of) -> dict:
    """Which lanes a figure covers: `reason_of(lane)` is why a lane is left out, or None."""
    why = [(x["lane"], reason_of(x)) for x in lanes]
    out = [{"lane": ln, "reason": r} for ln, r in why if r]
    return {
        "lanes_included": [ln for ln, r in why if not r],
        "lanes_excluded": out,
        "complete": not out,
    }


def _no_estimate(x: dict):
    return x.get("unavailable")


def _no_opportunities(x: dict):
    return x.get("unavailable") or (
        None
        if x.get("opportunities_available", True)
        else "opportunities_created is masked in the window"
    )


def _offer_ratio_sentence(support: list[dict]) -> str:
    if not support:
        return ""
    per_lane = ". ".join(
        f"{x['lane']}: "
        + ("the team fallback applied" if x["group"] == "its team" else "its own ratio")
        + (", floored at 1" if x["floored_at_one"] else ", not floored")
        for x in support
    )
    return f". Offers per admission is the segment and source's own arrivals over admissions when it has at least {THIN_ADMISSIONS:g} admissions in the window, else its team's, and is never below 1. By segment and source, {per_lane}"


def _mql_block(item: Item, s: dict) -> dict:
    rows, lanes = s["rows"], s["lanes"]
    estimate, opportunities = (
        _lane_coverage(lanes, _no_estimate),
        _lane_coverage(lanes, _no_opportunities),
    )
    counted = set(opportunities["lanes_included"])
    mature = [r for r in rows if r["in_offers_per_mql_window"]]
    recent = [r for r in rows if r["in_offers_per_admission_window"]]
    withheld = unavailable("opportunities_created is masked in the lane")
    by_lane = [
        {
            "source_lane": ln,
            "mqls": _sum(mine, "mqls"),
            "offers": _sum(mine, "offers"),
            "opportunities": _sum(mine, "opportunities_created")
            if ln in counted
            else withheld,
        }
        for ln in sorted({r["source_lane"] for r in mature})
        for mine in [[r for r in mature if r["source_lane"] == ln]]
    ]
    kept = [r for r in mature if r["source_lane"] in counted]
    raw = {
        **_ratio(
            "opportunities_created over mqls, summed over the lanes whose opportunity counts are unmasked and the offers-per-MQL window",
            _sum(kept, "opportunities_created"),
            _sum(kept, "mqls"),
        ),
        **opportunities,
        "offers_per_mql": {
            **_ratio(
                "offers over mqls in the offers-per-MQL window",
                _sum(mature, "offers"),
                _sum(mature, "mqls"),
            ),
            **estimate,
        },
        "offers_per_admission": {
            **_ratio(
                "offers divided by admissions in the offers-per-admission window, before any cap at 1 or team fallback",
                _sum(recent, "offers"),
                _sum(recent, "admissions"),
            ),
            **estimate,
        },
    }
    estimator = estimator_block(
        lanes,
        method="gamma_poisson_flow_ratio",
        rate="offers per MQL over offers per admission",
        aggregation="exposure-weighted average over the segments and sources with an estimate (exposure: MQLs in the window)",
    )
    dropped = [x["lane"] for x in estimate["lanes_excluded"]]
    estimator |= {
        "weights_renormalized": bool(dropped),
        "lanes_without_weight": dropped,
        "weights_note": "the weights are renormalized over the segments and sources that have an estimate, and those without one carry no weight"
        if dropped
        else "every segment and source has an estimate, so the weights are each one's share of the MQLs in the window",
    }
    support = [
        {"lane": x["lane"], **x["offer_ratio_support"]}
        for x in lanes
        if x.get("offer_ratio_support")
    ]
    basis = {
        **MQL_BASIS,
        "modeled": MQL_BASIS["modeled"] + _offer_ratio_sentence(support),
    }
    return _nondeal(
        item, "monthly_flow", rows, raw, s["window"], basis,
        by_source_lane=by_lane, estimator=estimator, offer_ratio_support=support,
        pooling_support=s.get("pooling_support"),
    )  # fmt: skip


def _sourcing_block(item: Item, s: dict) -> dict:
    rows, role = s["rows"], "BDR" if "bdr" in item.metric else "AE"
    raw = _ratio(
        "opportunities sourced in whole-tenured person-months divided by those person-months, over the segment's newest 12 closed months",
        _sum(rows, "opportunities_sourced_by_tenured"),
        _sum(rows, "tenured_person_months"),
    )
    basis = {k: v.format(role=role) for k, v in SOURCING_BASIS.items()}
    return _nondeal(
        item, "person_month", rows, raw, s["window"], basis,
        people=s["people"], estimator=s["estimator"], pooling_support=s.get("pooling_support"),
    )  # fmt: skip


def _heads_block(item: Item, s: dict) -> dict:
    rows = [
        {
            **r,
            "short_of_plan": r["planned_heads"] - r["employed_heads"]
            if isinstance(r["planned_heads"], int | float)
            and isinstance(r["employed_heads"], int | float)
            else unavailable(
                "the plan or the employed heads state no figure for the month"
            ),
        }
        for r in s["rows"]
    ]
    raw = {"planned_heads_last_month": item.plan_value}
    return _nondeal(item, "month", rows, raw, s["window"], HEADS_BASIS)


CAPACITY_BASIS = {
    "plan": "open deals one ramped AE carries, as the plan states it for the segment's team, with ramped AEs counted under the plan's own carry ramp",
    "modeled": "estimated open deals per ramped AE when capacity limits admissions. It takes an upper-middle quantile of the month-end open deals per ramped AE over the team's admission-constrained months (demand waiting or expired for capacity, admissions positive, no departure overhang), kept within the median month-end load and the median load after admissions. Ramped AEs are counted under the model's carry ramp setting",
}
RAMP_BASIS = {
    "plan": "days from a start until the plan's AE is ramped. Output is zero before and full from the first tenure month whose midpoint is past the stated days",
    "modeled": "estimated ramp time: the midpoint of the first tenure month whose fitted sourcing weight reaches 0.5. The weights are ratios of each tenure bin's per-day sourcing rate to the tenured rate (Poisson on person-months with a segment effect and a ridge), repeated over the bin's months",
    "not_comparable": "the plan's days is where a step ramp turns on. The model's is the midpoint of the first month a graded fitted curve reaches half its tenured rate, so the two are different readings of a curve",
}
SLIP_BASIS = {
    "plan": "days a hire starts after its requisition's planned start, as the plan states it for the role: a point value applied to every requisition of the role",
    "modeled": "estimated median hiring delay, counting requisitions still open. Roles with fewer than 5 completed hires use all roles' requisitions. It is the Kaplan-Meier time from planned start to start, with open requisitions censored at their wait so far, and the median is the first day by which survival is 0.5 or less",
}


def _carry_ramp(plan: tuple | None, modeled: tuple | None, modeled_source: str) -> dict:
    """The two definitions of a ramped AE: the plan's stated step ramp (or the default where it states none) and the model's."""
    stated = plan is not None
    plan_weights = tuple(plan) if stated else DEFAULT_CARRY_RAMP.weights
    span = range(1, max(len(plan_weights), len(modeled or ())) + 2)
    identical = modeled is not None and all(
        RampCurve(plan_weights).weight(m) == RampCurve(tuple(modeled)).weight(m)
        for m in span
    )
    return {"plan": list(plan_weights),
            "plan_source": "the plan's stated AE ramp, a step curve (0 before, 1 from the first tenure month past the stated days)" if stated
            else "the default carry ramp setting, because the plan states no AE ramp",
            "modeled": None if modeled is None else list(modeled), "modeled_source": modeled_source, "identical": identical}  # fmt: skip


def _quantile_point(loads: list[float], after: list[float], q: float) -> float:
    """The estimator's rule: the q quantile of the constrained months' loads, kept inside the two medians."""
    low = float(np.median(loads))
    return float(np.clip(np.quantile(loads, q), low, max(low, float(np.median(after)))))


def _one_decimal(value) -> str:
    """A load figure as the reader sees it: one decimal place, or the value's own words when it is not a number."""
    return (
        f"{value:.1f}"
        if isinstance(value, (int, float)) and not isinstance(value, bool)
        else str(value)
    )


def _capacity_block(item: Item, s: dict) -> dict:
    rows, est, ramp = s["rows"], s["estimator"], s["carry_ramp"]
    used = [r for r in rows if r["used_for_ceiling"]]
    usable = [r for r in rows if r["usable"]]
    peak = max(
        (r for r in usable if _number(r["load_end"])),
        key=lambda r: r["load_end"],
        default=None,
    )
    raw = {
        "formula": "the estimator's quantile rule rebuilt from the constrained rows: the quantile of month-end open deals per ramped AE, kept within the two medians",
        "constrained_months": len(used),
        "usable_months": len(usable),
        "historical_maximum": {"value": peak["load_end"], "month": peak["month"]}
        if peak
        else None,
    }
    cells = [r[k] for r in used for k in ("load_end", "load_after_admissions")]
    if est["status"] == "estimated" and used and all(_number(c) for c in cells):
        loads, after = (
            [r["load_end"] for r in used],
            [r["load_after_admissions"] for r in used],
        )
        raw |= {
            "value": _quantile_point(loads, after, est["quantile"]),
            "median_month_end_load": float(np.median(loads)),
            "median_load_after_admissions": float(np.median(after)),
        }
    else:
        raw |= {
            "value": None,
            "reason": "a constrained month has no load figure, so the ceiling cannot be rebuilt from the rows"
            if est["status"] == "estimated" and used
            else est["reason"] or f"the ceiling is {est['status']}",
        }
    how = f"the {est['quantile']} quantile of the constrained months' month-end open deals per ramped AE, kept within the median month-end load and the median load after admissions. The highest month-end load seen outside a departure overhang is {_one_decimal(est['observed_upper_tail'])}"
    basis = {
        **CAPACITY_BASIS,
        "not_comparable": (
            f"a ramped AE is counted differently on the two sides: the plan counts under {ramp['plan_source']} {ramp['plan']}, the model under {ramp['modeled_source']}"
            + (f" {ramp['modeled']}" if ramp["modeled"] else "")
            + ", so an open-deals-per-ramped-AE figure is not the same quantity"
        ),
    }
    return _nondeal(
        item, "team_month", rows, raw, s["window"], basis,
        comparable=ramp["identical"], how_taken=how, carry_ramp=ramp, selection=s.get("selection"), estimator=est,
    )  # fmt: skip


def _first_ramped_month(weights: list[float]):
    return next((m for m, w in enumerate(weights, 1) if w >= 0.5), None)


def _ramp_block(item: Item, s: dict) -> dict:
    observed, est = s["person_months"], s["estimator"]
    n_bins = len(s["bins"])
    raw = {
        "formula": "person-month observations' days by tenure bin, in months. Each bin's raw ratio is its opportunities per person-month, over months lying wholly in the bin, divided by the tenured rate",
        "person_months_by_bin": [
            sum(r["tenure_bin_days"][b] for r in observed) / DAYS_PER_MONTH
            for b in range(n_bins)
        ],
        "tenured_person_months": _sum(observed, "tenured_days") / DAYS_PER_MONTH,
        "raw_ratios_to_tenured": [b["raw_ratio_to_tenured"] for b in s["bins"]],
    }
    return _nondeal(
        item, "person_months", observed, raw, s["window"], RAMP_BASIS,
        people=s["people"], bins=s["bins"], curves=s["curves"], estimator=est,
    )  # fmt: skip


def _slip_block(item: Item, s: dict) -> dict:
    rows = s["rows"]
    hired = [r["slip_days"] for r in rows if r["kind"] == "hired"]
    waiting = [r["waiting_days"] for r in rows if r["kind"] == "open"]
    days, survival, _ = _km(hired, waiting)
    raw = {
        "formula": "the plain median and mean of completed hires' days from planned start to start, and the Kaplan-Meier median the estimator takes (open requisitions censored at their wait)",
        "completed": len(hired),
        "open": len(waiting),
        "median_completed_days": statistics.median(hired) if hired else None,
        "mean_completed_days": sum(hired) / len(hired) if hired else None,
        "km_median_days": survival_median(days, survival),
        "km": {"days": list(days), "survival": list(survival)},
    }
    found = raw["km_median_days"] is not None
    unidentified = (
        item.evidence_note
        or "the Kaplan-Meier survival never reaches one half in the follow-up, so the median is not identified"
    )
    return _nondeal(
        item, "requisitions", rows, raw, s["window"], {**SLIP_BASIS, "not_comparable": unidentified},
        comparable=found, estimator=s["estimator"],
    )  # fmt: skip


NONDEAL_BLOCKS = {
    "mql_to_opportunity": _mql_block,
    "provisional_bdr_opps_per_ramped_month": _sourcing_block,
    "provisional_ae_self_sourced_per_ramped_month": _sourcing_block,
    "provisional_planned_heads": _heads_block,
    "provisional_carrying_capacity_per_ae": _capacity_block,
    "provisional_ramp_days": _ramp_block,
    "provisional_hire_slip_days": _slip_block,
}


def _scenario_item(item: Item, legacy: bool) -> dict:
    """The item's two endpoints and unit; the focus what-if keeps `modeled_rate` for a win rate."""
    unit = EVIDENCE_METRICS.get(item.metric, (None, None))[1] or {"ratio": "rate"}.get(
        item.unit, item.unit
    )
    out = {
        "metric": item.metric,
        "plan_lane": item.plan_lane,
        "unit": unit,
        "plan_value": item.plan_value,
        "evidence_value": item.evidence_value,
    }
    return (
        {**out, "modeled_rate": item.evidence_value}
        if legacy and item.metric == "win_rate"
        else out
    )


def _compound(item: Item) -> tuple[str, list[dict], str, bool] | None:
    """(label, what changed, baseline, holds everything else at the evidence) for an item whose what-if replaces curves or a monthly series."""
    if item.curves:
        role = parse_lane_key(item.plan_lane).get("role", "")
        defaulted = [c for c in item.curves if "option default" in c.source]
        baseline = "the forecast on the model's estimates" + "".join(
            f". Its {c.curve} baseline is the {c.source}" for c in defaulted
        )
        changed = [
            {
                "curve": c.curve,
                "plan_weights": list(c.plan),
                "evidence_weights": list(c.replacement) if c.replacement else None,
                "source": c.source,
            }
            for c in item.curves
        ]
        return (
            COMPOUND_LABELS[item.metric].format(role=role),
            changed,
            baseline,
            not defaulted,
        )
    if item.metric == "provisional_planned_heads":
        changed = [
            {
                "series": "planned heads by month and requisition",
                "note": "the plan's monthly series is applied. The item's plan value is its last month only, so the estimate has no single value to set beside it",
            }
        ]
        return (
            COMPOUND_LABELS[item.metric],
            changed,
            "the forecast on the model's estimates",
            True,
        )
    return None


def scenario_block(b: GapBridge, item: Item | None, legacy: bool = False) -> dict:
    """The evidence forecast with only `item` set back to the plan's value (or, for a compound item, the plan's curves or series)."""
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
    compound = _compound(item)
    shown = _scenario_item(item, legacy)
    if compound:
        label, changed, baseline, holds = compound
        shown |= {"plan_value": None, "evidence_value": None}
        shown.pop("modeled_rate", None)
        conditional = f"what-if: {label} laid over {baseline}, with everything else at the model's estimate"
    else:
        label = conditional = SCALAR_LABEL
        changed, baseline, holds = None, "the forecast on the model's estimates", True
    return {
        "kind": "compound" if compound else "scalar",
        "label": label,
        "conditional": conditional,
        "baseline": baseline,
        "changed": changed,
        "additive": False,
        "additive_reason": ADDITIVE_REASON,
        "holds_everything_else_at_evidence": holds,
        "item": shown,
        "add_back_cents": item.add_back_dollars.cents,
        "forecast_cents": forecast,
        "gap_cents": gap,
        "reset_forecast_cents": base,
    }


def scenario_by_item(b: GapBridge) -> dict:
    """The two-point what-if of every item that has an add-back run in every segment."""
    out = {}
    for i in b.items:
        block = scenario_block(b, i)
        if _usable(block):
            out[item_id(i)] = block
    return out


# ---- the rows behind the grid --------------------------------------------------------------------


def _series(
    rows: list[dict], name: str, reason: str, closed_only: bool = False
) -> list:
    return [
        r[name]
        if r[name] is not None and (r["closed"] or not closed_only)
        else unavailable(
            reason
            if r["closed"] or not closed_only
            else "the month is not closed at the as-of date"
        )
        for r in rows
    ]


def monthly_blocks(raw: dict | None) -> dict:
    """Per segment and Total, the twelve fiscal months: target, plan run, measured bookings of closed months and forecast."""
    if raw is None:
        return unavailable("the monthly series were not supplied")
    out = {}
    for seg, rows in raw.items():
        cells = {
            "target_cents": _series(rows, "target", MONTHLY_REASONS["target"]),
            "plan_implied_cents": _series(
                rows, "plan_implied", MONTHLY_REASONS["plan_implied"]
            ),
            "actual_closed_cents": _series(
                rows,
                "actual",
                "no measured bookings for the closed month",
                closed_only=True,
            ),
            "forecast_cents": _series(rows, "forecast", MONTHLY_REASONS["forecast"]),
        }
        out[seg] = [
            {
                "month": r["month"],
                "closed": r["closed"],
                **{k: v[i] for k, v in cells.items()},
            }
            for i, r in enumerate(rows)
        ]
    first = next(iter(out.values()))
    out["Total"] = [
        {
            "month": m["month"],
            "closed": m["closed"],
            **{
                k: _sum_cells([out[seg][i][k] for seg in raw])
                for k in (
                    "target_cents",
                    "plan_implied_cents",
                    "actual_closed_cents",
                    "forecast_cents",
                )
            },
        }
        for i, m in enumerate(first)
    ]
    return out


def _sum_cells(cells: list):
    """The sum of the segments' cells, or the reason all of them lack one, or that some do."""
    missing = [c for c in cells if not isinstance(c, int)]
    if not missing:
        return sum(cells)
    reasons = {c["reason"] for c in missing}
    return unavailable(
        reasons.pop()
        if len(missing) == len(cells) and len(reasons) == 1
        else MONTHLY_REASONS["total"]
    )


def composition_blocks(raw: dict | None, grid: dict) -> dict:
    """Per segment and Total: the forecast as closed to date, open deals and deals not yet created."""
    if raw is None:
        return unavailable("the forecast's composition was not supplied")
    if "unavailable" in raw:
        return unavailable(raw["unavailable"])
    out = {}
    for seg in grid:
        parts = [raw[s] for s in raw] if seg == "Total" else [raw[seg]]
        current = sum(p["current_spell_cents"] for p in parts)
        after = sum(p["after_reopen_cents"] for p in parts)
        out[seg] = {
            "closed_to_date_cents": grid[seg]["closed_to_date_cents"],
            "from_open_deals_cents": sum(p["open_cents"] for p in parts),
            "from_open_deals_current_spell_cents": current,
            "from_open_deals_after_reopen_cents": after,
            "from_open_deals_currently_open_cents": current,
            "from_reopen_expectation_cents": after,
            "from_future_pipeline_cents": sum(p["new_cents"] for p in parts),
            "from_future_pipeline_not_yet_created_cents": sum(
                p["not_yet_created_cents"] for p in parts
            ),
            "from_lost_deals_reopening_cents": sum(
                p["lost_reopening_cents"] for p in parts
            ),
            "part_month_actual_cents": sum(p["part_month_actual_cents"] for p in parts),
            "model_lanes_without_future_production": [
                x for p in parts for x in p["lanes_without_future"]
            ],
        }
    out["Total"]["definitions"] = COMPOSITION_DEFINITIONS
    return out


def _rows_of(rows: list[dict], seg: str) -> list[dict]:
    return rows if seg == "Total" else [r for r in rows if r["segment"] == seg]


def _won_closed_by(rows: list[dict], as_of: date, closed: bool) -> int:
    """Booked cents of the wins in months closed (or not yet closed) by `as_of`; a win with no amount adds nothing."""
    return sum(
        r["amount_cents"] or 0
        for r in rows
        if month_closed_by(r["closed"][:7], as_of) == closed
    )


def deals_block(raw: dict | None, grid: dict, as_of: date) -> dict:
    """The deals behind the grid, known at the as-of date: wins to date and the open book, with their reconciliation."""
    if raw is None:
        return unavailable("the deals were not supplied")
    reconciliation = {}
    for seg, g in grid.items():
        won, live = _rows_of(raw["closed_won"], seg), _rows_of(raw["open"], seg)
        counted = _won_closed_by(won, as_of, True)
        reconciliation[seg] = {
            "closed_to_date_cents": g["closed_to_date_cents"],
            "closed_won_rows_cents": counted,
            "residual_cents": g["closed_to_date_cents"] - counted,
            "won_after_last_closed_month_cents": _won_closed_by(won, as_of, False),
            "closed_won_count": len(won),
            "closed_won_without_amount": sum(r["amount_cents"] is None for r in won),
            "open_rows_count": len(live),
            "open_rows_known_amount_cents": sum(r["amount_cents"] or 0 for r in live),
            "open_rows_without_amount": sum(r["amount_cents"] is None for r in live),
        }
    return {
        "known_at": raw["known_at"],
        "definitions": DEAL_DEFINITIONS,
        "closed_won": raw["closed_won"],
        "open": raw["open"],
        "expected_by_deal": {"available": True, "basis": EXPECTED_BY_DEAL_BASIS},
        "reconciliation": reconciliation,
    }


def attribute_deals(deals: dict, facts: dict | None) -> None:
    """Give each won and open deal row its region, owner, sourcing rep and campaign, from the same governed queries as the funnel's facts: a won
    deal's owner is the one at the close, an open deal's the one on the as-of date. A row the queries do not list has
    neither (null), and the count of those is stated."""
    if not facts or "closed_won" not in deals:
        return
    missing = {}
    for kind, name in (("won", "closed_won"), ("open", "open")):
        lost = 0
        for row in deals[name]:
            region, owner, rep, campaign = facts["by_deal"][kind].get(
                row["id"], (None,) * 4
            )
            row["region"], row["owner"], row["sourcing_rep"], row["campaign"] = (
                region,
                owner,
                rep,
                campaign,
            )
            lost += region is None
        missing[name] = lost
    deals["definitions"] = {
        **deals["definitions"],
        "region": "the catalog's region as of the deal's creation. Where none existed then, the account's current country is used, and those cases are counted in the attribution facts. Unknown where the account has no country the rules can place",
        "owner": "for closed-won deals, the owner at the close (the catalog's booking owner). For open deals, the owner on the as-of date",
        "sourcing_rep": "the Salesforce user who sourced the deal, from the catalog's sourcing person. Unknown where none",
        "campaign": "the campaign associated with the opportunity as known at the as-of date. This is its own campaign, else its converted lead's earliest touch, which may postdate the opportunity's creation. None where neither exists. It is not the governed source attribution",
    }
    deals["rows_without_region_or_owner"] = missing


# ---- the checks ----------------------------------------------------------------------------------

INDEPENDENT = "independent"
CONSISTENCY = "document_consistency"


def _check(
    name: str,
    left: float,
    right: float,
    tolerance: float = 0,
    unit: str = "cents",
    basis: str | None = None,
    compared: int | None = None,
    reason: str | None = None,
) -> dict:
    """One check: `independent` when `basis` names two separately computed sources, else arithmetic within the document.
    `compared` is how many things were set side by side: none makes the check `skipped` (with `reason`), never a pass.
    `difference` and `tolerance` are in `unit`; the `_cents` fields repeat them for the money checks the screen reads."""
    difference = left - right
    kind = INDEPENDENT if basis else CONSISTENCY
    if compared == 0:
        return _skipped(name, reason or "nothing was compared", kind, basis, unit)
    ok = abs(difference) <= tolerance
    return {"name": name, "ok": ok, "status": "ok" if ok else "failed", "kind": kind,
            "basis": basis, "difference_cents": difference, "tolerance_cents": tolerance, "unit": unit,
            "difference": difference, "tolerance": tolerance}  # fmt: skip


def _skipped(
    name: str,
    reason: str,
    kind: str = CONSISTENCY,
    basis: str | None = None,
    unit: str = "count",
) -> dict:
    """A check that could not run on this data: counted apart from the passes, and it does not block the write."""
    return {"name": name, "ok": None, "status": "skipped", "reason": reason, "kind": kind, "basis": basis,
            "difference_cents": None, "tolerance_cents": None, "unit": unit, "difference": None, "tolerance": None}  # fmt: skip


def blocking(checks: list[dict]) -> list[dict]:
    """The checks that failed; skipped ones do not block."""
    return [c for c in checks if c["status"] == "failed"]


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
    if "forecast_open_book_deals" in src and _usable(doc["deals"]):
        checks.append(_check("open_deal_rows_equal_forecast_open_book", len(doc["deals"]["open"]),
                             src["forecast_open_book_deals"], unit="count",
                             basis="open deal rows read from the observations against the forecast's own count"))  # fmt: skip
    ev = doc["evidence"]
    lanes = ev.get("estimator", {}).get("by_model_lane") if _usable(ev) else None
    if lanes and all("status" not in x for x in lanes):
        checks.append(_check("evidence_cohort_equals_estimator_input_count", sum(ev["counts"].values()),
                             sum(x["wins"] + x["losses"] + x["censored"] for x in lanes), unit="count",
                             basis="deal rows traced from the observations against the counts the estimator itself used"))  # fmt: skip
    return checks


def _expected_witnesses(family: str, choice: str, found: list[dict]) -> int:
    """How many things are wrong with one run's witnesses: not exactly one for the freeze state and one for
    today, a request other than this family at this choice, or a strength choice outside the family."""
    wrong = sorted(w["state"] for w in found) != ["freeze", "today"]
    for w in found:
        wrong += w["requested"] != {family: choice}
        for name, choices in w["observed"].items():
            allowed = (
                {choice, "best"} if name == family and not w["reused"] else {"best"}
            )
            wrong += not set(choices) <= allowed
    return int(wrong)


def _sensitivity_checks(doc: dict) -> list[dict]:
    """Document consistency of the sensitivity block: each family's best values against the bridge block's
    figures, to the cent; that every family, lane and item is present; and that each alternate's estimates
    (the fits they report) were made with the stated choice for their family alone. Absent without the runs."""
    sens = doc["sensitivity"]
    if sens.get("status") == "not_run":
        return [
            _skipped(
                "sensitivity_not_run",
                "the sensitivity runs were not requested (--sensitivity)",
            )
        ]
    checks, bridge, grid = [], doc["bridge"], doc["grid"]
    for family, lanes in sens["forecast_cents"].items():
        checks += [
            _check(f"sensitivity_best_equals_bridge_forecast:{family}:{s}", t["best"], bridge[s]["runs"]["D"])
            for s, t in lanes.items()
            if s in bridge and isinstance(t["best"], int)
        ]  # fmt: skip
    listed = bridge["Total"]["assumptions"]
    entries = [*listed["items"], *listed["items_without_dollars"]]
    for entry in listed["items"]:
        found = sens["items"].get(entry["item_id"])
        if not found or "removal_cents" not in found:
            continue
        for measure, field in (
            ("removal", "removal_cents"),
            ("add_back", "add_back_cents"),
        ):
            if isinstance(entry[field], int) and isinstance(found[field]["best"], int):
                checks.append(_check(f"sensitivity_best_equals_bridge_{measure}@{entry['item_id']}",
                                     found[field]["best"], entry[field]))  # fmt: skip
    for f in sens["families"]:
        if f["skipped"] or f["not_run"]:
            continue
        for name, run in f["runs"].items():
            wrong = _expected_witnesses(f["family"], CHOICES[name], run["witnesses"])
            wrong += run["strength_choice"] != CHOICES[name]
            checks.append(_check(f"sensitivity_{f['family']}_{name}_made_with_stated_choice", wrong, 0, unit="count"))  # fmt: skip
    if sens["best_witnesses"] is not None:
        bad = sorted(w["state"] for w in sens["best_witnesses"]) != ["freeze", "today"]
        bad += sum(
            c != ["best"]
            for w in sens["best_witnesses"]
            for c in w["observed"].values()
        )
        checks.append(
            _check("sensitivity_best_made_with_best", int(bad), 0, unit="count")
        )
    lanes = {"Total", *(s for s in grid if s != "Total")}
    checks += [
        _check("sensitivity_every_family_present", len({f["family"] for f in sens["families"]} ^ set(FAMILIES)), 0, unit="count"),
        _check("sensitivity_every_lane_present", sum(len(lanes - set(t)) for t in sens["forecast_cents"].values()), 0, unit="count"),
        _check("sensitivity_every_item_present", len({e["item_id"] for e in entries} - set(sens["items"])), 0, unit="count"),
    ]  # fmt: skip
    return checks


def _scenario_item_checks(doc: dict) -> list[dict]:
    """The same identities as the focus what-if, once for each item's what-if (segments taken together)."""
    grid, checks = doc["grid"], []
    segments = [s for s in grid if s != "Total"]
    for i, sc in doc["scenario_by_item"].items():
        checks += [
            _check(f"scenario_less_base_equals_add_back@{i}",
                   sc["forecast_cents"]["Total"] - sc["reset_forecast_cents"]["Total"], sc["add_back_cents"]),
            *(_check(f"scenario_segments_sum_to_total:{f.removesuffix('_cents')}@{i}",
                     sum(sc[f][s] for s in segments), sc[f]["Total"]) for f in ("forecast_cents", "gap_cents")),
            _check(f"scenario_gap_equals_target_less_forecast@{i}",
                   sum(abs(sc["gap_cents"][s] - (grid[s]["target_cents"] - sc["forecast_cents"][s])) for s in grid), 0),
            _check(f"scenario_base_equals_grid_forecast@{i}",
                   sum(abs(sc["reset_forecast_cents"][s] - grid[s]["forecast_cents"]) for s in grid), 0),
        ]  # fmt: skip
    return checks


def _evidence_item_checks(doc: dict) -> list[dict]:
    """For each traced item: rows against counts, breakdowns against counts, and the estimator against the rows and the modeled value."""
    checks = []
    for i, ev in doc["evidence_by_item"].items():
        if not _usable(ev) or ev["metric"] not in EVIDENCE_METRICS:
            continue
        key, unit = EVIDENCE_METRICS[ev["metric"]]
        counts = ev["counts"]
        shown = counts["won"] + (counts["lost"] if ev["metric"] == "win_rate" else 0)
        checks.append(
            _check(
                f"evidence_counts_equal_deal_rows@{i}",
                shown,
                len(ev["deals"]),
                unit="count",
            )
        )
        for name in ("by_fiscal_quarter_of_creation", "by_source_lane"):
            checks.append(_check(f"evidence_{name}_sum_to_counts@{i}",
                                 sum(abs(sum(r[o] for r in ev[name]) - counts[o]) for o in counts), 0, unit="count"))  # fmt: skip
        lanes = (
            ev["estimator"].get("by_model_lane") if _usable(ev["estimator"]) else None
        )
        if not lanes or any("status" in x for x in lanes) or ev[key] is None:
            continue
        checks.append(_check(f"evidence_lane_weights_reproduce_modeled_value@{i}",
                             sum(x[key] * x["exposure_weight"] for x in lanes), ev[key],
                             WEIGHT_TOLERANCE[unit], unit,
                             "the item's modeled value from the bridge against the lanes' values the estimator holds, weighted by exposure"))  # fmt: skip
        if ev["metric"] == "average_deal":
            checks.append(_check(f"evidence_cohort_equals_estimator_input_count@{i}", counts["won"],
                                 sum(x["n_wins"] for x in lanes), unit="count",
                                 basis="won deals traced from the observations against the wins the estimator itself used"))  # fmt: skip
            if all("won_total_cents" in x for x in lanes):
                checks.append(_check(f"evidence_amounts_equal_estimator_input_total@{i}",
                                     sum(r["amount_cents"] or 0 for r in ev["deals"]), sum(x["won_total_cents"] for x in lanes),
                                     basis="booked amounts of the won deal rows against the amounts the estimator itself pooled"))  # fmt: skip
        else:
            checks.append(_check(f"evidence_cohort_equals_estimator_input_count@{i}", sum(counts.values()),
                                 sum(x["wins"] + x["losses"] + x["censored"] for x in lanes), unit="count",
                                 basis="deal rows traced from the observations against the counts the estimator itself used"))  # fmt: skip
    return checks


def _mql_checks(i: str, ev: dict) -> list[dict]:
    mature = [r for r in ev["rows"] if r["in_offers_per_mql_window"]]
    have = [x for x in ev["estimator"]["by_model_lane"] if "status" not in x]
    mature = [r for r in mature if r["source_lane"] in {x["lane"] for x in have}]
    by_lane = [x for x in ev["by_source_lane"] if _number(x["opportunities"])]
    return [
        _check(f"evidence_rows_equal_estimator_offers@{i}", _sum(mature, "offers"), sum(x["count"] for x in have),
               unit="count", basis="offers summed from the monthly rows against the offers the estimator's own provenance counts"),
        _check(f"evidence_rows_equal_estimator_mqls@{i}", _sum(mature, "mqls"), sum(x["exposure"] for x in have),
               unit="count", basis="MQLs summed from the monthly rows against the exposure the estimator's own provenance holds"),
        _check(f"evidence_lane_weights_reproduce_modeled_value@{i}",
               sum(x["modeled_value"] * x["exposure_weight"] for x in have), ev["evidence_value"],
               WEIGHT_TOLERANCE["rate"], "rate",
               "the item's modeled value from the bridge against the lanes' values the estimator holds, weighted by exposure"),
        _check(f"evidence_by_source_lane_sums_to_raw@{i}",
               sum(abs(_sum(by_lane, k) - ev["raw"][n]) for k, n in (("opportunities", "numerator"), ("mqls", "denominator"))), 0,
               unit="count"),
    ]  # fmt: skip


def _sourcing_checks(i: str, ev: dict) -> list[dict]:
    est, raw = ev["estimator"], ev["raw"]
    return [
        _check(f"evidence_rows_equal_estimator_sourced@{i}", raw["numerator"], est["count"], unit="count",
               basis="opportunities sourced in tenured person-months from the monthly rows against the count the estimator's own provenance holds"),
        _check(f"evidence_rows_equal_estimator_person_months@{i}", raw["denominator"], est["exposure"],
               WEIGHT_TOLERANCE["rate"], "person_months",
               "tenured person-months from the monthly rows against the exposure the estimator's own provenance holds"),
        _check(f"evidence_people_sum_to_raw@{i}",
               abs(_sum(ev["people"], "opportunities_sourced_by_tenured") - raw["numerator"])
               + abs(_sum(ev["people"], "tenured_person_months") - raw["denominator"]), 0, WEIGHT_TOLERANCE["rate"], "person_months"),
        _check(f"evidence_modeled_value_equals_estimator_aggregate@{i}", est["aggregate_rate"], ev["evidence_value"],
               WEIGHT_TOLERANCE["rate"], "rate", "the item's modeled value from the bridge against the aggregate rate the estimator's assumption holds"),
    ]  # fmt: skip


def _heads_checks(i: str, ev: dict) -> list[dict]:
    rows = ev["rows"]
    last = rows[-1]["planned_heads"] if rows else None
    seen = [
        r
        for r in rows
        if r["snapshot_heads"] is not None and _number(r["employed_heads"])
    ]
    seg = _plan_segment(ev["plan_lane"])
    reached = [
        r
        for r in rows
        if _number(r["employed_heads"]) and _usable(r["employed_by_segment"])
    ]
    covered = [r for r in reached if seg is None or seg in r["employed_by_segment"]]
    out = [
        _check(f"evidence_last_planned_head_equals_plan_value@{i}", last if _number(last) else 0, ev["plan_value"], unit="count",
               basis="the month-by-month planned heads read from the plan lines against the bridge's plan value (the last line's)",
               compared=1 if _number(last) else 0, reason="the plan states no heads for the last month"),
        _check(f"evidence_roster_heads_equal_snapshot_heads@{i}",
               sum(abs(r["employed_heads"] - r["snapshot_heads"]) for r in seen), 0, unit="count",
               basis="heads counted from the roster's assignments against the snapshot's heads by team and month",
               compared=len(seen), reason="no month has both roster heads and snapshot heads (the snapshot counts AE teams only, and only closed months)"),
        _check(f"evidence_heads_by_segment_equal_employed@{i}",
               sum(abs(_reached(r["employed_by_segment"], ev["plan_lane"]) - r["employed_heads"]) for r in covered), 0,
               WEIGHT_TOLERANCE["rate"], "count", compared=len(covered),
               reason=f"no month states employed heads by segment for {seg or 'the plan lane'}" + (" (the segment is not in the roster's heads)" if reached else "")),
    ]  # fmt: skip
    return out


def _number(cell) -> bool:
    return isinstance(cell, int | float) and not isinstance(cell, bool)


def _reached(by_segment: dict, plan_lane: str):
    """The heads of the plan lane's segment, or of every segment where the lane names none."""
    seg = _plan_segment(plan_lane)
    return sum(by_segment.values()) if seg is None else by_segment[seg]


def _capacity_checks(i: str, ev: dict) -> list[dict]:
    est, raw = ev["estimator"], ev["raw"]
    checks = [
        _check(f"evidence_constrained_rows_equal_estimator_months@{i}", raw["constrained_months"], est["constrained_months"], unit="count"),
        _check(f"evidence_usable_rows_equal_estimator_months_used@{i}", raw["usable_months"], est["months_used"], unit="count",
               basis="months with a known stock and ramped heads in the rows against the months the estimator's payload used"),
    ]  # fmt: skip
    if raw["value"] is not None:
        checks.append(_check(f"evidence_ceiling_rebuilt_from_rows_equals_estimator@{i}", raw["value"], est["ceiling"],
                             WEIGHT_TOLERANCE["rate"], "open_deals_per_ramped_ae",
                             "the quantile rule applied to the rows' month-end loads against the ceiling the estimator holds"))  # fmt: skip
    if ev["evidence_value"] is not None and est["ceiling"] is not None:
        checks.append(_check(f"evidence_modeled_value_equals_estimator_ceiling@{i}", est["ceiling"], ev["evidence_value"],
                             WEIGHT_TOLERANCE["rate"], "open_deals_per_ramped_ae",
                             "the item's modeled value from the bridge against the ceiling the estimator's assumption holds"))  # fmt: skip
    return checks


def _ramp_checks(i: str, ev: dict) -> list[dict]:
    est, raw = ev["estimator"], ev["raw"]
    people = ev["people"]
    per_person = [
        sum(p["person_months_by_bin"][b] for p in people)
        for b in range(len(raw["person_months_by_bin"]))
    ]
    checks = [
        _check(f"evidence_bin_person_months_equal_estimator@{i}",
               sum(abs(a - b) for a, b in zip(raw["person_months_by_bin"], est["person_months"], strict=True)), 0,
               WEIGHT_TOLERANCE["rate"], "person_months",
               "person-months by tenure bin summed from the person-month observations against the information the fitted ramp holds"),
        _check(f"evidence_tenured_person_months_equal_estimator@{i}", raw["tenured_person_months"], est["tenured_person_months"],
               WEIGHT_TOLERANCE["rate"], "person_months",
               "tenured person-months summed from the person-month observations against those the fitted ramp holds"),
        _check(f"evidence_people_sum_to_person_month_rows@{i}",
               sum(abs(a - b) for a, b in zip(per_person, raw["person_months_by_bin"], strict=True))
               + abs(_sum(people, "tenured_person_months") - raw["tenured_person_months"])
               + abs(_sum(people, "opportunities_sourced") - _sum(ev["rows"], "opportunities_sourced")), 0,
               WEIGHT_TOLERANCE["rate"], "person_months"),
    ]  # fmt: skip
    first = _first_ramped_month(est["weights"] or [])
    if first is not None and ev["evidence_value"] is not None:
        checks.append(_check(f"evidence_modeled_days_reproduce_from_fitted_weights@{i}", (first - 0.5) * MONTH_DAYS, ev["evidence_value"],
                             WEIGHT_TOLERANCE["days"], "days",
                             "the item's modeled days from the bridge against the midpoint of the first month the fitted weights reach 0.5"))  # fmt: skip
    return checks


def _slip_checks(i: str, ev: dict) -> list[dict]:
    est, raw = ev["estimator"], ev["raw"]
    gap = abs(len(raw["km"]["days"]) - len(est["days"])) + sum(
        abs(a - b) for a, b in zip(raw["km"]["days"], est["days"])
    )
    gap += sum(abs(a - b) for a, b in zip(raw["km"]["survival"], est["survival"]))
    checks = [
        _check(f"evidence_hired_rows_equal_estimator_completed@{i}", raw["completed"], est["n_completed"], unit="count",
               basis="completed hires read from the roster against the completed hires the estimator's delay distribution holds"),
        _check(f"evidence_open_rows_equal_estimator_open@{i}", raw["open"], est["n_open"], unit="count",
               basis="open requisitions past their planned start in the rows against those the estimator's delay distribution holds"),
        _check(f"evidence_survival_rebuilt_from_rows_equals_estimator@{i}", gap, 0, WEIGHT_TOLERANCE["rate"], "survival"),
    ]  # fmt: skip
    if ev["evidence_value"] is not None:
        checks.append(_check(f"evidence_km_median_equals_modeled_value@{i}", raw["km_median_days"], ev["evidence_value"],
                             WEIGHT_TOLERANCE["days"], "days",
                             "the median of the curve rebuilt from the rows against the item's modeled value from the bridge"))  # fmt: skip
    else:
        checks.append(_skipped(f"evidence_km_median_equals_modeled_value@{i}",
                               ev["evidence_note"] or "the median is not identified: no modeled value to compare",
                               INDEPENDENT, "the median of the curve rebuilt from the rows against the item's modeled value from the bridge"))  # fmt: skip
    return checks


NONDEAL_CHECKS = {
    "mql_to_opportunity": _mql_checks,
    "provisional_bdr_opps_per_ramped_month": _sourcing_checks,
    "provisional_ae_self_sourced_per_ramped_month": _sourcing_checks,
    "provisional_planned_heads": _heads_checks,
    "provisional_carrying_capacity_per_ae": _capacity_checks,
    "provisional_ramp_days": _ramp_checks,
    "provisional_hire_slip_days": _slip_checks,
}


def _nondeal_checks(doc: dict) -> list[dict]:
    """For each item whose evidence is not deals: the rows against the estimator's own provenance and the modeled value."""
    return [
        c
        for i, ev in doc["evidence_by_item"].items()
        if _usable(ev) and ev["metric"] in NONDEAL_CHECKS
        for c in NONDEAL_CHECKS[ev["metric"]](i, ev)
    ]


def _monthly_checks(doc: dict) -> list[dict]:
    """Each monthly series against the grid figure it spreads: the plan's months, the plan run, the measured months and the forecast."""
    if not _usable(doc["monthly"]):
        return []
    grid, checks = doc["grid"], []
    for s, g in grid.items():
        rows = doc["monthly"][s]
        stated = [m for m in rows if isinstance(m["target_cents"], int)]
        closed = [m for m in rows if m["closed"]]
        total = lambda ms, k: sum(m[k] for m in ms if isinstance(m[k], int))
        checks += [
            _check(f"monthly_target_equals_grid:{s}", total(rows, "target_cents"), g["target_cents"],
                   basis="the plan's target by month, from a second tie-out run, against the bridge's target"),
            _check(f"monthly_plan_implied_equals_grid:{s}", total(stated, "plan_implied_cents"), g["plan_implied_cents"],
                   basis="the plan run's months over the plan's stated months, from a second tie-out run, against the bridge's run B"),
            _check(f"monthly_forecast_equals_grid:{s}", total(stated, "forecast_cents"), g["forecast_cents"],
                   ROUNDING_TOLERANCE_CENTS, basis="a second D run's months over the plan's stated months against the bridge's D"),
            _check(f"monthly_actual_closed_equals_closed_to_date:{s}", total(closed, "actual_closed_cents"), g["closed_to_date_cents"],
                   basis="the second D run's measured months against the bridge's closed bookings"),
            _check(f"monthly_closed_forecast_equals_actual:{s}", total(closed, "forecast_cents"), total(closed, "actual_closed_cents")),
        ]  # fmt: skip
    return checks


def _composition_checks(doc: dict) -> list[dict]:
    comp = doc["forecast_composition"]
    if not _usable(comp):
        return []
    return [
        _check(f"forecast_composition_sums_to_forecast:{s}",
               c["closed_to_date_cents"] + c["from_open_deals_cents"] + c["from_future_pipeline_cents"] + c["part_month_actual_cents"],
               doc["grid"][s]["forecast_cents"],
               basis="the second D run's open and new bookings, allocated by lane and month as the bridge books them, with the closed months against the bridge's D")
        for s, c in comp.items()
    ]  # fmt: skip


def _row_sum(rows: list[dict], key: str) -> int:
    return sum(r[key] for r in rows)


def _open_expectation_checks(doc: dict) -> list[dict]:
    """The open deal rows' expectations against the composition's lane-level split and each split against its parent, and each chance a probability.
    All are document consistency: the rows and the lane totals both come from the run's own bookings terms."""
    comp, deals = doc["forecast_composition"], doc["deals"]
    if not (_usable(comp) and _usable(deals)):
        return []
    checks = []
    for s, c in comp.items():
        live = _rows_of(deals["open"], s)
        slack = len(live)  # each deal's expectation rounds to a cent on its own
        checks += [
            _check(f"open_deal_expectation_rows_equal_currently_open:{s}",
                   _row_sum(live, "expected_cents_current_spell_fiscal_year"), c["from_open_deals_current_spell_cents"], slack),
            _check(f"open_deal_expectation_rows_after_reopen_equal_composition:{s}",
                   _row_sum(live, "expected_cents_after_reopen_fiscal_year"), c["from_open_deals_after_reopen_cents"], slack),
            _check(f"open_deal_expectation_rows_equal_from_open_deals:{s}",
                   _row_sum(live, "expected_cents_fiscal_year"), c["from_open_deals_cents"], slack),
            _check(f"open_deals_split_sums_to_from_open_deals:{s}",
                   c["from_open_deals_current_spell_cents"] + c["from_open_deals_after_reopen_cents"],
                   c["from_open_deals_cents"]),
            _check(f"future_pipeline_split_sums_to_from_future_pipeline:{s}",
                   c["from_future_pipeline_not_yet_created_cents"] + c["from_lost_deals_reopening_cents"],
                   c["from_future_pipeline_cents"]),
        ]  # fmt: skip
    keys = (
        "win_probability_fiscal_year",
        "win_probability_current_spell_fiscal_year",
        "win_probability_after_reopen_fiscal_year",
    )
    excess = max(
        (max(0.0, -r[k], r[k] - 1) for r in deals["open"] for k in keys), default=0.0
    )
    return [
        *checks,
        _check("open_deal_win_probabilities_within_zero_and_one", excess, 0, RATE_TOLERANCE, unit="probability"),
    ]  # fmt: skip


def _deal_checks(doc: dict) -> list[dict]:
    """The deal rows against the grid: wins to date against closed bookings, open rows against the open book."""
    deals = doc["deals"]
    if not _usable(deals):
        return []
    as_of, checks = date.fromisoformat(doc["meta"]["as_of"]), []
    for s, g in doc["grid"].items():
        won, live = _rows_of(deals["closed_won"], s), _rows_of(deals["open"], s)
        known = [r["amount_cents"] for r in live if r["amount_cents"] is not None]
        checks += [
            _check(f"closed_won_equals_closed_to_date:{s}", _won_closed_by(won, as_of, True), g["closed_to_date_cents"],
                   basis="booked amounts of the won deal rows against the bridge's closed bookings from the snapshot"),
            _check(f"open_deal_rows_equal_grid_count:{s}", len(live), g["open_deal_count"], unit="count"),
            _check(f"open_deal_rows_equal_grid_known_amount:{s}", sum(known), g["open_amount_known_cents"]),
            _check(f"open_deal_rows_equal_grid_missing_amount:{s}", len(live) - len(known), g["open_deals_missing_amount"], unit="count"),
        ]  # fmt: skip
    return checks


def _sealed(cell: dict) -> bool:
    """A cell whose every lane is one the run does not forecast (out of scope): it holds an actual and no forecast."""
    scope = cell.get("forecast_scope")
    return bool(scope) and scope.get("covered_lanes") == 0


def _plan_sealed(cell: dict) -> bool:
    """A cell whose every lane is one the plan does not plan: no plan figure, and a scope that says why."""
    return cell.get("plan_scope") is not None and cell["plan"] is None


NOT_SUMMED = "the parent's plan is a stated or derived target, and the rows beneath carry plans implied by the plan's inputs, so they are not expected to sum"


def _not_summed(parents: int) -> str:
    return f"{parents} parent row{'s' if parents != 1 else ''}: {NOT_SUMMED}"


def _children_sum_checks(
    funnel_rows: list[dict], prefix: str, scope_prefix: str
) -> list[dict]:
    """For each additive stage and field: every parent's figure against the sum of its children's, in one row order.
    An out-of-scope child adds its actual to a parent's forecast (and nothing to its plan), and each scope a parent
    carries must be the union of its children's."""
    rows = {r["id"]: r for r in funnel_rows}
    children = {}
    for r in funnel_rows:
        children.setdefault(r["parent"], []).append(r)
    checks = []
    for stage in funnel_data.MEASURED:
        unit = "cents" if stage == "bookings" else "count"
        for field in ("actual", "forecast", "plan"):
            gaps, mixed = [], 0
            for parent, kids in ((p, k) for p, k in children.items() if p):
                cells = [
                    rows[parent]["cells"][stage],
                    *(k["cells"][stage] for k in kids),
                ]
                values = [c[field] for c in cells]
                if (
                    field == "plan"
                ):  # lines of different bases (stated, implied) do not add
                    live = [c for c in cells[1:] if not _plan_sealed(c)]
                    if values[0] is None or any(c["plan"] is None for c in live):
                        continue
                    if len({c["plan_basis"] for c in [cells[0], *live]}) > 1:
                        mixed += 1
                        continue
                    gaps.append(abs(sum(c["plan"] for c in live) - values[0]))
                    continue
                if all(c["not_applicable"] for c in cells):
                    continue
                parts, gone = [], False
                for c in cells[1:]:
                    if c[field] is not None:
                        parts.append(c[field])
                    elif field == "forecast" and _sealed(c) and c["actual"] is not None:
                        parts.append(
                            c["actual"]
                        )  # nothing is forecast for it: what has happened stays in
                    elif not c["not_applicable"]:
                        gone = True
                if (
                    values[0] is None
                ):  # a parent is null only because a child that should contribute is (or none is covered)
                    covered = field == "forecast" and _sealed(cells[0]) and all(_sealed(c) or c["not_applicable"] for c in cells[1:])  # fmt: skip
                    gaps.append(0 if gone or covered else 1)
                elif (
                    gone
                ):  # a figure over a child with none is built from part of its parts
                    gaps.append(1)
                else:
                    gaps.append(abs(sum(parts) - values[0]))
            checks.append(_check(f"{prefix}:{stage}:{field}", max(gaps, default=0), 0,
                                 0 if unit == "cents" else RATE_TOLERANCE, unit=unit, compared=len(gaps),
                                 reason=_not_summed(mixed) if mixed else "no parent had every child's figure"))  # fmt: skip
            if (
                mixed and gaps
            ):  # some parents were compared; say that the others were not, never leave them out
                checks.append(
                    _skipped(
                        f"{scope_prefix}_plan_not_compared:{stage}", _not_summed(mixed)
                    )
                )
    return checks + _scope_checks(funnel_rows, rows, children, scope_prefix)


def _scope_checks(
    funnel_rows: list[dict], rows: dict, children: dict, scope_prefix: str
) -> list[dict]:
    """A parent's forecast scope is the union of its children's (excluded lanes and their actual), its plan scope too
    where its plan and its children's are all the plan run's; a cell with no covered lane has no forecast in any month."""
    wrong = {"forecast": [], "plan": []}
    for parent, kids in ((p, k) for p, k in children.items() if p):
        for stage in funnel_data.MEASURED:
            top, mine = rows[parent]["cells"][stage], [k["cells"][stage] for k in kids]
            have = [c["forecast_scope"] for c in mine if c["forecast_scope"]]
            names = sorted(n for sc in have for n in sc["excluded"])
            actuals = [sc["excluded_actual"] for sc in have]
            got = top["forecast_scope"]
            if not have:
                wrong["forecast"].append(int(got is not None))
            else:
                wrong["forecast"].append(int(got is None or sorted(got["excluded"]) != names or None in actuals or got["excluded_actual"] != sum(actuals)))  # fmt: skip
            if all(c["plan_basis"] in ("implied", "absent") for c in [top, *mine]):
                names = sorted(
                    n
                    for c in mine
                    if c["plan_scope"]
                    for n in c["plan_scope"]["excluded"]
                )
                got = top["plan_scope"]
                wrong["plan"].append(
                    int(sorted(got["excluded"]) != names if got else bool(names))
                )
    for r in funnel_rows:
        for stage in funnel_data.MEASURED:
            c = r["cells"][stage]
            if _sealed(c):  # out of scope means no figure, in any month
                wrong["forecast"].append(int(c["forecast"] is not None or any(e["forecast"] is not None for e in c["monthly"])))  # fmt: skip
    return [
        _check(f"{scope_prefix}_{kind}_scope_matches_children", sum(found), 0, unit="count", compared=len(found),
               reason="no row carried or needed a scope")
        for kind, found in wrong.items()
    ]  # fmt: skip


def _path(rows: dict, row: dict) -> dict:
    """The row's own level and its ancestors' as {level: label} (segment, source_group, source)."""
    path = {}
    while row is not None:
        path[row["level"]] = row["label"]
        row = rows.get(row["parent"])
    return path


def _leaf_checks(funnel_rows: list[dict]) -> list[dict]:
    """The source group order's leaves against the segment order's: the same cell, in every stage."""
    rows = {r["id"]: r for r in funnel_rows}
    leaf = lambda order: {
        (p.get("segment"), p.get("source_group"), p.get("source")): r
        for r in funnel_rows
        if r["hierarchy"] == order and r["level"] == "source"
        for p in [_path(rows, r)]
    }
    segment_leaves, group_leaves = leaf("segment"), leaf("source_group")
    differ = sum(
        group_leaves[k]["cells"] != segment_leaves[k]["cells"]
        if k in segment_leaves
        else 1
        for k in group_leaves
    ) + len(segment_leaves.keys() - group_leaves.keys())
    return [_check("funnel_source_group_leaves_equal_segment_leaves", differ, 0, unit="count",
                   compared=len(group_leaves) + len(segment_leaves.keys() - group_leaves.keys()),
                   reason="the funnel has no source rows")]  # fmt: skip


FACT_STAGES = (
    ("opportunities_created", 5),
    ("won_deals", 6),
    ("bookings", 7),
)  # a stage and its column of an actual fact


def _lane_of(row: dict) -> tuple[str, str]:
    """A deal row's segment and source, from its lane name."""
    parts = dict(p.split("=", 1) for p in row["source_lane"].split(";"))
    return parts["segment"], parts["source"]


def _tally(rows, key, count=lambda r: 1) -> dict:
    out = defaultdict(int)
    for r in rows:
        out[key(r)] += count(r)
    return out


def _gap(left: dict, right: dict) -> int:
    """The summed absolute difference of two tallies over the keys of either."""
    return sum(
        abs(left.get(k, 0) - right.get(k, 0)) for k in left.keys() | right.keys()
    )


def _lane_sum_checks(table, prefix, rows, leaves, months, residual) -> list[dict]:
    """A facts table summed over everything but segment, source and month against each lane's monthly and to-date actual
    (admissions plus the unattributed residual) and against the total, for the three additive stages."""
    month_at = table["columns"].index("month")
    by_month = defaultdict(lambda: defaultdict(int))
    for stage, offset in (
        ("opportunities_created", 1),
        ("won_deals", 2),
        ("bookings", 3),
    ):
        for r in table["rows"]:
            by_month[stage][r[0], r[1], r[month_at]] += r[month_at + offset]
    checks = []
    for stage, _ in FACT_STAGES:
        extra = residual if stage == "opportunities_created" else {}
        unit = "cents" if stage == "bookings" else "count"
        month_gaps, todate_gaps = [], []
        for (segment, source), leaf in leaves.items():
            cell = leaf["cells"][stage]
            mine = [
                by_month[stage][segment, source, m] + extra.get((segment, source, m), 0)
                for m in months
            ]
            for entry in cell.get("monthly", []):
                if entry["month"] in months and entry["actual"] is not None:
                    month_gaps.append(
                        abs(mine[months.index(entry["month"])] - entry["actual"])
                    )
            if cell["actual"] is not None:
                todate_gaps.append(abs(sum(mine) - cell["actual"]))
        lane_total = sum(
            v for (seg, src, _), v in by_month[stage].items() if (seg, src) in leaves
        ) + sum(extra.values())
        everything = sum(by_month[stage].values()) + sum(extra.values())
        total = rows["total"]["cells"][stage]["actual"]
        shown = (
            lane_total if stage == "opportunities_created" else everything
        )  # admissions of a deal with no lane are in no snapshot lane
        checks += [
            _check(
                f"{prefix}_equal_leaf_monthly_actuals:{stage}",
                max(month_gaps, default=0),
                0,
                unit=unit,
                compared=len(month_gaps),
                reason="no lane had a monthly actual",
            ),
            _check(
                f"{prefix}_equal_leaf_actual_to_date:{stage}",
                max(todate_gaps, default=0),
                0,
                unit=unit,
                compared=len(todate_gaps),
                reason="no lane had an actual",
            ),
            _check(
                f"{prefix}_equal_total_actual:{stage}",
                0 if total is None else shown - total,
                0,
                unit=unit,
                compared=0 if total is None else 1,
                reason="the total has no actual",
            ),
        ]
    return checks


def _lost_deal_checks(facts: dict) -> list[dict]:
    """Lost deals have no figure in the grid to add up to, so they are reconciled inside the facts: each of the sourcing
    rep and campaign tables against the actual table by lane and month, and the actual table's total against the count
    of lost deals the attribution states."""
    lost = lambda t: facts[t]["columns"].index("lost_deals")
    by_lane = lambda t: _tally(
        facts[t]["rows"],
        lambda r: (r[0], r[1], r[facts[t]["columns"].index("month")]),
        lambda r: r[lost(t)],
    )
    mine = by_lane("actual")
    checks = [
        _check(
            f"{prefix}_equal_actual_monthly:lost_deals",
            _gap(by_lane(table), mine),
            0,
            unit="count",
            compared=len(by_lane(table).keys() | mine.keys()),
            reason="no lost deal in either table",
        )
        for table, prefix in (
            ("by_sourcing_rep", "funnel_facts_sourcing_rep"),
            ("by_campaign", "funnel_facts_campaign"),
        )
    ]
    return checks + [
        _check(
            "funnel_facts_lost_deals_equal_attribution",
            sum(mine.values()),
            facts["attribution"]["lost_deals"]["facts"],
            unit="count",
        )
    ]


def _facts_checks(doc: dict) -> list[dict]:
    """The facts behind a region or owner split against the figures the document already states: every lane's monthly and
    to-date actuals, the total, the open balance against the grid (and the deals with no known lane against the
    document), the records and the Deals rows against the facts, and every owner id against the owner table."""
    funnel = doc["funnel"]
    if not _usable(funnel) or "facts" not in funnel:
        return []
    facts, rows = funnel["facts"], {r["id"]: r for r in funnel["rows"]}
    months = facts["months"]
    leaves = {
        (p["segment"], p["source"]): r
        for r in funnel["rows"]
        if r["hierarchy"] == "segment-source" and r["level"] == "source"
        for p in [_path(rows, r)]
    }
    residual = defaultdict(int)
    for segment, source, month, n in facts["unattributed"]["rows"]:
        residual[segment, source, month] += n
    checks = []
    for table, prefix in (
        ("actual", "funnel_facts"),
        ("by_sourcing_rep", "funnel_facts_sourcing_rep"),
        ("by_campaign", "funnel_facts_campaign"),
    ):
        checks += _lane_sum_checks(facts[table], prefix, rows, leaves, months, residual)
    checks += _lost_deal_checks(facts)
    known = lambda r: (r[0], r[1]) in leaves
    grid, segments = doc["grid"], [s for s in doc["grid"] if s != "Total"]
    open_rows = facts["open"]["rows"]
    for label, col, field in (
        ("deals", 4, "open_deal_count"),
        ("amount", 5, "open_amount_known_cents"),
        ("missing_amount", 6, "open_deals_missing_amount"),
    ):
        gaps = [
            abs(
                sum(r[col] for r in open_rows if known(r) and r[0] == s)
                - grid[s][field]
            )
            for s in segments
        ]
        gaps.append(
            abs(sum(r[col] for r in open_rows if known(r)) - grid["Total"][field])
        )
        checks.append(
            _check(
                f"funnel_facts_open_equals_grid:{label}",
                max(gaps),
                0,
                unit="cents" if label == "amount" else "count",
            )
        )
    checks.append(
        _check(
            "funnel_facts_open_without_known_lane_equals_document",
            sum(r[4] for r in open_rows if not known(r)),
            doc.get("open_deals_without_known_lane") or 0,
            unit="count",
        )
    )
    records = [
        r
        for r in funnel["records"]["opportunities"]
        if (r.get("counted") or "")[:7] in months
    ]
    mine = _tally(
        records,
        lambda r: (
            r["segment"],
            r["source"],
            r["region"],
            r["owner"],
            r["counted"][:7],
        ),
    )
    theirs = {
        (r[0], r[1], r[2], r[3], r[4]): r[5] for r in facts["actual"]["rows"] if r[5]
    }
    checks.append(
        _check(
            "funnel_facts_opportunity_records_agree",
            _gap(mine, theirs),
            0,
            unit="count",
            compared=len(mine | theirs),
            reason="no opportunity record or fact",
        )
    )
    deals = doc["deals"]
    if _usable(deals):
        won = [r for r in deals["closed_won"] if r["closed"][:7] in months]
        rows_won = _tally(
            won, lambda r: (*_lane_of(r), r.get("region"), r.get("owner"))
        )
        facts_won = _tally(
            [r for r in facts["actual"]["rows"] if known(r) and r[6]],
            lambda r: (r[0], r[1], r[2], r[3]),
            lambda r: r[6],
        )
        cents_won = _tally(
            won,
            lambda r: (*_lane_of(r), r.get("region"), r.get("owner")),
            lambda r: r["amount_cents"] or 0,
        )
        facts_cents = _tally(
            [r for r in facts["actual"]["rows"] if known(r) and r[7]],
            lambda r: (r[0], r[1], r[2], r[3]),
            lambda r: r[7],
        )
        checks.append(
            _check(
                "funnel_facts_won_deal_rows_agree",
                _gap(rows_won, facts_won) + _gap(cents_won, facts_cents),
                0,
                unit="count",
                compared=len(rows_won | facts_won),
                reason="no won deal row or fact",
            )
        )
        live = deals["open"]
        rows_open = _tally(
            live, lambda r: (*_lane_of(r), r.get("region"), r.get("owner"))
        )
        facts_open = _tally(
            [r for r in open_rows if known(r)],
            lambda r: (r[0], r[1], r[2], r[3]),
            lambda r: r[4],
        )
        checks.append(
            _check(
                "funnel_facts_open_deal_rows_agree",
                _gap(rows_open, facts_open),
                0,
                unit="count",
                compared=len(rows_open | facts_open),
                reason="no open deal row or fact",
            )
        )
        named = {r.get("owner") for r in deals["closed_won"] + live}
        for name, key in (("sourcing_rep", "sourcing_rep"), ("campaign", "campaign")):
            table = facts[
                "by_sourcing_rep" if name == "sourcing_rep" else "by_campaign"
            ]
            at = table["columns"].index(key)
            want = _tally(
                [r for r in table["rows"] if known(r) and r[at + 3]],
                lambda r, at=at: (r[0], r[1], r[at]),
                lambda r, at=at: r[at + 3],
            )
            got = _tally(won, lambda r, key=key: (*_lane_of(r), r.get(key)))
            checks.append(
                _check(
                    f"funnel_facts_{name}_won_deal_rows_agree",
                    _gap(got, want),
                    0,
                    unit="count",
                    compared=len(got | want),
                    reason="no won deal row or fact",
                )
            )
        named_reps = {r.get("sourcing_rep") for r in deals["closed_won"] + live}
        named_campaigns = {r.get("campaign") for r in deals["closed_won"] + live}
    else:
        named, named_reps, named_campaigns = set(), set(), set()
    opp_records = funnel["records"]["opportunities"]
    for name, key, table in (
        ("sourcing_rep", "sourcing_rep", "by_sourcing_rep"),
        ("campaign", "campaign", "by_campaign"),
    ):
        at = facts[table]["columns"].index(key)
        mine = _tally(
            records,
            lambda r, key=key: (r["segment"], r["source"], r[key], r["counted"][:7]),
        )
        theirs = {
            (r[0], r[1], r[at], r[at + 1]): r[at + 2]
            for r in facts[table]["rows"]
            if r[at + 2]
        }
        checks.append(
            _check(
                f"funnel_facts_{name}_opportunity_records_agree",
                _gap(mine, theirs),
                0,
                unit="count",
                compared=len(mine | theirs),
                reason="no opportunity record or fact",
            )
        )
    named |= (
        {r[3] for r in facts["actual"]["rows"]}
        | {r[3] for r in open_rows}
        | {r["owner"] for r in opp_records}
    )
    reps = (
        named_reps
        | {r[2] for r in facts["by_sourcing_rep"]["rows"]}
        | {r["sourcing_rep"] for r in opp_records}
    )
    campaigns = (
        named_campaigns
        | {r[2] for r in facts["by_campaign"]["rows"]}
        | {r["campaign"] for r in opp_records}
    )
    checks += [
        _check(
            "funnel_facts_owner_ids_are_in_the_people_table",
            len(named - set(funnel["people"])),
            0,
            unit="count",
            compared=len(named),
            reason="no owner id",
        ),
        _check(
            "funnel_facts_sourcing_rep_ids_are_in_the_people_table",
            len(reps - set(funnel["people"])),
            0,
            unit="count",
            compared=len(reps),
            reason="no sourcing rep id",
        ),
        _check(
            "funnel_facts_campaign_ids_are_in_the_campaigns_table",
            len(campaigns - set(funnel["campaigns"])),
            0,
            unit="count",
            compared=len(campaigns),
            reason="no campaign id",
        ),
    ]
    return checks


SEGMENT_ORDER, OTHER_ORDERS = "segment", tuple(h for h in funnel_data.ORDERS if h not in ("segment", "source_group"))  # fmt: skip


def _order_shape_check(funnel_rows: list[dict]) -> dict:
    """Exactly the five orders the page asks for, each with one total row and every segment-by-source leaf of the segment
    order: an order that is missing, extra, short or doubled fails rather than passing for want of rows."""
    rows = {r["id"]: r for r in funnel_rows}
    parents = {r["parent"] for r in funnel_rows}
    wrong = len({r["hierarchy"] for r in funnel_rows} ^ set(funnel_data.ORDERS))
    leaves = lambda order: {
        (p.get("segment"), p.get("source"))
        for r in funnel_rows
        if r["hierarchy"] == order and r["id"] not in parents
        for p in [_path(rows, r)]
    }
    want = leaves(SEGMENT_ORDER)
    for order in funnel_data.ORDERS:
        wrong += abs(
            sum(r["level"] == "total" and r["hierarchy"] == order for r in funnel_rows)
            - 1
        )
        wrong += len(want ^ leaves(order)) + int(not want)
    return _check("funnel_row_orders_are_complete", wrong, 0, unit="count", compared=len(funnel_data.ORDERS),
                  reason="the funnel has no rows")  # fmt: skip


def _row_order_checks(funnel_rows: list[dict]) -> list[dict]:
    """The source first orders against the segment order: every leaf (a segment's source, the row with no children)
    is the same cell, and every order's total row is the segment order's total."""
    rows = {r["id"]: r for r in funnel_rows}
    parents = {r["parent"] for r in funnel_rows}
    leaf = lambda order: {
        (p.get("segment"), p.get("source")): r
        for r in funnel_rows
        if r["hierarchy"] == order and r["id"] not in parents
        for p in [_path(rows, r)]
    }
    mine = leaf(SEGMENT_ORDER)
    differ = compared = 0
    for order in OTHER_ORDERS:
        theirs = leaf(order)
        compared += len(theirs | mine) if theirs else 0
        differ += sum(theirs[k]["cells"] != mine[k]["cells"] if k in mine else 1 for k in theirs) + (len(mine.keys() - theirs.keys()) if theirs else 0)  # fmt: skip
    totals = {r["hierarchy"]: r["cells"] for r in funnel_rows if r["level"] == "total"}
    bad = sum(totals[h] != totals[SEGMENT_ORDER] for h in totals if h != SEGMENT_ORDER)
    return [
        _check("funnel_row_orders_leaves_equal_segment_leaves", differ, 0, unit="count", compared=compared,
               reason="no source first order has rows"),
        _check("funnel_row_orders_totals_equal_segment_total", bad, 0, unit="count", compared=len(totals) - 1,
               reason="the funnel has one row order"),
        _order_shape_check(funnel_rows),
    ]  # fmt: skip


def _belongs(path: dict, record: dict) -> bool:
    """Whether an opportunity record is one of the row whose segment, source group and source `path` names."""
    return all(record[field] == path[level] for level, field in (("segment", "segment"), ("source_group", "source_group"), ("source", "source")) if level in path)  # fmt: skip


def _record_checks(funnel: dict) -> list[dict]:
    """Opportunities created at every row against the count of opportunity records that belong to the row, over the
    year to date and month by month (records grouped by the month they were counted in, which is not their CRM
    created date, against the monthly actual)."""
    records = funnel["records"]["opportunities"]
    rows = {r["id"]: r for r in funnel["rows"]}
    as_of = date.fromisoformat(funnel["window"]["as_of"])
    gaps, monthly = [], []
    for r in funnel["rows"]:
        cell = r["cells"]["opportunities_created"]
        if cell["actual"] is None:
            continue
        mine = [rec for rec in records if _belongs(_path(rows, r), rec)]
        gaps.append(abs(len(mine) - cell["actual"]))
        for e in cell["monthly"]:
            if month_closed_by(e["month"], as_of) and e["actual"] is not None:
                counted = sum(
                    (rec.get("counted") or "")[:7] == e["month"] for rec in mine
                )
                monthly.append(abs(counted - e["actual"]))
    return [
        _check("funnel_opportunity_records_equal_opportunities_created", max(gaps, default=0), 0, unit="count",
               compared=len(gaps), reason="no row had an opportunities_created actual"),
        _check("funnel_opportunity_records_by_counted_month_equal_monthly_actual", max(monthly, default=0), 0,
               unit="count", compared=len(monthly), reason="no row had a monthly opportunities_created actual"),
    ]  # fmt: skip


def _monthly_funnel_checks(funnel: dict) -> list[dict]:
    """Each monthly series against its cell (closed months against the actual and the plan to date, closed actuals plus
    months ahead against the forecast, every month's plan against the year's) and each parent's months against its
    children's. Cents compare exactly except a plan, which is rounded to the cent per month and per cell."""
    as_of = date.fromisoformat(funnel["window"]["as_of"])
    rows = funnel["rows"]
    by_id = {r["id"]: r for r in rows}
    children = {}
    for r in rows:
        children.setdefault(r["parent"], []).append(r)
    checks = []
    for stage in funnel_data.MEASURED:
        unit = "cents" if stage == "bookings" else "count"
        exact = 0 if unit == "cents" else RATE_TOLERANCE
        rounded = ROUNDING_TOLERANCE_CENTS if unit == "cents" else RATE_TOLERANCE
        closed = lambda e: month_closed_by(e["month"], as_of)
        gaps = {"actual": [], "forecast": [], "plan": [], "plan_to_date": []}
        for r in rows:
            c = r["cells"][stage]
            entries = c["monthly"] or []
            done = [e for e in entries if closed(e)]
            if c["actual"] is not None:
                have = [e["actual"] for e in done]
                gaps["actual"].append(
                    max(abs(c["actual"]), 1)
                    if None in have
                    else abs(sum(have) - c["actual"])
                )
                coming = [e["forecast"] for e in entries if not closed(e)]
                if (
                    c["forecast"] is not None
                ):  # a year's forecast needs every month behind it
                    gaps["forecast"].append(max(abs(c["forecast"]), 1) if None in have or None in coming else abs(sum(have) + sum(coming) - c["forecast"]))  # fmt: skip
                elif (
                    entries and None not in have and None not in coming
                ):  # months all there, but no year
                    gaps["forecast"].append(1)
                else:
                    gaps["forecast"].append(0)
            if (
                c["plan"] is not None
                and entries
                and all(e["plan"] is not None for e in entries)
            ):
                gaps["plan"].append(abs(sum(e["plan"] for e in entries) - c["plan"]))
            if (
                c["plan_to_date"] is not None
                and done
                and all(e["plan"] is not None for e in done)
            ):
                gaps["plan_to_date"].append(
                    abs(sum(e["plan"] for e in done) - c["plan_to_date"])
                )
        for field, name in (("actual", "actual_sums_to_actual"), ("forecast", "closed_plus_ahead_sums_to_forecast"),
                            ("plan", "plan_sums_to_plan"), ("plan_to_date", "plan_closed_months_sum_to_plan_to_date")):  # fmt: skip
            found = gaps[field]
            checks.append(_check(f"funnel_monthly_{name}:{stage}", max(found, default=0), 0, rounded if "plan" in field else exact,
                                 unit=unit, compared=len(found), reason="no cell had a series to compare"))  # fmt: skip
        mixed = 0
        for field in ("actual", "forecast", "plan"):
            found = []
            for parent, kids in ((p, k) for p, k in children.items() if p):
                top = by_id[parent]["cells"][stage]
                mine = [k["cells"][stage] for k in kids]
                if not top["monthly"] or any(not k["monthly"] for k in mine):
                    continue
                if field == "plan" and len({c["plan_basis"] for c in [top, *mine]}) > 1:
                    mixed += 1
                    continue
                for i, e in enumerate(top["monthly"]):
                    if (field == "actual") != closed(e) and field != "plan":
                        continue  # actuals sit in closed months, forecasts in months ahead
                    values = [k["monthly"][i][field] for k in mine]
                    if field == "plan":
                        live = [
                            v
                            for v, k in zip(values, mine, strict=True)
                            if not _plan_sealed(k)
                        ]
                        values = live
                        if e[field] is None or None in values:
                            continue
                    else:
                        if all(c["not_applicable"] for c in [top, *mine]):
                            continue
                        gone = any(v is None and not k["not_applicable"] and not (field == "forecast" and _sealed(k)) for v, k in zip(values, mine, strict=True))  # fmt: skip
                        if (
                            e[field] is None
                        ):  # null only because a contributing child's month is
                            sealed = field == "forecast" and _sealed(top) and all(_sealed(k) or k["not_applicable"] for k in mine)  # fmt: skip
                            found.append(0 if gone or sealed else 1)
                            continue
                        if gone:
                            found.append(1)
                            continue
                    found.append(abs(sum(v or 0 for v in values) - e[field]))
            checks.append(_check(f"funnel_monthly_children_sum_to_parent:{stage}:{field}", max(found, default=0), 0,
                                 rounded if field == "plan" else exact, unit=unit, compared=len(found), reason="no parent had every child's month"))  # fmt: skip
        if mixed:
            checks.append(
                _skipped(
                    f"funnel_monthly_plan_not_compared:{stage}", _not_summed(mixed)
                )
            )
    return checks


def _row_dims(rows: dict, row: dict) -> dict:
    """The row's segment, source group and source, from its path, with the group dropped once a source is on it."""
    path = _path(rows, row)
    return {k: v for k, v in path.items() if k in ("segment", "source_group", "source") and not (k == "source_group" and "source" in path)}  # fmt: skip


def _lane_in(lane: dict, dims: dict) -> bool:
    return all(lane[k] == v for k, v in dims.items())


def _cell_counts(cell: dict, views: dict) -> tuple | None:
    """(deals, won, lost, unresolved) behind a win rate cell: its aggregate's, or its evidence view's where the plan states it."""
    a = cell.get("aggregate")
    if a:
        return a["deals"], a["won"], a["lost"], a["unresolved"]
    counts = (views.get(cell.get("evidence_id")) or {}).get("counts")
    return (
        None
        if not counts
        else (sum(counts.values()), counts["won"], counts["lost"], counts["censored"])
    )


def _lane_checks(doc: dict) -> list[dict]:
    """Win rate and sales cycle at every row against the per-lane figures the funnel exports: counts add up, each value is
    the deal-weighted average of its lanes, the floors hold, every order agrees and the lanes are the plan items' lanes."""
    funnel, views = doc["funnel"], doc.get("evidence_by_item") or {}
    lanes = funnel.get("lanes")
    if lanes is None:
        return []
    floors, rows = funnel["evidence_floors"], {r["id"]: r for r in funnel["rows"]}
    stages = [("win_rate", "win"), ("sales_cycle_median", "cycle")]
    out = [_check("funnel_lane_deals_equal_outcomes", sum(x["deals"] != x["won"] + x["lost"] + x["unresolved"] for x in lanes), 0,
                  unit="count", compared=len(lanes), reason="the funnel has no lanes")]  # fmt: skip
    for stage, key in stages:
        bad = compared = 0
        for r in funnel["rows"]:
            c = r["cells"][stage]
            if c["modeled"] is None or (
                "aggregate" not in c and c.get("evidence_id") not in views
            ):
                continue  # a stated value is compared where the document carries the view it came from
            have = [
                x
                for x in lanes
                if _lane_in(x, _row_dims(rows, r)) and x[key] is not None
            ]
            deals = sum(x["deals"] for x in have)
            compared += 1
            bad += (
                not deals
                or abs(c["modeled"] - sum(x[key] * x["deals"] for x in have) / deals)
                > RATE_TOLERANCE
            )
        out.append(_check(f"funnel_lane_value_is_deal_weighted_average:{stage}", bad, 0, unit="count", compared=compared,
                          reason="no row states a value"))  # fmt: skip
    kids = defaultdict(list)
    for r in funnel["rows"]:
        kids[r["parent"]].append(r)
    bad = compared = 0
    for r in funnel["rows"]:
        mine = _cell_counts(r["cells"]["win_rate"], views)
        under = [_cell_counts(k["cells"]["win_rate"], views) for k in kids[r["id"]]]
        if mine is None or not under or None in under:
            continue
        compared += 1
        bad += mine != tuple(map(sum, zip(*under)))
    out.append(_check("funnel_lane_counts_sum_to_parent", bad, 0, unit="count", compared=compared, reason="no row has counts beneath it"))  # fmt: skip
    by_grain = defaultdict(list)
    for r in funnel["rows"]:
        by_grain[frozenset(_row_dims(rows, r).items())].append(r)
    bad = compared = 0
    for same in by_grain.values():
        if len(same) > 1:
            compared += 1
            bad += any(
                x["cells"][st] != same[0]["cells"][st] for x in same for st, _ in stages
            )
    out.append(_check("funnel_lane_cells_agree_across_orders", bad, 0, unit="count", compared=compared, reason="the funnel has one row order"))  # fmt: skip
    bad = compared = 0
    for r in funnel["rows"]:
        for stage, _ in stages:
            c = r["cells"][stage]
            a = c.get("aggregate")
            if a is None:
                continue
            compared += 1
            short = a["deals"] < floors["deals"] or (
                stage == "sales_cycle_median"
                and a["won"] < floors["won_deals_for_cycle"]
            )
            bad += (c["modeled"] is None) != (short or not a["lanes"]) or (c["modeled"] is None and not c["modeled_note"]) or (c["modeled"] is not None and c["modeled_note"] is not None)  # fmt: skip
    out.append(_check("funnel_lane_floors_hold", bad, 0, unit="count", compared=compared, reason="no row is aggregated"))  # fmt: skip
    label = lambda x: " / ".join(parse_lane_key(x["lane"]).values())
    for stage, key in stages:
        bad = compared = 0
        for r in funnel["rows"]:
            c = r["cells"][stage]
            a = c.get("aggregate")
            if a is None:
                continue
            compared += 1
            mine = [x for x in lanes if _lane_in(x, _row_dims(rows, r))]
            have = [x for x in mine if x[key] is not None]
            gone = [x for x in mine if x[key] is None]
            sums = tuple(
                sum(x[k] for x in have) for k in ("deals", "won", "lost", "unresolved")
            )
            left = (
                {
                    "deals": sum(x["deals"] for x in gone),
                    "lanes": [label(x) for x in gone],
                }
                if gone
                else None
            )
            listed = [
                {"lane": label(x), "deals": x["deals"], "value": x[key]} for x in have
            ]
            basis = (
                c["basis"] is None
                if c["modeled"] is None
                else c["basis"] == {"count": sums[0], "noun": "deals"}
            )
            same = (a["deals"], a["won"], a["lost"], a["unresolved"]) == sums and a[
                "left_out"
            ] == left
            bad += not (
                same
                and a["lanes"] == listed
                and basis
                and a["single"] == (len(mine) == 1)
            )
        out.append(_check(f"funnel_lane_cell_claims_equal_lanes:{stage}", bad, 0, unit="count", compared=compared,
                          reason="no row is aggregated"))  # fmt: skip
    seen = {"win": {}, "cycle": {}}
    bad = compared = 0
    fitted = {
        "win": ("win_rate", "modeled_rate"),
        "cycle": ("sales_cycle_median", "modeled_days"),
    }
    for v in views.values():
        for key, (metric, field) in fitted.items():
            if v.get("metric") != metric:
                continue
            for e in (v.get("estimator") or {}).get("by_model_lane") or ():
                if field not in e:
                    continue
                x = next((x for x in lanes if x["lane"] == e["lane"]), None)
                compared += 1
                seen[key][e["lane"]] = True
                same = x is not None and x[key] == e[field] and (x["deals"], x["won"], x["lost"], x["unresolved"]) == (round(e["exposure"]), e["wins"], e["losses"], e["censored"])  # fmt: skip
                bad += not same
    bad += sum(
        x[key] is not None and not seen[key].get(x["lane"])
        for x in lanes
        for key in seen
    )
    out.append(_check("funnel_lane_figures_equal_estimator", bad, 0, unit="count", compared=compared or None,
                      reason="the document carries no estimator lanes"))  # fmt: skip
    plan_lanes = {x["lane"] for v in views.values() if v.get("metric") == "win_rate" for x in (v.get("estimator") or {}).get("by_model_lane") or () if "modeled_rate" in x}  # fmt: skip
    have = {x["lane"] for x in lanes if x["win"] is not None}
    total = next((r for r in funnel["rows"] if r["level"] == "total"), None)
    shown = {
        " / ".join(parse_lane_key(x["lane"]).values())
        for x in lanes
        if x["win"] is not None
    }
    totals = (
        (total["cells"]["win_rate"].get("aggregate") or {}).get("lanes")
        if total
        else None
    )
    wrong = len(plan_lanes ^ have) + (
        len(shown ^ {x["lane"] for x in totals}) if totals else 0
    )
    out.append(_check("funnel_lanes_equal_plan_item_lanes", wrong, 0, unit="count", compared=len(have) or None, reason="no lane has a value"))  # fmt: skip
    return out


def _funnel_checks(doc: dict) -> list[dict]:
    """The funnel's children against their parents for every additive stage (in both row orders), its bookings against
    the grid, its won deals against the deal rows, its monthly series against their cells and its opportunity records
    against the counts."""
    funnel = doc["funnel"]
    if not _usable(funnel):
        return []
    by_order = lambda order: [r for r in funnel["rows"] if r["hierarchy"] == order]
    rows = {r["id"]: r for r in funnel["rows"]}
    checks = _children_sum_checks(
        by_order("segment"), "funnel_children_sum_to_parent", "funnel"
    )
    for s, g in doc["grid"].items():
        cells = rows["total" if s == "Total" else s]["cells"]
        for field, grid_field, label in (("actual", "closed_to_date_cents", "actual_equals_grid_closed_to_date"),
                                         ("plan", "target_cents", "plan_equals_grid_target"),
                                         ("forecast", "forecast_cents", "forecast_equals_grid_forecast")):  # fmt: skip
            shown = cells["bookings"][field]
            checks.append(  # a cell the funnel could not state disagrees with the grid's figure: one cent over it
                _check(
                    f"funnel_bookings_{label}:{s}",
                    g[grid_field] + 1 if shown is None else shown,
                    g[grid_field],
                )
            )
        if _usable(doc["deals"]):
            checks.append(_check(f"funnel_won_deals_equals_closed_won_rows:{s}", cells["won_deals"]["actual"] or 0,
                                 len(_rows_of(doc["deals"]["closed_won"], s)), unit="count"))  # fmt: skip
    return (
        checks
        + _children_sum_checks(
            by_order("source_group"),
            "funnel_source_group_children_sum_to_parent",
            "funnel_source_group",
        )
        + [
            c
            for order in OTHER_ORDERS
            for c in _children_sum_checks(
                by_order(order),
                f"funnel_{order.replace('-', '_')}_children_sum_to_parent",
                f"funnel_{order.replace('-', '_')}",
            )
        ]
        + _leaf_checks(funnel["rows"])
        + _row_order_checks(funnel["rows"])
        + _lane_checks(doc)
        + _record_checks(funnel)
        + _monthly_funnel_checks(funnel)
        + _facts_checks(doc)
    )


def _comparison(row: dict) -> dict:
    """A check from an overview comparison row. A `tie` (compared with a figure from a different path) is an independent
    check; `arithmetic` (true by construction) is document consistency, and says so in the page's count of checks."""
    return _check(row["name"], row["left"], row["right"], row["tolerance"], unit=row["unit"], basis=row["basis"],
                  compared=row["compared"], reason=row["reason"])  # fmt: skip


def _overview_checks(doc: dict) -> list[dict]:
    """The history block against the Funnel's actuals and its own arithmetic, and the per-deal forecast against the deal rows."""
    funnel, deals = doc.get("funnel"), doc.get("deals")
    funnel = funnel if funnel and _usable(funnel) else None
    checks = []
    if _usable(doc.get("history") or {"status": "unavailable"}):
        checks += [
            _comparison(r)
            for r in overview_data.history_comparisons(
                doc["history"],
                funnel,
                _described(deals) if deals and _usable(deals) else None,
                deals["open"] if deals and _usable(deals) else None,
            )
        ]
    forecast = doc.get("deal_forecast") or {"status": "unavailable"}
    if _usable(forecast):
        rows = deals["open"] if funnel and deals and _usable(deals) else None
        months = (
            [e["month"] for e in funnel["rows"][0]["cells"]["bookings"]["monthly"]]
            if funnel
            else []
        )
        checks += [
            _comparison(r)
            for r in overview_data.deal_forecast_comparisons(forecast, rows, months)
        ]
    return checks


def _block_checks(doc: dict, state_ids) -> list[dict]:
    """The checks of the forecast-by-vintage and deal-registry blocks, for each block the document holds. The vintages are
    checked against the document's own as-of date; the registry against `state_ids` (the as-of state's opportunity ids,
    read apart from the block; none, its two state checks are skipped)."""
    from engine.harness.scripts import (
        deal_registry,
        forecast_vintages,
        overall_assumptions,
    )  # they read this module

    out = []
    if doc.get("forecast_vintages"):
        out += forecast_vintages.vintage_checks(
            doc["forecast_vintages"], doc, doc["meta"]["as_of"]
        )
    if doc.get("deal_registry"):
        out += deal_registry.registry_checks(doc["deal_registry"], doc, state_ids)
    out += overall_assumptions.overall_checks(doc)
    return out


def state_ids(explore: dict) -> list[str] | None:
    """The ids of the as-of state's opportunities as the history's own read holds them (a read apart from the deal
    registry's), sorted; none where the exploration inputs carry no such read."""
    latest = (explore.get("history") or {}).get("latest")
    return None if latest is None else sorted(r.opp for r in latest)


def run_checks(doc: dict, state_ids=None) -> list[dict]:
    """Every reconciliation of the document: arithmetic within it, and its figures against separate sources. `state_ids`
    are the as-of state's opportunity ids, for the deal registry's check against the state."""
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
    return (
        checks
        + _scenario_item_checks(doc)
        + _evidence_item_checks(doc)
        + _nondeal_checks(doc)
        + _monthly_checks(doc)
        + _composition_checks(doc)
        + _deal_checks(doc)
        + _open_expectation_checks(doc)
        + _independent_checks(doc)
        + _sensitivity_checks(doc)
        + _funnel_checks(doc)
        + _overview_checks(doc)
        + _block_checks(doc, state_ids)
    )


def list_unavailable(node, path: str = "") -> list[dict]:
    """Every cell the engine could not supply or only substituted, with where it is. The document's own index is not
    one of them, so indexing a document again gives the same list."""
    if isinstance(node, dict):
        if node.get("status") in STATUSES:
            return [{"path": path, "status": node["status"], "reason": node["reason"]}]
        return [
            u
            for k, v in node.items()
            if path or k != "unavailable"
            for u in list_unavailable(v, f"{path}.{k}" if path else k)
        ]
    if isinstance(node, list):
        return [
            u for i, v in enumerate(node) for u in list_unavailable(v, f"{path}.{i}")
        ]
    return []


# ---- the document --------------------------------------------------------------------------------


def _link_items(doc: dict) -> None:
    """Give each bridge item the ids of its evidence and its what-if, null where there is none."""
    for block in doc["bridge"].values():
        a = block["assumptions"]
        for entry in (*a["items"], *a["items_without_dollars"]):
            i = entry["item_id"]
            entry["evidence_id"] = i if i in doc["evidence_by_item"] else None
            entry["scenario_id"] = i if i in doc["scenario_by_item"] else None


def history_block(sources: dict | None, b: GapBridge, described=()) -> dict:
    """The history block for the as-of date and fiscal year of the bridge, or why there is none. `described` are the deals
    the document's deals block has rows for."""
    if sources is None:
        return unavailable("the deal history was not supplied")
    start = date(b.fiscal_year, FISCAL_YEAR_START_MONTH, 1)
    return overview_data.history_block(
        sources, start, date.fromisoformat(b.as_of), described, _segment
    )


def _described(deals: dict) -> set:
    """The ids of the deals the deals block has rows for."""
    return {r["id"] for name in ("closed_won", "open") for r in deals.get(name, ())}


def attach_close_dates(deals: dict, history: dict | None, as_of: date) -> None:
    """Give each open deal row its CRM close date as known at the as-of date (null where none), read from the history's deals."""
    if not history or "open" not in deals:
        return
    known = overview_data.close_dates(history["deals"], as_of)
    for row in deals["open"]:
        row["close_date"] = known.get(row["id"])
    deals["definitions"] = {
        **deals["definitions"],
        "close_date": "for open deals, the CRM close date as known at the as-of date, null where none is recorded. The open deals with a close date in a quarter are the deals behind that quarter's bridge closing population, less the deals with no known segment and source, which the forecast's open deals leave out",
    }


def assemble(
    meta: dict,
    b: GapBridge,
    book: dict,
    evidence: dict | None,
    sources: dict,
    explore: dict | None = None,
    sensitivity: BridgeSensitivity | None = None,
    vintages: dict | None = None,
    registry: dict | None = None,
) -> dict:
    """The document from the computed bridge, the open book by lane, the focus item's cohort, the separate
    sources and the exploration inputs (monthly rows, composition, deals and every item's cohort)."""
    focus = focus_lane(b)
    item = pick_item(b, focus) if focus else None
    ev, explore = evidence or {}, explore or {}
    grid = grid_blocks(b, book)
    deals = deals_block(explore.get("deals"), grid, date.fromisoformat(b.as_of))
    supplied = dict(explore.get("evidence") or {})
    if item and item.metric == "win_rate" and evidence is not None:
        supplied[item_id(item)] = evidence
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
        "grid": grid,
        "bridge": bridge_blocks(b),
        "evidence": evidence_block(
            item, ev.get("rows"), ev.get("window", {}), ev.get("estimator_lanes")
        ),
        "scenario": scenario_block(b, item, legacy=True),
        "monthly": monthly_blocks(explore.get("monthly")),
        "forecast_composition": composition_blocks(explore.get("composition"), grid),
        "deals": deals,
        "evidence_by_item": evidence_by_item(b, supplied),
        "scenario_by_item": scenario_by_item(b),
        "reconciliation_sources": sources,
        "sensitivity": sensitivity_block(sensitivity),
        "history": history_block(
            explore.get("history"), b, _described(deals) if _usable(deals) else ()
        ),
        "deal_forecast": explore.get("deal_forecast")
        or unavailable("the run's per-deal expectation was not supplied"),
    }
    if vintages is not None:
        doc["forecast_vintages"] = vintages
    if registry is not None:
        doc["deal_registry"] = registry
    attribute_deals(doc["deals"], (explore.get("funnel") or {}).get("facts"))
    if _usable(deals):
        attach_close_dates(
            doc["deals"], explore.get("history"), date.fromisoformat(b.as_of)
        )
    doc["funnel"] = funnel_blocks(explore.get("funnel"), b, doc["evidence_by_item"])
    from engine.harness.scripts import overall_assumptions  # it reads this module

    overall_assumptions.attach(
        doc["bridge"], explore.get("funnel"), explore.get("overall"), doc["funnel"]
    )
    _link_items(doc)
    doc["checks"] = run_checks(doc, state_ids(explore))
    doc["check_summary"] = {
        k: sum(c["status"] == k for c in doc["checks"])
        for k in ("ok", "skipped", "failed")
    }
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


def _latest_amounts(deals, known_at: str) -> dict[int, int]:
    """Each deal's last amount recorded by the knowledge time, in cents, by deal row."""
    seen = deals.amount_recorded <= np.datetime64(known_at.rstrip("Z"))
    return dict(
        zip(deals.amount_deal[seen].tolist(), deals.amount_cents[seen].tolist())
    )


def _observed(mid):
    """The creation-cohort observations the estimator fits, and the options it fits them with."""
    options = _estimate_options().incidence
    return observe(mid.deals, rc.MID_YEAR, mid.known_at, options), options


def _lane_cohorts(obs) -> dict:
    """Every lane's deals created in the estimator's window by outcome, estimated or not (`unresolved` is censored),
    read from the observations the estimator fitted."""
    creation = obs.stage_labels.index(CREATION)
    out = {}
    for r in np.flatnonzero(obs.stage == creation):
        event = int(obs.event[r])
        outcome = OUTCOMES[event - 1] if event else "censored"
        lane = out.setdefault(
            obs.lanes[obs.lane[r]],
            dict.fromkeys(("deals", "won", "lost", "unresolved"), 0),
        )
        lane["deals"] += 1
        lane["unresolved" if outcome == "censored" else outcome] += 1
    return out


def _cohort(mid, item: Item, obs, options, amounts) -> tuple[list[dict], dict]:
    """The created-in-window deals behind a win rate or cycle item, resolved or not, and the window they sit in."""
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
                "amount": amounts.get(deal),
            }
        )
    window = {
        "created_after": str(
            add_months(np.datetime64(rc.MID_YEAR, "D"), -options.recency_months)
        ),
        "created_through": str(obs.censor_date),
        "recency_months": options.recency_months,
        "known_at": mid.known_at,
    }
    return rows, window


def _estimator_lanes(mid, item: Item) -> list[dict]:
    """Each model lane's pooled value (win rate, or median day for a cycle), exposure and counts from the evidence the bridge read."""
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
        value = (
            {
                "modeled_days": float(_median_day(inc)),
                "support_end_days": int(inc.support_end),
            }
            if item.metric == "sales_cycle_median"
            else {"modeled_rate": float(inc.win[-1] / (inc.win[-1] + inc.loss[-1]))}
        )
        out.append(
            {
                "lane": lane,
                **value,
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


def _won_spells(deals, known_at, after, through, last_only: bool = False) -> list[dict]:
    """Won spells closed after `after` and by `through`, recorded by K: the deal, the close, the amount in effect
    at the close (as `won_amounts` reads it), the latest amount by `through` and the lane held at the close
    (None where the evidence has none)."""
    sd = deals.spell_deal
    final = np.append(sd[1:] != sd[:-1], True)
    picked = np.flatnonzero(
        (deals.spell_outcome == WON)
        & (deals.spell_close_date > after)
        & (deals.spell_close_date <= through)
        & (deals.spell_end_recorded_at <= known_at)
        & (final if last_only else True)
    )
    out = []
    for r in picked:
        d, close = int(sd[r]), deals.spell_close_date[r]
        a0, a1 = np.searchsorted(deals.amount_deal, [d, d + 1])
        l0, l1 = np.searchsorted(deals.lane_deal, [d, d + 1])
        cents = _amount_at(
            deals, a0, a1, (close + DAY).astype("datetime64[s]"), known_at
        )
        latest = _amount_at(
            deals, a0, a1, (through + DAY).astype("datetime64[s]"), known_at
        )
        seen = np.flatnonzero(
            (deals.lane_valid_from[l0:l1] <= close)
            & (deals.lane_recorded_at[l0:l1] <= known_at)
        )
        out.append(
            {
                "deal": d,
                "spell": int(r),
                "created": str(deals.created[d]),
                "closed": str(close),
                "cents": None if cents is None else int(cents),
                "latest": None if latest is None else int(latest),
                "lane": deals.lanes[int(deals.lane_index[l0 + seen[-1]])]
                if len(seen)
                else None,
                "amounts": (int(a0), int(a1)),
            }
        )
    return out


def _size_input(mid, item: Item, won: list[dict], window: dict, totals: dict) -> dict:
    """The won deals behind a deal size item (the estimator's trailing window, own lanes) and its lanes' estimates."""
    estimates = mid.evidence.resolve().assumptions
    lanes = []
    for lane in item.model_lanes:
        found = estimates.get(("deal_size", lane))
        size = getattr(found, "payload", None)
        if not isinstance(size, DealSize):
            lanes.append(
                {
                    "lane": lane,
                    "unavailable": "the evidence has no deal size estimate for the lane",
                }
            )
            continue
        prov = found.provenance
        lanes.append(
            {
                "lane": lane,
                "modeled_cents": size.expected_dollars * 100.0,
                "exposure": float(prov.exposure),
                "count": float(prov.count),
                "parent": prov.parent,
                "weight_on_parent": prov.weight,
                "n_wins": int(size.n_wins),
                "won_total_cents": totals.get(lane, 0),
            }
        )
    rows = [
        {
            "id": str(mid.deals.deal_ids[w["deal"]]),
            "source_lane": w["lane"],
            "created": w["created"],
            "closed": w["closed"],
            "outcome": "won",
            "amount": w["cents"],
        }
        for w in won
        if w["lane"] in item.model_lanes
    ]
    return {"rows": rows, "window": window, "estimator_lanes": lanes}


def _item_inputs(b: GapBridge, mid, observed) -> dict:
    """Every traceable item's cohort and estimator lanes, or why its cohort cannot be read."""
    obs, options = observed
    amounts = _latest_amounts(mid.deals, mid.known_at)
    T, K = check_clocks(rc.MID_YEAR, mid.known_at)
    months = _estimate_options().size_months
    lag = options.lag_quantile
    through = (
        T
        if lag is None
        else min(
            T,
            K.astype("datetime64[D]")
            - int(recording_lag_days(mid.deals, K, lag)) * DAY,
        )
    )
    after = add_months(T, -months)
    won = [
        w
        for w in _won_spells(mid.deals, K, after, through)
        if w["cents"] is not None and w["lane"] is not None
    ]
    sizes = won_amounts(mid.deals, T, K, months, through if lag is not None else None)
    totals = {ln: int(np.rint(v * 100).sum()) for ln, v in sizes.items()}
    window = {
        "closed_after": str(after),
        "closed_through": str(through),
        "size_months": months,
        "known_at": mid.known_at,
    }
    out = {}
    for i in b.items:
        if i.metric == "average_deal":
            out[item_id(i)] = _size_input(mid, i, won, window, totals)
        elif i.metric in EVIDENCE_METRICS:
            rows, span = _cohort(mid, i, obs, options, amounts)
            out[item_id(i)] = (
                {
                    "rows": rows,
                    "window": span,
                    "estimator_lanes": _estimator_lanes(mid, i),
                }
                if rows
                else {
                    "unavailable": "none of the item's model lanes has a deal created in the estimator's window"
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


def _second_d_run(
    b: GapBridge, mid, as_of: date = rc.MID_YEAR, horizon: int | None = None
):
    """The current forecast run again, apart from the bridge's own. A vintage runs it for its own date and
    horizon (`as_of` and `horizon`); by default it is the bridge's."""
    horizon = dict(b.runs)["D"].horizon_months if horizon is None else horizon
    return _Runs(mid, as_of, horizon, mid.known_at).forecast(
        mid.evidence, ForecastOptions()
    )


def _sources(b: GapBridge, mid, plan, book, fc) -> dict:
    """Figures read apart from the bridge: a second D run, the plan's target lines, the snapshot's bookings."""
    months, snap = _fiscal_months(b), mid.snapshot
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


def _covered_cents(fc, rows: list[int], month: str) -> int | None:
    """The run's cents for a month, or None where it covers the month with neither measured nor forecast bookings."""
    covered = month in fc.months or month in fc.actual_months
    return _cell_cents(fc, rows, month) if covered else None


def _monthly(b: GapBridge, fc, tie) -> dict:
    """Per segment and fiscal month: the plan's target, the plan run, measured bookings of closed months and the forecast."""
    target = {(m.lane, m.month): m.target_cents for m in tie.months}
    out = {}
    for x in b.by_lane:
        rows, plan_rows = (
            _segment_rows(fc.lanes, x.lane),
            _segment_rows(tie.forecast.lanes, x.lane),
        )
        out[_name(x.lane)] = [
            {
                "month": m,
                "closed": month_closed_by(m, rc.MID_YEAR),
                "target": target.get((x.lane, m)),
                "plan_implied": _covered_cents(tie.forecast, plan_rows, m),
                "actual": int(
                    fc.actual_bookings_cents[rows, fc.actual_months.index(m)].sum()
                )
                if m in fc.actual_months and month_closed_by(m, rc.MID_YEAR)
                else None,
                "forecast": _covered_cents(fc, rows, m),
            }
            for m in _fiscal_months(b)
        ]
    return out


def _cell_split(fc, rows: list[int], p: int) -> dict[str, int]:
    """One forecast month's cents of a set of model lanes, allocated lane by lane the way the bridge books
    them (each lane-month rounded to cents once, `_cell_cents`): the open part is rounded, the new part is the
    rest of the lane-month's cents, and each is divided between its two sources the same way, so every
    split sums exactly to its whole and the whole to the bridge's cents."""
    split = dict.fromkeys(
        ("open", "current_spell", "after_reopen", "new", "not_yet_created", "lost_reopening"), 0
    )  # fmt: skip
    for i in rows:
        whole = round(float(fc.bookings[i, p]) * 100)
        opened = round(float(fc.bookings_open[i, p]) * 100)
        reopened = round(float(fc.bookings_reopen_of_open[i, p]) * 100)
        lost = round(float(fc.bookings_reopen_of_lost[i, p]) * 100)
        split["open"] += opened
        split["after_reopen"] += reopened
        split["current_spell"] += opened - reopened
        split["new"] += whole - opened
        split["lost_reopening"] += lost
        split["not_yet_created"] += whole - opened - lost
    return split


def _composition(b: GapBridge, fc, as_of: date = rc.MID_YEAR) -> dict:
    """Per segment: the forecast's bookings this year from open deals and from deals not yet created, from the run's two sources.
    Cents are allocated per lane and month as the bridge books them, so the parts sum to the bridge's cents exactly."""
    months = _fiscal_months(b)
    ahead = [i for i, m in enumerate(fc.months) if m in months]
    open_month = [
        i
        for i, m in enumerate(fc.actual_months)
        if m in months and not month_closed_by(m, as_of)
    ]
    out = {}
    for x in b.by_lane:
        rows = _segment_rows(fc.lanes, x.lane)
        parts = Counter()
        for p in ahead:
            parts.update(_cell_split(fc, rows, p))
        out[_name(x.lane)] = {
            "open_cents": parts["open"],
            "current_spell_cents": parts["current_spell"],
            "after_reopen_cents": parts["after_reopen"],
            "not_yet_created_cents": parts["not_yet_created"],
            "lost_reopening_cents": parts["lost_reopening"],
            "new_cents": parts["new"],
            "part_month_actual_cents": int(
                fc.actual_bookings_cents[np.ix_(rows, open_month)].sum()
            )
            if open_month
            else 0,
            "lanes_without_future": [
                fc.lanes[i] for i in rows if fc.lanes[i] in fc.unavailable
            ],
        }
    return out


def _won_row(mid, w: dict, as_of) -> dict:
    """One win to date: the booked amount, and the amount on record at the last monthly landmark before the close."""
    deals, close = mid.deals, np.datetime64(w["closed"], "D")
    marks = [
        m
        for m in (add_months(as_of, -k) for k in range(1, 25))
        if deals.spell_start[w["spell"]] <= m < close
    ]
    mark = (max(marks) + DAY).astype("datetime64[s]") if marks else None
    recorded = _amount_at(deals, *w["amounts"], mark, mark) if marks else None
    return {
        "id": str(deals.deal_ids[w["deal"]]),
        "segment": _segment(w["lane"]),
        "source_lane": w["lane"],
        "created": w["created"],
        "closed": w["closed"],
        "amount_cents": w["latest"],
        "amount_at_close_cents": w["cents"],
        "recorded_amount_cents": int(recorded) if recorded is not None else None,
        "cycle_days": (
            date.fromisoformat(w["closed"]) - date.fromisoformat(w["created"])
        ).days,
    }


def _segment(lane: str) -> str:
    return _name(lane.split(";")[0])


def _open_expectations(b: GapBridge, fc) -> dict:
    """Per open deal id: the chance of a win in the fiscal year's months still ahead and the cents that books, on the current spell and after a loss and reopening, and whether the lane's size stood in for a missing amount."""
    months = _fiscal_months(b)
    ahead = [i for i, m in enumerate(fc.months) if m in months]
    x = fc.open_deal_expectation
    cents = lambda a, j: int(np.rint(a[j, ahead].sum() * 100))
    chance = lambda a, j: float(a[j, ahead].sum())
    return {
        x.deal_id[j]: {
            "win_probability_fiscal_year": chance(x.win_prob, j)
            + chance(x.win_prob_after_reopen, j),
            "expected_cents_fiscal_year": cents(x.expected_bookings, j)
            + cents(x.expected_bookings_after_reopen, j),
            "win_probability_current_spell_fiscal_year": chance(x.win_prob, j),
            "expected_cents_current_spell_fiscal_year": cents(x.expected_bookings, j),
            "win_probability_after_reopen_fiscal_year": chance(
                x.win_prob_after_reopen, j
            ),
            "expected_cents_after_reopen_fiscal_year": cents(
                x.expected_bookings_after_reopen, j
            ),
            "expected_uses_lane_average_size": bool(x.amount_imputed[j]),
        }
        for j in range(len(x.deal_id))
    }


def _open_row(mid, book, i: int, expected: dict) -> dict:
    lane, age = mid.snapshot.lanes[book.lane[i]], int(book.age_days[i])
    known = not np.isnan(book.amount[i])
    row = {
        "id": book.deal_id[i],
        "segment": _segment(lane),
        "source_lane": lane,
        "stage": book.stage[i],
        "created": str(rc.MID_YEAR - timedelta(days=age)),
        "age_days": age,
        "amount_cents": int(np.rint(book.amount[i] * 100)) if known else None,
        **expected[book.deal_id[i]],
    }
    return row if known else {**row, "amount": "unavailable"}


def _deals(b: GapBridge, mid, book, fc) -> dict:
    """The wins of the fiscal year to date and the open deals, as known at the as-of date."""
    T, K = check_clocks(rc.MID_YEAR, mid.known_at)
    expected = _open_expectations(b, fc)
    year_start = np.datetime64(date(b.fiscal_year, FISCAL_YEAR_START_MONTH, 1), "D")
    wins = _won_spells(mid.deals, K, year_start - DAY, T, last_only=True)
    return {
        "known_at": mid.known_at,
        "closed_won": [_won_row(mid, w, T) for w in wins if w["lane"] is not None],
        "open": [_open_row(mid, book, i, expected) for i in range(len(book))],
    }


def _estimator_months(snapshot, options):
    """The closed months, the offers-per-MQL window and the newest-months window, as the estimator slices them."""
    ended = _ended(snapshot, rc.MID_YEAR)
    mature = ended[: max(0, len(ended) - options.mature_months)][
        -options.recent_months :
    ]
    return ended, mature, ended[-options.recent_months :]


def _span(snapshot, months: list[int]) -> list[str]:
    return [snapshot.months[months[0]], snapshot.months[months[-1]]] if months else []


def _lane_role(options, lane: str):
    """The role the estimator gives a lane (its source's, unless the lane is named): mql, bdr, ae_self or run_rate."""
    if options.lane_roles and lane in options.lane_roles:
        return options.lane_roles[lane]
    return options.source_roles.get(parse_lane_key(lane).get(options.source_dimension))


def _offer_ratio_support(
    s, i: int, ended: list[int], window: int, how: str, ratio: float
) -> dict:
    """The offers and admissions behind one lane's offers-per-admission ratio: its own, or its team's when it fell back."""
    idx = ended[-window:]
    own = how.startswith("the lane")
    group = (
        [i] if own else [j for j, t in enumerate(s.lane_team) if t == s.lane_team[i]]
    )
    offers, admissions = (
        [float(s.arrivals.values[j][idx].sum()) for j in group],
        [float(s.admissions.values[j][idx].sum()) for j in group],
    )
    raw = sum(offers) / sum(admissions) if sum(admissions) else None
    return {"group": "the lane" if own else "its team", "ratio": ratio, "raw_ratio": raw,
            "floored_at_one": raw is not None and raw < 1.0, "months": _span(s, idx),
            "lanes": [{"lane": s.lanes[j], "offers": int(o), "admissions": int(d)} for j, o, d in zip(group, offers, admissions, strict=True)]}  # fmt: skip


def _mql_pool(s, options, mature: list[int], wanted: set[str], found) -> dict:
    """The MQL-driven lanes the pooled offers-per-MQL fit consumed: the item's lanes' fit and the other lanes' counts."""
    seg = lambda ln: parse_lane_key(ln).get(options.segment_dimension, "*")
    pool = []
    for j, ln in enumerate(s.lanes):
        if _lane_role(options, ln) != "mql" or not mature:
            continue
        if s.arrivals.missing[j, mature].any() or s.mqls.missing[j, mature].any():
            continue
        offers, mqls = (
            float(s.arrivals.values[j, mature].sum()),
            float(s.mqls.values[j, mature].sum()),
        )
        if mqls > 0:
            pool.append(
                {
                    "lane": ln,
                    "segment": seg(ln),
                    "offers": int(offers),
                    "mqls": int(mqls),
                }
            )
    mine = []
    for x in pool:
        a = found.get(("offers_per_mql", x["lane"]))
        if x["lane"] in wanted and isinstance(
            getattr(a, "payload", None), OffersPerMql
        ):
            w, own = a.provenance.weight, x["offers"] / x["mqls"]
            mine.append({**x, "parent": a.provenance.parent, "weight_on_parent": w, "pooled_value": a.payload.per_mql,
                         "implied_parent_rate": (a.payload.per_mql - (1 - w) * own) / w if w else None})  # fmt: skip
    other = [x for x in pool if x["lane"] not in wanted]
    return {"method": "gamma-Poisson on offers over MQLs, shrunk from each segment and source toward its parent. The parent's rate comes from every MQL-driven segment and source beneath it",
            "lanes": mine, "other_lanes": other,
            "other_lanes_total": {"offers": sum(x["offers"] for x in other), "mqls": sum(x["mqls"] for x in other)}}  # fmt: skip


def _mql_input(mid, item: Item, options) -> dict:
    """Each model lane's monthly MQLs, offers, admissions and opportunities in the estimator's two windows, and its pooled estimate."""
    s, found = mid.snapshot, mid.evidence.resolve().assumptions
    ended, mature, recent = _estimator_months(s, options)
    ratios = _offer_ratio(s, ended, options.recent_months)
    months = sorted({*mature, *recent})
    withheld = unavailable("opportunities_created is masked in the month")
    lanes, rows = [], []
    for lane in item.model_lanes:
        i, a = s.lanes.index(lane), found.get(("offers_per_mql", lane))
        ratio, how = ratios[i]
        payload = getattr(a, "payload", None)
        if not isinstance(payload, OffersPerMql) or ratio is None:
            why = (
                getattr(payload, "reason", None)
                if not isinstance(payload, OffersPerMql)
                else how
            )
            lanes.append(
                {
                    "lane": lane,
                    "unavailable": why
                    or "the model has no offers-per-MQL estimate for this segment and source",
                }
            )
            continue
        prov, opp = a.provenance, s.opportunities_created
        lanes.append({"lane": lane, "per_mql": payload.per_mql, "offer_ratio": ratio, "ratio_basis": how,
                      "modeled_value": payload.per_mql / ratio, "exposure": float(prov.exposure),
                      "count": float(prov.count), "parent": prov.parent, "weight_on_parent": prov.weight,
                      "opportunities_available": not s.opportunities_created.missing[i, mature].any(),
                      "offer_ratio_support": _offer_ratio_support(s, i, ended, options.recent_months, how, ratio)})  # fmt: skip
        rows += [
            {"month": s.months[m], "source_lane": lane, "mqls": int(s.mqls.values[i, m]),
             "offers": int(s.arrivals.values[i, m]), "admissions": int(s.admissions.values[i, m]),
             "opportunities_created": int(opp.values[i, m]) if not opp.missing[i, m] else withheld,
             "in_offers_per_mql_window": m in mature, "in_offers_per_admission_window": m in recent}
            for m in months
        ]  # fmt: skip
    window = {"offers_per_mql_months": _span(s, mature), "offers_per_admission_months": _span(s, recent),
              "closed_through": s.months[ended[-1]] if ended else None, "known_at": mid.known_at}  # fmt: skip
    return {
        "rows": rows,
        "lanes": lanes,
        "window": window,
        "pooling_support": _mql_pool(s, options, mature, set(item.model_lanes), found),
    }


def _sourcing_input(mid, item: Item, options) -> dict:
    """A segment's BDR or AE person-months in the estimator's window: heads, tenured months, sourced, by month and person."""
    s, T, K, found = (
        mid.snapshot,
        rc.MID_YEAR,
        mid.known_at,
        mid.evidence.resolve().assumptions,
    )
    role, kind, payload = (
        ("BDR", "bdr_output", BdrOutput)
        if "bdr" in item.metric
        else ("AE", "ae_self_sourcing", AeSelfSourcing)
    )
    pool_role = "bdr" if "bdr" in item.metric else "ae_self"
    seg, lane = _plan_segment(item.plan_lane), item.model_lanes[0]
    a = found.get((kind, lane))
    if not isinstance(getattr(a, "payload", None), payload):
        return {"unavailable": f"the evidence has no {kind} estimate for {lane}"}
    try:
        pm = person_months(s, T, K, role, segment=seg)
    except MaskedSourcing as why:
        return {"unavailable": f"{why}: the person-months cannot be rebuilt"}
    _, _, recent = _estimator_months(s, options)
    whole = (pm.days[:, :-1].sum(axis=1) == 0) & (pm.days[:, -1] > 0)
    inside = np.isin(pm.month, recent)
    assigned = assignments_at(s.roster, T, K)
    since = {x.person_id: x.employed_since for x in assigned}
    ids = sorted(
        {x.person_id for x in assigned if x.role == role and x.person_id in s.persons}
    )
    months = lambda sel: float(pm.days[sel].sum()) / DAYS_PER_MONTH
    tenured = lambda sel: float(pm.days[sel & whole, -1].sum()) / DAYS_PER_MONTH
    shown = lambda sel: {"person_months": months(sel), "tenured_person_months": tenured(sel),
                         "opportunities_sourced": int(pm.y[sel].sum()),
                         "opportunities_sourced_by_tenured": int(pm.y[sel & whole].sum())}  # fmt: skip
    rows = [{"month": s.months[m], "segment": seg or "*", "employed_heads": int((pm.month == m).sum()), **shown(pm.month == m)} for m in recent]  # fmt: skip
    people = [{"person_id": ids[k], "start_date": str(since[ids[k]]), **shown(inside & (pm.person == k))} for k in sorted(set(pm.person[inside].astype(int)))]  # fmt: skip
    prov, p = a.provenance, a.payload
    estimator = {"lane": lane, "count": float(prov.count), "exposure": float(prov.exposure), "aggregate_rate": p.aggregate_rate,
                 "lane_share": p.share, "lane_rate": p.rate, "low95": p.low95, "high95": p.high95, "parent": prov.parent,
                 "weight_on_parent": prov.weight, "months_with_two_roles_excluded_all_history": pm.mixed_months}  # fmt: skip
    w, own = prov.weight, prov.count / prov.exposure if prov.exposure else None
    segments = {
        parse_lane_key(ln).get(options.segment_dimension, "*")
        for ln in s.lanes
        if _lane_role(options, ln) == pool_role
    }
    others = []
    for other in sorted(segments - {seg or "*"}):
        try:
            count, tenured_months = tenured_rate(
                person_months(s, T, K, role, segment=None if other == "*" else other),
                recent,
            )
            others.append(
                {
                    "segment": other,
                    "opportunities_sourced_by_tenured": int(count),
                    "tenured_person_months": tenured_months,
                }
            )
        except MaskedSourcing as why:
            others.append(
                {
                    "segment": other,
                    "unavailable": f"{why}: the person-months cannot be rebuilt",
                }
            )
    pooling = {"method": "gamma-Poisson on tenured person-months, each segment shrunk toward the pooled rate of every segment of the role",
               "parent": prov.parent, "weight_on_parent": w, "own_rate": own,
               "implied_parent_rate": (p.aggregate_rate - (1 - w) * own) / w if w and own is not None else None,
               "other_segments": others}  # fmt: skip
    return {"rows": rows, "people": people, "estimator": estimator, "pooling_support": pooling,
            "window": {"months": _span(s, recent), "segment": seg, "known_at": K}}  # fmt: skip


def _heads_input(b: GapBridge, mid, plan, fc, item: Item) -> dict:
    """Per fiscal month: the plan's heads, and the heads employed (roster through the as-of date, the forecast after it)."""
    s, T, K = mid.snapshot, rc.MID_YEAR, mid.known_at
    dims = parse_lane_key(item.plan_lane)
    role, seg = dims.get("role"), dims.get("segment")
    lines = _plan_series(plan, item.metric, item.plan_lane, T, FISCAL_YEAR_START_MONTH)
    people = [x for x in assignments_at(s.roster, T, K) if x.role == role]
    segments = sorted({x.segment for x in people if x.segment})
    team_of = {x.segment: x.team for x in people if x.segment}
    held = lambda sg, last: sum(
        x.segment == sg and x.start <= last and (x.end is None or x.end >= last)
        for x in people
    )
    rows = []
    for label in _fiscal_months(b):
        last = month_bounds(label)[1]
        stated = [x for x in lines if x.period <= str(last)]
        if last <= T:
            by, source = {sg: held(sg, last) for sg in segments}, "roster"
        elif (
            role == "AE"
            and label in fc.months
            and all(team_of[sg] in fc.teams for sg in segments)
        ):
            at = fc.months.index(label)
            by = {
                sg: float(fc.heads[fc.teams.index(team_of[sg]), at]) for sg in segments
            }
            source = "projection"
        else:
            by, source = None, "projection"
        reached = [sg for sg in segments if seg in (None, sg)]
        seen = (
            role == "AE"
            and label in s.months
            and not s.heads.missing[:, s.months.index(label)].any()
        )
        rows.append({
            "month": label,
            "planned_heads": stated[-1].value if stated else unavailable("the plan states no heads on or before the month"),
            "plan_line_stated": any(x.period[:7] == label for x in lines),
            "employed_heads": sum(by[sg] for sg in reached) if by is not None else unavailable("the forecast projects heads for AE teams only"),
            "employed_by_segment": by if by is not None else unavailable("the forecast projects heads for AE teams only"),
            "employed_source": source,
            "snapshot_heads": int(sum(s.heads.values[s.teams.index(team_of[sg]), s.months.index(label)] for sg in reached)) if seen and last <= T else None,
        })  # fmt: skip
    window = {"as_of": str(T), "known_at": K, "plan_lines": len(lines), "roster_through": str(T),
              "projection": "the forecast on the model's estimates: expected headcount at each period's last day, AE teams only"}  # fmt: skip
    return {"rows": rows, "window": window}


def _constrained_months(snapshot, options, known_at: str) -> dict[str, set[int]]:
    """Per team, the months the estimator itself counts as admission-constrained: each month run alone, one such month enough."""
    one = replace(options.ceiling, min_constrained=1)
    out = {team: set() for team in snapshot.teams}
    for m in range(len(snapshot.months)):
        for team, r in estimate_ceilings(
            snapshot, rc.MID_YEAR, known_at, one, np.array([m])
        ).items():
            if r.payload.constrained_months:
                out[team].add(m)
    return out


def _capacity_rows(
    snap, t: int, ramped, heads, used: set[int], opts, T
) -> tuple[list[dict], dict]:
    """A team's closed months as the estimator reads them: its stock mask (the four needed measures only), the queue cell apart, and what selects constrained months."""
    n = len(snap.months)
    stock = {name: snap.by_team(getattr(snap, name)) for name in NEEDED}
    queue = snap.by_team(snap.queue_end)
    lanes = [i for i, x in enumerate(snap.lane_team) if x == snap.teams[t]]
    reasons = [
        i
        for i, r in enumerate(snap.exit_reasons)
        if any(x in r for x in opts.capacity_reasons)
    ]
    cut = np.ix_(lanes, range(n), reasons)
    exits_known = bool(reasons) and not snap.exits.missing[cut].any()
    queue_known = not queue.missing[t].any()
    exits = snap.exits.values[cut].sum(axis=(0, 2)) if reasons else np.zeros(n)
    exits_gone = (
        snap.exits.missing[cut].any(axis=(0, 2)) if reasons else np.ones(n, bool)
    )
    fell = np.zeros(n, dtype=bool)
    for k in range(1, n):
        if heads[k] < heads[k - 1]:
            fell[k : k + opts.overhang_months + 1] = True
    masked = unavailable("the snapshot masks the stock in the month")
    rows = []
    for m in _ended(snap, T):
        known = not any(x.missing[t, m] for x in stock.values())
        usable = known and ramped[m] >= opts.min_ramped_heads
        after = (
            stock["open_start"].values[t, m]
            + stock["admissions"].values[t, m]
            + stock["reopened"].values[t, m]
        )
        admitted = (
            known
            and stock["admissions"].values[t, m] + stock["reopened"].values[t, m] > 0
        )
        if queue_known or exits_known:
            pressed = bool(
                (queue_known and queue.values[t, m] > 0)
                or (exits_known and exits[m] > 0)
            )
        else:
            pressed = unavailable(
                "queue_end and exits are masked: cannot tell whether demand pressed on capacity"
            )
        rows.append({"month": snap.months[m], "heads": int(heads[m]), "ramped_heads": float(ramped[m]),
                     **{n_: int(stock[n_].values[t, m]) if known else masked for n_ in NEEDED},
                     "queue_end": int(queue.values[t, m]) if not queue.missing[t, m] else unavailable("the snapshot masks the queue in the month"),
                     "capacity_exits": int(exits[m]) if not exits_gone[m] else unavailable("the snapshot masks the capacity exits in the month"),
                     "load_end": stock["open_end"].values[t, m] / ramped[m] if usable else unavailable("no ramped head, or the stock is masked"),
                     "load_after_admissions": after / ramped[m] if usable else unavailable("no ramped head, or the stock is masked"),
                     "admitted": bool(admitted), "demand_pressed": pressed, "departure_overhang": bool(fell[m]),
                     "usable": bool(usable), "used_for_ceiling": m in used})  # fmt: skip
    selection = {"queue_known": queue_known, "exits_known": exits_known, "overhang_months": opts.overhang_months,
                 "rule": "a month counts as constrained when it is usable, demand is pressed (the month-end queue is positive when no queue cell is masked in the team's history, or there is a capacity exit when none is masked), admissions or reopenings are positive, and headcount has not fallen in this month or the months before"}  # fmt: skip
    return rows, selection


def _capacity_input(
    mid, item: Item, options, constrained: dict, plan_ramp: tuple | None
) -> dict:
    """A team's month-end open deals per ramped AE through the closed months, with the months the estimator used."""
    s, T, K = mid.snapshot, rc.MID_YEAR, mid.known_at
    team = item.model_lanes[0]
    found = mid.evidence.resolve().assumptions.get(("carrying_ceiling", team))
    p = getattr(found, "payload", None)
    if team not in s.teams or not isinstance(p, CarryingCeiling):
        return {"unavailable": f"the evidence has no carrying ceiling for {team}"}
    t, opts = s.teams.index(team), options.ceiling
    ramped, heads, source = ramped_heads_by_month(
        s, t, team, assignments_at(s.roster, T, K), opts
    )
    if ramped is None:
        return {"unavailable": source}
    rows, selection = _capacity_rows(s, t, ramped, heads, constrained[team], opts, T)
    est = {"team": team, "status": p.status, "reason": p.reason, "ceiling": p.ceiling, "ceiling_low": p.ceiling_low,
           "ceiling_high": p.ceiling_high, "quantile": p.quantile, "months_used": p.months_used,
           "constrained_months": p.constrained_months, "excluded_overhang_months": p.excluded_overhang_months,
           "observed_upper_tail": p.observed_upper_tail, "ramped_source": source}  # fmt: skip
    modeled = (None, "the snapshot's own ramped_heads count (its ramp is not stated)") if source == "snapshot" else (
        opts.carry_ramp.weights, "the estimator's ceiling options (carry_ramp), applied to the roster")  # fmt: skip
    return {
        "rows": rows,
        "estimator": est,
        "selection": selection,
        "carry_ramp": _carry_ramp(plan_ramp, *modeled),
        "window": {
            "months": [rows[0]["month"], rows[-1]["month"]] if rows else [],
            "known_at": K,
        },
    }


def _ramp_input(mid, item: Item, options) -> dict:
    """The role's people and person-months by tenure bin behind the fitted sourcing ramp, with each bin's plain ratio."""
    s, T, K = mid.snapshot, rc.MID_YEAR, mid.known_at
    role = parse_lane_key(item.plan_lane).get("role")
    found = mid.evidence.resolve().assumptions.get(("ramp", f"role={role}"))
    p = getattr(found, "payload", None)
    if not isinstance(p, Ramp):
        return {"unavailable": f"the evidence has no ramp for {role}"}
    try:
        pm = person_months(s, T, K, role, p.bins)
    except MaskedSourcing as why:
        return {"unavailable": f"{why}: the person-months cannot be rebuilt"}
    assigned = assignments_at(s.roster, T, K)
    since = {x.person_id: x.employed_since for x in assigned}
    mine = [x for x in assigned if x.role == role and x.person_id in s.persons]
    ids = sorted({x.person_id for x in mine})
    current = {pid: max(x.start for x in mine if x.person_id == pid) for pid in ids}
    n = len(p.bins)

    def held(k: int, m: int):
        first, last = month_bounds(s.months[m])
        return next(
            x
            for x in mine
            if x.person_id == ids[k]
            and x.start <= last
            and (x.end is None or x.end >= first)
        )

    observed = [
        {"person_id": ids[int(pm.person[r])], "month": s.months[int(pm.month[r])], "segment": pm.groups[int(pm.group[r])],
         "assignment_start": str(held(int(pm.person[r]), int(pm.month[r])).start),
         "tenure_bin_days": [float(d) for d in pm.days[r, :-1]], "tenured_days": float(pm.days[r, -1]),
         "opportunities_sourced": int(pm.y[r])}
        for r in range(len(pm.y))
    ]  # fmt: skip
    people = [
        {"person_id": ids[k], "segment": pm.groups[int(pm.group[pm.person == k][-1])], "employment_start": str(since[ids[k]]),
         "current_assignment_start": str(current[ids[k]]), "months_observed": int((pm.person == k).sum()),
         "person_months_by_bin": [float(pm.days[pm.person == k, b].sum()) / DAYS_PER_MONTH for b in range(n)],
         "tenured_person_months": float(pm.days[pm.person == k, -1].sum()) / DAYS_PER_MONTH,
         "opportunities_sourced": int(pm.y[pm.person == k].sum())}
        for k in sorted(set(pm.person.astype(int)))
    ]  # fmt: skip
    count, months = tenured_rate(pm)
    plan = next(
        (c.plan for c in item.curves if c.curve.startswith("sourcing ramp")), ()
    )

    def raw_ratio(b: int):
        alone = (pm.days[:, b] > 0) & (np.delete(pm.days, b, axis=1).sum(axis=1) == 0)
        info = float(pm.days[alone, b].sum()) / DAYS_PER_MONTH
        return (
            (float(pm.y[alone].sum()) / info) / (count / months)
            if info > 0 and count > 0
            else None
        )

    bins = [
        {"first_tenure_month": lo, "last_tenure_month": hi, "person_months": p.person_months[b],
         "raw_ratio_to_tenured": raw_ratio(b), "fitted_ratio": p.ratios[b] if p.ratios else None,
         "fitted_range": list(p.ranges[b]) if p.ranges else None, "plan_weights": list(plan[lo - 1 : hi])}
        for b, (lo, hi) in enumerate(p.bins)
    ]  # fmt: skip
    est = {"role": role, "source": p.source, "reason": p.reason, "person_months": list(p.person_months),
           "tenured_person_months": p.tenured_person_months, "weights": list(p.weights)}  # fmt: skip
    return {"person_months": observed, "people": people, "bins": bins, "estimator": est, "curves": _compound(item)[1] if item.curves else [],
            "window": {"months": [s.months[0], max(s.months[m] for m in _ended(s, T))], "known_at": K}}  # fmt: skip


def _slip_input(mid, item: Item) -> dict:
    """The hires with a planned start and the requisitions open or not yet due, as the start-delay estimate reads them."""
    s, T, K = mid.snapshot, rc.MID_YEAR, mid.known_at
    role = parse_lane_key(item.plan_lane).get("role")
    found = mid.evidence.resolve().assumptions.get(("heads", "*"))
    p = getattr(found, "payload", None)
    mine = [r for r in p.requisitions if r.role == role] if isinstance(p, Heads) else []
    if not mine:
        return {
            "unavailable": item.evidence_note
            or f"the evidence has no requisition of role {role}"
        }
    delay = mine[0].delay
    pooled = lambda r: delay.source == "all roles" or r == delay.source
    assigned = assignments_at(s.roster, T, K)
    team_segment = {x.team: x.segment for x in assigned if x.segment}
    row = lambda kind, i, r, team, seg, planned, start=None, slip=None, wait=None: {
        "kind": kind, "id": i, "role": r, "team": team, "segment": seg, "planned_start": str(planned),
        "start": None if start is None else str(start), "slip_days": slip, "waiting_days": wait}  # fmt: skip
    hired = [row("hired", x.person_id, x.role, x.team, x.segment, x.planned_start, x.start, max(0, (x.start - x.planned_start).days))
             for x in assigned if x.planned_start is not None and x.start == x.employed_since and pooled(x.role)]  # fmt: skip
    pending = []
    for r in s.pending_requisitions:
        waited = (T - date.fromisoformat(r.planned_start)).days
        if pooled(r.role):
            pending.append(row("open" if waited >= 0 else "not_yet_due", r.req_id, r.role, r.team, team_segment.get(r.team),
                               r.planned_start, wait=waited if waited >= 0 else None))  # fmt: skip
    est = {"source": delay.source, "n_completed": delay.n_completed, "n_open": delay.n_open, "days": list(delay.days),
           "survival": list(delay.survival), "max_followup": delay.max_followup}  # fmt: skip
    return {"rows": sorted([*hired, *pending], key=lambda r: (r["planned_start"], r["id"])), "estimator": est,
            "window": {"as_of": str(T), "known_at": K, "pool": delay.source}}  # fmt: skip


def _nondeal_inputs(b: GapBridge, mid, plan, fc) -> dict:
    """The rows behind every item whose evidence is not deals, keyed by item id."""
    options = _estimate_options()
    constrained = _constrained_months(mid.snapshot, options, mid.known_at)
    plan_ramp = next(
        (c.plan for i in b.items for c in i.curves if c.curve == "capacity ramp"), None
    )
    readers = {
        "mql_to_opportunity": lambda i: _mql_input(mid, i, options),
        "provisional_bdr_opps_per_ramped_month": lambda i: _sourcing_input(mid, i, options),
        "provisional_ae_self_sourced_per_ramped_month": lambda i: _sourcing_input(mid, i, options),
        "provisional_planned_heads": lambda i: _heads_input(b, mid, plan, fc, i),
        "provisional_carrying_capacity_per_ae": lambda i: _capacity_input(mid, i, options, constrained, plan_ramp),
        "provisional_ramp_days": lambda i: _ramp_input(mid, i, options),
        "provisional_hire_slip_days": lambda i: _slip_input(mid, i),
    }  # fmt: skip
    return {item_id(i): readers[i.metric](i) for i in b.items if i.metric in readers}


@dataclass(frozen=True)
class Reestimate:
    """`estimate` at one pooling family's chosen strengths, reporting the fits it made. An object, not a
    closure, so that worker processes can unpickle it."""

    def __call__(self, state, requested: dict):
        fits: dict = {}
        evidence = estimate(
            state.snapshot, state.deals, state.roster, _hierarchy(state.snapshot.lanes),
            state.as_of, state.known_at,
            replace(_estimate_options(), strength_choices=requested), fit_log=fits,
        )  # fmt: skip
        return evidence, fits


def _sensitivity(
    freeze, mid, plan, b: GapBridge, best_fits: dict, jobs: int = 1
) -> BridgeSensitivity:
    """The bridge at best (`b` itself) and, family by family, at borrow least and borrow most; each estimate
    reports the fits it made, which are kept as its witness. `jobs` worker processes run the reruns."""
    return bridge_sensitivity(
        freeze, mid, plan, rc.MID_YEAR, ForecastOptions(), Reestimate(), best=b, best_fits=best_fits, jobs=jobs
    )  # fmt: skip


def build(
    root: Path,
    variant: str,
    seed: int,
    sensitivity: bool = False,
    jobs: int = 1,
    vintages: bool = True,
    registry: bool = True,
) -> dict:
    """The screen document for the generated company at `root`. `sensitivity` adds the family-by-family runs
    (several bridges and estimates more: minutes; `jobs` worker processes share them, the document is the same).
    `vintages` adds the forecast-by-vintage block (one more state and forecast per extract date; on by default).
    `registry` adds the deal registry block (every deal once, with cohort fields, recorded history and events; on by default)."""
    from engine.harness.scripts import overall_assumptions  # it reads this module

    fits: dict[str, dict] = {"freeze": {}, "today": {}}
    freeze, mid, plan = (
        rc.build_state(root, rc.PLAN_DATE, fits["freeze"]),
        rc.build_state(root, rc.MID_YEAR, fits["today"]),
        rc.read_plan(root),
    )
    b = gap_bridge(freeze, mid, plan, rc.MID_YEAR, ForecastOptions())
    focus = focus_lane(b)
    item = pick_item(b, focus) if focus else None
    book = open_book(
        mid.deals,
        rc.MID_YEAR,
        mid.known_at,
        mid.snapshot.lanes,
        _estimate_options().incidence,
    )
    fc = _second_d_run(b, mid)
    tie = tie_out(
        freeze.snapshot, freeze.deals, freeze.roster, plan, freeze.evidence,
        plan.frozen_on, replace(ForecastOptions(), known_at=freeze.known_at),
    )  # fmt: skip
    observed = _observed(mid)
    inputs = {**_item_inputs(b, mid, observed), **_nondeal_inputs(b, mid, plan, fc)}
    months = _fiscal_months(b)
    closed = [m for m in months if month_closed_by(m, rc.MID_YEAR)]
    funnel = funnel_data.sources(
        root,
        rc.MID_YEAR,
        months,
        closed,
        plan.lines,
        fc,
        tie.forecast,
        mid.snapshot,
        {lane: _lane_role(_estimate_options(), lane) for lane in fc.lanes},
        _lane_cohorts(observed[0]),
    )
    explore = {
        "monthly": _monthly(b, fc, tie),
        "composition": _composition(b, fc),
        "deals": _deals(b, mid, book, fc),
        "evidence": inputs,
        "funnel": funnel,
        "overall": overall_assumptions.sources(
            b.items,
            mid.evidence.resolve().assumptions,
            model_shape(
                mid.snapshot, mid.roster, rc.MID_YEAR, f"{rc.MID_YEAR}T23:59:59Z"
            ).offer_ratio,
            tie.plan_win_curves,
        ),
        "history": overview_data.history_sources(
            root,
            rc.MID_YEAR,
            funnel["records"]["opportunities"],
            mid.deals,
            mid.snapshot.lanes,
            date(b.fiscal_year, FISCAL_YEAR_START_MONTH, 1),
        ),
        "deal_forecast": overview_data.deal_forecast_block(
            fc.open_deal_expectation, fc.months, overview_data.open_book_months(fc)
        ),
    }
    return assemble(
        {"variant": variant, "seed": seed, "commit": _commit()},
        b,
        _book_by_lane(b, mid, book),
        inputs.get(item_id(item)) if item and item.metric == "win_rate" else None,
        _sources(b, mid, plan, book, fc),
        explore,
        _sensitivity(freeze, mid, plan, b, fits, jobs) if sensitivity else None,
        _vintages(root, b) if vintages else None,
        _registry(root, mid, observed) if registry else None,
    )


def _vintages(root: Path, b: GapBridge) -> dict:
    from engine.harness.scripts import (
        forecast_vintages,  # it reads this module's helpers
    )

    return forecast_vintages.forecast_vintages_block(root, b)


def _registry(root: Path, mid, observed):
    from engine.harness.scripts import deal_registry  # it reads this module's helpers

    obs, options = observed
    store = overview_data.load(overview_data.extract_folders(root, rc.MID_YEAR))
    return deal_registry.deal_registry_block(
        store, rc.MID_YEAR, mid.deals, obs, options
    )


# the reruns number about a dozen, and each worker holds both states and a bridge
MAX_DEFAULT_JOBS = 8


def resolve_jobs(flag: int | None, environ, cpus: int | None) -> int:
    """The worker count: `--jobs`, else the `FT_JOBS` environment variable, else the cores up to a cap."""
    if flag is None and environ.get("FT_JOBS"):
        try:
            flag = int(environ["FT_JOBS"])
        except ValueError:
            raise ValueError(
                f"FT_JOBS must be a whole number, not {environ['FT_JOBS']!r}"
            ) from None
    if flag is None:
        return max(1, min(cpus or 1, MAX_DEFAULT_JOBS))
    if flag < 1:
        raise ValueError(f"the worker count must be at least 1, not {flag}")
    return flag


def dumps_document(doc: dict) -> str:
    """The document as the file holds it: indented one level per key, except that each deal row of the deal registry is
    one line (a deal per line keeps the file a third smaller and a change to one deal a change to one line)."""
    rows = (doc.get("deal_registry") or {}).get("deals")
    if not rows:
        return json.dumps(doc, indent=1)
    marks = [f"\0deal-{i}\0" for i in range(len(rows))]
    text = json.dumps(
        {**doc, "deal_registry": {**doc["deal_registry"], "deals": marks}}, indent=1
    )
    one_line = lambda m: json.dumps(rows[int(m[1])], separators=(",", ":"))
    return re.sub(r'"\\u0000deal-(\d+)\\u0000"', one_line, text)


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--variant", choices=VARIANTS, required=True)
    ap.add_argument("--seed", type=int, required=True)
    ap.add_argument("--workdir", type=Path, required=True)
    ap.add_argument(
        "--sensitivity",
        action="store_true",
        help="also run the bridge with each pooling family's strengths at the ends of their intervals (slow)",
    )
    ap.add_argument(
        "--vintages",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="the forecast-by-vintage block (a state and a forecast more per month end; on by default, --no-vintages leaves it out)",
    )
    ap.add_argument(
        "--registry",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="the deal registry block (every deal once, with cohort fields, recorded history and events; on by default, --no-registry leaves it out)",
    )
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument(
        "--keep", action="store_true", help="keep the generated company's folder"
    )
    ap.add_argument(
        "--jobs",
        type=int,
        default=None,
        help="worker processes for the --sensitivity reruns (default: $FT_JOBS, else the cores up to "
        f"{MAX_DEFAULT_JOBS}); 1 runs them in this process; the document is the same for any value",
    )
    return ap


def main(argv=None) -> int:
    ap = parser()
    args = ap.parse_args(argv)
    try:
        jobs = resolve_jobs(args.jobs, os.environ, os.cpu_count())
    except ValueError as e:
        ap.error(str(e))
    if args.seed in HELD_OUT_SEEDS:
        ap.error(f"seed {args.seed} is held out for scoring; development uses 1 to 20")
    args.workdir.mkdir(parents=True, exist_ok=True)
    root = generate_company(args.variant, args.seed, args.workdir)
    try:
        doc = build(
            root,
            args.variant,
            args.seed,
            sensitivity=args.sensitivity,
            jobs=jobs,
            vintages=args.vintages,
            registry=args.registry,
        )
    finally:
        if not args.keep:
            shutil.rmtree(root, ignore_errors=True)
    failed = blocking(doc["checks"])
    if failed:
        for c in failed:
            print(
                f"CHECK FAILED {c['name']}: difference {c['difference_cents']} ({c['unit']}), tolerance {c['tolerance_cents']}"
            )
        print(
            f"!!! {len(failed)} of {len(doc['checks'])} checks failed; {args.out} not written !!!"
        )
        return 1
    args.out.write_text(dumps_document(doc))
    print(
        f"wrote {args.out}: {doc['check_summary']['ok']} checks ok, {doc['check_summary']['skipped']} skipped, "
        f"{len(doc['unavailable'])} unavailable cells"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
