// The row pivot: the dimension chips, the orders the data carries, and the grid's expand controls.
// Pure: no DOM, no I/O.
import { drillChips } from "./funnel-model.js";
import { ORDERS } from "./orders.js";

export { dimensionName, hierarchyOf, moveDimension, nudge, orderText, removeDim, addDim, addChoices, normalizeDims } from "./orders.js";

export const orderOf = (hierarchy) => [...ORDERS[hierarchy]];

const topRows = (grid) => {
  const total = grid.rows.find((r) => r.level === "total");
  return grid.rows.filter((r) => r.parent === total.id);
};

/** The lanes that open every top row one level: whatever the top dimension's rows are. */
export const expandAll = (grid) => topRows(grid).filter((r) => grid.rows.some((c) => c.parent === r.id)).map((r) => r.id);

const LEVEL_WORD = { segment: "segment", source_group: "source group", source: "source" };

/** "Expand all to source group", "... to segment", "... to source", by what the top rows split into; null when nothing opens. */
export function expandLabel(grid) {
  const top = topRows(grid).find((r) => grid.rows.some((c) => c.parent === r.id));
  const child = top && grid.rows.find((r) => r.parent === top.id);
  return child ? `Expand all to ${LEVEL_WORD[child.level]}` : null;
}

/** One chip per open row, saying what it was split by; the last is the one underlined. */
export function expandedChips(grid, lanes) {
  const chips = drillChips(grid, lanes).filter((c) => c.id);
  return chips.map((c, i) => ({ ...c, last: i === chips.length - 1 }));
}
