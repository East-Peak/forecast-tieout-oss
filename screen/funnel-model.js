// The funnel grid's view model: the document's funnel block to what the screen draws. Pure: no DOM, no I/O.
import { fmtThousands, fmtValue } from "./model.js";
import { slug, emptyDeals, encodeDeals, readDealsToken, finishDeals, DEAL_WORDS } from "./deals-model.js";

export { slug };

const MINUS = "−";
const BEHIND_AT = 0.05; // behind plan by this share or more reads as behind
const HIDDEN_BY_DEFAULT = new Set(["mql_to_opportunity", "sales_cycle_median"]);

const IMPLIED = "what the plan's own inputs imply";

/** A lane's name on screen: the source nobody recorded reads as such. */
export const displayLabel = (row) => (row.label === "Unknown" && (row.level === "source_group" || row.level === "source") ? "No source recorded" : row.label);

const LEVEL_DEPTH = { total: 0, segment: 1, source_group: 2, source: 3 };
const round1 = (n) => Math.round(n * 10) / 10;

// whole numbers stay whole; a fraction keeps one decimal only below 10
function count(n) {
  if (Number.isInteger(n) || n >= 10) return Math.round(n).toLocaleString("en-US");
  return String(round1(n));
}

function show(n, unit) {
  return unit === "count" ? count(n) : unit === "cents" ? fmtThousands(n) : fmtValue(n, unit);
}

// the lines under a figure: millions with one decimal, so forecast and plan share a line
const brief = (n, unit) => (unit === "cents" && n >= 1e8 ? `$${(n / 1e8).toFixed(1)}M` : show(n, unit));

const signedPct = (ratio) => {
  const p = Math.round((ratio - 1) * 100);
  return `${p > 0 ? "+" : p < 0 ? MINUS : ""}${Math.abs(p)}%`;
};

// where a CRM rate exists when its row is too coarse to show one
const RATE_GRAIN = { mql_to_opportunity: { depth: 3, name: "source" }, win_rate: { depth: 2, name: "source group" }, sales_cycle_median: { depth: 2, name: "source group" } };

const coarserThan = (level, stageId) => {
  const grain = RATE_GRAIN[stageId];
  return grain && (level === "total" || level === "segment") && LEVEL_DEPTH[level] < grain.depth ? `by ${grain.name}` : "";
};

// a rate or a cycle has no in-year actual (it would be censored); its figure is the engine's modeled value
const isModeled = (stage) => stage.kind === "rate" || stage.kind === "days";
const figureOf = (cell, stage) => (isModeled(stage) ? (cell.modeled ?? null) : cell.actual);
const lowerBound = (cell, stage) => stage.id === "opportunities_created" && cell.actual !== null && !!cell.actual_note;

/** What one cell draws: the figure, its verdict against plan, a bar, and the two lines beneath. `level` is the row's. */
export function cellFigures(cell, stage, period, level = "source") {
  const toDate = period === "todate";
  const plan = toDate ? cell.plan_to_date : cell.plan;
  const fmt = (n) => show(n, stage.unit);
  const value = figureOf(cell, stage);
  const has = value !== null;
  const forecast = cell.forecast;
  const open = forecast !== null && !toDate; // a forecast is held against the plan for the year
  const basis = cell.basis ? `${count(cell.basis.count)} ${cell.basis.noun}` : "";
  const left = forecast !== null ? `fcst ${brief(forecast, stage.unit)}` : basis;
  const why = !has ? (isModeled(stage) ? (cell.modeled_note ?? cell.actual_note) : cell.actual_note) ?? cell.plan_note
    : lowerBound(cell, stage) ? cell.actual_note
    : cell.plan_basis === "implied" ? IMPLIED : cell.plan_note;
  const out = {
    text: has ? `${lowerBound(cell, stage) ? "≥" : ""}${fmt(value)}` : "–",
    pct: "",
    verdict: "none",
    bar: null,
    left: has ? left : cell.not_applicable ? "" : coarserThan(level, stage.id),
    right: has ? "no plan" : "",
    why,
  };
  if (!has || plan === null || plan === 0) return out;
  const ratio = (open ? forecast : value) / plan;
  const better = stage.kind === "days" ? 1 - ratio : ratio - 1;
  return {
    ...out,
    pct: signedPct(ratio),
    verdict: better <= -BEHIND_AT + 1e-9 ? "behind" : "ahead",
    bar: { solid: round1(Math.min(100, (value / plan) * 100)), hatch: open ? round1(Math.min(100, (forecast / plan) * 100)) : 0 },
    right: `plan ${brief(plan, stage.unit)}`,
  };
}

/** Where the forecast leans on an estimate that differs from the shown actual: a line for the drawer and hover. */
export function forecastUses(cell, stage) {
  if (stage.id !== "average_deal" || cell.modeled == null) return null;
  return `The forecast uses ${show(cell.modeled, stage.unit)}${cell.basis ? `, estimated from ${count(cell.basis.count)} ${cell.basis.noun}` : ""}`;
}

/** The columns to draw: the funnel's order, with the two secondary stages only when asked for. */
export function visibleStages(funnel, all) {
  return funnel.stages.filter((s) => all || !HIDDEN_BY_DEFAULT.has(s.id));
}

// ---- rows and the drill -------------------------------------------------------------------------

const SPLIT_NAME = { segment: "source group", source_group: "source" };

const childrenOf = (funnel, id) => funnel.rows.filter((r) => r.parent === id);
const canOpen = (funnel, row) => row.level !== "total" && childrenOf(funnel, row.id).length > 0;

/** The rows to draw, depth first: a lane's children follow it only while it is open and every lane above it is. */
export function funnelRows(funnel, lanes) {
  const open = new Set(lanes);
  const out = [];
  const walk = (row) => {
    const expandable = canOpen(funnel, row);
    const isOpen = expandable && open.has(row.id);
    const what = SPLIT_NAME[row.level];
    const name = lanePath(funnel, row).crumb;
    const tip = !expandable ? null : isOpen ? `Hide the ${what}s of ${name}` : `Split ${name} by ${what}`;
    out.push({ ...row, indent: Math.max(0, LEVEL_DEPTH[row.level] - 1), expandable, open: isOpen, tip });
    if (row.level === "total" || (expandable && open.has(row.id))) childrenOf(funnel, row.id).forEach(walk);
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
  const level = Math.min(...closed.map((r) => LEVEL_DEPTH[r.level]));
  return [...lanes, ...closed.filter((r) => LEVEL_DEPTH[r.level] === level).map((r) => r.id)];
}

/** The path above the grid: the row split, then one chip per open lane; the last one carries the highlighter. */
export function drillChips(funnel, lanes) {
  const open = funnelRows(funnel, lanes).filter((r) => r.open);
  const byId = new Map(funnel.rows.map((r) => [r.id, r]));
  const name = (r) => (r.level === "source_group" ? `${byId.get(r.parent).label}, ${displayLabel(r)}` : displayLabel(r));
  const chips = [{ id: null, label: "Segment" }, ...open.map((r) => ({ id: r.id, label: `${name(r)} by ${SPLIT_NAME[r.level]}` }))];
  return chips.map((c, i) => ({ ...c, last: i === chips.length - 1 }));
}

// ---- state in the URL hash ----------------------------------------------------------------------
// A plain name, letters, digits and hyphens: "lanes-enterprise-cell-enterprise-bookings-todate".

const WORDS = new Set(["lanes", "cell", "todate", "columns", "cumulative", "deals", "assumptions", "checks", ...DEAL_WORDS]);
const VIEWS = ["deals", "assumptions", "checks"];

export function encodeHash({ lanes, cell, period, all, view, deals = emptyDeals(), chart = "monthly" }, funnel) {
  const slugOf = (id) => slug(funnel.rows.find((r) => r.id === id)?.id ?? id);
  const parts = [
    ...(VIEWS.includes(view) ? [view] : []),
    ...(lanes.length ? ["lanes", ...lanes.map(slugOf)] : []),
    ...(cell ? ["cell", slugOf(cell.row), slug(cell.stage)] : []),
    ...(view === "deals" ? encodeDeals(deals) : []),
    ...(period === "todate" ? ["todate"] : []),
    ...(all ? ["columns"] : []),
    ...(chart === "cumulative" ? ["cumulative"] : []),
  ];
  return parts.join("-");
}

export function decodeHash(hash, funnel) {
  const tokens = hash.replace(/^#/, "").split("-");
  const rows = new Map(funnel.rows.map((r) => [slug(r.id), r]));
  const stages = new Map(funnel.stages.map((s) => [slug(s.id), s.id]));
  const state = { lanes: [], cell: null, period: "full", all: false, view: "funnel", deals: emptyDeals(), chart: "monthly" };
  for (let i = 0; i < tokens.length; i++) {
    const word = tokens[i];
    if (VIEWS.includes(word)) state.view = word;
    else if (word === "todate") state.period = "todate";
    else if (word === "columns") state.all = true;
    else if (word === "cumulative") state.chart = "cumulative";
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
  state.deals = finishDeals(state.deals);
  const byId = new Map(funnel.rows.map((r) => [r.id, r]));
  if (state.cell) {
    // a cell is drawn only inside open lanes: open the ones above it
    for (let p = byId.get(byId.get(state.cell.row).parent); p && p.level !== "total"; p = byId.get(p.parent)) {
      if (!state.lanes.includes(p.id)) state.lanes.push(p.id);
    }
  }
  const order = funnel.rows.map((r) => r.id);
  state.lanes.sort((x, y) => order.indexOf(x) - order.indexOf(y));
  return state;
}

// ---- which drawer a cell opens ------------------------------------------------------------------

/** The segment a lane sits under, the path to it, and (below a segment) the source names whose deals it counts. */
function lanePath(funnel, row) {
  const byId = new Map(funnel.rows.map((r) => [r.id, r]));
  const chain = [];
  for (let r = row; r && r.level !== "total"; r = byId.get(r.parent)) chain.unshift(r);
  const sources = row.level === "source" ? [row.label] : funnel.rows.filter((r) => r.parent === row.id && r.level === "source").map((r) => r.label);
  return { segment: chain[0]?.label ?? "Total", crumb: chain.map(displayLabel).join(" › "), sources };
}

/** `known` holds what the document can show: the evidence ids it has views for, and the names in its grid. */
export function drawerFor(row, stageId, known, funnel = null) {
  const cell = row.cells[stageId];
  if (cell.evidence_id && known.evidence.has(cell.evidence_id)) return { kind: "item", id: cell.evidence_id };
  const which = stageId === "won_deals" ? "closed" : stageId === "bookings" ? "forecast" : null;
  if (which && funnel && (row.level === "source_group" || row.level === "source")) {
    const { segment, crumb, sources } = lanePath(funnel, row);
    if (known.grid.has(segment)) return { kind: "cell", segment, cell: which, sources, crumb };
  }
  const segment = row.level === "total" ? "Total" : row.level === "segment" ? row.label : null;
  if (which && known.grid.has(segment)) return { kind: "cell", segment, cell: which };
  return { kind: "figures" };
}

// ---- the sentence -----------------------------------------------------------------------------

const list = (names) => (names.length < 2 ? names.join("") : `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`);
const are = (names) => (names.length === 1 ? "is" : "are");

/** One sentence on bookings against plan: the total, then which segments are behind and which are ahead. */
export function headline(funnel, period) {
  const bookings = funnel.stages.find((s) => s.id === "bookings");
  const figures = (row) => cellFigures(row.cells.bookings, bookings, period);
  const total = funnel.rows.find((r) => r.level === "total");
  const t = figures(total);
  const held = period === "todate" ? total.cells.bookings.actual : total.cells.bookings.forecast;
  const lead = period === "todate" ? `Bookings to date are ${t.text}` : `Bookings are forecast at ${show(held, "cents")}`;
  if (t.verdict === "none") return `${lead}${period === "todate" ? "" : " for the year"}; the plan states no figure to hold them against.`;
  const against = period === "todate" ? total.cells.bookings.plan_to_date : total.cells.bookings.plan;
  const share = Math.abs(Math.round((held / against - 1) * 100));
  const standing = share === 0 ? "on plan" : `${share}% ${held < against ? "behind" : "ahead"}`;
  const segments = funnel.rows.filter((r) => r.level === "segment");
  const behind = segments.filter((r) => figures(r).verdict === "behind").map((r) => r.label);
  const ahead = segments.filter((r) => figures(r).verdict === "ahead").map((r) => r.label);
  const split = !behind.length
    ? "every segment is at or above plan"
    : !ahead.length
      ? `${list(behind)} ${are(behind)} behind`
      : `${list(behind)} ${are(behind)} behind, ${list(ahead)} ${are(ahead)} ahead`;
  return `${lead} against a plan of ${show(against, "cents")}, ${standing}; ${split}.`;
}

// ---- the values behind a cell -------------------------------------------------------------------

/** Every value behind a cell, one line each: what hover shows, and what a screen reader hears. */
export function cellTitle(funnel, row, stage, period) {
  const cell = row.cells[stage.id];
  const fmt = (n) => show(n, stage.unit);
  const parent = funnel.rows.find((r) => r.id === row.parent);
  const where = row.level === "source_group" ? `${parent.label}, ${displayLabel(row)}` : displayLabel(row);
  const lines = [`${where}: ${stage.label}`];
  const value = figureOf(cell, stage);
  if (value === null) {
    const why = isModeled(stage) ? (cell.modeled_note ?? cell.actual_note) : cell.actual_note;
    return [...lines, `Not measured: ${why ?? cell.plan_note ?? "no value at this grain"}`];
  }
  const basis = cell.basis ? ` (${count(cell.basis.count)} ${cell.basis.noun})` : "";
  const note = cell.actual_note && !isModeled(stage) ? ` (${cell.actual_note})` : "";
  lines.push(isModeled(stage) ? `Running at, as modeled ${fmt(value)}${basis}` : `Actual to date ${lowerBound(cell, stage) ? "≥" : ""}${fmt(value)}${note}`);
  if (cell.forecast !== null) lines.push(`Forecast for the year ${fmt(cell.forecast)}`);
  const toDate = period === "todate";
  const plan = toDate ? cell.plan_to_date : cell.plan;
  const name = isModeled(stage) ? "Plan" : toDate ? "Plan to date" : "Plan for the year";
  lines.push(plan === null ? `No plan${cell.plan_note ? `: ${cell.plan_note}` : ""}` : `${name} ${fmt(plan)}${cell.plan_basis === "implied" ? ` (${IMPLIED})` : ""}`);
  const uses = forecastUses(cell, stage);
  return uses ? [...lines, uses] : lines;
}

// ---- the drawer for a cell with nothing further behind it ----------------------------------------

/** The figures of one cell, for the drawer that has no deals or evidence to open. */
export function figuresDrawer(funnel, row, stage, period) {
  const cell = row.cells[stage.id];
  const fmt = (n) => show(n, stage.unit);
  const byId = new Map(funnel.rows.map((r) => [r.id, r]));
  const path = [];
  for (let r = row; r && r.level !== "total"; r = byId.get(r.parent)) path.unshift(displayLabel(r));
  const toDate = period === "todate";
  const plan = toDate ? cell.plan_to_date : cell.plan;
  const implied = cell.plan_basis === "implied" && plan !== null;
  const planLabel = implied ? `${IMPLIED[0].toUpperCase()}${IMPLIED.slice(1)}${toDate ? ", to date" : ""}` : toDate ? "Plan to date" : "Plan for the year";
  const value = figureOf(cell, stage);
  const boxes = [
    ...(value === null ? [] : [{ label: isModeled(stage) ? "Running at, as modeled" : "Actual to date", text: `${lowerBound(cell, stage) ? "≥" : ""}${fmt(value)}` }]),
    ...(cell.forecast === null ? [] : [{ label: "Forecast for the year", text: fmt(cell.forecast) }]),
    { label: planLabel, text: plan === null ? "Not stated" : fmt(plan) },
  ];
  const first = isModeled(stage) ? cell.modeled_note : cell.actual_note;
  const notes = [first, forecastUses(cell, stage), implied ? null : cell.plan_note].filter(Boolean);
  return { crumb: path.join(" › ") || "All segments", title: stage.label, boxes, notes, line: "No records for this figure yet." };
}
