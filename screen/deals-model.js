// Filtering, sorting and URL state for the deal tables. Pure: no DOM, no I/O.
// A filter value is kept as a slug (letters and digits, lower case): the same word the hash carries.

export const slug = (text) => String(text ?? "").toLowerCase().replace(/[^a-z0-9]/g, "");

/** Amount bands, in cents. A deal on an edge belongs to the band above it. */
export const BANDS = [
  { id: "under10k", label: "Under $10K", from: 0 },
  { id: "10to50k", label: "$10K to $50K", from: 1_000_000 },
  { id: "50to250k", label: "$50K to $250K", from: 5_000_000 },
  { id: "250kplus", label: "$250K and up", from: 25_000_000 },
];

/** The band's id for an amount, or null where no amount is recorded. */
export function bandOf(cents) {
  if (typeof cents !== "number" || !Number.isFinite(cents)) return null;
  return [...BANDS].reverse().find((b) => cents >= b.from).id;
}

// ---- filters ------------------------------------------------------------------------------------

const LISTS = ["segment", "source", "stage", "status", "month", "band"];

export const emptyFilters = () => ({ segment: [], source: [], stage: [], status: [], month: [], band: [], q: "" });

/** Rows match when, for each filter with values, the row's value is one of them (and the id holds the search). */
function matches(row, filters, except = null) {
  for (const field of LISTS) {
    const wanted = filters[field];
    if (field !== except && wanted.length && !wanted.includes(slug(row.tags[field]))) return false;
  }
  return !filters.q || slug(row.id).includes(filters.q);
}

/** Only the fields this table offers, and only values it has rows for: anything else in the hash is no filter. */
export function normalizeFilters(table, filters) {
  const out = emptyFilters();
  for (const field of table.fields ?? []) {
    const known = new Set(field.values.map((v) => v.value));
    out[field.id] = (filters[field.id] ?? []).filter((v) => known.has(v));
  }
  out.q = filters.q ?? "";
  return out;
}

export const filterRows = (rows, filters) => rows.filter((r) => matches(r, filters));

/**
 * What each control offers: every value the table has a row for, with how many rows it would give next to the other filters.
 * A value no row has (a month the document has not reached) is not offered, unless it is already chosen, so it can be cleared.
 */
function controlFor(table, filters, field) {
  const pool = table.rows.filter((r) => matches(r, filters, field.id));
  const options = field.values
    .map((v) => ({
      value: v.value,
      label: v.label,
      count: pool.filter((r) => slug(r.tags[field.id]) === v.value).length,
      held: table.rows.some((r) => slug(r.tags[field.id]) === v.value),
      selected: filters[field.id].includes(v.value),
    }))
    .filter((o) => o.held || o.selected)
    .map(({ held, ...o }) => o);
  return { id: field.id, label: field.label, options, selected: options.filter((o) => o.selected).length };
}

const CHIP_NAME = { q: "ID" };
const named = (labels) => (labels.length <= 2 ? labels.join(", ") : `${labels.length} selected`);

/** The bar over a table: one control per field, one chip per active filter. */
export function filterBar(table, given) {
  const filters = normalizeFilters(table, given);
  const controls = (table.fields ?? []).map((f) => controlFor(table, filters, f));
  const chips = controls
    .filter((c) => c.selected)
    .map((c) => ({ field: c.id, label: `${c.label}: ${named(c.options.filter((o) => o.selected).map((o) => o.label))}` }));
  if (filters.q) chips.push({ field: "q", label: `${CHIP_NAME.q}: ${filters.q}` });
  return { controls, chips, query: filters.q, active: chips.length > 0, filters };
}

export function toggleValue(filters, field, value) {
  const has = filters[field].includes(value);
  return { ...filters, [field]: has ? filters[field].filter((v) => v !== value) : [...filters[field], value] };
}

export const clearField = (filters, field) => ({ ...filters, [field]: field === "q" ? "" : [] });
export const setQuery = (filters, text) => ({ ...filters, q: slug(text) });

// ---- sorting ------------------------------------------------------------------------------------

const TEXT_FIRST = new Set(["id", "segment", "source", "stage", "status", "month", "start", "planned", "employment", "assignment", "role"]); // the rest start with the biggest or latest
export const SORT_KEYS = new Set(["id", "segment", "source", "stage", "status", "created", "closed", "cycle", "age", "amount", "today", "prob", "expected"]);

/** A click on a header: the sorted column reverses; another starts with its natural direction. */
export function nextSort(current, key) {
  if (current?.key === key) return { key, dir: current.dir === "asc" ? "desc" : "asc" };
  return { key, dir: TEXT_FIRST.has(key) ? "asc" : "desc" };
}

// ---- the page's state: tab, filters, sort -------------------------------------------------------

/** What the Build tab's chart can be asked: the measure it plots and the dimension it stacks by. */
export const MEASURES = ["dollars", "count"];
export const STACKS = ["sourcegroup", "segment", "source"];
export const GRAIN_NAMES = ["week", "month"];
export const BASES = ["created", "evaluation"];

export const emptyDeals = () => ({ tab: "build", filters: emptyFilters(), sort: null, measure: MEASURES[0], stack: STACKS[0], basis: BASES[0], grain: GRAIN_NAMES[0], week: null, month: null });

/** Months belong to the closed-won table, stages to the open one, the chart's choices to Build; Build's table has neither months nor stages. */
function forTab(deals) {
  const filters = { ...deals.filters, ...(deals.tab === "open" ? { month: [] } : deals.tab === "closed" ? { stage: [] } : { month: [], stage: [] }) };
  const build = deals.tab === "build" ? {} : { measure: MEASURES[0], stack: STACKS[0], basis: BASES[0], grain: GRAIN_NAMES[0], week: null, month: null };
  return { ...deals, ...build, filters };
}

/** Another tab keeps what both tables have (segment, source, amount, search) and starts its own sort. */
export function switchTab(deals, tab) {
  if (deals.tab === tab) return deals;
  return forTab({ ...deals, tab, sort: null });
}

// ---- the hash -----------------------------------------------------------------------------------
// "won-segment-smb-source-paid-events-amount-10to50k-find-0062-sort-closed-desc". Build is the tab at rest, so it says
// nothing until it has more to say ("build-measure-count-stack-source-week-20250630"); "open" and "won" name the other
// two tables, and a close month with no tab word means closed won. A link made before Build existed has filters or a sort
// and no tab word: it is the Open table, as it was then.

const WORD = { segment: "segment", source: "source", stage: "stage", status: "status", month: "closed", band: "amount" };
export const DEAL_WORDS = new Set(["build", "open", "won", "measure", "stack", "basis", "grain", "week", "month", "find", "sort", ...Object.values(WORD)]);

export function encodeDeals(deals) {
  const f = deals.filters;
  const state = forTab(deals).filters;
  const rest = [
    ...LISTS.flatMap((field) => (state[field].length ? [WORD[field], ...state[field]] : [])),
    ...(f.q ? ["find", f.q] : []),
    ...(deals.sort ? ["sort", deals.sort.key, deals.sort.dir] : []),
  ];
  if (deals.tab === "closed") return ["won", ...rest];
  if (deals.tab === "open") return rest.length ? rest : ["open"]; // a link with filters and no tab word is Open, so only the bare tab needs the word
  const build = [
    ...(deals.measure !== MEASURES[0] ? ["measure", deals.measure] : []),
    ...(deals.stack !== STACKS[0] ? ["stack", deals.stack] : []),
    ...(deals.basis !== BASES[0] ? ["basis", deals.basis] : []),
    ...(deals.grain !== GRAIN_NAMES[0] ? ["grain", deals.grain] : []),
    ...(deals.grain === "week" && deals.week ? ["week", deals.week] : []),
    ...(deals.grain === "month" && deals.month ? ["month", deals.month] : []),
    ...rest,
  ];
  return build.length ? ["build", ...build] : [];
}

/** The Build words that take a value, and what a value may be. */
const BUILD_VALUES = {
  measure: (v) => MEASURES.includes(v),
  stack: (v) => STACKS.includes(v),
  basis: (v) => BASES.includes(v),
  grain: (v) => GRAIN_NAMES.includes(v),
  week: (v) => /^\d{8}$/.test(v),
  month: (v) => /^\d{6}$/.test(v),
};

/** Read the deals word at `i` into `deals`; returns how many tokens after it were used, or -1 for a word that is not ours. */
export function readDealsToken(deals, tokens, i, stop = DEAL_WORDS) {
  const word = tokens[i];
  if (!DEAL_WORDS.has(word)) return -1;
  if (word === "open" || word === "won" || word === "build") {
    deals.tab = word === "won" ? "closed" : word;
    tabNamed.add(deals);
    return 0;
  }
  if (word in BUILD_VALUES) {
    // these belong to Build, so naming one names the tab (a month names the grain, too)
    const value = tokens[i + 1];
    deals.tab = "build";
    tabNamed.add(deals);
    if (!BUILD_VALUES[word](value ?? "")) return 0;
    deals[word] = value;
    if (word === "month") deals.grain = "month";
    return 1;
  }
  touched.add(deals);
  if (word === "find") {
    const next = tokens[i + 1];
    if (next === undefined || stop.has(next)) return 0;
    deals.filters.q = slug(next);
    return 1;
  }
  if (word === "sort") {
    const [key, dir] = [tokens[i + 1], tokens[i + 2]];
    if (!SORT_KEYS.has(key) || !["asc", "desc"].includes(dir)) return 0;
    deals.sort = { key, dir };
    return 2;
  }
  const field = LISTS.find((f) => WORD[f] === word);
  let used = 0;
  while (i + used + 1 < tokens.length && !stop.has(tokens[i + used + 1])) {
    const value = tokens[i + ++used];
    if (!deals.filters[field].includes(value)) deals.filters[field].push(value);
  }
  return used;
}

/** The states whose hash named a tab outright, and the ones that carried a filter or sort, while they are being read. */
const tabNamed = new WeakSet();
const touched = new WeakSet();

/** With no tab named: a close month means the closed-won table, the only one with close months; any other filter or sort is a link from before Build, and means Open. */
export function finishDeals(deals) {
  if (tabNamed.has(deals)) return forTab(deals);
  return forTab(deals.filters.month.length ? { ...deals, tab: "closed" } : touched.has(deals) ? { ...deals, tab: "open" } : deals);
}

export function decodeDeals(tokens) {
  const deals = emptyDeals();
  for (let i = 0; i < tokens.length; i++) {
    const used = readDealsToken(deals, tokens, i);
    if (used > 0) i += used;
  }
  return finishDeals(deals);
}
