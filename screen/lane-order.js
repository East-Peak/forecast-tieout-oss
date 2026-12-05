// Ordering the lanes of the grid: siblings reorder among themselves, and a second-level lane can be promoted to the top.
// An order is a flat list of row ids; each family (the children of one row) it names is listed whole, in its order.
// Pure: no DOM, no I/O.
import { displayLabel } from "./funnel-model.js";

const childrenOf = (funnel, parent) => funnel.rows.filter((r) => r.parent === parent);

/** The ids of a row's siblings (itself included), in the data's order; the total row has none. */
export function siblingsOf(funnel, id) {
  const row = funnel.rows.find((r) => r.id === id);
  return row && row.parent !== null ? childrenOf(funnel, row.parent).map((r) => r.id) : [];
}

/** The funnel with each family's rows in the order asked for. A family named in part fills the slots its named rows hold. */
export function applyOrder(funnel, order) {
  if (!order.length) return funnel;
  const rows = [...funnel.rows];
  const rank = new Map(order.map((id, i) => [id, i]));
  for (const parent of new Set(funnel.rows.map((r) => r.parent))) {
    const slots = rows.flatMap((r, i) => (r.parent === parent && rank.has(r.id) ? [i] : []));
    const named = slots.map((i) => rows[i]).sort((a, b) => rank.get(a.id) - rank.get(b.id));
    slots.forEach((slot, k) => { rows[slot] = named[k]; });
  }
  return { ...funnel, rows };
}

/** The order cleaned: only real rows, once each, and only the families that differ from the data's order. */
export function normalizeOrder(funnel, order) {
  const known = new Set(funnel.rows.map((r) => r.id));
  const seen = [...new Set(order)].filter((id) => known.has(id));
  const arranged = applyOrder(funnel, seen);
  const out = [];
  for (const parent of new Set(seen.map((id) => funnel.rows.find((r) => r.id === id).parent))) {
    if (parent === null) continue;
    const now = childrenOf(arranged, parent).map((r) => r.id);
    const data = childrenOf(funnel, parent).map((r) => r.id);
    if (now.join("\n") !== data.join("\n")) out.push(...now);
  }
  return out;
}

/** Take a lane out and put it back at `to` among its siblings (an index past either end goes to that end). */
export function moveSibling(funnel, order, id, to) {
  const family = siblingsOf(funnel, id);
  if (!family.length) return normalizeOrder(funnel, order);
  const now = childrenOf(applyOrder(funnel, order), funnel.rows.find((r) => r.id === id).parent).map((r) => r.id);
  const rest = now.filter((x) => x !== id);
  rest.splice(Math.max(0, Math.min(rest.length, to)), 0, id);
  const others = order.filter((x) => !family.includes(x));
  return normalizeOrder(funnel, [...others, ...rest]);
}

/** One place up (-1) or down (+1): the keyboard's way of the same move. */
export function nudgeSibling(funnel, order, id, delta) {
  const parent = funnel.rows.find((r) => r.id === id)?.parent;
  const now = childrenOf(applyOrder(funnel, order), parent).map((r) => r.id);
  const at = now.indexOf(id);
  return at < 0 ? normalizeOrder(funnel, order) : moveSibling(funnel, order, id, at + delta);
}

/** What a screen reader hears after a move. */
export function moveText(funnel, order, id) {
  const row = funnel.rows.find((r) => r.id === id);
  const now = childrenOf(applyOrder(funnel, order), row.parent).map((r) => r.id);
  return `${displayLabel(row)} moved to position ${now.indexOf(id) + 1} of ${now.length}`;
}

const PROMOTE = { source_group: "Group by source group first", segment: "Group by segment first", source: "Group by source first" };

/** Where dropping this lane on the top band takes the grid: the dimension to put first, and the band's words. Null if it cannot. */
export function promoteOf(row, funnel) {
  const parent = funnel.rows.find((r) => r.id === row.parent);
  const second = parent && funnel.rows.find((r) => r.id === parent.parent)?.level === "total";
  return second ? { dim: row.level, label: PROMOTE[row.level] } : null;
}
