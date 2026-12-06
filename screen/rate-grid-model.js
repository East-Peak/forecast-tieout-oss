// The lane figures behind a rate cell: the scope its row stands for, how its deals resolved, and the segment by source grid. Pure: no DOM, no I/O.
import { rowScope } from "./funnel-model.js";
import { recordScope, isFiltered } from "./filter-model.js";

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
  return { won, lost, unresolved, deals, parts: PARTS.map(([key, label]) => ({ key, label, count: sum(key), share: deals ? (sum(key) / deals) * 100 : 0 })).filter((p) => p.count > 0) };
}

/** The stages whose drawers show lane figures: where each lane keeps its value, and which way is better. */
export const RATE_LANES = {
  win_rate: { key: "win", higherIsBetter: true },
  sales_cycle_median: { key: "cycle", higherIsBetter: false },
};

/** What a rate cell's drawer adds to its figures: how the deals resolved (win rate only, where the scope has deals). */
export function rateView(funnel, row, stageId, filters = {}) {
  if (!RATE_LANES[stageId]) return null;
  const scope = rateScope(funnel, row, filters);
  const r = stageId === "win_rate" ? resolution(funnel, scope) : null;
  return { scope, resolution: r && r.deals > 0 ? r : null };
}
