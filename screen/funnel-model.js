// The funnel grid's view model: the document's funnel block to what the screen draws. Pure: no DOM, no I/O.
import { fmtThousands, fmtValue } from "./model.js";
import { slug, emptyDeals, encodeDeals, readDealsToken, finishDeals, DEAL_WORDS } from "./deals-model.js";
import { normalizeOrder } from "./lane-order.js";
import { periodValues, periodWord, readPeriodWord, resolvePeriod, hierarchyView } from "./period-model.js";
import { ORDERS, DEFAULT_DIMS, dimsWords, readDims, hierarchyOf } from "./orders.js";
import { filterWords, readFilter, liftTableWords, normalizeFilters, shownRows, planKind, NOTHING_MATCHES } from "./filter-model.js";

export { slug };

const MINUS = "−";
const BEHIND_AT = 0.05; // behind plan by this share or more reads as behind
const HIDDEN_BY_DEFAULT = new Set(["mql_to_opportunity", "sales_cycle_median"]);

const IMPLIED = "calculated from the plan's inputs";

/** A lane's name on screen: the source nobody recorded reads as such. */
/** The total row's name: it totals whatever the rows below it are. */
const TOTALS = { segment: "All segments", source_group: "All source groups", source: "All sources" };
export const totalLabel = (row) => (row.selected ? row.label : TOTALS[ORDERS[row.hierarchy ?? "segment"][0]]);

export const displayLabel = (row) => (row.label === "Unknown" && (row.level === "source_group" || row.level === "source") ? "No source recorded" : row.label);

const LEVEL_DEPTH = { total: 0, segment: 1, source_group: 2, source: 3 };
const round1 = (n) => Math.round(n * 10) / 10;

// whole numbers stay whole; a fraction keeps one decimal only below 10
function count(n) {
  if (Number.isInteger(n) || n >= 10) return Math.round(n).toLocaleString("en-US");
  return String(round1(n));
}

export function show(n, unit) {
  return unit === "count" ? count(n) : unit === "cents" ? fmtThousands(n) : fmtValue(n, unit);
}

// the lines under a figure: millions with one decimal, so forecast and plan share a line
const brief = (n, unit) => (unit === "cents" && n >= 1e8 ? `$${(n / 1e8).toFixed(1)}M` : show(n, unit));

const signedPct = (ratio) => {
  const p = Math.round((ratio - 1) * 100);
  return `${p > 0 ? "+" : p < 0 ? MINUS : ""}${Math.abs(p)}%`;
};

// where a CRM rate exists when its row is too coarse to show one
const RATE_GRAIN = { mql_to_opportunity: { depth: 3, name: "source" } };

const SOURCE_FIRST = new Set(["source-segment", "source_group-source-segment"]);

/**
 * A row's level as the grid reads it: a source group with no segment above it is not a source group of a segment, a
 * source across segments is stated by segment, and a segment beneath a source is as fine as a row gets.
 */
export function gridLevel(row) {
  const hierarchy = row.hierarchy ?? "segment";
  if (row.level === "source_group" && hierarchy !== "segment") return "group_top";
  if (SOURCE_FIRST.has(hierarchy)) return row.level === "source" ? "source_top" : row.level === "segment" ? "leaf" : row.level;
  return row.level;
}

const coarserThan = (level, stageId) => {
  if (level === "group_top") return stageId === "mql_to_opportunity" ? "by source" : "by segment";
  if (level === "source_top") return stageId === "mql_to_opportunity" ? "" : "by segment";
  const grain = RATE_GRAIN[stageId];
  return grain && (level === "total" || level === "segment") && LEVEL_DEPTH[level] < grain.depth ? `by ${grain.name}` : "";
};

// ---- where a rate is stated, from the order the grid is in -------------------------------------------------

const GRAIN = { mql_to_opportunity: ["source"] }; // win rate and sales cycle are stated at every row; only a blank says why
const DIM_WORD = { segment: "segment", source_group: "source group", source: "source" };
/** A source belongs to one group, so a row split by source is the same grain with or without its group. */
const grainSet = (dims) => new Set(dims.includes("source") ? dims.filter((d) => d !== "source_group") : dims);

/**
 * What to put in a cell that has no estimate: "by source group" when splitting the rows this order shows reaches the grain
 * the engine states it at, "stated by ..." when none of them does, nothing on a row already at or below that grain.
 */
export function hintFor(row, stageId, dims) {
  const grain = GRAIN[stageId];
  if (!grain) return "";
  const order = ORDERS[row.hierarchy ?? "segment"];
  const depth = row.level === "total" ? 0 : order.indexOf(row.level) + 1;
  const mine = new Set(order.slice(0, depth));
  if (grain.every((d) => mine.has(d))) return "";
  for (let n = depth + 1; n <= dims.length; n++) {
    const reach = grainSet(dims.slice(0, n));
    if (reach.size === grain.length && grain.every((d) => reach.has(d))) return `by ${DIM_WORD[grain.filter((d) => !mine.has(d)).at(-1)]}`;
  }
  return `stated by ${grain.map((d) => DIM_WORD[d]).join(" and ")}`;
}

// a rate or a cycle has no in-year actual (it would be censored); its figure is the engine's modeled value
const isModeled = (stage) => stage.kind === "rate" || stage.kind === "days";
const figureOf = (cell, stage) => (isModeled(stage) ? (cell.modeled ?? null) : cell.actual);
const lowerBound = (cell, stage) => stage.id === "opportunities_created" && cell.actual !== null && !!cell.actual_note;

// ---- scope: what a forecast or a plan leaves out ------------------------------------------------

/** An excluded lane is "Segment / Source"; the source nobody recorded reads as such. */
const lastPart = (label) => label.split(" / ").pop();
const lowerFirst = (text) => (/^[A-Z]{2}/.test(text) ? text : `${text.charAt(0).toLowerCase()}${text.slice(1)}`);
const who = (labels) => {
  const parts = [...new Set(labels.map(lastPart))];
  if (parts.length === 1 && parts[0] === "Unknown" && labels.every((l) => lastPart(l) === "Unknown")) return "with no source recorded";
  const pretty = labels.map((l) => l.split(" / ").join(", "));
  return `for ${pretty.length < 2 ? pretty[0] : `${pretty.slice(0, -1).join(", ")} and ${pretty.at(-1)}`}`;
};

/** Two excluded lanes that differ only in the segment share a signature: the source they have in common. */
const scopeSig = (scope) => (scope?.excluded?.length ? [...new Set(scope.excluded.map(lastPart))].sort().join("|") : null);

/** What the forecast or the plan leaves out, in the page's words, built from the scope's fields (never the data's note). */
export function scopeText(kind, scope, stage) {
  const what = lowerFirst(stage.label);
  const group = who(scope.excluded);
  if (kind === "plan") return `The plan has no ${what} ${group}.`;
  const to = scope.excluded_actual != null ? ` Their ${count(scope.excluded_actual)} to date are counted.` : "";
  return scope.covered_lanes === 0 ? `Not forecast: ${what} ${group}.${to}` : `Excludes future ${what} ${group}.${to}`;
}

/** What a forecast leaves out, as the short line beside the figures: who, and how many of them are counted to date. The sentence is in the disclosure. */
export function scopeShort(scope) {
  const group = who(scope.excluded);
  const name = group === "with no source recorded" ? "No source" : group.replace(/^for /, "");
  return scope.excluded_actual != null ? `${name}: ${count(scope.excluded_actual)} to date` : `${name}: not forecast`;
}

/** The exclusion most rows of a column share, as one note for its header; a kind no row has is null. */
export function columnScope(rows, stage) {
  const pick = (kind, key) => {
    const sigs = rows.map((r) => scopeSig(r.cells[stage.id]?.[key])).filter(Boolean);
    if (!sigs.length) return null;
    const tally = new Map();
    for (const sig of sigs) tally.set(sig, (tally.get(sig) ?? 0) + 1);
    const sig = [...tally].sort((a, b) => b[1] - a[1])[0][0];
    const labels = sig.split("|").map((part) => `X / ${part}`);
    const what = lowerFirst(stage.label);
    const group = who(labels);
    return { sig, text: kind === "plan" ? `The plan has no ${what} ${group}.` : `Excludes future ${what} ${group}. Their counts to date are included.` };
  };
  return { forecast: pick("forecast", "forecast_scope"), plan: pick("plan", "plan_scope") };
}

/** What one cell draws: the figure, its verdict against plan, a bar, and the two lines beneath. `level` is the row's. */
export function cellFigures(cell, stage, period, level = "source", cells = null, hint = undefined) {
  const p = asPeriod(period);
  const sub = p.kind !== "todate" && p.kind !== "full"; // a quarter or a month
  const pv = periodValues(cells ?? { [stage.id]: cell }, stage, p);
  const fmt = (n) => show(n, stage.unit);
  const modeled = isModeled(stage);
  const aheadOnly = sub && !modeled && pv.value === null && pv.forecast !== null; // nothing closed yet: the figure is the forecast
  const value = modeled ? figureOf(cell, stage) : aheadOnly ? pv.forecast : pv.value;
  const has = value !== null;
  const basis = cell.basis ? `${count(cell.basis.count)} ${cell.basis.noun}` : "";
  const hasLine = pv.lineForecast !== null && pv.lineForecast !== undefined;
  // a row the run has no forecast for says so, where a forecast would have shown (not in a closed period, which expects none)
  const noForecast = !modeled && has && !aheadOnly && !hasLine && (!sub || p.hasAhead);
  const notCompared = modeled && has && cell.evidence_scope?.comparable === false; // an estimate over a different basis than its plan: shown, not scored
  const lanes = modeled ? cell.aggregate : null; // an estimate the engine states per lane and the page adds up: no plan at this grain
  const left = lanes ? (has ? `modeled, ${basis}` : "") : notCompared ? (basis ? `modeled, ${basis}` : "modeled") : aheadOnly ? "Forecast" : hasLine ? `Forecast ${brief(pv.lineForecast, stage.unit)}` : noForecast ? "no forecast" : basis;
  const plan = pv.plan;
  const why = !has ? (modeled ? (cell.modeled_note ?? cell.actual_note) : cell.actual_note) ?? cell.plan_note
    : lowerBound(cell, stage) ? cell.actual_note
    : plan === null && sub && !pv.fy ? (cell.monthly_note ?? cell.plan_note)
    : cell.plan_basis === "implied" ? IMPLIED : cell.plan_note;
  const out = {
    text: has ? `${lowerBound(cell, stage) ? "≥" : ""}${fmt(value)}` : "–",
    pct: "",
    verdict: "none",
    bar: null,
    left: has ? left : lanes ? (cell.modeled_note ?? "") : cell.not_applicable ? "" : (hint ?? coarserThan(level, stage.id)),
    right: has && !lanes ? "no plan" : "", // a figure built from lanes has no plan line: the tooltip and drawer say so
    why,
    fy: lanes ? false : pv.fy,
    historical: !!lanes,
    forecastNote: has && (hasLine || aheadOnly) && cell.forecast_scope?.excluded?.length ? scopeText("forecast", cell.forecast_scope, stage) : null,
    forecastSig: has && (hasLine || aheadOnly) ? scopeSig(cell.forecast_scope) : null,
    planNote: has && plan !== null && cell.plan_scope?.excluded?.length ? scopeText("plan", cell.plan_scope, stage) : null,
    planSig: has && plan !== null ? scopeSig(cell.plan_scope) : null,
    noForecastNote: noForecast && cell.forecast_scope?.excluded?.length ? scopeText("forecast", cell.forecast_scope, stage) : null,
  };
  const stated = plan === null ? "no plan" : `${cell.plan_basis === "implied" ? "modeled plan" : "plan"} ${brief(plan, stage.unit)}`;
  if (notCompared) return { ...out, right: stated, why: cell.evidence_scope.comparable_reason ?? out.why };
  if (has && plan === 0) return { ...out, right: stated }; // a plan of zero is a plan; there is no ratio against it
  if (!has || plan === null) return out;
  const open = pv.open;
  const shown = open ? pv.forecast : value;
  const ratio = shown / plan;
  const better = stage.kind === "days" ? 1 - ratio : ratio - 1;
  return {
    ...out,
    pct: signedPct(ratio),
    verdict: better <= -BEHIND_AT + 1e-9 ? "behind" : "ahead",
    bar: { solid: aheadOnly ? 0 : round1(Math.min(100, (value / plan) * 100)), hatch: open ? round1(Math.min(100, (pv.forecast / plan) * 100)) : 0 },
    right: stated,
  };
}

/** A period given as an old word ("todate", "full") or already resolved. */
const asPeriod = (period) => (typeof period === "string" ? { kind: period === "todate" ? "todate" : "full", short: period === "todate" ? "the year to date" : "the full year", name: period === "todate" ? "Year to date" : "Full year", months: [], closed: [], ahead: [] } : period);

/** Where the forecast leans on an estimate that differs from the shown actual: a line for the drawer and hover. */
export function forecastUses(cell, stage) {
  if (stage.id !== "average_deal" || cell.modeled == null) return null;
  return `The forecast uses ${show(cell.modeled, stage.unit)}${cell.basis ? `, estimated from ${count(cell.basis.count)} ${cell.basis.noun}` : ""}`;
}

const STATISTIC = {
  win_rate: { many: "Average of the modeled win rates of the sources in this row, weighted by deals", one: "Modeled win rate of this source" },
  sales_cycle_median: { many: "Average of the modeled median cycles of the sources in this row, weighted by deals", one: "Modeled median cycle of this source" },
};

const laneCounts = (a) => `${count(a.deals)} deals: ${count(a.won)} won, ${count(a.lost)} lost, ${count(a.unresolved)} unresolved`;
const laneLeftOut = (a) => (a.left_out?.deals > 0 ? `${count(a.left_out.deals)} deals with no source are left out` : null);

/** The counts behind a figure built from lanes, what the figure is, and the deals it leaves out, one plain line each. */
export function laneLines(cell, stage) {
  const a = cell.aggregate;
  if (!a) return [];
  const what = STATISTIC[stage.id];
  const figure = cell.modeled != null;
  return [laneCounts(a), figure && what ? (a.single ? what.one : what.many) : null, figure ? HISTORICAL : null, figure ? windowLine(a) : null, laneLeftOut(a)].filter(Boolean);
}

const HISTORICAL = "Historical model estimate that does not change with the period";
const windowLine = (a) => (a.window?.created_after ? `Deals created after ${a.window.created_after} and through ${a.window.created_through}` : null);

/** How a figure built from lanes is made, in two or three sentences without a full stop (the drawer adds it). */
export function laneHow(cell, stage) {
  const a = cell.aggregate;
  const w = a?.window;
  const since = w?.created_after ? `deals created after ${w.created_after} and through ${w.created_through}` : "the deals the estimator was fitted on";
  return [
    `Built from ${since}, with deals still open counted as undecided`,
    "Estimates for sources with few deals also use segment and company history",
    STATISTIC[stage.id]?.[a?.single ? "one" : "many"],
    HISTORICAL,
  ].filter(Boolean);
}

const WINDOW_TEXT = [
  (w) => w.offers_per_mql_months && `MQLs and offers ${w.offers_per_mql_months[0]} to ${w.offers_per_mql_months[1]}${w.offers_per_admission_months ? `, and admissions ${w.offers_per_admission_months[0]} to ${w.offers_per_admission_months[1]}` : ""}`,
  (w) => w.created_after && `deals created ${w.created_after} to ${w.created_through}`,
  (w) => w.closed_after && `deals closed ${w.closed_after} to ${w.closed_through}`,
];

/** What an estimate stands on, in plain sentences: why it is not set against the plan, what it leaves out, the window it was estimated over. */
export function evidenceLines(cell) {
  const scope = cell.evidence_scope;
  if (!scope) return [];
  const lines = [];
  if (scope.comparable === false && scope.comparable_reason) lines.push(`Not compared with the plan: ${scope.comparable_reason}`);
  const byReason = new Map();
  for (const x of scope.excluded ?? []) byReason.set(x.reason, [...(byReason.get(x.reason) ?? []), x.lane.split(" / ").join(", ")]);
  for (const [reason, lanes] of byReason) lines.push(`Leaves out ${lanes.join(" and ")} (${reason}).`);
  const window = scope.window && WINDOW_TEXT.map((f) => f(scope.window)).find(Boolean);
  if (window) lines.push(`Estimated from ${window}.`);
  return lines;
}

const ADDITIVE = new Set(["mqls", "opportunities_created", "won_deals", "bookings"]);
const ABOVE_SHORT = { stated: "Stated target", derived: "Sum of stated targets", implied: "Implied by the plan's inputs" };
const ABOVE = { stated: (row) => `Stated ${LEVEL_NAME[row.level] ?? ""} target`.replace("  ", " "), derived: () => "Sum of the stated lines", implied: () => "Implied by the plan's inputs" };
const BELOW = { stated: "stated lines", derived: "sums of stated lines", implied: "implied by the plan's inputs" };

/**
 * Where a row's annual plan is not the sum of the plans of the rows beneath it in this order (a stated target above plans
 * implied by the plan's inputs), one sentence saying so; null where they add up, or there is nothing to compare.
 */
export function planSumNote(funnel, row, stageId, { short = false } = {}) {
  if (!ADDITIVE.has(stageId)) return null;
  const kids = funnel.rows.filter((r) => r.parent === row.id).map((r) => r.cells[stageId]).filter((c) => !(c.plan === null && c.plan_scope));
  const cell = row.cells[stageId];
  if (!kids.length || cell.plan === null || kids.some((c) => c.plan === null)) return null;
  const sum = kids.reduce((total, c) => total + c.plan, 0);
  if (Math.abs(sum - cell.plan) <= Math.max(kids.length, 1e-6 * Math.abs(cell.plan))) return null;
  const bases = [...new Set(kids.map((c) => c.plan_basis))];
  const below = bases.length === 1 ? BELOW[bases[0]] : "of mixed bases";
  if (short) return ABOVE_SHORT[cell.plan_basis] ?? "Plan";
  return `${ABOVE[cell.plan_basis]?.(row) ?? "Plan"}. It is not the sum of the plans beneath, which are ${below}.`;
}

/** The columns to draw: the funnel's order, with the two secondary stages only when asked for. */
export function visibleStages(funnel, all) {
  return funnel.stages.filter((s) => all || !HIDDEN_BY_DEFAULT.has(s.id));
}

// ---- rows and the drill -------------------------------------------------------------------------

const LEVEL_NAME = { segment: "segment", source_group: "source group", source: "source" };

/** What opening a row splits it by: the level of the rows beneath it, in whichever order the grid is in. */
export const splitName = (funnel, row) => LEVEL_NAME[funnel.rows.find((r) => r.parent === row.id)?.level] ?? "";

const childrenOf = (funnel, id) => funnel.rows.filter((r) => r.parent === id);
const canOpen = (funnel, row) => row.level !== "total" && childrenOf(funnel, row.id).length > 0;

/** The rows to draw, depth first: a lane's children follow it only while it is open and every lane above it is. */
export function funnelRows(funnel, lanes) {
  const open = new Set(lanes);
  const out = [];
  const walk = (row, depth = 0) => {
    const expandable = canOpen(funnel, row);
    const isOpen = expandable && open.has(row.id);
    const what = splitName(funnel, row);
    const name = rowScope(funnel, row).crumb;
    const tip = !expandable ? null : isOpen ? `Hide the ${what}s of ${name}` : `Split ${name} by ${what}`;
    const planNotes = Object.fromEntries([...ADDITIVE].map((id) => [id, planSumNote(funnel, row, id)]).filter(([, note]) => note));
    out.push({ ...row, indent: Math.max(0, depth - 1), expandable, open: isOpen, tip, planNotes });
    if (row.level === "total" || (expandable && open.has(row.id))) childrenOf(funnel, row.id).forEach((c) => walk(c, depth + 1));
  };
  funnel.rows.filter((r) => r.parent === null).forEach(walk);
  return out;
}

const below = (funnel, id) => childrenOf(funnel, id).flatMap((c) => [c.id, ...below(funnel, c.id)]);

/** Open a lane, or close it and everything under it. A lane with nothing under it stays as it was. */
export function toggleLane(funnel, lanes, id) {
  const row = funnel.rows.find((r) => r.id === id);
  if (!row || !canOpen(funnel, row)) return lanes;
  if (!lanes.includes(id)) return [...lanes, id];
  const gone = new Set([id, ...below(funnel, id)]);
  return lanes.filter((l) => !gone.has(l));
}

/** "Split by": open every lane at the shallowest level that still has closed lanes. */
export function splitNext(funnel, lanes) {
  const closed = funnelRows(funnel, lanes).filter((r) => r.expandable && !r.open);
  if (!closed.length) return lanes;
  const depth = Math.min(...closed.map((r) => r.indent));
  return [...lanes, ...closed.filter((r) => r.indent === depth).map((r) => r.id)];
}

/** The path above the grid: the row split, then one chip per open lane; the last one carries the highlighter. */
export function drillChips(funnel, lanes) {
  const open = funnelRows(funnel, lanes).filter((r) => r.open);
  const byId = new Map(funnel.rows.map((r) => [r.id, r]));
  const name = (r) => (byId.get(r.parent)?.level !== "total" ? `${byId.get(r.parent).label}, ${displayLabel(r)}` : displayLabel(r));
  const chips = [{ id: null, label: "Segment" }, ...open.map((r) => ({ id: r.id, label: `${name(r)} by ${splitName(funnel, r)}` }))];
  return chips.map((c, i) => ({ ...c, last: i === chips.length - 1 }));
}

// ---- state in the URL hash ----------------------------------------------------------------------
// A plain name, letters, digits and hyphens: "lanes-enterprise-cell-enterprise-bookings-todate".

const WORDS = new Set(["lanes", "order", "cell", "filter", "todate", "period", "rows", "columns", "cumulative", "deals", "assumptions", "checks", "deal", "flow", "drill", ...DEAL_WORDS]);
const VIEWS = ["deals", "assumptions", "checks"];

/** A lane's word in the hash: its id's letters and digits, less the order's own prefix (the first two orders' ids keep theirs). */
const laneSlug = (row) => slug(row.id.startsWith(`${row.hierarchy}:`) ? row.id.slice(row.hierarchy.length + 1) : row.id);

export function encodeHash({ lanes, cell, period, all, view, deals = emptyDeals(), chart = "monthly", hierarchy = "segment", dims = ORDERS[hierarchy], order = [], filters = {}, deal = null, flow = "count", basis = "created", drill = null }, funnel) {
  const shown = hierarchyView(funnel, hierarchy, dims.length);
  const slugOf = (id) => laneSlug(shown.rows.find((r) => r.id === id) ?? { id, hierarchy });
  const laneOrder = normalizeOrder(shown, order);
  const words = dimsWords(dims);
  const early = words[1] === "sourcegroup"; // the old link word keeps its old place; the others come last, where no deals filter can run into them
  const parts = [
    ...(VIEWS.includes(view) ? [view] : []),
    ...(early ? words : []),
    ...(lanes.length ? ["lanes", ...lanes.map(slugOf)] : []),
    ...(laneOrder.length ? ["order", ...laneOrder.map(slugOf)] : []),
    ...(cell ? ["cell", slugOf(cell.row), slug(cell.stage)] : []),
    ...(view === "deals" ? encodeDeals(deals) : []),
    ...periodWord(period),
    ...(all ? ["columns"] : []),
    ...(chart === "cumulative" ? ["cumulative"] : []),
    ...(flow === "dollars" && view === "funnel" ? ["flow", "dollars"] : []), // the Opportunity flow's measure; deals is the one at rest
    ...(basis === "closed" && view === "funnel" ? ["basis", "closed"] : []), // the flow's basis; created is the one at rest
    ...(drill && view === "funnel" ? ["drill", drill] : []), // the figure of the Opportunity flow whose deals the drawer lists
    ...filterWords(normalizeFilters(funnel, filters)),
    ...(early ? [] : words),
    ...(deal ? ["deal", deal] : []),
  ];
  return parts.join("-");
}

export function decodeHash(hash, funnel) {
  const tokens = hash.replace(/^#/, "").split("-");
  const at = tokens.indexOf("rows");
  const dims = at >= 0 ? readDims(tokens, at).dims : [...DEFAULT_DIMS];
  const hierarchy = hierarchyOf(dims);
  const rowList = hierarchyView(funnel, hierarchy, dims.length).rows;
  const rows = new Map(rowList.map((r) => [laneSlug({ ...r, hierarchy: r.hierarchy ?? hierarchy }), r]));
  const stages = new Map(funnel.stages.map((s) => [slug(s.id), s.id]));
  const state = { lanes: [], cell: null, period: "full", all: false, view: "funnel", deals: emptyDeals(), chart: "monthly", hierarchy, dims, order: [], filters: {} };
  for (let i = 0; i < tokens.length; i++) {
    const word = tokens[i];
    if (VIEWS.includes(word)) state.view = word;
    else if (word === "todate") state.period = "todate";
    else if (word === "rows") i += readDims(tokens, i).used;
    else if (word === "period") {
      if (funnel.window && readPeriodWord(tokens, i, funnel.window)) state.period = resolvePeriod(funnel.window, tokens[++i]).id;
    }
    else if (word === "columns") state.all = true;
    else if (word === "filter") {
      const read = readFilter(funnel, tokens, i);
      state.filters = read.filters;
      i += read.used;
    }
    else if (word === "order") {
      while (i + 1 < tokens.length && !WORDS.has(tokens[i + 1])) {
        const row = rows.get(tokens[++i]);
        if (row) state.order.push(row.id);
      }
    }
    else if (word === "cumulative") state.chart = "cumulative";
    else if (word === "flow") {
      if (tokens[i + 1] === "dollars") state.flow = tokens[++i];
    }
    else if (word === "basis" && !tokens.some((t) => VIEWS.includes(t))) {
      if (tokens[i + 1] === "closed") state.basis = tokens[++i]; // the Funnel's own; the deals view's basis word is the Build tab's
    }
    else if (word === "drill") {
      if (tokens[i + 1]) state.drill = tokens[++i]; // a figure's word, even one ("won") that is also a word of the deals page
    }
    else if (word === "deal") {
      if (tokens[i + 1] && !WORDS.has(tokens[i + 1])) state.deal = tokens[++i];
    }
    else if (word === "lanes") {
      while (i + 1 < tokens.length && !WORDS.has(tokens[i + 1])) {
        const row = rows.get(tokens[++i]);
        if (row && !state.lanes.includes(row.id)) state.lanes.push(row.id);
      }
    } else if (word === "cell") {
      const row = rows.get(tokens[i + 1]);
      const stage = stages.get(tokens[i + 2]);
      if (row && stage) state.cell = { row: row.id, stage };
      i += 2;
    } else {
      const used = readDealsToken(state.deals, tokens, i, WORDS);
      if (used > 0) i += used;
    }
  }
  const tableWords = { segment: state.deals.filters.segment, source: state.deals.filters.source };
  state.deals = finishDeals(state.deals);
  state.filters = liftTableWords(funnel, state.filters, tableWords); // an older link's table words are the page filter now
  state.deals = { ...state.deals, filters: { ...state.deals.filters, segment: [], source: [] } };
  const byId = new Map(rowList.map((r) => [r.id, r]));
  const shown = shownRows(funnel, hierarchy, dims.length, state.filters);
  const visible = new Set(shown.map((r) => r.id));
  const shownById = new Map(shown.map((r) => [r.id, r]));
  state.lanes = state.lanes.filter((id) => visible.has(id) && shown.some((r) => r.parent === id)); // a lane opens only where there is something under it
  if (state.cell && !visible.has(state.cell.row)) state.cell = null;
  if (state.cell) {
    // a cell is drawn only inside open lanes: open the ones above it
    for (let p = shownById.get(shownById.get(state.cell.row).parent); p && p.level !== "total"; p = shownById.get(p.parent)) {
      if (!state.lanes.includes(p.id)) state.lanes.push(p.id);
    }
  }
  state.order = normalizeOrder({ rows: shown }, state.order);
  const order = rowList.map((r) => r.id);
  state.lanes.sort((x, y) => order.indexOf(x) - order.indexOf(y));
  return state;
}

// ---- which drawer a cell opens ------------------------------------------------------------------

/** The segment a lane sits under, the path to it, and (below a segment) the source names whose deals it counts. */
export function rowScope(funnel, row) {
  const byId = new Map(funnel.rows.map((r) => [r.id, r]));
  const chain = [];
  for (let r = row; r && r.level !== "total"; r = byId.get(r.parent)) chain.unshift(r);
  const below = (id) => funnel.rows.filter((r) => r.parent === id).flatMap((r) => (r.level === "source" ? [r.label] : below(r.id)));
  const grouped = chain.some((r) => r.level === "source_group" || r.level === "source");
  const source = chain.find((r) => r.level === "source");
  const sources = source ? [source.label] : grouped ? below(row.id) : null;
  return { segment: chain.find((r) => r.level === "segment")?.label ?? "Total", crumb: chain.map(displayLabel).join(" › "), sources };
}

const VOLUME_STAGES = new Set(["mqls", "opportunities_created", "won_deals", "average_deal", "bookings"]);

/** `known` holds what the document can show: the evidence ids it has views for. Every volume and money cell has months to draw. */
export function drawerFor(row, stageId, known) {
  if (VOLUME_STAGES.has(stageId)) return { kind: "series" };
  const cell = row.cells[stageId];
  if (cell.evidence_id && known.evidence.has(cell.evidence_id)) return { kind: "item", id: cell.evidence_id };
  return { kind: "figures" };
}

// ---- the sentence -----------------------------------------------------------------------------


/** One sentence on bookings against plan for the period: the forecast or the actual, the plan (modeled under a source filter), how far apart. */
export function headline(funnel, period, selection = null, filters = {}) {
  const p = asPeriod(period);
  const bookings = funnel.stages.find((s) => s.id === "bookings");
  const total = funnel.rows.find((r) => r.level === "total");
  if (total.cells.bookings.actual_note === NOTHING_MATCHES) return NOTHING_MATCHES;
  const t = cellFigures(total.cells.bookings, bookings, p, "total", total.cells);
  const pv = periodValues(total.cells, bookings, p);
  const held = pv.open ? pv.forecast : pv.value;
  const sub = p.kind !== "todate" && p.kind !== "full";
  const named = sub ? ` in ${p.short}` : "";
  const who = selection ? ` for ${selection}` : "";
  const label = `Bookings${p.kind === "todate" ? " to date" : ""}${who}${p.kind === "todate" ? "" : named}`;
  const lead = `${label}: ${p.kind !== "todate" && pv.open ? `${show(held, "cents")} forecast` : `${t.text} actual`}`;
  if (t.verdict === "none") return `${lead}, no ${p.kind === "todate" ? "plan to date" : sub ? `plan for ${p.short}` : "annual plan"}${selection ? " for this selection" : ""}`;
  const share = Math.abs(Math.round((held / pv.plan - 1) * 100));
  const standing = share === 0 ? "on plan" : `${share}% ${held < pv.plan ? "behind" : "ahead"}`;
  const word = planKind(filters, total.cells.bookings) === "modeled" ? "modeled plan" : "plan"; // the Overview's rule: a plan by source is the model's
  return `${lead} vs ${show(pv.plan, "cents")} ${word}, ${standing}`;
}

/**
 * The legend's labels. A sub-year period is named once (`period`) and the items are bare; what the period has none of is
 * left out: no forecast item where every month is closed, no actual item where none is.
 */
export function legendLabels(period) {
  const p = asPeriod(period);
  if (p.kind === "todate") return { period: null, actual: "Actual to date", forecast: "Forecast", plan: "Plan to date" };
  if (p.kind === "full") return { period: null, actual: "Actual to date", forecast: "Annual forecast", plan: "Annual plan" };
  return { period: p.short, actual: p.closed.length ? "Actual" : null, forecast: p.ahead.length ? "Forecast" : null, plan: "Plan" };
}

// ---- the values behind a cell -------------------------------------------------------------------

/** A row at source grain: a source group or a source, or a segment beneath a source; its plan is the model's whatever the filter. */
const atSource = (row) => row.level === "source_group" || row.level === "source" || (row.level === "segment" && SOURCE_FIRST.has(row.hierarchy ?? "segment"));

/** Whether the plan of a row's cell is the model's: a plan by source is, so a row at source grain or a filter naming a source says so. */
const modeledPlan = (filters, row, cell) => planKind(atSource(row) ? { ...filters, source: filters.source ?? [row.label] } : filters, cell) === "modeled";

/** Every value behind a cell, one line each: what hover shows, and what a screen reader hears. The page's `filters` name the plan's kind. */
export function cellTitle(funnel, row, stage, period, filters = {}) {
  const p = asPeriod(period);
  const cell = row.cells[stage.id];
  const fmt = (n) => show(n, stage.unit);
  const parent = funnel.rows.find((r) => r.id === row.parent);
  const where = row.level === "source_group" && parent && parent.level !== "total" ? `${parent.label}, ${displayLabel(row)}` : displayLabel(row);
  const lines = [`${where}: ${stage.label}`];
  const sub = p.kind !== "todate" && p.kind !== "full";
  const pv = periodValues(row.cells, stage, p);
  const value = isModeled(stage) ? figureOf(cell, stage) : pv.value;
  if (value === null && !(sub && pv.forecast !== null)) {
    const why = isModeled(stage) ? (cell.modeled_note ?? cell.actual_note) : cell.actual_note;
    return [...lines, `Unavailable: ${why ?? cell.plan_note ?? "no value at this level"}`, ...laneLines(cell, stage)];
  }
  const basis = cell.basis ? ` (${count(cell.basis.count)} ${cell.basis.noun})` : "";
  const note = cell.actual_note && !isModeled(stage) ? ` (${cell.actual_note})` : "";
  const when = sub ? ` ${p.short}` : "";
  if (isModeled(stage)) lines.push(`Estimate ${fmt(value)}${basis}`);
  else if (value !== null) lines.push(`Actual${sub ? when : " to date"} ${lowerBound(cell, stage) ? "≥" : ""}${fmt(value)}${note}`);
  if (pv.forecast !== null && pv.forecast !== undefined) lines.push(`${sub ? "Forecast" : "Annual forecast"}${when} ${fmt(pv.forecast)}`);
  else if (!sub && cell.forecast !== null) lines.push(`Annual forecast ${fmt(cell.forecast)}`);
  const modeled = modeledPlan(filters, row, cell);
  const plan = modeled ? "Modeled plan" : "Plan";
  const name = isModeled(stage) ? plan : p.kind === "todate" ? `${plan} to date` : sub ? `${plan}${when}` : modeled ? "Modeled annual plan" : "Annual plan";
  if (isModeled(stage)) lines.push(...laneLines(cell, stage));
  lines.push(pv.plan === null ? (cell.aggregate ? "No plan at this level of detail" : `No plan${cell.plan_note ? `: ${cell.plan_note}` : ""}`) : `${name} ${fmt(pv.plan)}${cell.plan_basis === "implied" ? ` (${IMPLIED})` : ""}`);
  const sum = planSumNote(funnel, row, stage.id);
  if (sum) lines.push(sum);
  if (pv.fy && !cell.aggregate) lines.push("A full-year figure with no monthly values");
  const uses = forecastUses(cell, stage);
  return [...lines, ...(uses ? [uses] : []), ...evidenceLines(cell)];
}

/** A drawer note as a sentence: capitalized, with no full stop (the drawer adds it). */
const sentence = (note) => {
  const text = note.replace(/\.$/, "");
  return `${text.charAt(0).toUpperCase()}${text.slice(1)}`;
};

// ---- the drawer for a cell with nothing further behind it ----------------------------------------

/** The figures of one cell, for the drawer that has no deals or evidence to open. */
export function figuresDrawer(funnel, row, stage, period, { counts = true, filters = {} } = {}) {
  const p = asPeriod(period);
  const cell = row.cells[stage.id];
  const fmt = (n) => show(n, stage.unit);
  const byId = new Map(funnel.rows.map((r) => [r.id, r]));
  const path = [];
  for (let r = row; r && r.level !== "total"; r = byId.get(r.parent)) path.unshift(displayLabel(r));
  const sub = p.kind !== "todate" && p.kind !== "full";
  const toDate = p.kind === "todate";
  const pv = periodValues(row.cells, stage, p);
  const plan = pv.plan;
  const implied = cell.plan_basis === "implied" && plan !== null;
  const when = sub ? ` ${p.short}` : "";
  const modeled = plan !== null && modeledPlan(filters, row, cell);
  const planLabel = modeled ? (toDate ? "Modeled plan YTD" : "Modeled plan") : toDate ? "Plan to date" : sub ? "Plan" : "Annual plan";
  const value = isModeled(stage) ? figureOf(cell, stage) : pv.value;
  const forecast = pv.forecast ?? (sub ? null : cell.forecast);
  const boxes = [
    ...(value === null ? [] : [{ label: isModeled(stage) ? "Estimate" : sub ? "Actual" : "Actual to date", text: `${lowerBound(cell, stage) ? "≥" : ""}${fmt(value)}` }]),
    ...(forecast === null ? [] : [{ label: sub ? "Forecast" : "Annual forecast", text: fmt(forecast), ...(cell.forecast_scope?.excluded?.length ? { note: scopeText("forecast", cell.forecast_scope, stage) } : {}) }]),
    { label: planLabel, text: plan === null ? (cell.aggregate ? "No plan at this level of detail" : "Not stated") : fmt(plan), ...(plan === null ? { absent: true } : {}), ...(plan !== null && cell.plan_scope?.excluded?.length ? { note: scopeText("plan", cell.plan_scope, stage) } : {}) },
  ];
  const scopeNotes = forecast !== null && cell.forecast_scope?.excluded?.length ? [scopeShort(cell.forecast_scope)] : [];
  const scopeSentences = [...new Set(boxes.map((b) => b.note).filter(Boolean))];
  const first = isModeled(stage) ? cell.modeled_note : cell.actual_note;
  const a = cell.aggregate;
  // what stays beside the figures: the counts, what is left out, what the forecast leans on, and why there is no figure.
  // Everything that explains how a figure is made or defined goes behind the drawer's one disclosure.
  const tidy = (list) => list.filter(Boolean).map(sentence);
  const notes = tidy([value === null ? first : null, ...(a ? [counts ? laneCounts(a) : null, laneLeftOut(a)] : []), ...(a && value !== null && cell.modeled != null ? [HISTORICAL] : []), forecastUses(cell, stage), planSumNote(funnel, row, stage.id, { short: true }), ...evidenceLines(cell)]);
  const method = tidy([value === null ? null : first, ...(a && value !== null ? laneHow(cell, stage).filter((x) => x !== HISTORICAL) : []), implied || a ? null : sub && plan === null ? (cell.monthly_note ?? cell.plan_note) : cell.plan_note, ...scopeSentences, planSumNote(funnel, row, stage.id)]);
  const unit = stage.unit;
  const seen = a?.lanes.filter((x) => x.deals > 0) ?? []; // a source with no deals has no weight: it only borrows its segment's value
  const lanes = seen.length ? { title: "Sources in this row", head: ["Source", "Deals", stage.label], rows: seen.map((x) => [x.lane, count(x.deals), show(x.value, unit)]) } : null;
  return { crumb: path.join(" › ") || totalLabel(row), title: stage.label, period: p, boxes, scopeNotes, notes, method, lanes };
}
