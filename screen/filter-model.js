// Filters on the funnel grid: which of the engine's rows a selection is made of, and the figures it states.
// Pure: no DOM, no I/O. The engine authors every row at a segment and source grain; this adds only two small, stated
// kinds of arithmetic (summing the engine's own rows, and summarizing its lanes) and says so where it cannot do either.
import { slug } from "./deals-model.js";
import { hierarchyView } from "./period-model.js";

export const FILTER_DIMS = ["segment", "source_group", "source"];
const NAMES = { segment: "Segment", source_group: "Source group", source: "Source" };
const WORD = { segment: "segment", source_group: "group", source: "source" };
const DIM_OF = Object.fromEntries(Object.entries(WORD).map(([dim, word]) => [word, dim]));

export const filterDimensionName = (dim) => NAMES[dim];
export const NOT_FOR_SELECTION = "not available for this selection";
export const NOTHING_MATCHES = "No matching rows";
const NOTHING = NOTHING_MATCHES;

/** A value as the page names it: the source nobody recorded reads as such. */
export const valueLabel = (dim, value) => (value === "Unknown" && dim !== "segment" ? "No source recorded" : value);

// ---- what the funnel's rows are made of -------------------------------------------------------------------------

const keyOf = (segment, group, source) => JSON.stringify([segment ?? "*", group ?? "*", source ?? "*"]);
const cache = new WeakMap();

/** The segments, source groups and sources the rows name (in the order they first appear), and the engine row for each grain. */
export function universe(funnel) {
  if (cache.has(funnel.rows)) return cache.get(funnel.rows);
  const byId = new Map(funnel.rows.map((r) => [r.id, r]));
  const sigOf = (row) => {
    const sig = {};
    for (let r = row; r && r.level !== "total"; r = byId.get(r.parent)) sig[r.level] = r.label;
    return sig;
  };
  const segments = [];
  const sources = [];
  const groupOf = {};
  const index = new Map();
  for (const row of funnel.rows) {
    const sig = sigOf(row);
    if (sig.segment && !segments.includes(sig.segment)) segments.push(sig.segment);
    if (sig.source && !sources.includes(sig.source)) sources.push(sig.source);
    if (sig.source && sig.source_group) groupOf[sig.source] = sig.source_group;
    const key = keyOf(sig.segment, sig.source ? null : sig.source_group, sig.source);
    if (!index.has(key)) index.set(key, row);
  }
  const groups = [...new Set(sources.map((s) => groupOf[s]).filter(Boolean))];
  const u = { segments, sources, groups, groupOf, values: { segment: segments, source_group: groups, source: sources }, index, sigOf, byId };
  cache.set(funnel.rows, u);
  return u;
}

/** Every value a filter on this dimension can take. */
export const dimensionValues = (funnel, dim) => universe(funnel).values[dim];

// ---- the filters ------------------------------------------------------------------------------------------------

export const noFilters = () => ({});
export const isFiltered = (filters) => Object.keys(filters).length > 0;

/** Unknown values dropped, values in the document's order, and a dimension with every value (or none) left out: no filter at all. */
export function normalizeFilters(funnel, filters = {}) {
  const u = universe(funnel);
  const out = {};
  for (const dim of FILTER_DIMS) {
    const wanted = new Set(filters[dim] ?? []);
    const kept = u.values[dim].filter((v) => wanted.has(v));
    if (kept.length && kept.length < u.values[dim].length) out[dim] = kept;
  }
  return out;
}

/** Choose or drop one value of a dimension. */
export function toggleFilter(funnel, filters, dim, value) {
  const now = filters[dim] ?? [];
  const next = now.includes(value) ? now.filter((v) => v !== value) : [...now, value];
  const { [dim]: _gone, ...rest } = filters;
  return normalizeFilters(funnel, next.length ? { ...rest, [dim]: next } : rest);
}

/** One dimension's filter taken away. */
export const clearFilter = (filters, dim) => Object.fromEntries(Object.entries(filters).filter(([d]) => d !== dim));

/** "Segment: Enterprise, SMB" for each active filter, in the order the dimensions go. */
export const filterChips = (filters) => FILTER_DIMS.filter((d) => filters[d]).map((dim) => ({ dim, name: NAMES[dim], values: filters[dim].map((v) => valueLabel(dim, v)), label: `${NAMES[dim]}: ${filters[dim].map((v) => valueLabel(dim, v)).join(", ")}` }));

/** What the selection is, in a phrase for the headline: "Enterprise or SMB · Paid". */
const orList = (values) => (values.length < 2 ? values.join("") : `${values.slice(0, -1).join(", ")} or ${values.at(-1)}`);
export const selectionText = (filters) => filterChips(filters).map((c) => orList(c.values)).join(" · ");

// ---- the hash words: filter-segment-enterprise+smb-source-paid --------------------------------------------------

/** The tokens for the filters; nothing when there are none. A dimension's values are slugs joined by "+". */
export function filterWords(filters) {
  const parts = FILTER_DIMS.filter((d) => filters[d]?.length).flatMap((d) => [WORD[d], filters[d].map(slug).join("+")]);
  return parts.length ? ["filter", ...parts] : [];
}

/** At `tokens[i] === "filter"`: the values its words name (unknown ones are left out) and how many tokens they take. */
export function readFilter(funnel, tokens, i) {
  const out = {};
  let used = 0;
  while (DIM_OF[tokens[i + 1 + used]] && tokens[i + 2 + used] !== undefined) {
    const dim = DIM_OF[tokens[i + 1 + used]];
    const wanted = tokens[i + 2 + used].split("+");
    if (!out[dim]) out[dim] = dimensionValues(funnel, dim).filter((v) => wanted.includes(slug(v)));
    used += 2;
  }
  return { filters: normalizeFilters(funnel, out), used };
}

/** True where no dimension is filtered, or the lane matches, in every filtered dimension, one of its values (values OR, dimensions AND). A deal with no lane matches no value. */
export function laneKept(lane, filters = {}) {
  const dims = FILTER_DIMS.filter((d) => filters[d]?.length);
  return !dims.length || (!!lane && dims.every((d) => filters[d].includes(lane[d])));
}

/** An old link's segment and source table words (slugs of the values the table showed) as page filters: in a dimension they name, they replace the page filter's values. */
export function liftTableWords(funnel, filters, words) {
  const out = { ...filters };
  for (const dim of ["segment", "source"]) {
    const wanted = new Set(words[dim] ?? []);
    if (!wanted.size) continue;
    const named = dimensionValues(funnel, dim).filter((v) => wanted.has(slug(v)) || wanted.has(slug(valueLabel(dim, v))));
    out[dim] = named;
  }
  return normalizeFilters(funnel, out);
}

// ---- the selection as sets --------------------------------------------------------------------------------------

// A population is the segments and sources it stands for, and the dimensions it was named by (a set each, or none):
// two names for the same deals (a source group with one source, and that source) are two engine rows.

/** What a set of filters names (a group filter narrows the sources to the group's). */
function selection(u, filters) {
  const named = { segment: filters.segment ?? null, source_group: filters.source_group ?? null, source: filters.source ?? null };
  const segments = new Set(named.segment ?? u.segments);
  const sources = new Set(u.sources.filter((s) => (!named.source_group || named.source_group.includes(u.groupOf[s])) && (!named.source || named.source.includes(s))));
  return { segments, sources, named };
}

/** What a row names: the values on its path. */
function populationOf(u, row) {
  const sig = u.sigOf(row);
  const named = { segment: sig.segment ? [sig.segment] : null, source_group: sig.source_group ? [sig.source_group] : null, source: sig.source ? [sig.source] : null };
  return {
    segments: new Set(named.segment ?? u.segments),
    sources: new Set(sig.source ? [sig.source] : sig.source_group ? u.sources.filter((s) => u.groupOf[s] === sig.source_group) : u.sources),
    named,
  };
}

const meet = (a, b) => new Set([...a].filter((x) => b.has(x)));
const both = (a, b) => (a && b ? a.filter((x) => b.includes(x)) : (a ?? b));

/** What the row and the filters name together, and the segments and sources that leaves. */
function intersect(u, own, sel) {
  return { segments: meet(own.segments, sel.segments), sources: meet(own.sources, sel.sources), named: Object.fromEntries(FILTER_DIMS.map((d) => [d, both(own.named[d], sel.named[d])])) };
}

/** The engine row that is exactly what these names say, when each names one value and the engine has a row for them. */
function namedRow(u, named) {
  if (FILTER_DIMS.some((d) => named[d] && named[d].length !== 1)) return null;
  return u.index.get(keyOf(named.segment?.[0], named.source ? null : named.source_group?.[0], named.source?.[0])) ?? null;
}

// ---- which engine rows make a population ------------------------------------------------------------------------

/** The one engine row that is exactly these segments and sources, if the engine has one. */
function engineRow(u, S, C) {
  const segment = S.size === u.segments.length ? null : S.size === 1 ? [...S][0] : undefined;
  if (segment === undefined) return null;
  let group = null;
  let source = null;
  if (C.size === 1) source = [...C][0];
  else if (C.size !== u.sources.length) {
    const g = new Set([...C].map((s) => u.groupOf[s]));
    if (g.size !== 1 || u.sources.filter((s) => u.groupOf[s] === [...g][0]).length !== C.size) return null;
    group = [...g][0];
  }
  return u.index.get(keyOf(segment, group, source)) ?? null;
}

/** The engine rows whose populations add up to this one, the fewest of them: a single row stands for itself. */
export function partsOf(u, S, C) {
  if (!S.size || !C.size) return [];
  const own = engineRow(u, S, C);
  if (own) return [own];
  const options = [];
  if (S.size > 1) options.push([...S].flatMap((x) => partsOf(u, new Set([x]), C)));
  const groups = new Set([...C].map((s) => u.groupOf[s]));
  if (groups.size > 1) options.push([...groups].flatMap((g) => partsOf(u, S, new Set([...C].filter((s) => u.groupOf[s] === g)))));
  if (C.size > 1) options.push([...C].flatMap((s) => partsOf(u, S, new Set([s]))));
  return options.sort((a, b) => a.length - b.length)[0] ?? [];
}

// ---- the figures of a selection ---------------------------------------------------------------------------------

const ADDITIVE = new Set(["mqls", "opportunities_created", "won_deals", "bookings"]);
const LANE_STAGES = { win_rate: "win", sales_cycle_median: "cycle" };
const sum = (xs) => (xs.length && !xs.some((x) => x === null || x === undefined) ? xs.reduce((a, b) => a + b, 0) : null);
const PLAN_NOTE = { stated: "sum of the stated lines", derived: "sum of the derived plans", implied: "sum of the plans implied by the plan's inputs" };

const blank = (note) => ({
  actual: null, actual_note: note ?? null, forecast: null, plan: null, plan_to_date: null, plan_basis: "absent", plan_note: NOT_FOR_SELECTION, basis: null,
  evidence_id: null, modeled: null, modeled_note: note ?? null, not_applicable: false, monthly_note: null, forecast_scope: null, plan_scope: null, evidence_scope: null,
}); // fmt: skip

function mergeScope(scopes, extra) {
  const some = scopes.filter(Boolean);
  if (!some.length) return null;
  const merged = { excluded: [...new Set(some.flatMap((s) => s.excluded))], note: "" };
  for (const [key, how] of Object.entries(extra)) {
    const have = some.map((s) => s[key]).filter((x) => x !== null && x !== undefined);
    if (have.length) merged[key] = how(have);
  }
  return merged;
}

const total = (xs) => xs.reduce((a, b) => a + b, 0);
const known = (x) => x !== null && x !== undefined;

/**
 * Where the engine's aggregation rule applies to parts: a part the metric is not defined for adds nothing; a part whose lanes the
 * run never forecasts is sealed (its to-date actual stands as its forecast, nothing further assumed); any other part without a
 * forecast is incomplete and blanks the sum.
 */
const sealed = (c) => c.forecast_scope?.covered_lanes === 0 && known(c.actual);

function sumStage(funnel, u, parts, crumbs, stageId) {
  const live = parts.map((row, i) => ({ row, cell: row.cells[stageId], crumb: crumbs[i] })).filter((x) => !x.cell.not_applicable);
  if (!live.length) return { ...blank(parts[0].cells[stageId].actual_note), not_applicable: true };
  const cells = live.map((x) => x.cell);
  const cell = blank();
  const gone = cells.findIndex((c) => !known(c.actual));
  cell.actual = sum(cells.map((c) => c.actual));
  cell.actual_note = gone >= 0 ? `No figure for ${live[gone].crumb}${cells[gone].actual_note ? `: ${cells[gone].actual_note}` : ""}` : stageId === "opportunities_created" ? (cells.map((c) => c.actual_note).find(Boolean) ?? null) : null;
  cell.forecast = sum(cells.map((c) => c.forecast ?? (sealed(c) ? c.actual : null)));
  // plans: the bases must agree (once); then each figure is a sum where every part has it, on its own
  const bases = new Set(cells.map((c) => c.plan_basis));
  const compatible = bases.size === 1 && !bases.has("absent") && !bases.has(null) && !bases.has(undefined);
  const planned = (pick) => (compatible ? sum(cells.map(pick)) : null);
  cell.plan = planned((c) => c.plan);
  cell.plan_to_date = planned((c) => c.plan_to_date);
  const months = cells.map((c) => c.monthly);
  const whole = months.every(Boolean) && months.every((m) => m.length === months[0].length && m.every((x, i) => x.month === months[0][i].month));
  if (whole) {
    const open = cells.map((c) => !sealed(c)); // a sealed part has no months ahead: it adds nothing there
    cell.monthly = months[0].map((m, i) => {
      const own = months.filter((_, k) => open[k]).map((x) => x[i].forecast);
      return { month: m.month, actual: sum(months.map((x) => x[i].actual)), plan: compatible ? sum(months.map((x) => x[i].plan)) : null, forecast: own.length ? sum(own) : null };
    });
  }
  const anyPlan = known(cell.plan) || known(cell.plan_to_date) || (cell.monthly ?? []).some((m) => known(m.plan));
  if (compatible && anyPlan) {
    const [basis] = bases;
    cell.plan_basis = basis === "stated" ? "derived" : basis;
    cell.plan_note = `${PLAN_NOTE[basis] ?? "sum of the plans"}: ${live.map((x) => x.crumb).join(" + ")}`;
  }
  const lanesIn = (row) => {
    const own = populationOf(u, row);
    return (funnel.lanes ?? []).filter((l) => own.segments.has(l.segment) && own.sources.has(l.source)).length;
  };
  const scopes = cells.map((c) => c.forecast_scope);
  if (scopes.some(Boolean)) {
    cell.forecast_scope = {
      excluded: [...new Set(scopes.filter(Boolean).flatMap((s) => s.excluded))],
      excluded_actual: scopes.some((s) => s && known(s.excluded_actual)) ? total(scopes.filter(Boolean).map((s) => s.excluded_actual ?? 0)) : null,
      covered_lanes: total(live.map((x, i) => scopes[i]?.covered_lanes ?? lanesIn(x.row))),
      note: "",
    };
  }
  const plans = cells.map((c) => c.plan_scope).filter(Boolean);
  if (plans.length) cell.plan_scope = { excluded: [...new Set(plans.flatMap((s) => s.excluded))], note: "" };
  return cell;
}

/** The average deal of a selection: bookings over won deals, in the year and in each month, and no plan at any period. */
function averageDeal(bookings, won) {
  const cell = blank();
  const over = (b, w) => (known(b) && w ? Math.round(b / w) : null);
  cell.actual = over(bookings.actual, won.actual);
  cell.forecast = over(bookings.forecast, won.forecast);
  cell.actual_note = cell.actual !== null ? "bookings divided by deals won" : "no deals won, so no average";
  cell.plan_note = "no plan for a selection. Average deal is bookings divided by deals won, for actual and forecast only";
  cell.plan_none = true;
  if (bookings.monthly && won.monthly) {
    cell.monthly = bookings.monthly.map((b, i) => ({ month: b.month, actual: over(b.actual, won.monthly[i].actual), forecast: over(b.forecast, won.monthly[i].forecast), plan: null }));
  }
  return cell;
}

const laneName = (l) => `${l.segment} / ${l.source}`;

/** A win rate or sales cycle of a selection: the engine's own lane aggregation (each lane's value weighted by its deals), same floors. */
export function laneCell(funnel, S, C, stageId, window) {
  const key = LANE_STAGES[stageId];
  const floors = funnel.evidence_floors;
  const entries = (funnel.lanes ?? []).filter((l) => S.has(l.segment) && C.has(l.source));
  const have = entries.filter((l) => l[key] !== null);
  const gone = entries.filter((l) => l[key] === null);
  const [deals, won, lost, unresolved] = ["deals", "won", "lost", "unresolved"].map((k) => total(have.map((l) => l[k])));
  const left = total(gone.map((l) => l.deals));
  const needWon = stageId === "sales_cycle_median" ? floors.won_deals_for_cycle : null;
  const why = !have.length && left ? `Deals with no source are not estimated: ${left} ${left === 1 ? "deal" : "deals"}`
    : deals < floors.deals ? `Too few deals for an estimate: ${deals} of the ${floors.deals} needed`
    : needWon && won < needWon ? `Too few won deals for a cycle: ${won} of the ${needWon} needed`
    : null; // fmt: skip
  const cell = blank();
  Object.assign(cell, {
    actual_note: "no year-to-date figure. Open deals have no outcome yet, so an in-year figure would be censored. See the modeled figure",
    modeled: why ? null : total(have.map((l) => l[key] * l.deals)) / deals,
    modeled_note: why,
    basis: why ? null : { count: deals, noun: "deals" },
    plan_note: "no plan at this level of detail",
    monthly_note: "a rate or median has one figure for the year and no monthly series",
    aggregate: {
      deals, won, lost, unresolved, single: entries.length === 1, window, floor: { deals: floors.deals, won: needWon },
      lanes: have.map((l) => ({ lane: laneName(l), deals: l.deals, value: l[key] })),
      left_out: gone.length ? { deals: left, lanes: gone.map(laneName) } : null,
    },
  }); // fmt: skip
  return cell;
}

const crumbOf = (u, row) => {
  const chain = [];
  for (let r = row; r && r.level !== "total"; r = u.byId.get(r.parent)) chain.unshift(valueLabel(r.level, r.label));
  return chain.join(", ") || "All";
};

/** The window the engine's lane estimates were fitted over, from any cell that carries it. */
const windowOf = (funnel) => (universe(funnel).window ??= funnel.rows.map((r) => r.cells.win_rate?.aggregate?.window).find(Boolean) ?? {});

/** The cells of a population: the engine row's own when one row is exactly it, else the sums and summaries the page states. */
export function cellsFor(funnel, S, C, named = null) {
  const u = universe(funnel);
  if (!S.size || !C.size || !partsOf(u, S, C).length) return Object.fromEntries(funnel.stages.map((s) => [s.id, blank(NOTHING)]));
  const exact = named && namedRow(u, named);
  if (exact) return exact.cells;
  const parts = partsOf(u, S, C);
  if (parts.length === 1) return parts[0].cells;
  const crumbs = parts.map((r) => crumbOf(u, r));
  const cells = {};
  for (const stage of funnel.stages) {
    if (ADDITIVE.has(stage.id)) cells[stage.id] = sumStage(funnel, u, parts, crumbs, stage.id);
    else if (LANE_STAGES[stage.id]) cells[stage.id] = laneCell(funnel, S, C, stage.id, windowOf(funnel));
  }
  for (const stage of funnel.stages) {
    if (stage.id === "average_deal") cells[stage.id] = averageDeal(cells.bookings, cells.won_deals);
    else if (!cells[stage.id]) cells[stage.id] = { ...blank(), not_applicable: true, modeled_note: "the model estimates this for one source at a time, so it is not available for this selection" };
  }
  return cells;
}

// ---- the rows ---------------------------------------------------------------------------------------------------

/** The rows of a row order (to a depth) that the filters leave: each with its parent, which is not always the engine's. */
export function shownRows(funnel, hierarchy, depth, filters) {
  const base = hierarchyView(funnel, hierarchy, depth);
  if (!isFiltered(filters)) return base.rows;
  const u = universe(funnel);
  const sel = selection(u, filters);
  const left = base.rows.filter((row) => {
    const own = populationOf(u, row);
    return row.level === "total" || (meet(own.segments, sel.segments).size > 0 && meet(own.sources, sel.sources).size > 0);
  });
  // a row whose only child is the same deals again shows no such level: its children are the first level that divides it
  let items = left.map((row) => ({ row, parent: row.parent }));
  for (;;) {
    const hit = items.find((it) => items.filter((x) => x.parent === it.row.id).length === 1);
    if (!hit) break;
    const only = items.find((x) => x.parent === hit.row.id);
    items = items.filter((x) => x !== only);
    for (const x of items) if (x.parent === only.row.id) x.parent = hit.row.id;
  }
  return items.map((it) => (it.parent === it.row.parent ? it.row : { ...it.row, parent: it.parent }));
}

/** What the total of a selection is called: the one value chosen, or Selected. */
function selectedName(filters) {
  const dims = FILTER_DIMS.filter((d) => filters[d]);
  return dims.length === 1 && filters[dims[0]].length === 1 ? valueLabel(dims[0], filters[dims[0]][0]) : "Selected";
}

/** The cells of everything the filters leave, as one: what the grid's Selected row shows (the company row's own cells with no filter). */
export function selectionCells(funnel, filters) {
  const u = universe(funnel);
  const total = funnel.rows.find((r) => r.level === "total");
  if (!isFiltered(filters)) return total.cells;
  const now = intersect(u, populationOf(u, total), selection(u, filters));
  return cellsFor(funnel, now.segments, now.sources, now.named);
}

/** The rows of a row order (to a depth) that the filters leave, with the figures of what each stands for under them. */
export function filteredView(funnel, hierarchy, depth, filters) {
  const base = hierarchyView(funnel, hierarchy, depth);
  if (!isFiltered(filters)) return base;
  const u = universe(funnel);
  const sel = selection(u, filters);
  const rows = shownRows(funnel, hierarchy, depth, filters).map((row) => {
    const own = populationOf(u, row);
    const now = intersect(u, own, sel);
    const cells = () => cellsFor(funnel, now.segments, now.sources, now.named);
    if (row.level === "total") return { ...row, selected: true, label: selectedName(filters), cells: selectionCells(funnel, filters) };
    return FILTER_DIMS.every((d) => (now.named[d]?.length ?? 0) === (own.named[d]?.length ?? 0)) ? row : { ...row, cells: cells() };
  });
  return { ...base, rows };
}

/** The ids of the rows of a row order that the filters leave (a cheap look, with no figures). */
export const visibleIds = (funnel, hierarchy, depth, filters) => new Set(shownRows(funnel, hierarchy, depth, filters).map((r) => r.id));

/** What a drawer's records are limited to under the filters: the segments and sources of the row's own population (null where it is every one). */
export function recordScope(funnel, row, filters) {
  const u = universe(funnel);
  const now = intersect(u, populationOf(u, row), selection(u, filters));
  const list = (set, all) => (set.size === all.length ? null : all.filter((v) => set.has(v)));
  return { segments: list(now.segments, u.segments), sources: list(now.sources, u.sources) };
}

/** A plan is a stated target only for segments; a plan at any source grain is the model's, whatever its basis says. */
export function planKind(filters, cell) {
  if (typeof cell.plan !== "number" || cell.plan_basis === "absent") return "none";
  const bySource = Boolean(filters.source_group || filters.source);
  return !bySource && (cell.plan_basis === "stated" || cell.plan_basis === "derived") ? "stated" : "modeled";
}
