// The row pivot: the dimension chips, the two orders the data carries, and the legal moves between them.
// Pure: no DOM, no I/O.
import { funnelRows, drillChips } from "./funnel-model.js";

const ORDERS = { segment: ["segment", "source_group", "source"], source_group: ["source_group", "segment", "source"] };
const NAMES = { segment: "Segment", source_group: "Source group", source: "Source" };

export const SNAP_NOTE = "Source is always the last split";

export const orderOf = (hierarchy) => [...ORDERS[hierarchy]];
export const dimensionName = (dim) => NAMES[dim];

/** The hierarchy the document carries for this order of dimensions, or null for an order it does not. */
export const hierarchyOf = (order) => Object.keys(ORDERS).find((h) => ORDERS[h].join() === order.join()) ?? null;

/** Take `dim` out and put it back at `to`. An order the data lacks (Source anywhere but last) snaps back, with a note. */
export function moveDimension(order, dim, to) {
  const at = Math.max(0, Math.min(order.length - 1, to));
  const next = order.filter((d) => d !== dim);
  next.splice(at, 0, dim);
  const hierarchy = hierarchyOf(next);
  if (hierarchy) return { order: next, hierarchy, note: null };
  return { order, hierarchy: hierarchyOf(order), note: SNAP_NOTE };
}

/** One place left (-1) or right (+1): the keyboard's way of the same move. */
export const nudge = (order, dim, delta) => moveDimension(order, dim, order.indexOf(dim) + delta);

/** What a screen reader hears after a move. */
export const orderText = (order) => `Rows: ${order.map((d) => NAMES[d]).join(", ")}`;

const topRows = (grid) => {
  const total = grid.rows.find((r) => r.level === "total");
  return grid.rows.filter((r) => r.parent === total.id);
};

/** The lanes that open every top row one level: the segments, or the source groups, whichever is on top. */
export const expandAll = (grid) => topRows(grid).filter((r) => grid.rows.some((c) => c.parent === r.id)).map((r) => r.id);

/** "Expand all to source group" in one order, "... to segment" in the other. */
export function expandLabel(grid) {
  const top = topRows(grid)[0];
  const child = grid.rows.find((r) => r.parent === top.id);
  return `Expand all to ${child.level === "source_group" ? "source group" : "segment"}`;
}

/** One chip per open row, saying what it was split by; the last is the one underlined. */
export function expandedChips(grid, lanes) {
  const chips = drillChips(grid, lanes).filter((c) => c.id);
  return chips.map((c, i) => ({ ...c, last: i === chips.length - 1 }));
}
