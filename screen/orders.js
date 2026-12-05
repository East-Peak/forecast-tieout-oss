// The split dimensions and the row orders the document carries: which chips make which hierarchy. Pure: no DOM, no I/O.

/** The document's row orders (`hierarchy` on each row) and the dimensions each nests, top to bottom. */
export const ORDERS = {
  segment: ["segment", "source_group", "source"],
  source_group: ["source_group", "segment", "source"],
  "source_group-source-segment": ["source_group", "source", "segment"],
  "source-segment": ["source", "segment"],
  "segment-source": ["segment", "source"],
};
export const DEFAULT_DIMS = ORDERS.segment;
export const FIRST_HIERARCHY = "segment";

const NAMES = { segment: "Segment", source_group: "Source group", source: "Source" };
export const GROUP_NOTE = "Each source already belongs to one group";

export const dimensionName = (dim) => NAMES[dim];

/** The chips cleaned: known dimensions once each, none empty, and a source group left of its source only (after it, it splits nothing). */
export function normalizeDims(dims) {
  const once = [...new Set(dims)].filter((d) => NAMES[d]);
  const kept = once.filter((d) => !(d === "source_group" && once.indexOf("source") >= 0 && once.indexOf("source") < once.indexOf(d)));
  const dropped = kept.length !== once.length;
  return { dims: kept.length ? kept : [...DEFAULT_DIMS], note: dropped ? GROUP_NOTE : null };
}

/** The hierarchy that nests these dimensions (any start of one of the five orders), or null for dimensions in an order none has. */
export const hierarchyOf = (dims) => {
  const { dims: kept } = normalizeDims(dims);
  return Object.keys(ORDERS).find((h) => kept.every((d, i) => ORDERS[h][i] === d)) ?? null;
};

const result = (raw) => {
  const { dims, note } = normalizeDims(raw);
  return { dims, hierarchy: hierarchyOf(dims), note };
};

/** Take `dim` out and put it back at `to`. */
export function moveDimension(dims, dim, to) {
  const at = Math.max(0, Math.min(dims.length - 1, to));
  const next = dims.filter((d) => d !== dim);
  next.splice(at, 0, dim);
  return result(next);
}

/** One place left (-1) or right (+1): the keyboard's way of the same move. */
export const nudge = (dims, dim, delta) => moveDimension(dims, dim, dims.indexOf(dim) + delta);

/** Take a chip away; the last one stays. */
export const removeDim = (dims, dim) => result(dims.length > 1 ? dims.filter((d) => d !== dim) : dims);

/** Put a dimension in use: at the end, except a source group, which goes before the source (after it, it splits nothing). */
export function addDim(dims, dim) {
  if (dims.includes(dim)) return result(dims);
  const before = dim === "source_group" ? dims.indexOf("source") : -1;
  return result(before < 0 ? [...dims, dim] : [...dims.slice(0, before), dim, ...dims.slice(before)]);
}

/** What the Add split menu offers: the dimensions not in use, and where a source group will go. */
export const addChoices = (dims) =>
  DEFAULT_DIMS.filter((d) => !dims.includes(d)).map((dim) => ({ dim, name: NAMES[dim], hint: dim === "source_group" && dims.includes("source") ? "goes before Source" : "" }));

/** What a screen reader hears after a change. */
export const orderText = (dims) => `Rows: ${dims.map((d) => NAMES[d]).join(", ")}`;

// ---- the hash words -----------------------------------------------------------------------------
const WORD = { segment: "segment", source_group: "group", source: "source" };
const DIM_OF = Object.fromEntries(Object.entries(WORD).map(([dim, word]) => [word, dim]));
const LEGACY = "sourcegroup"; // the first link format: source group first, the rest as in the default

/** The tokens for the chips: nothing for the default order; the old word where it already said it. */
export function dimsWords(dims) {
  if (dims.join() === DEFAULT_DIMS.join()) return [];
  if (dims.join() === ORDERS.source_group.join()) return ["rows", LEGACY];
  return ["rows", ...dims.map((d) => WORD[d])];
}

/** At `tokens[i] === "rows"`: the chips its words name and how many tokens they take (a repeated word is not one of them). */
export function readDims(tokens, i) {
  if (tokens[i + 1] === LEGACY) return { dims: [...ORDERS.source_group], used: 1 };
  const named = [];
  while (DIM_OF[tokens[i + 1 + named.length]] && !named.includes(DIM_OF[tokens[i + 1 + named.length]])) named.push(DIM_OF[tokens[i + 1 + named.length]]);
  return { dims: named.length ? normalizeDims(named).dims : [...DEFAULT_DIMS], used: named.length };
}
