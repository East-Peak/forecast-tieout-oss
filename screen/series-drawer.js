// The view model of the drawer behind a volume or money cell: the figures for the period, the chart, then the records.
// Pure: no DOM, no I/O.
import { cellDrawer, opportunitiesTable } from "./model.js";
import { figuresDrawer, rowScope, totalLabel } from "./funnel-model.js";
import { seriesView } from "./series-model.js";
import { emptyFilters } from "./deals-model.js";
import { sourceVolume } from "./source-volume-model.js";
import { recordScope, isFiltered, filterChips } from "./filter-model.js";

const RECORD_OPTIONS = {
  won: { id: "won", label: "Won deals" },
  open: { id: "open", label: "Open deals" },
};

/** The records a stage lists, in the order of its tabs; none for MQLs and the average deal. */
const RECORDS = { opportunities_created: ["opps"], won_deals: ["won"], bookings: ["won", "open"] };

/**
 * `opts`: `mode` ("monthly" or "cumulative") and `records` (the open tab). `known` has the evidence ids the document can
 * show, so an average deal with evidence offers the link to it.
 */
export function seriesDrawer(doc, grid, row, stage, period, opts = {}, known = null) {
  const filters = opts.filters ?? {};
  const limit = isFiltered(filters) ? recordScope(doc.funnel, row, filters) : null;
  const own = rowScope(grid, row);
  // under the page's filters the records are the deals of the segments and sources the row stands for there
  const scope = limit ? { ...own, segment: limit.segments?.length === 1 ? limit.segments[0] : own.segment, segments: limit.segments && limit.segments.length > 1 ? limit.segments : null, sources: limit.sources ?? own.sources } : own;
  const base = figuresDrawer(grid, row, stage, period, { filters });
  const cell = row.cells[stage.id];
  const kinds = RECORDS[stage.id] ?? null;
  const current = kinds && (kinds.includes(opts.records) ? opts.records : kinds[0]);
  const tableFor = (kind) => {
    if (kind === "opps") return opportunitiesTable(grid.records.opportunities, scope, period.year);
    const cellKind = kind === "won" ? "closed" : "forecast";
    return cellDrawer(doc, scope.segment, cellKind, { sources: scope.sources, segments: scope.segments, crumb: scope.crumb }).table;
  };
  const composition = stage.id === "bookings" && !scope.sources && !limit ? cellDrawer(doc, scope.segment, "forecast").composition : null;
  return {
    kind: "series",
    title: stage.label,
    subtitle: scope.crumb || totalLabel(row),
    pageFilters: filterChips(filters).map((c) => c.label),
    period,
    boxes: base.boxes,
    scopeNotes: base.scopeNotes,
    notes: base.notes,
    method: base.method,
    chart: seriesView(row.cells, stage, period, opts.mode ?? "monthly"),
    composition,
    stageId: stage.id,
    bySource: sourceVolume(doc.funnel, row, stage, period, filters),
    records: kinds ? { options: kinds.length > 1 ? kinds.map((k) => RECORD_OPTIONS[k]) : [], current, table: tableFor(current) } : null,
    evidenceId: cell.evidence_id && known?.evidence.has(cell.evidence_id) ? cell.evidence_id : null,
  };
}

const slug = (text) => String(text).toLowerCase().replace(/[^a-z0-9]/g, "");

/**
 * The state a table starts in when its drawer opens. Opportunities, won deals and bookings for a quarter or a month open
 * on that period's months (created, or closed), as a filter the person can remove; for the year to date or the full year
 * they open on all of them.
 */
export function openingTable(stageId, period) {
  if (!["opportunities_created", "won_deals", "bookings"].includes(stageId) || period.kind === "todate" || period.kind === "full") return {};
  return { filters: { ...emptyFilters(), month: period.months.map(slug) } };
}
