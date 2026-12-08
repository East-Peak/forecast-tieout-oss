// A hand-made document for the overall rows: a shipped document with the overall block attached to each name, as the engine writes it.
import { readFileSync } from "node:fs";

const at = (f) => new URL(`./data/${f}`, import.meta.url);
const base = () => JSON.parse(readFileSync(at("demand_limited_1.json")));

const ids = (b, metric) => b.assumptions.items.filter((i) => i.metric === metric).map((i) => i.item_id);
const sum = (b, metric, k) => b.assumptions.items.filter((i) => i.metric === metric).reduce((n, i) => n + i[k], 0);

/** One name's entries, in the engine's order. `tweak` changes any entry by metric. */
export function entries(b, tweak = {}) {
  const own = (metric) => ({ items: ids(b, metric), removal_sum_cents: sum(b, metric, "removal_cents"), add_back_sum_cents: sum(b, metric, "add_back_cents"), impact_basis: "sum of isolated lane what-ifs, not additive" });
  const all = [
    { metric: "win_rate", unit: "ratio", label: "Win rate", basis: "lane win rates at plan mix", plan_value: 0.3, plan_value_matched: 0.28, evidence_value: 0.25, coverage: { members: 3, of: 3 }, evidence_coverage: { members: 3, of: 3 }, ...own("win_rate") },
    { metric: "average_deal", unit: "cents", label: "Average deal", basis: "plan bookings / plan won deals", plan_value: 5_000_000, evidence_value: 6_000_000, actual_to_date: 4_000_000, plan_basis: "stated", plan_note: null, coverage: { members: 3, of: 3 }, ...own("average_deal") },
    { metric: "mql_to_opportunity", unit: "ratio", label: "MQL to opportunity", basis: "opportunities per MQL at plan MQL mix", plan_value: 0.2, plan_value_matched: 0.2, evidence_value: 0.1, comparable: false, comparable_reason: "the evidence is a flow estimate", coverage: { members: 2, of: 2 }, evidence_coverage: { members: 2, of: 2 }, ...own("mql_to_opportunity") },
  ];
  return all.map((e) => ({ ...e, ...(tweak[e.metric] ?? {}) }));
}

/** A document at the current schema with `overall` on Total and every segment. `tweak(name)` returns per-metric changes. */
export function overallDoc(tweak = () => ({})) {
  const doc = base();
  doc.schema_version = 12;
  for (const [name, b] of Object.entries(doc.bridge)) {
    b.assumptions.overall = entries(b, tweak(name));
    b.assumptions.overall_omitted = [{ metric: "sales_cycle_median", reason: "no curves" }];
    b.assumptions.plan_reconciliation = {};
  }
  return doc;
}
