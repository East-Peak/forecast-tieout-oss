"""The funnel block of the screen document: segments down, the funnel across, a cell per stage.

`sources` reads what the block needs from a generated company and its runs; `funnel_block` is pure, from
those sources to the block, so every rule is testable on hand-built inputs. Volumes and money are the
evidence layer's as-of queries; rates and medians are the engine's evidence values (the bridge's), never a
new cohort statistic. A cell the engine cannot supply is null with its reason, never zero.

Every volume and money cell also carries its fiscal months (`monthly`): the measured actual of each closed month,
the run's forecast of each month still ahead, and the plan's figure for the month on the same basis as the cell's
plan. Nothing is spread, blended or interpolated: a month the source does not yield is null, and `monthly_note`
says why. The rows come in five orders (`hierarchy`, see `ORDERS`): every order the page can split by, each a prefix
of one of these (a source group after its source would split nothing, so none is carried).
"""

import calendar
import copy
from collections import defaultdict
from datetime import date, datetime
from typing import NamedTuple

import numpy as np

from engine.harness.catalog import load_catalog
from engine.harness.contract.keys import parse_lane_key
from engine.harness.evidence import load
from engine.harness.evidence.lanes import make_asof
from engine.harness.evidence.snapshot_builder import _demand_status
from engine.harness.planning.plan_assumptions import SOURCE_GROUP
from engine.harness.planning.tieout import _cell_cents
from engine.harness.query import query, records
from engine.harness.scripts import funnel_facts as facts_module
from engine.harness.scripts import report_common as rc

STAGES = (
    ("mqls", "MQLs", "volume", "count"),
    ("mql_to_opportunity", "MQL to opportunity", "rate", "ratio"),
    ("opportunities_created", "Opportunities created", "volume", "count"),
    ("win_rate", "Win rate", "rate", "ratio"),
    ("sales_cycle_median", "Sales cycle", "days", "days"),
    ("won_deals", "Won deals", "volume", "count"),
    ("average_deal", "Average deal", "money", "cents"),
    ("bookings", "Bookings", "money", "cents"),
)
QUERIED = (
    "mqls",
    "won_deals",
    "bookings",
)  # read from the as-of queries; opportunities come from the snapshot
CENSORED = "no year-to-date figure. Open deals have no outcome yet, so an in-year figure would be censored. See the modeled figure"
MEASURED = (
    "mqls",
    "opportunities_created",
    "won_deals",
    "bookings",
)  # the additive stages
EVIDENCED = {  # rate or median: the item field behind its evidence value, and what that field counts
    "mql_to_opportunity": ("evidence_exposure", "MQLs"),
    "win_rate": ("evidence_exposure", "deals"),
    "sales_cycle_median": ("evidence_count", "won deals"),
    "average_deal": ("evidence_count", "won deals"),
}
LEVELS = ("segment", "source.group", "source")
UNKNOWN = "Unknown"
UNKNOWN_OWNER = "Unknown"  # the owner bucket of a deal no owner was ever recorded for
ORDERS = {  # the row orders: name (its dimensions, in order) -> the dimensions nested, top to bottom
    "segment": ("segment", "source.group", "source"),
    "source_group": ("source.group", "segment", "source"),
    "source_group-source-segment": ("source.group", "source", "segment"),
    "source-segment": ("source", "segment"),
    "segment-source": ("segment", "source"),
}
LEGACY_IDS = {
    "segment": "",
    "source_group": "group:",
}  # the first two orders' row ids predate the rest
LEVEL_OF = {"segment": "segment", "source.group": "source_group", "source": "source"}
STATED = {  # what each estimate is, and the grain the engine states it at (a fact about the stage, true at any row)
    "mql_to_opportunity": ("MQL to opportunity", "per source"),
    "average_deal": ("average deal", "per segment and source group"),
}
LANE_FIGURES = {
    "win_rate": ("win", "modeled_rate", "win rate"),
    "sales_cycle_median": ("cycle", "modeled_days", "sales cycle"),
}
RECORD_CLOCKS = {
    "region": "the catalog's region as of the opportunity's creation. Where none existed then, the account's current country is used, and those cases are counted in the attribution facts. Unknown where the account has no country the rules can place",
    "owner": "the owner on the day the opportunity was admitted, or on its creation day when none was recorded yet (flagged as an owner fallback)",
}
FLOORS = {
    "deals": 30,
    "won_deals_for_cycle": 5,
}  # fewest deals (unresolved included), and for a cycle won deals, a row states
NO_PLAN_HERE = "no plan at this level of detail"
IMPLIED_BASIS = "implied by the plan's inputs: the plan-inputs run of the tie-out, summed over the segment and source pairs in this row"


class Row(NamedTuple):
    id: str
    label: str
    level: str
    parent: str | None
    dims: dict
    hierarchy: str = "segment"


def _key(dims) -> frozenset:
    return frozenset(dims.items())


def _members(lane: str) -> dict:
    dims = parse_lane_key(lane)
    return {**dims, "source.group": SOURCE_GROUP.get(dims["source"], UNKNOWN)}


def _order_rows(lanes, hierarchy: str) -> list[Row]:
    """One row order: the total, then each member of the first dimension with the rest nested beneath, depth first.
    A row's `dims` are the dimensions on its path; a source belongs to one group, so the group is dropped from them
    once a source is on the path (a row at the same grain in another order is then the same cell). Ids are the labels
    on the path joined with `/`, after the order's own prefix."""
    members = [_members(lane) for lane in lanes]
    prefix = LEGACY_IDS.get(hierarchy, f"{hierarchy}:")
    order = ORDERS[hierarchy]
    rows = [Row(f"{prefix}total", "Total", "total", None, {}, hierarchy)]

    def nest(depth: int, mine: list, parent: str, path: tuple, dims: dict) -> None:
        dim = order[depth]
        for label in dict.fromkeys(m[dim] for m in mine):
            put = {**dims, dim: label}
            if dim == "source":
                put.pop("source.group", None)
            here = {d: put[d] for d in LEVEL_OF if d in put}  # one canonical key order
            names = (*path, label)
            ident = prefix + "/".join(names)
            rows.append(Row(ident, label, LEVEL_OF[dim], parent, here, hierarchy))
            if depth + 1 < len(order):
                nest(
                    depth + 1, [m for m in mine if m[dim] == label], ident, names, here
                )

    nest(0, members, f"{prefix}total", (), {})
    return rows


def _sum(values):
    """The sum of the values present; None when none is."""
    found = [v for v in values if v is not None]
    return sum(found) if found else None


def _complete(table: dict, lanes: list, stage: str) -> tuple:
    """(the stage's figure summed over `lanes`, the lanes missing it). A lane without a figure leaves the sum None:
    a total is never built from part of its parts. Lanes a stage does not apply to or a run does not cover are
    left out of `lanes` by the caller."""
    found = [(lane, table[lane].get(stage)) for lane in lanes]
    gone = [lane for lane, v in found if v is None]
    return (None if gone or not found else sum(v for _, v in found)), gone


def _whole(values):
    """The sum of the values, or None unless every one is present."""
    return None if not values or None in values else sum(values)


class _Plan:
    """The plan's lines by metric and lane, read over the fiscal year and the part of it closed by the as-of date."""

    def __init__(self, lines, year, to_date):
        self.year, self.to_date = year, to_date
        self.series = defaultdict(lambda: defaultdict(dict))
        for x in lines:
            self.series[x.metric][_key(parse_lane_key(x.lane))][x.period[:7]] = x.value

    def _summed(self, serieses, months):
        """The sum of the lanes over `months`, or None unless every lane states every month."""
        if serieses and all(m in s for s in serieses for m in months):
            return sum(s[m] for s in serieses for m in months)

    def stated(self, metric, dims, rate):
        """(year, to date, note) of the line a plan states at exactly this lane; a rate must be one value all year."""
        s = self.series[metric].get(_key(dims))
        if s is None:
            return None, None, None
        if rate:
            values = {s.get(m) for m in self.year}
            one = values.pop() if len(values) == 1 and None not in values else None
            note = (
                None
                if one is not None
                else f"the plan's {_words(metric)} is not one value over the year"
            )
            return one, one, note
        year, to_date = self._summed([s], self.year), self._summed([s], self.to_date)
        stated = sum(m in s for m in self.year)
        note = (
            None
            if year is not None
            else f"stated for {stated} of {len(self.year)} months of the year, and a partial sum is not used"
        )
        return year, to_date, note

    def _unmapped(self, metric) -> list:
        return [
            s for k, s in self.series[metric].items() if {d for d, _ in k} - set(LEVELS)
        ]

    def stated_months(self, metric, dims, months) -> dict:
        """The line a plan states at exactly this lane, month by month (None for a month it does not state)."""
        s = self.series[metric].get(_key(dims)) or {}
        return {m: s.get(m) for m in months}

    def unmapped_months(self, metric, months) -> dict:
        """The lines that name no segment or source, summed month by month (None unless every line states the month)."""
        lanes = self._unmapped(metric)
        return {m: self._summed(lanes, [m]) for m in months}

    def unmapped(self, metric):
        """(year, to date, lane count) of the lines that name no segment or source, summed as one total."""
        lanes = self._unmapped(metric)
        return (
            self._summed(lanes, self.year),
            self._summed(lanes, self.to_date),
            len(lanes),
        )

    def grain(self, metric) -> str | None:
        grains = {
            " x ".join(sorted(d for d, _ in k)) or "total" for k in self.series[metric]
        }
        return " or ".join(sorted(grains)) or None


def _months_of(cell: dict) -> dict:
    return {e["month"]: e["plan"] for e in cell["monthly"] or ()}


def _plan_cell(
    plan: _Plan, row: Row, kids: list, metric: str, rate: bool, implied: tuple
):
    """(plan, plan to date, basis, note, months): stated at this lane; else derived by summing stated lines; else
    implied. `months` is the plan's figure for each fiscal month on that same basis (None where it has none);
    `implied` is (year, to date, month -> figure)."""
    year, to_date, why = plan.stated(metric, row.dims, rate)
    months = plan.year
    if year is not None or to_date is not None:
        return (
            year,
            to_date,
            "stated",
            None,
            plan.stated_months(metric, row.dims, months),
        )
    if not rate:
        if kids and all(k["plan_basis"] in ("stated", "derived") for k in kids):
            year, to_date = (
                _whole([k[field] for k in kids]) for field in ("plan", "plan_to_date")
            )
            if year is not None or to_date is not None:
                each = [_months_of(k) for k in kids]
                return (
                    year,
                    to_date,
                    "derived",
                    f"sum of the stated {_words(metric)} lines: "
                    + " + ".join(k["label"] for k in kids),
                    {m: _whole([e.get(m) for e in each]) for m in months},
                )
        if row.level == "total":
            year, to_date, n = plan.unmapped(metric)
            if year is not None or to_date is not None:
                return (
                    year,
                    to_date,
                    "derived",
                    f"sum of the {n} stated {_words(metric)} plan lines that name no segment or source, since the plan states no total",
                    plan.unmapped_months(metric, months),
                )
        if implied[0] is not None:
            return implied[0], implied[1], "implied", IMPLIED_BASIS, implied[2]
    grain = plan.grain(metric)
    return (
        None,
        None,
        "absent",
        why
        or (
            f"the plan states {_words(metric)} only at {grain}"
            if grain
            else f"the plan states no {_words(metric)}"
        ),
        dict.fromkeys(months),
    )


def _lane_label(lane: str) -> str:
    return " / ".join(parse_lane_key(lane).values())


def _evidence_scope(block: dict | None) -> dict | None:
    """What an estimate stands on, from its evidence view: whether it can be set against the plan, the window it was
    estimated over, and the lanes it leaves out (null where the view has none)."""
    if not block:
        return None
    raw = block.get("raw") or {}
    return {
        "comparable": block.get("comparable"),
        "comparable_reason": block.get("comparable_reason"),
        "window": block.get("estimation_window"),
        "excluded": [
            {"lane": _lane_label(x["lane"]), "reason": x["reason"]}
            for x in raw.get("lanes_excluded") or ()
        ],
    }


def _evidence_cell(found: dict | None, stage: str, ids) -> dict:
    """A rate or median shows no actual to date (it would be censored); `modeled` is the engine's evidence value at the
    lane the plan states it, the one the forecast uses, else null and why. `ids` holds the evidence views (or, as a set,
    only which exist); `evidence_scope` carries each estimate's window, exclusions and comparability."""
    if found is None:
        noun, where = STATED[stage]
        return {
            "actual_note": CENSORED,
            "modeled_note": f"the model estimates {noun} only {where}",
        }
    value = found["evidence_value"]
    field, noun = EVIDENCED[stage]
    known = found["item_id"] in ids
    return {
        "actual_note": CENSORED,
        "modeled": value,
        "modeled_note": None
        if value is not None
        else found["evidence_note"]
        or "the model has no estimate for this segment and source",
        "basis": None if value is None else {"count": found[field], "noun": noun},
        "evidence_id": found["item_id"] if known else None,
        "evidence_scope": _evidence_scope(ids.get(found["item_id"]))
        if known and hasattr(ids, "get")
        else None,
    }


def _lane_table(lanes: list, items: list[dict], views, cohorts: dict) -> list[dict]:
    """One entry per model lane: its deals created in the estimator's window (resolved or not), their outcomes and the
    engine's pooled win rate and cycle for the lane. Figures come from the evidence views of the items that carry them
    (each lane sits under exactly one plan item); a lane the engine does not estimate keeps its deal counts from
    `cohorts` and no value."""
    found = defaultdict(dict)
    for i in items:
        figure = LANE_FIGURES.get(i["metric"])
        view = views.get(i["item_id"]) if hasattr(views, "get") else None
        for x in ((view or {}).get("estimator") or {}).get("by_model_lane") or ():
            if figure and figure[1] in x:
                found[x["lane"]] |= {figure[0]: x[figure[1]], "deals": round(x["exposure"]), "won": x["wins"],
                                     "lost": x["losses"], "unresolved": x["censored"]}  # fmt: skip
    out = []
    for lane in lanes:
        m = _members(lane)
        counts = found.get(lane) or {
            k: (cohorts.get(lane) or {}).get(k, 0)
            for k in ("deals", "won", "lost", "unresolved")
        }
        reread = cohorts.get(lane)
        if (
            lane in found
            and reread
            and any(reread[k] != found[lane][k] for k in reread)
        ):
            raise ValueError(
                f"the cohort read for {_lane_label(lane)} ({reread}) differs from the counts the estimator fitted "
                f"({ {k: found[lane][k] for k in reread} })"
            )
        out.append({"lane": lane, "segment": m["segment"], "source": m["source"], "source_group": m["source.group"],
                    **{k: counts[k] for k in ("deals", "won", "lost", "unresolved")},
                    "win": found.get(lane, {}).get("win"), "cycle": found.get(lane, {}).get("cycle")})  # fmt: skip
    return out


def _lane_cell(stage: str, entries: list[dict], window) -> dict:
    """A row the plan states no win rate or cycle for: the engine's own aggregation (each lane's pooled value weighted by
    its deals) over the lanes in the row, or why it is blank. A figure needs `FLOORS`; the counts are always given."""
    key = LANE_FIGURES[stage][0]
    have = [x for x in entries if x[key] is not None]
    gone = [x for x in entries if x[key] is None]
    deals, won = (sum(x[k] for x in have) for k in ("deals", "won"))
    left = sum(x["deals"] for x in gone)
    need = FLOORS["won_deals_for_cycle"] if stage == "sales_cycle_median" else None
    if not have and left:
        why = f"Deals with no source are not estimated: {left} deals"
    elif deals < FLOORS["deals"]:
        why = f"Too few deals for an estimate: {deals} of the {FLOORS['deals']} needed"
    elif need and won < need:
        why = f"Too few won deals for a cycle: {won} of the {need} needed"
    else:
        why = None
    value = None if why else sum(x[key] * x["deals"] for x in have) / deals
    aggregate = {
        "deals": deals, "won": won, "lost": sum(x["lost"] for x in have), "unresolved": sum(x["unresolved"] for x in have),
        "single": len(entries) == 1, "window": window, "floor": {"deals": FLOORS["deals"], "won": need},
        "lanes": [{"lane": _lane_label(x["lane"]), "deals": x["deals"], "value": x[key]} for x in have],
        "left_out": {"deals": left, "lanes": [_lane_label(x["lane"]) for x in gone]} if gone else None,
    }  # fmt: skip
    return {"actual_note": CENSORED, "modeled": value, "modeled_note": why,
            "basis": None if why else {"count": deals, "noun": "deals"}, "aggregate": aggregate}  # fmt: skip


def _average_deal(cells: dict) -> None:
    """A row's average deal in each column: its bookings over its won deals (an identity over its own cells, not a
    blend). The plan stays the stated value where the plan states one; elsewhere it is derived the same way. Each
    month is the same identity over the month's own figures."""
    cell, bookings, wins = cells["average_deal"], cells["bookings"], cells["won_deals"]
    over = lambda field: (
        round(bookings[field] / wins[field])
        if bookings[field] is not None and wins[field]
        else None
    )
    cell["actual"], cell["forecast"] = over("actual"), over("forecast")
    cell["actual_note"] = (
        "bookings divided by deals won"
        if cell["actual"] is not None
        else "no deals won, so no average"
    )
    derived = cell["plan_basis"] != "stated"
    if derived:
        cell["plan"], cell["plan_to_date"] = over("plan"), over("plan_to_date")
        if cell["plan"] is not None or cell["plan_to_date"] is not None:
            cell["plan_basis"], cell["plan_note"] = (
                "derived",
                "plan bookings divided by plan won deals of this row",
            )
    for e, b, w in zip(
        cell["monthly"], bookings["monthly"], wins["monthly"], strict=True
    ):
        for field in ("actual", "forecast", "plan"):
            if field != "plan" or (derived and cell["plan_basis"] == "derived"):
                e[field] = round(b[field] / w[field]) if b[field] is not None and w[field] else e[field]  # fmt: skip


RATE_MONTHLY_NOTE = "a rate or median has one figure for the year and no monthly series"


def _source(lane: str) -> tuple:
    """The (segment, source) a model lane is, the key of its source row in the queries."""
    m = _members(lane)
    return m["segment"], m["source"]


_LABELS = {stage: label for stage, label, *_ in STAGES}


def _words(metric: str) -> str:
    """A stage as the reader calls it, in running text: 'MQLs', 'won deals', 'MQL to opportunity'."""
    label = _LABELS.get(metric, metric.replace("_", " "))
    return label if label.startswith("MQL") else f"{label[0].lower()}{label[1:]}"


def _lane_name(lane: str) -> str:
    return " / ".join(parse_lane_key(lane).values())


def _named(months: list[str], missing: dict) -> str:
    """The months, each with the model lanes the run has no figure for in it."""
    return ", ".join(
        f"{m} ({', '.join(_lane_name(x) for x in missing[m])})" if missing.get(m) else m
        for m in months
    )


def _monthly_note(
    cell: dict, closed: set, ratio: bool = False, missing: dict | None = None
) -> str | None:
    """Why any month of a volume or money cell is null (the source did not yield it), or None when the series is whole.
    `missing` maps a month ahead to the contributing model lanes the run has no figure for in it. `ratio` marks the
    average deal, whose months are null where no deal was won (or expected) or its bookings or wins are incomplete."""
    if cell["monthly"] is None:
        return RATE_MONTHLY_NOTE
    missing = missing or {}
    parts = []
    entries = cell["monthly"]
    sealed = cell["forecast_scope"] and cell["forecast_scope"]["covered_lanes"] == 0
    if cell["actual"] is None:
        parts.append(cell["actual_note"] or "no actual to date")
    elif sealed:  # every lane of the row is one the run does not forecast
        parts.append(cell["forecast_scope"]["note"])
    else:
        gone = [
            e["month"] for e in entries if e["month"] in closed and e["actual"] is None
        ]
        if gone:
            parts.append(
                ("no deal won in " if ratio else "no measured actual for ")
                + ", ".join(gone)
            )
        gone = [
            e["month"]
            for e in entries
            if e["month"] not in closed and e["forecast"] is None
        ]
        if gone and ratio:
            parts.append("no average forecast for " + ", ".join(gone) + ": no deal is expected, or the bookings or won deals are incomplete in the forecast")  # fmt: skip
        elif gone:
            parts.append("the forecast has no figure for " + _named(gone, missing) + ", so the year's forecast is not stated")  # fmt: skip
        elif cell["forecast"] is None:
            parts.append("the forecast has no figure for this row")
    gone = [e["month"] for e in entries if e["plan"] is None]
    if gone:
        parts.append(
            "plan: "
            + (cell["plan_note"] or "the plan does not state " + ", ".join(gone))
        )
    return ". ".join(f"{p[0].upper()}{p[1:]}" for p in parts) or None


def _forecast_scope(src: dict, stage: str, out: list, cover: list) -> dict:
    """The lanes of a row the run never forecasts for `stage`, their actual to date (counted in the row's forecast,
    with nothing further assumed) and the sentence that says so."""
    label = next(label for s, label, *_ in STAGES if s == stage)
    names = ", ".join(_lane_name(x) for x in out)
    actuals = [
        src["actual"].get((stage, "source", _source(x)), (None,))[0] for x in out
    ]
    shown = None if None in actuals else sum(actuals)
    note = (
        f"The forecast does not cover {label} for {names}. Their {shown:g} to date are included and nothing further is assumed."
        if cover
        else f"The forecast does not cover {label} for {names}, and none is assumed."
    )
    return {
        "excluded": [_lane_name(x) for x in out],
        "excluded_actual": shown,
        "covered_lanes": len(cover),
        "note": note,
    }


def _plan_scope(stage: str, out: list, cover: list) -> dict:
    label = next(label for s, label, *_ in STAGES if s == stage)
    names = ", ".join(_lane_name(x) for x in out)
    note = f"The plan does not plan {label} for {names}."
    return {
        "excluded": [_lane_name(x) for x in out],
        "note": note + ("" if cover else " No plan figure is stated."),
    }


def _applies(src: dict, stage: str, lane: str) -> bool:
    """False where the lane's source is marked not applicable for the stage (MQLs of a Sales source)."""
    return not src["actual"].get((stage, "source", _source(lane)), (None, None, False))[
        2
    ]


def plan_lanes(src: dict, stage: str, dims: dict) -> list[str]:
    """The model lanes whose members match `dims` that the plan-inputs run covers for `stage`: lanes the stage does not apply to
    (MQLs of a Sales source) and lanes the run leaves out of the stage are not among them."""
    out = src["out_of_scope"]["plan"].get(stage, ())
    return [
        lane
        for lane in src["ahead"]
        if all(_members(lane)[d] == v for d, v in dims.items())
        and _applies(src, stage, lane)
        and lane not in out
    ]


def plan_volume(src: dict, stage: str, dims: dict) -> float | None:
    """The plan-inputs run's figure for `stage` over the fiscal year, summed over `plan_lanes`: the figure the funnel shows as
    implied for a row of those dimensions. None where no lane remains or a counted lane has no figure: a partial sum is not a plan."""
    return _complete(src["implied"]["year"], plan_lanes(src, stage, dims), stage)[0]


def funnel_block(src: dict, items: list[dict], evidence_ids: set) -> dict:
    """The block from the sources, the bridge's item entries (with their evidence values) and the ids of the evidence views."""
    lanes = list(src["ahead"])
    rows = [row for hierarchy in ORDERS for row in _order_rows(lanes, hierarchy)]
    members = {lane: _members(lane) for lane in lanes}
    plan = _Plan(src["plan_lines"], src["year"], src["to_date"])
    year, closed = list(src["year"]), set(src["to_date"])
    ahead_months = [m for m in year if m not in closed]
    evidence = {
        (i["metric"], _key(parse_lane_key(i["plan_lane"]))): i
        for i in items
        if i["metric"] in EVIDENCED
    }
    kids = defaultdict(list)
    for r in rows:
        kids[r.parent].append(r)
    lane_rows = _lane_table(lanes, items, evidence_ids, src.get("lane_cohorts", {}))
    table = {x["lane"]: x for x in lane_rows}
    window = next((v.get("estimation_window") for i in items if i["metric"] in LANE_FIGURES for v in [evidence_ids.get(i["item_id"]) if hasattr(evidence_ids, "get") else None] if v), None)  # fmt: skip
    cells, gaps = {}, {}
    scope = {k: src.get("out_of_scope", {}).get(k, {}) for k in ("forecast", "plan")}

    def applies(stage: str, lane: str) -> bool:
        return _applies(src, stage, lane)

    def build(row: Row) -> None:
        mine = [
            lane
            for lane in lanes
            if all(members[lane][d] == v for d, v in row.dims.items())
        ]
        built = cells[row.id] = {}
        for stage, label, kind, unit in STAGES:
            cell = {"actual": None, "actual_note": None, "forecast": None, "plan": None, "plan_to_date": None,
                    "plan_basis": None, "plan_note": None, "basis": None, "evidence_id": None,
                    "modeled": None, "modeled_note": None, "not_applicable": False,
                    "monthly": None, "monthly_note": None, "forecast_scope": None, "plan_scope": None,
                    "evidence_scope": None}  # fmt: skip
            actual_by = {}
            if stage in MEASURED:
                where = (stage, row.level, tuple(row.dims.values()))
                value, note, na = src["actual"].get(
                    where, (None, "the query returned no cell", False)
                )
                cell.update(actual=value, actual_note=note, not_applicable=na)
                live = [lane for lane in mine if applies(stage, lane)]
                out_f = [
                    lane for lane in live if lane in scope["forecast"].get(stage, ())
                ]
                out_p = [lane for lane in live if lane in scope["plan"].get(stage, ())]
                cover_f, cover_p = (
                    [x for x in live if x not in out_f],
                    [x for x in live if x not in out_p],
                )
                ahead, _ = _complete(src["ahead"], cover_f, stage)
                if stage == "bookings":
                    cell["forecast"] = ahead
                elif value is not None and ahead is not None:
                    cell["forecast"] = (
                        value + ahead
                    )  # the row's actual already holds the excluded lanes' to date
                if out_f:
                    cell["forecast_scope"] = _forecast_scope(src, stage, out_f, cover_f)
                implied = (
                    *(_complete(src["implied"][when], cover_p, stage)[0] for when in ("year", "to_date")),
                    {m: _complete(src["implied_by_month"][m], cover_p, stage)[0] for m in year},
                )  # fmt: skip
                actual_by = src["actual_monthly"].get(where, {})
                found = {
                    m: _complete(src["ahead_by_month"][m], cover_f, stage)
                    for m in ahead_months
                }
                ahead_by = {m: figure for m, (figure, _) in found.items()}
                gaps[row.id, stage] = {
                    m: lanes_gone for m, (_, lanes_gone) in found.items()
                }
            else:
                found = evidence.get((stage, _key(row.dims)))
                if found is None and stage in LANE_FIGURES:
                    cell.update(
                        _lane_cell(stage, [table[lane] for lane in mine], window)
                    )
                else:
                    cell.update(_evidence_cell(found, stage, evidence_ids))
                implied = (None, None, {})
            below = [{**cells[k.id][stage], "label": k.label} for k in kids[row.id]]
            plan_value, to_date, basis, note, by_month = _plan_cell(
                plan, row, below, stage, stage not in MEASURED, implied
            )
            if unit == "cents" and stage in MEASURED:
                plan_value, to_date = (
                    None if v is None else round(v) for v in (plan_value, to_date)
                )
                by_month = {
                    m: None if v is None else round(v) for m, v in by_month.items()
                }
            if (
                stage in MEASURED
                and out_p
                and (basis == "implied" or (basis == "absent" and not cover_p))
            ):
                cell["plan_scope"] = _plan_scope(stage, out_p, cover_p)
                if basis == "absent":
                    note = cell["plan_scope"]["note"]
            cell.update(
                plan=plan_value,
                plan_to_date=to_date,
                plan_basis=basis,
                plan_note=NO_PLAN_HERE if "aggregate" in cell else note,
            )
            if kind in ("volume", "money"):
                cell["monthly"] = [
                    {"month": m,
                     "actual": actual_by.get(m) if m in closed else None,
                     "plan": by_month.get(m),
                     "forecast": None if m in closed or stage == "average_deal" or (stage != "bookings" and cell["actual"] is None) else ahead_by.get(m)}
                    for m in year
                ]  # fmt: skip
            built[stage] = cell
        _average_deal(built)
        for stage, cell in built.items():
            cell["monthly_note"] = _monthly_note(
                cell, closed, stage == "average_deal", gaps.get((row.id, stage))
            )

    by_dims = {}
    for hierarchy in ORDERS:
        for row in reversed(
            [r for r in rows if r.hierarchy == hierarchy]
        ):  # a row's cells are built after its children's (derived plans sum them); a grain an earlier order built is that cell
            if _key(row.dims) in by_dims:
                cells[row.id] = copy.deepcopy(cells[by_dims[_key(row.dims)]])
            else:
                build(row)
                by_dims[_key(row.dims)] = row.id
    return {
        "window": src["window"],
        "stages": [{"id": s, "label": label, "kind": kind, "unit": unit} for s, label, kind, unit in STAGES],
        "rows": [{"id": r.id, "label": r.label, "level": r.level, "parent": r.parent, "hierarchy": r.hierarchy, "cells": cells[r.id]} for r in rows],
        "records": {"opportunities": src["records"]["opportunities"], "clocks": RECORD_CLOCKS},
        "lanes": lane_rows,
        "evidence_floors": dict(FLOORS),
        **(
            {"facts": src["facts"]["block"], "people": src["facts"]["people"], "campaigns": src["facts"]["campaigns"]}
            if src.get("facts")
            else {}
        ),
    }  # fmt: skip


# ---- the sources ---------------------------------------------------------------------------------------


def _reason(cell) -> str | None:
    if cell.value is not None:
        return None
    if cell.applicability == "not_applicable":
        return "not applicable: the metric is not defined for this member"
    return f"no value ({cell.availability}: {cell.availability_reason})"


GRAINS = (  # each level's grouping; a source group alone is the second order's top row (its key has one member)
    ("total", []),
    ("segment", ["segment"]),
    ("source_group", ["segment", "source.group"]),
    ("source", ["segment", "source"]),
    ("source_group", ["source.group"]),
    (
        "source",
        ["source"],
    ),  # a source across segments: the source first orders' top rows (its key has one member)
)


def _known_at(as_of: date) -> datetime:
    return datetime(as_of.year, as_of.month, as_of.day, 23, 59, 59)


def _store(root, as_of: date):
    return load(rc._folders_through(root, as_of)), load_catalog(rc.CATALOG_PATH)


def _cells(root, as_of: date, start: date, by_month: bool):
    """Each queried stage at every grain over [start, as_of], optionally by month: (metric, level, key, cell)."""
    store, catalog = _store(root, as_of)
    for metric in QUERIED:
        for level, by in GRAINS:
            for c in query(store, catalog, metric, [*by, "month"] if by_month else by, None, (start, as_of), as_of, known_at=_known_at(as_of)):  # fmt: skip
                yield metric, level, tuple(c.key), c


def measured(root, as_of: date, start: date) -> dict:
    """Each additive stage over the window by total, segment, source group and source, from the as-of queries."""
    return {
        (metric, level, key): (c.value, _reason(c), c.applicability == "not_applicable")
        for metric, level, key, c in _cells(root, as_of, start, False)
    }


def measured_monthly(root, as_of: date, start: date, months) -> dict:
    """The same queries by closed month: `{(metric, level, key): {month: value}}`; a month the query lacks is absent."""
    out = defaultdict(dict)
    for metric, level, key, c in _cells(root, as_of, start, True):
        if key[-1] in months:
            out[metric, level, key[:-1]][key[-1]] = c.value
    return dict(out)


def _levels(m: dict):
    return (
        ("total", ()),
        ("segment", (m["segment"],)),
        ("source_group", (m["segment"], m["source.group"])),
        ("source", (m["segment"], m["source"])),
        ("source_group", (m["source.group"],)),
        ("source", (m["source"],)),
    )


def admissions(snapshot, months) -> dict:
    """Opportunities to date at every level: the snapshot's admissions, the measure the forecast continues from. They
    include admitted leads whose opportunity never reached an extract, so they can exceed a created-date count."""
    columns = [i for i, m in enumerate(snapshot.months) if m in months]
    measure = snapshot.admissions
    note = (
        None
        if measure.bound == "exact"
        else f"{measure.bound.replace('_', ' ')}: the model's admissions are not exact"
    )
    out = {}
    for i, lane in enumerate(snapshot.lanes):
        gap = measure.missing is not None and bool(measure.missing[i, columns].any())
        value = None if gap else int(measure.values[i, columns].sum())
        for level, key in _levels(_members(lane)):
            old = out.get(("opportunities_created", level, key), (0, note, False))[0]
            out["opportunities_created", level, key] = (
                None if None in (old, value) else old + value,
                note
                if value is not None
                else "admissions missing for a lane-month in the window",
                False,
            )
    return out


def admissions_monthly(snapshot, months) -> dict:
    """The admissions above by month: `{("opportunities_created", level, key): {month: value}}`; a month in which a lane's
    admissions are missing is null for every row it belongs to."""
    measure, out = snapshot.admissions, {}
    for i, lane in enumerate(snapshot.lanes):
        for p, month in enumerate(snapshot.months):
            if month not in months:
                continue
            gap = measure.missing is not None and bool(measure.missing[i, p])
            value = None if gap else int(measure.values[i, p])
            for level, key in _levels(_members(lane)):
                by = out.setdefault(("opportunities_created", level, key), {})
                old = by.get(month, 0)
                by[month] = None if None in (old, value) else old + value
    return out


def admission_dates(asof) -> dict[str, str]:
    """The day each opportunity is counted on in the snapshot's admissions (so in the monthly actual), by the
    snapshot builder's own rule: the day its demand episode was admitted when the leads and their dispositions can be
    read exactly, else (and for a deal no lead converted into) its CRM creation day."""
    created = {
        opp: str(made)[:10]
        for opp, made in asof._rows(
            "SELECT opportunity_id, created_at FROM asof_opportunity(?, ?) WHERE type = 'New Business'",
            asof.t,
            asof.k,
        )
    }
    episodes = asof._rows(
        """SELECT e.lead_id, e.offer_seq, e.offered_on, e.outcome, e.outcome_at, e.reason_class,
                  l.converted_opportunity_id
           FROM asof_demand_episode(?, ?) e LEFT JOIN asof_lead(?, ?) l ON l.lead_id = e.lead_id
           ORDER BY e.lead_id, e.offer_seq""",
        asof.t, asof.k, asof.t, asof.k,
    )  # fmt: skip
    if _demand_status(asof, episodes)[0] != "exact":
        return created
    converted = {e[6] for e in episodes if e[6] is not None} | {
        r[0]
        for r in asof._rows(
            "SELECT converted_opportunity_id FROM asof_lead(?, ?) WHERE converted_opportunity_id IS NOT NULL",
            asof.t,
            asof.k,
        )
    }
    counted = {opp: day for opp, day in created.items() if opp not in converted}
    for *_, outcome, at, _, opp in episodes:
        if outcome == "admitted" and opp is not None and at is not None:
            counted[opp] = str(at)[:10]
    return counted


def opportunity_records(root, as_of: date, start: date) -> list[dict]:
    store, catalog = _store(root, as_of)
    return admission_records(store, catalog, as_of, start)


def admission_records(store, catalog, as_of: date, start: date) -> list[dict]:
    """The opportunities the evidence layer counts as created over [start, as_of] (its `opportunities_created`
    records), with their state as known at the as-of date: the CRM extract's own fields, never the generator's.
    `created` is the CRM creation day; `counted` the day the snapshot's admissions (and so the monthly actual) count it on.
    `region` is the catalog's (at creation, Unknown kept); `owner` is the opportunity's owner on the day it was counted
    (on its creation day when none was recorded yet, flagged `owner_fallback`; "Unknown" when none ever was)."""
    known_at = _known_at(as_of)
    where = {}
    for c in query(store, catalog, "opportunities_created", ["segment", "source", "region"], None, (start, as_of), as_of, known_at=known_at):  # fmt: skip
        for r in records(store, catalog, c):
            where[r.id] = c.key
    asof = make_asof(store, as_of, known_at)
    found = asof._rows(
        "SELECT opportunity_id, created_at, stage, close_date, amount_cents FROM asof_opportunity(?, ?) WHERE list_contains(?, opportunity_id)",
        asof.t,
        asof.k,
        list(where),
    )
    status, counted = (
        {"Closed Won": "won", "Closed Lost": "lost"},
        admission_dates(asof),
    )
    on_counted = asof.owners_on(
        {
            opp: date.fromisoformat(counted.get(opp) or str(created)[:10])
            for opp, created, *_ in found
        }
    )
    on_created = asof.owners_on(
        {opp: date.fromisoformat(str(created)[:10]) for opp, created, *_ in found}
    )
    attrs = facts_module.opportunity_attributes(store, as_of, known_at)
    out = []
    for opp, created, stage, close, cents in found:
        owner = on_counted.get(opp)
        fallback = owner is None and on_created.get(opp) is not None
        out.append(
            {"id": opp, "segment": where[opp][0], "source": where[opp][1],
             "source_group": SOURCE_GROUP.get(where[opp][1], UNKNOWN), "region": where[opp][2],
                "sourcing_rep": attrs[opp]["sourcing_rep"],
                "campaign": attrs[opp]["campaign"],
             "owner": owner or on_created.get(opp) or UNKNOWN_OWNER,
             **({"owner_fallback": True} if fallback else {}),
             "created": str(created)[:10], "counted": counted.get(opp),
             "status": status.get(stage, "open"), "stage": stage,
             "closed": str(close)[:10] if stage in status and close is not None else None,
             "amount_cents": None if cents is None else int(cents)}
        )  # fmt: skip
    return sorted(out, key=lambda r: (r["created"], r["id"]))


def lane_figures(fc, months) -> dict:
    """Per model lane, the run's expected MQLs, opportunities and wins over `months`, and its bookings in cents
    (measured closed months plus the forecast's). A figure is None unless the run has it for every one of the
    months: a month the run does not cover is not a zero, and a partial sum is not a figure."""
    columns = [p for p, m in enumerate(fc.months) if m in months]
    covered = len(columns) == len(months)
    uncovered = any(m not in fc.months and m not in fc.actual_months for m in months)

    def expected(table, i):
        if table is None or not covered or np.isnan(table[i, columns]).any():
            return None
        return float(table[i, columns].sum())

    return {
        lane: {"mqls": expected(fc.mqls, i), "opportunities_created": expected(fc.admissions, i),
               "won_deals": expected(fc.wins, i),
               "bookings": None if uncovered else sum(_cell_cents(fc, [i], m) for m in months)}
        for i, lane in enumerate(fc.lanes)
    }  # fmt: skip


def out_of_scope(run, roles: dict) -> dict:
    """The lanes the run's own structure leaves out of a stage, as opposed to lanes it fails to cover. MQLs drive only
    a lane whose role is `mql` (the run fills `mqls` for those and leaves NaN elsewhere), so a lane is out of scope for
    MQLs when its declared role is not `mql`, the run does not list it unavailable, and it has no MQL figure in any
    month. A lane of role `mql` that has none, or has some months, is incomplete, never out of scope."""
    if run.mqls is None:
        return {}
    return {
        "mqls": {
            lane
            for i, lane in enumerate(run.lanes)
            if roles[lane] != "mql"
            and lane not in run.unavailable
            and np.isnan(run.mqls[i]).all()
        }
    }


def sources(
    root,
    as_of: date,
    year: list[str],
    to_date: list[str],
    plan_lines,
    forecast,
    implied,
    snapshot,
    roles: dict,
    lane_cohorts: dict | None = None,
) -> dict:
    """What `funnel_block` reads. `roles` is each model lane's declared role (mql, bdr, ae_self, run_rate), from the run's options. `forecast` is the current run (the grid's forecast); `implied` the tie-out's
    run from the plan's inputs; `snapshot` the evidence snapshot whose admissions are the opportunities to date. Months ahead are the run's own months in the fiscal year after the as-of date."""
    first, last = year[0], year[-1]
    start = date(int(first[:4]), int(first[5:]), 1)
    end = date(
        int(last[:4]),
        int(last[5:]),
        calendar.monthrange(int(last[:4]), int(last[5:]))[1],
    )
    full = lane_figures(forecast, year)
    ahead = lane_figures(forecast, [m for m in year if m not in to_date])
    for (
        lane,
        figures,
    ) in ahead.items():  # expected volumes ahead, but bookings for the whole year (measured plus forecast)
        figures["bookings"] = full[lane]["bookings"]
    months_ahead = [m for m in year if m not in to_date]
    store, catalog = _store(root, as_of)
    records_ = admission_records(store, catalog, as_of, start)
    by_month = admissions_monthly(snapshot, to_date)
    admitted = {
        key: values
        for (_, level, key), values in by_month.items()
        if level == "source" and len(key) == 2
    }
    facts = facts_module.read_facts(
        store, catalog, as_of, start, to_date, records_, admitted
    )
    return {
        "window": {"fiscal_year_start": start.isoformat(), "as_of": as_of.isoformat(), "fiscal_year_end": end.isoformat()},
        "year": year,
        "to_date": to_date,
        "actual": {**measured(root, as_of, start), **admissions(snapshot, to_date)},
        "actual_monthly": {**measured_monthly(root, as_of, start, to_date), **admissions_monthly(snapshot, to_date)},
        "ahead": ahead,
        "ahead_by_month": {m: lane_figures(forecast, [m]) for m in months_ahead},
        "implied": {"year": lane_figures(implied, year), "to_date": lane_figures(implied, to_date)},
        "implied_by_month": {m: lane_figures(implied, [m]) for m in year},
        "out_of_scope": {"forecast": out_of_scope(forecast, roles), "plan": out_of_scope(implied, roles)},
        "records": {"opportunities": records_},
        "facts": facts,
        "plan_lines": list(plan_lines),
        "lane_cohorts": lane_cohorts or {},
    }  # fmt: skip
