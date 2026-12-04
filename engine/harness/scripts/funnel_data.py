"""The funnel block of the screen document: segments down, the funnel across, a cell per stage.

`sources` reads what the block needs from a generated company and its runs; `funnel_block` is pure, from
those sources to the block, so every rule is testable on hand-built inputs. Volumes and money are the
evidence layer's as-of queries; rates and medians are the engine's evidence values (the bridge's), never a
new cohort statistic. A cell the engine cannot supply is null with its reason, never zero.
"""

import calendar
from collections import defaultdict
from datetime import date, datetime
from typing import NamedTuple

import numpy as np

from engine.harness.catalog import load_catalog
from engine.harness.contract.keys import parse_lane_key
from engine.harness.evidence import load
from engine.harness.planning.plan_assumptions import SOURCE_GROUP
from engine.harness.planning.tieout import _cell_cents
from engine.harness.query import query
from engine.harness.scripts import report_common as rc

STAGES = (
    ("mqls", "MQLs", "volume", "count"),
    ("mql_to_opportunity", "MQL to opportunity", "rate", "ratio"),
    ("opportunities_created", "Opportunities created", "volume", "count"),
    ("win_rate", "Win rate", "rate", "ratio"),
    ("sales_cycle_median", "Sales cycle (median)", "days", "days"),
    ("won_deals", "Won deals", "volume", "count"),
    ("average_deal", "Average deal", "money", "cents"),
    ("bookings", "Bookings", "money", "cents"),
)
QUERIED = (
    "mqls",
    "won_deals",
    "bookings",
)  # read from the as-of queries; opportunities come from the snapshot
CENSORED = "not shown to date: an in-year figure would be censored (open deals have no outcome yet); see modeled"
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
IMPLIED_BASIS = "implied by the plan's inputs: the tie-out's plan-inputs run, summed over the model lanes in this row"


class Row(NamedTuple):
    id: str
    label: str
    level: str
    parent: str | None
    dims: dict


def _key(dims) -> frozenset:
    return frozenset(dims.items())


def _members(lane: str) -> dict:
    dims = parse_lane_key(lane)
    return {**dims, "source.group": SOURCE_GROUP.get(dims["source"], UNKNOWN)}


def _rows(lanes) -> list[Row]:
    members = [_members(lane) for lane in lanes]
    rows = [Row("total", "Total", "total", None, {})]
    for seg in dict.fromkeys(m["segment"] for m in members):
        mine = [m for m in members if m["segment"] == seg]
        rows.append(Row(seg, seg, "segment", "total", {"segment": seg}))
        for group in dict.fromkeys(m["source.group"] for m in mine):
            gid = f"{seg}/{group}"
            rows.append(
                Row(
                    gid,
                    group,
                    "source_group",
                    seg,
                    {"segment": seg, "source.group": group},
                )
            )
            for source in dict.fromkeys(
                m["source"] for m in mine if m["source.group"] == group
            ):
                rows.append(
                    Row(
                        f"{gid}/{source}",
                        source,
                        "source",
                        gid,
                        {"segment": seg, "source": source},
                    )
                )
    return rows


def _sum(values):
    """The sum of the values present; None when none is."""
    found = [v for v in values if v is not None]
    return sum(found) if found else None


def _over(table: dict, lanes: list, metric: str):
    """One figure summed over the lanes of a row."""
    return _sum(table[lane].get(metric) for lane in lanes)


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
                else f"the plan's {metric} is not one value over the year"
            )
            return one, one, note
        year, to_date = self._summed([s], self.year), self._summed([s], self.to_date)
        stated = sum(m in s for m in self.year)
        note = (
            None
            if year is not None
            else f"stated for {stated} of {len(self.year)} months of the year (a partial sum is not used)"
        )
        return year, to_date, note

    def unmapped(self, metric):
        """(year, to date, lane count) of the lines that name no segment or source, summed as one total."""
        lanes = [
            s for k, s in self.series[metric].items() if {d for d, _ in k} - set(LEVELS)
        ]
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


def _plan_cell(
    plan: _Plan, row: Row, kids: list, metric: str, rate: bool, implied: tuple
):
    """(plan, plan to date, basis, note): stated at this lane; else derived by summing stated lines; else implied."""
    year, to_date, why = plan.stated(metric, row.dims, rate)
    if year is not None or to_date is not None:
        return year, to_date, "stated", None
    if not rate:
        if kids and all(k["plan_basis"] in ("stated", "derived") for k in kids):
            year, to_date = (
                _whole([k[field] for k in kids]) for field in ("plan", "plan_to_date")
            )
            if year is not None or to_date is not None:
                return (
                    year,
                    to_date,
                    "derived",
                    f"sum of the stated {metric} lines: "
                    + " + ".join(k["label"] for k in kids),
                )
        if row.level == "total":
            year, to_date, n = plan.unmapped(metric)
            if year is not None or to_date is not None:
                return (
                    year,
                    to_date,
                    "derived",
                    f"sum of the stated {metric} lines of {n} lanes that name no segment or source (no stated total line)",
                )
        if implied[0] is not None:
            return implied[0], implied[1], "implied", IMPLIED_BASIS
    grain = plan.grain(metric)
    return (
        None,
        None,
        "absent",
        why
        or (
            f"the plan states {metric} only at {grain}"
            if grain
            else f"the plan states no {metric}"
        ),
    )


def _evidence_cell(found: dict | None, stage: str, ids: set) -> dict:
    """A rate or median shows no actual to date (it would be censored); `modeled` is the engine's evidence value
    at the lane the plan states it, the one the forecast uses, else null and why."""
    if found is None:
        return {
            "actual_note": CENSORED,
            "modeled_note": f"the engine states no evidence value for {stage} at this level",
        }
    value = found["evidence_value"]
    field, noun = EVIDENCED[stage]
    return {
        "actual_note": CENSORED,
        "modeled": value,
        "modeled_note": None if value is not None else found["evidence_note"] or "the engine has no evidence value for this lane",
        "basis": None if value is None else {"count": found[field], "noun": noun},
        "evidence_id": found["item_id"] if found["item_id"] in ids else None,
    }  # fmt: skip


def _average_deal(cells: dict) -> None:
    """A row's average deal in each column: its bookings over its won deals (an identity over its own cells, not a
    blend). The plan stays the stated value where the plan states one; elsewhere it is derived the same way."""
    cell, bookings, wins = cells["average_deal"], cells["bookings"], cells["won_deals"]
    over = lambda field: (
        round(bookings[field] / wins[field])
        if bookings[field] is not None and wins[field]
        else None
    )
    cell["actual"], cell["forecast"] = over("actual"), over("forecast")
    cell["actual_note"] = (
        "bookings over deals won"
        if cell["actual"] is not None
        else "no deals won: no average"
    )
    if cell["plan_basis"] == "stated":
        return
    cell["plan"], cell["plan_to_date"] = over("plan"), over("plan_to_date")
    if cell["plan"] is not None or cell["plan_to_date"] is not None:
        cell["plan_basis"], cell["plan_note"] = (
            "derived",
            "plan bookings / plan won deals of this row",
        )


def funnel_block(src: dict, items: list[dict], evidence_ids: set) -> dict:
    """The block from the sources, the bridge's item entries (with their evidence values) and the ids of the evidence views."""
    lanes = list(src["ahead"])
    rows, members = _rows(lanes), {lane: _members(lane) for lane in lanes}
    plan = _Plan(src["plan_lines"], src["year"], src["to_date"])
    evidence = {
        (i["metric"], _key(parse_lane_key(i["plan_lane"]))): i
        for i in items
        if i["metric"] in EVIDENCED
    }
    kids = defaultdict(list)
    for r in rows:
        kids[r.parent].append(r)
    cells = {}
    for row in reversed(
        rows
    ):  # a row's cells are built after its children's: derived plans sum them
        mine = [
            lane
            for lane in lanes
            if all(members[lane][d] == v for d, v in row.dims.items())
        ]
        built = cells[row.id] = {}
        for stage, label, kind, unit in STAGES:
            cell = {"actual": None, "actual_note": None, "forecast": None, "plan": None, "plan_to_date": None,
                    "plan_basis": None, "plan_note": None, "basis": None, "evidence_id": None,
                    "modeled": None, "modeled_note": None, "not_applicable": False}  # fmt: skip
            if stage in MEASURED:
                value, note, na = src["actual"].get(
                    (stage, row.level, tuple(row.dims.values())),
                    (None, "the query returned no cell", False),
                )
                cell.update(actual=value, actual_note=note, not_applicable=na)
                if stage == "bookings":
                    cell["forecast"] = _over(src["ahead"], mine, stage)
                elif value is not None:
                    cell["forecast"] = value + (_over(src["ahead"], mine, stage) or 0)
                implied = tuple(
                    _over(src["implied"][when], mine, stage)
                    for when in ("year", "to_date")
                )
            else:
                cell.update(
                    _evidence_cell(
                        evidence.get((stage, _key(row.dims))), stage, evidence_ids
                    )
                )
                implied = (None, None)
            below = [{**cells[k.id][stage], "label": k.label} for k in kids[row.id]]
            plan_value, to_date, basis, note = _plan_cell(
                plan, row, below, stage, stage not in MEASURED, implied
            )
            if unit == "cents" and stage in MEASURED:
                plan_value, to_date = (
                    None if v is None else round(v) for v in (plan_value, to_date)
                )
            cell.update(
                plan=plan_value, plan_to_date=to_date, plan_basis=basis, plan_note=note
            )
            built[stage] = cell
        _average_deal(built)
    return {
        "window": src["window"],
        "stages": [{"id": s, "label": label, "kind": kind, "unit": unit} for s, label, kind, unit in STAGES],
        "rows": [{"id": r.id, "label": r.label, "level": r.level, "parent": r.parent, "cells": cells[r.id]} for r in rows],
    }  # fmt: skip


# ---- the sources ---------------------------------------------------------------------------------------


def _reason(cell) -> str | None:
    if cell.value is not None:
        return None
    if cell.applicability == "not_applicable":
        return "not applicable: the metric is not defined for this member"
    return f"no value ({cell.availability}: {cell.availability_reason})"


def measured(root, as_of: date, start: date) -> dict:
    """Each additive stage over the window by total, segment, source group and source, from the as-of queries."""
    store, catalog = (
        load(rc._folders_through(root, as_of)),
        load_catalog(rc.CATALOG_PATH),
    )
    known_at = datetime(as_of.year, as_of.month, as_of.day, 23, 59, 59)
    out = {}
    for metric in QUERIED:
        for level, by in (
            ("total", []),
            ("segment", ["segment"]),
            ("source_group", ["segment", "source.group"]),
            ("source", ["segment", "source"]),
        ):
            for c in query(
                store,
                catalog,
                metric,
                by,
                None,
                (start, as_of),
                as_of,
                known_at=known_at,
            ):
                out[metric, level, tuple(c.key)] = (
                    c.value,
                    _reason(c),
                    c.applicability == "not_applicable",
                )
    return out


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
        m = _members(lane)
        gap = measure.missing is not None and bool(measure.missing[i, columns].any())
        value = None if gap else int(measure.values[i, columns].sum())
        for level, key in (("total", ()), ("segment", (m["segment"],)), ("source_group", (m["segment"], m["source.group"])), ("source", (m["segment"], m["source"]))):  # fmt: skip
            old = out.get(("opportunities_created", level, key), (0, note, False))[0]
            out["opportunities_created", level, key] = (
                None if None in (old, value) else old + value,
                note
                if value is not None
                else "admissions missing for a lane-month in the window",
                False,
            )
    return out


def lane_figures(fc, months) -> dict:
    """Per model lane, the run's expected MQLs, opportunities and wins over `months` (None where the lane has none),
    and its bookings in cents (measured closed months plus the forecast's)."""
    columns = [p for p, m in enumerate(fc.months) if m in months]

    def expected(table, i):
        if table is None or not columns or np.isnan(table[i, columns]).all():
            return None
        return float(np.nansum(table[i, columns]))

    return {
        lane: {"mqls": expected(fc.mqls, i), "opportunities_created": expected(fc.admissions, i),
               "won_deals": expected(fc.wins, i), "bookings": sum(_cell_cents(fc, [i], m) for m in months)}
        for i, lane in enumerate(fc.lanes)
    }  # fmt: skip


def sources(
    root,
    as_of: date,
    year: list[str],
    to_date: list[str],
    plan_lines,
    forecast,
    implied,
    snapshot,
) -> dict:
    """What `funnel_block` reads. `forecast` is the current run (the grid's forecast); `implied` the tie-out's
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
    return {
        "window": {"fiscal_year_start": start.isoformat(), "as_of": as_of.isoformat(), "fiscal_year_end": end.isoformat()},
        "year": year,
        "to_date": to_date,
        "actual": {**measured(root, as_of, start), **admissions(snapshot, to_date)},
        "ahead": ahead,
        "implied": {"year": lane_figures(implied, year), "to_date": lane_figures(implied, to_date)},
        "plan_lines": list(plan_lines),
    }  # fmt: skip
