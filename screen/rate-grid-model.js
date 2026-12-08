// The lane figures behind a rate cell: the scope its row stands for, how its deals resolved, and the segment by source grid. Pure: no DOM, no I/O.
import { rowScope, show } from "./funnel-model.js";
import { recordScope, isFiltered } from "./filter-model.js";
import { decodeRoute, encodeRoute } from "./route.js";
import { ORDERS } from "./orders.js";

/**
 * The segments and sources a row stands for, each null where it is all of them. The page's filters narrow it to what
 * they leave, as they do the records of a series drawer.
 */
export function rateScope(funnel, row, filters = {}) {
  const own = rowScope(funnel, row);
  const limit = isFiltered(filters) ? recordScope(funnel, row, filters) : null;
  const segments = limit?.segments ?? (own.segment === "Total" ? null : [own.segment]);
  const sources = limit?.sources ?? (own.sources ? [...new Set(own.sources)] : null);
  return { segments, sources };
}

const inScope = (scope) => (lane) => (!scope.segments || scope.segments.includes(lane.segment)) && (!scope.sources || scope.sources.includes(lane.source));

/** The lanes of the scope that have a figure: a lane with no figure (the deals with no source) is left out, as it is of the row's own counts. */
const figured = (funnel, scope, key) => funnel.lanes.filter(inScope(scope)).filter((l) => l[key] !== null && l[key] !== undefined);

const PARTS = [["won", "Won"], ["lost", "Lost"], ["unresolved", "Unresolved"]];

/** How the deals of the scope resolved: the three counts, and each part's share of the bar (a part with no deals has none). */
export function resolution(funnel, scope) {
  const lanes = figured(funnel, scope, "win");
  const sum = (key) => lanes.reduce((n, l) => n + l[key], 0);
  const [won, lost, unresolved] = PARTS.map(([key]) => sum(key));
  const deals = won + lost + unresolved;
  return { won, lost, unresolved, deals, lanes: lanes.map((l) => l.lane), parts: PARTS.map(([key, label]) => ({ key, label, count: sum(key), share: deals ? (sum(key) / deals) * 100 : 0 })).filter((p) => p.count > 0) };
}

/** The stages whose drawers show lane figures: where each lane keeps its value, and which way is better. */
export const RATE_LANES = {
  win_rate: { key: "win", higherIsBetter: true },
  sales_cycle_median: { key: "cycle", higherIsBetter: false },
};

// ---- which row a lane, a source or a segment opens ------------------------------------------------------------------

const inOrder = (funnel, hierarchy) => funnel.rows.filter((r) => (r.hierarchy ?? "segment") === hierarchy);
const keyOf = (segment, source) => `${segment}\u0000${source}`;
const targets = new WeakMap();

/** The rows a lane, a source and a segment are, each in the row order that states it (a source across segments has a row only where sources come first). */
function targetsOf(funnel) {
  if (targets.has(funnel)) return targets.get(funnel);
  const t = { lanes: new Map(), sources: new Map(), segments: new Map() };
  for (const r of inOrder(funnel, "segment")) {
    if (r.level === "segment") t.segments.set(r.label, { hierarchy: "segment", row: r.id });
    if (r.level === "source") t.lanes.set(keyOf(rowScope(funnel, r).segment, r.label), { hierarchy: "segment", row: r.id });
  }
  for (const r of inOrder(funnel, "source-segment")) if (r.level === "source") t.sources.set(r.label, { hierarchy: "source-segment", row: r.id });
  targets.set(funnel, t);
  return t;
}

export const laneTarget = (funnel, segment, source) => targetsOf(funnel).lanes.get(keyOf(segment, source)) ?? null;
export const sourceTarget = (funnel, source) => targetsOf(funnel).sources.get(source) ?? null;
export const segmentTarget = (funnel, segment) => targetsOf(funnel).segments.get(segment) ?? null;

/** A lane with fewer resolved deals than this stands on thin evidence: its bar is hatched. */
export const THIN = 20;
/** A lane this close to the overall figure, as a share of it, is level with it: no color. */
const NEAR = 0.05;

const resolvedOf = (l) => l.won + l.lost;

/**
 * The segment by source grid of a rate: a column per segment and a row per source (the busiest first) of the scope's
 * lanes that have a figure, each cell the lane's own figure, its counts and its bar on the scale of the largest figure
 * shown. `tick` is the scope's overall figure on that scale. Null where the scope is one lane (a grid of one cell says nothing).
 */
export function rateGrid(funnel, row, stage, scope) {
  const spec = RATE_LANES[stage.id];
  if (!spec) return null;
  const lanes = figured(funnel, scope, spec.key);
  const columns = [...new Set(lanes.map((l) => l.segment))];
  const sources = [...new Set(lanes.map((l) => l.source))];
  if (columns.length * sources.length < 2) return null;
  const deals = (source) => lanes.filter((l) => l.source === source).reduce((n, l) => n + l.deals, 0);
  const ordered = sources.map((source, i) => ({ source, i })).sort((a, b) => deals(b.source) - deals(a.source) || a.i - b.i).map((x) => x.source);
  const counted = lanes.filter((l) => l.deals > 0);
  const top = Math.max(...counted.map((l) => l[spec.key]));
  const raw = resolution(funnel, scope);
  const own = row.cells[stage.id].modeled ?? null;
  const overall = own ?? (stage.id === "win_rate" && raw.won + raw.lost > 0 ? raw.won / (raw.won + raw.lost) : null);
  const good = (v) => overall === null || (spec.higherIsBetter ? v >= overall : v <= overall);
  const cell = (l) => {
    if (!l) return null;
    if (l.deals === 0) return { segment: l.segment, source: l.source, none: true, deals: 0, won: 0 };
    const value = l[spec.key];
    return {
      segment: l.segment,
      source: l.source,
      value,
      text: show(value, stage.unit),
      share: top > 0 ? (value / top) * 100 : 0,
      tone: overall !== null && Math.abs(value - overall) <= Math.abs(overall) * NEAR ? "near" : good(value) ? "good" : "bad",
      thin: resolvedOf(l) < THIN,
      deals: l.deals,
      won: l.won,
      resolved: resolvedOf(l),
      target: laneTarget(funnel, l.segment, l.source),
      sub: stage.id === "win_rate" ? `${l.won} won of ${resolvedOf(l)}` : `${l.won} won`,
    };
  };
  const at = (source, segment) => cell(lanes.find((l) => l.source === source && l.segment === segment));
  return {
    columns,
    columnTargets: columns.map((segment) => segmentTarget(funnel, segment)),
    rows: ordered.map((source) => ({ source, target: sourceTarget(funnel, source), cells: columns.map((segment) => at(source, segment)) })),
    overall,
    tick: overall === null || !(top > 0) ? null : Math.min(100, (overall / top) * 100),
  };
}

/** What a rate cell's drawer adds to its figures: how the deals resolved (win rate only, where the scope has deals), and the grid. */
export function rateView(funnel, row, stage, filters = {}) {
  if (!RATE_LANES[stage.id]) return null;
  const scope = rateScope(funnel, row, filters);
  const r = stage.id === "win_rate" ? resolution(funnel, scope) : null;
  return { stage: stage.id, title: stage.label, scope, resolution: r && r.deals > 0 ? r : null, grid: rateGrid(funnel, row, stage, scope), extremes: extremes(funnel, stage, scope) };
}

/**
 * The page state with a target's drawer open. The target's row order is used as is: the splits already in use stay where
 * they reach the row; where they do not (or it is another order), the order's own splits open, so the row is on the page.
 */
export function openTarget(state, funnel, target, stageId) {
  const there = (dims, lanes, order) => decodeRoute(`#${encodeRoute({ ...state, hierarchy: target.hierarchy, dims, lanes, order, cell: { row: target.row, stage: stageId }, deal: null, view: "funnel" }, funnel)}`, funnel);
  const kept = target.hierarchy === state.hierarchy ? there(state.dims, state.lanes, state.order) : null;
  return kept?.cell ? kept : there(ORDERS[target.hierarchy], [], []);
}

/**
 * The best and the worst lane of the scope by the rate, among lanes with at least THIN resolved deals (a thinner lane
 * could top or bottom the list by luck). Null under two such lanes. A lane is named by its source, or by its segment
 * where the scope is one source; the other part, where the scope has several of it, comes before the figure.
 */
export function extremes(funnel, stage, scope) {
  const spec = RATE_LANES[stage.id];
  if (!spec) return null;
  const lanes = figured(funnel, scope, spec.key);
  const solid = lanes.filter((l) => resolvedOf(l) >= THIN);
  if (solid.length < 2) return null;
  const several = (key) => new Set(lanes.map((l) => l[key])).size > 1;
  const named = (l) => {
    const by = several("source") || !several("segment") ? "source" : "segment";
    const other = by === "source" ? "segment" : "source";
    const text = show(l[spec.key], stage.unit);
    return { name: l[by], sub: several(other) ? `${l[other]}, ${text}` : text, value: l[spec.key], target: laneTarget(funnel, l.segment, l.source) };
  };
  const ranked = [...solid].sort((a, b) => (spec.higherIsBetter ? b[spec.key] - a[spec.key] : a[spec.key] - b[spec.key]));
  return { strongest: named(ranked[0]), weakest: named(ranked.at(-1)) };
}
