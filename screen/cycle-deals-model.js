// The won deals behind a single source's sales cycle, longest cycle first. Pure: no DOM, no I/O.
import { fmtDate, fmtDollars, sourceName } from "./model.js";
import { recordScope, universe } from "./filter-model.js";

/**
 * The deals of `doc.deals.closed_won` in the row's one source (and its segment, where it has one), each with its
 * created and closed dates, cycle days and amount. `caption` is the window of that list as the document states it (every
 * deal won in the fiscal year to the as-of date), which is not the cohort of the modeled median. Null for a row that is
 * not one source.
 */
export function cycleDeals(doc, funnel, row, filters = {}) {
  const u = universe(funnel);
  const limit = recordScope(funnel, row, filters);
  const sources = limit.sources ?? u.sources;
  if (!u.sigOf(row).source || sources.length !== 1) return null;
  const money = (cents) => (typeof cents === "number" ? fmtDollars(cents) : "–");
  const rows = doc.deals.closed_won
    .filter((d) => sourceName(d.source_lane) === sources[0] && (!limit.segments || limit.segments.includes(d.segment)))
    .sort((a, b) => (b.cycle_days ?? -1) - (a.cycle_days ?? -1))
    .map((d) => ({ id: d.id, created: fmtDate(d.created, true), closed: fmtDate(d.closed, true), cycle: d.cycle_days, cycleText: typeof d.cycle_days === "number" ? String(d.cycle_days) : "–", amount: money(d.amount_cents) }));
  return { title: "Won deals", caption: `closed ${fmtDate(funnel.window.fiscal_year_start)} to ${fmtDate(funnel.window.as_of)}`, rows };
}
