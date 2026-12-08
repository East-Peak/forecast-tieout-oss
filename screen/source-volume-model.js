// A volume or money cell by source: one row per source under the drawer's row, on one scale. Pure: no DOM, no I/O.
import { cellFigures, displayLabel, show } from "./funnel-model.js";
import { periodValues } from "./period-model.js";
import { cellsFor, isFiltered, recordScope, universe } from "./filter-model.js";

const sum = (list) => list.reduce((n, x) => n + x, 0);
const round2 = (n) => Math.round(n * 100) / 100;

/** The stages that add up across sources: counts and money, not the average deal. */
const addsUp = (stage) => (stage.kind === "volume" || stage.kind === "money") && stage.id !== "average_deal";

/** The source rows under a row: the total row's are in the source-first hierarchy, a segment's in the segment-first one. */
function sourceRows(funnel, row) {
  const rows = funnel.rows;
  if (row.level === "total") {
    const total = rows.find((r) => r.hierarchy === "source-segment" && r.level === "total");
    return rows.filter((r) => r.hierarchy === "source-segment" && r.level === "source" && r.parent === total?.id);
  }
  const parent = rows.find((r) => r.id === row.parent);
  if (row.level !== "segment" || parent?.level !== "total") return [];
  const mine = rows.find((r) => r.hierarchy === "segment-source" && r.level === "segment" && r.label === row.label);
  return rows.filter((r) => r.hierarchy === "segment-source" && r.level === "source" && r.parent === mine?.id);
}

/** What the figure column and the verb of the section are called for the period: the same words the drawer's own figures use. */
const headerFor = (period) => (period.kind === "todate" ? "Actual to date" : period.kind === "full" ? "Full-year forecast" : period.hasAhead ? "Forecast" : "Actual");

/**
 * The rows of "<stage> by source". Each row's `actual` is what has closed, `forecast` the figure the period's own cell
 * reads (the forecast where months are ahead, the actual where not), `plan` the period's plan; `bar` is each in percent of
 * `scale`, the largest of any row's figure or plan. `tone` follows the Funnel cell: behind at 5% or more under plan.
 * `tie` is the rows added up less the row's own cell, for actual, forecast and plan. Null where the stage or the row has no sources.
 */
export function sourceVolume(funnel, row, stage, period, filters = {}) {
  if (!addsUp(stage)) return null;
  const found = sourceRows(funnel, row);
  if (!found.length) return null;
  // under page filters each source's cells are those of the selection's deals in that source, built as the grid builds them
  const limit = isFiltered(filters) ? recordScope(funnel, row, filters) : null;
  const all = universe(funnel).segments;
  const cellsOf = (r) => (limit ? cellsFor(funnel, new Set(limit.segments ?? all), new Set([r.label])) : r.cells);
  const wanted = (r) => !limit?.sources || limit.sources.includes(r.label);
  const read = (cells) => {
    const pv = periodValues(cells, stage, period);
    const shown = pv.open && pv.forecast !== null && pv.forecast !== undefined ? pv.forecast : pv.value;
    return { pv, actual: pv.value, shown, plan: pv.plan };
  };
  const made = found
    .filter(wanted)
    .map((r, i) => ({ r, i, cells: cellsOf(r) }))
    .map((x) => ({ ...x, ...read(x.cells) }))
    .filter((x) => (x.actual ?? 0) !== 0 || (x.shown ?? 0) !== 0 || (x.plan ?? 0) !== 0)
    .sort((a, b) => (b.shown ?? 0) - (a.shown ?? 0) || a.i - b.i);
  if (!made.length) return null;
  const scale = Math.max(...made.map((x) => Math.max(x.shown ?? 0, x.plan ?? 0)));
  const at = (n) => round2((n / scale) * 100);
  const rows = made.map(({ r, cells, pv, actual, shown, plan }) => {
    const f = cellFigures(cells[stage.id], stage, period, "source", cells);
    const figure = shown ?? 0;
    const solid = pv.open ? Math.min(actual ?? 0, figure) : figure;
    return {
      name: displayLabel(r),
      implied: plan !== null && cells[stage.id].plan_basis === "implied",
      row: r.id,
      target: { hierarchy: r.hierarchy, row: r.id },
      actual,
      forecast: shown,
      plan,
      text: show(figure, stage.unit),
      vsPlan: f.verdict === "none" ? "" : f.pct,
      tone: f.verdict,
      bar: { solid: at(solid), hatch: at(figure - solid), plan: plan ? at(plan) : null },
    };
  });
  const implied = rows.some((r) => r.implied);
  const own = read(row.cells);
  return {
    title: `${stage.label} by source`,
    implied,
    headers: [headerFor(period), implied ? "vs modeled plan" : "vs plan"],
    scale,
    rows,
    tie: {
      actual: sum(rows.map((r) => r.actual ?? 0)) - (own.actual ?? 0),
      forecast: sum(rows.map((r) => r.forecast ?? 0)) - (own.shown ?? 0),
      plan: sum(rows.map((r) => r.plan ?? 0)) - (own.plan ?? 0),
    },
  };
}
