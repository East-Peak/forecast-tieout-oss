// MQL to opportunity by source: one row per source under a row, each its MQLs, opportunities created and their ratio. Pure: no DOM, no I/O.
import { displayLabel, show } from "./funnel-model.js";
import { periodValues } from "./period-model.js";
import { cellsFor, partsOf, recordScope, universe } from "./filter-model.js";
import { axisFor } from "./lane-model.js";

const sum = (list) => list.reduce((n, x) => n + x, 0);

/** The figure column's words: the same ones the volume drawer's by-source figures use for a period. */
const captionFor = (period) => (period.kind === "todate" || period.kind === "full" ? "Actual to date" : "Actual");

/** The row a source's own cell is on: under this row in its own row order where there is one, else the source-first row. */
function targetFor(funnel, u, row, source) {
  const under = funnel.rows.filter((r) => r.level === "source" && r.label === source && r.hierarchy === row.hierarchy && hangsUnder(u, r, row.id));
  const found = under.length === 1 ? under[0] : funnel.rows.find((r) => r.hierarchy === "source-segment" && r.level === "source" && r.label === source);
  return found ? { hierarchy: found.hierarchy, row: found.id } : null;
}

function hangsUnder(u, r, id) {
  for (let p = u.byId.get(r.parent); p; p = u.byId.get(p.parent)) if (p.id === id) return true;
  return false;
}

/**
 * The rows of "Conversion by source": each source's MQLs and opportunities created for the period (what has been
 * counted: the measured part, not a forecast), and `rate`, the second over the first, null where there are no MQLs.
 * Sources with neither are left out, so the rows add up to the row's own cells; `tie` is that sum less the cells.
 * Null for a row that is one source, and where no source has either figure.
 */
export function conversionBySource(funnel, row, stage, period, filters = {}) {
  const u = universe(funnel);
  const limit = recordScope(funnel, row, filters);
  const sources = limit.sources ?? u.sources;
  if (sources.length === 1 && u.sigOf(row).source) return null;
  const segments = new Set(limit.segments ?? u.segments);
  const [mqlsStage, oppsStage] = ["mqls", "opportunities_created"].map((id) => funnel.stages.find((s) => s.id === id));
  const made = sources
    .filter((source) => partsOf(u, segments, new Set([source])).length) // a source the selection has no row for has no figures
    .map((source, i) => {
      const cells = cellsFor(funnel, segments, new Set([source]));
      const [mqls, opportunities] = [mqlsStage, oppsStage].map((s) => periodValues(cells, s, period).value ?? 0);
      return { source, i, mqls, opportunities };
    })
    .filter((x) => x.mqls !== 0 || x.opportunities !== 0)
    .sort((a, b) => b.mqls - a.mqls || a.i - b.i);
  if (!made.length) return null;
  const rates = made.map((x) => (x.mqls > 0 ? x.opportunities / x.mqls : null));
  const some = rates.filter((r) => r !== null);
  const axis = some.length ? axisFor(some) : null;
  const own = [mqlsStage, oppsStage].map((s) => periodValues(row.cells, s, period).value ?? 0);
  const count = (n) => show(n, "count");
  return {
    title: "Conversion by source",
    caption: captionFor(period),
    headers: ["Source", "MQLs", "Opportunities", "Conversion"],
    rows: made.map((x, i) => ({
      name: displayLabel({ label: x.source, level: "source" }),
      mqls: x.mqls,
      opportunities: x.opportunities,
      mqlsText: count(x.mqls),
      opportunitiesText: count(x.opportunities),
      rate: rates[i],
      text: rates[i] === null ? "–" : show(rates[i], "ratio"),
      at: rates[i] === null ? null : ((rates[i] * 100) / axis.max) * 100,
      target: targetFor(funnel, u, row, x.source),
    })),
    axis,
    tie: { mqls: sum(made.map((x) => x.mqls)) - own[0], opportunities: sum(made.map((x) => x.opportunities)) - own[1] },
  };
}

/** The id of the one assumption behind a row that is one source's MQL to opportunity, when the document has a drawer for it. */
export function conversionAssumption(doc, row, filters = {}) {
  const funnel = doc.funnel;
  const u = universe(funnel);
  const limit = recordScope(funnel, row, filters);
  const sources = limit.sources ?? u.sources;
  if (sources.length !== 1) return null;
  const id = funnel.rows.find((r) => r.level === "source" && r.label === sources[0] && r.cells.mql_to_opportunity?.evidence_id)?.cells.mql_to_opportunity.evidence_id;
  return id && (doc.evidence_by_item?.[id] || doc.scenario_by_item?.[id]) ? id : null;
}
