// The deal registry (`doc.deal_registry`): every deal of the as-of state once, as columns and rows. Indexed once per document. Pure: no DOM, no I/O.
import { slug } from "./deals-model.js";

const indexes = new WeakMap();

/** The registry's rows by id (the hash's lower-case word reads too), built on first use and kept for the document. */
export function registryIndex(doc) {
  if (indexes.has(doc)) return indexes.get(doc);
  const block = doc.deal_registry;
  const columns = block?.columns ?? [];
  const byId = new Map();
  for (const row of block?.deals ?? []) byId.set(slug(row[0]), row);
  const lanes = block?.lanes ?? [];
  const deal = (row) => {
    const d = Object.fromEntries(columns.map((c, i) => [c, row[i]]));
    return { ...d, lane: d.lane_at_creation === null ? null : lanes[d.lane_at_creation]?.lane ?? null };
  };
  const index = { byId, columns, lanes, deal };
  indexes.set(doc, index);
  return index;
}

/** A deal's lane at creation (its segment, source group and source), or null where the registry has none. */
export function dealLane(doc, key) {
  const { byId, lanes, columns } = registryIndex(doc);
  const at = byId.get(slug(key))?.[columns.indexOf("lane_at_creation")];
  return at === null || at === undefined ? null : lanes[at];
}

/** One registry deal by id, as an object by column name, or null. */
export function registryDeal(doc, key) {
  const index = registryIndex(doc);
  const row = index.byId.get(slug(key));
  return row ? index.deal(row) : null;
}

const cohorts = new WeakMap();

/**
 * The cohort's deals by lane and outcome (`by.get(lane)` is { won, lost, unresolved }, each a list of registry rows, the
 * largest amount first), built on first use and kept for the document. `at` names the columns the rows are read by. A
 * deal with no cohort lane is in no lane's counts.
 */
export function cohortIndex(doc) {
  if (cohorts.has(doc)) return cohorts.get(doc);
  const { lanes, columns, byId } = registryIndex(doc);
  const col = (name) => columns.indexOf(name);
  const at = { amount: col("amount_cents"), created: col("created"), lane: col("cohort_lane"), outcome: col("cohort_outcome"), end: col("cohort_end") };
  const by = new Map();
  for (const row of byId.values()) {
    const lane = row[at.lane];
    if (lane === null || lane === undefined) continue;
    const key = lanes[lane].lane;
    if (!by.has(key)) by.set(key, { won: [], lost: [], unresolved: [] });
    by.get(key)[row[at.outcome]].push(row);
  }
  const cents = (r) => r[at.amount] ?? -1;
  for (const lists of by.values()) for (const list of Object.values(lists)) list.sort((a, b) => cents(b) - cents(a) || (a[0] < b[0] ? -1 : 1));
  const index = { by, at };
  cohorts.set(doc, index);
  return index;
}
