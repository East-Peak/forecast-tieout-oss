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

/** What each control offers: every value the table has, with how many rows it would give next to the other filters. */
function controlFor(table, filters, field) {
  const pool = table.rows.filter((r) => matches(r, filters, field.id));
  const options = field.values.map((v) => ({
    value: v.value,
    label: v.label,
    count: pool.filter((r) => slug(r.tags[field.id]) === v.value).length,
    selected: filters[field.id].includes(v.value),
  }));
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
export const SORT_KEYS = new Set(["id", "segment", "source", "stage", "status", "created", "closed", "cycle", "age", "amount", "prob", "expected"]);

/** A click on a header: the sorted column reverses; another starts with its natural direction. */
export function nextSort(current, key) {
  if (current?.key === key) return { key, dir: current.dir === "asc" ? "desc" : "asc" };
  return { key, dir: TEXT_FIRST.has(key) ? "asc" : "desc" };
}

// ---- the page's state: tab, filters, sort -------------------------------------------------------

export const emptyDeals = () => ({ tab: "open", filters: emptyFilters(), sort: null });

/** Months belong to the closed-won table, stages to the open one. */
function forTab(deals) {
  const filters = { ...deals.filters, ...(deals.tab === "open" ? { month: [] } : { stage: [] }) };
  return { ...deals, filters };
}

/** Another tab keeps what both tables have (segment, source, amount, search) and starts its own sort. */
export function switchTab(deals, tab) {
  if (deals.tab === tab) return deals;
  return forTab({ ...deals, tab, sort: null });
}

// ---- the hash -----------------------------------------------------------------------------------
// "won-segment-smb-source-paid-events-amount-10to50k-find-0062-sort-closed-desc". Open deals are the
// tab at rest; "won" names the closed-won table, whose months follow the word "closed". A link from
// before the default changed may still say "open", or give close months without "won".

const WORD = { segment: "segment", source: "source", stage: "stage", status: "status", month: "closed", band: "amount" };
export const DEAL_WORDS = new Set(["open", "won", "find", "sort", ...Object.values(WORD)]);

export function encodeDeals(deals) {
  const f = deals.filters;
  const state = forTab(deals).filters;
  return [
    ...(deals.tab === "closed" ? ["won"] : []),
    ...LISTS.flatMap((field) => (state[field].length ? [WORD[field], ...state[field]] : [])),
    ...(f.q ? ["find", f.q] : []),
    ...(deals.sort ? ["sort", deals.sort.key, deals.sort.dir] : []),
  ];
}

/** Read the deals word at `i` into `deals`; returns how many tokens after it were used, or -1 for a word that is not ours. */
export function readDealsToken(deals, tokens, i, stop = DEAL_WORDS) {
  const word = tokens[i];
  if (!DEAL_WORDS.has(word)) return -1;
  if (word === "open" || word === "won") {
    deals.tab = word === "won" ? "closed" : "open";
    tabNamed.add(deals);
    return 0;
  }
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

/** The states whose hash named a tab outright, while they are being read. */
const tabNamed = new WeakSet();

/** A close month with no tab named means the closed-won table, the only one with close months. */
export const finishDeals = (deals) => forTab(!tabNamed.has(deals) && deals.filters.month.length ? { ...deals, tab: "closed" } : deals);

export function decodeDeals(tokens) {
  const deals = emptyDeals();
  for (let i = 0; i < tokens.length; i++) {
    const used = readDealsToken(deals, tokens, i);
    if (used > 0) i += used;
  }
  return finishDeals(deals);
}
