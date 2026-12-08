// The Forecast by vintage drawer's view model: one vintage's four parts by segment, and what changed from the vintage before.
// Pure: no DOM, no I/O. Every figure is the document's own `forecast_vintages`; money is integer cents.
import { fmtMillions, fmtSignedMillions, fmtSignedThousands, fmtDate } from "./model.js";
import { fmtPart } from "./overview-drawers-model.js";
import { vintageSeries, toneOf, STACK } from "./vintage-model.js";

const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;
const SHORT = "no future-production estimate";

/** One table: a row per part and a Total row, a Total column then one per segment. `cell` makes a cell of its cents. */
function table(title, names, rows, total, cell) {
  const line = (label, get, extra) => ({ label, ...extra, cells: [get(null), ...names.map(get)].map(cell) });
  return {
    title,
    columns: [{ label: "Total" }, ...names.map((label) => ({ label }))],
    rows: rows.map(({ id, label, color, get }) => line(label, get, { id, color })),
    total: line("Total", total, {}),
  };
}

/** What the drawer of one vintage (by its `as_of` date) shows; null for a date the document has no vintage for. */
export function vintageView(doc, asOf) {
  const all = doc.forecast_vintages?.vintages ?? [];
  const at = all.findIndex((x) => x.as_of === asOf);
  if (at < 0) return null;
  const x = all[at];
  const prev = all[at - 1];
  const cols = vintageSeries(doc).columns;
  const col = cols[at];
  const names = Object.keys(x.segments);
  const of = (v) => (name, key) => (name === null ? v.total[key] : v.segments[name][key]);
  const parts = STACK.map(([, key], i) => ({ id: col.parts[i].id, label: col.parts[i].label, color: col.parts[i].color, key }));
  const diff = x.total.forecast_cents - x.total.target_cents;
  const lanes = x.lanes_without_future?.length ?? 0;
  const notes = [];
  let revision = null;
  if (col.muted) notes.push(`${lanes ? plural(lanes, "lane has", "lanes have") : "Some lanes have"} ${SHORT} at this date`);
  else if (prev && cols[at - 1].muted) notes.push(`Not compared with ${fmtDate(prev.as_of)}: it has lanes with ${SHORT}`);
  else if (prev) {
    const change = (name, key) => of(x)(name, key) - of(prev)(name, key);
    const signed = (cents) => ({ cents, text: fmtSignedThousands(cents), tone: toneOf(cents) });
    revision = table(`Revision since ${fmtDate(prev.as_of)}`, names, parts.map((p) => ({ ...p, get: (n) => change(n, p.key) })), (n) => change(n, "forecast_cents"), signed);
  }
  const amount = (cents) => ({ cents, text: fmtPart(cents) });
  return {
    asOf,
    title: col.label,
    subtitle: `Full year, as run ${fmtDate(asOf, true)}`,
    figures: [
      { label: "Forecast", text: fmtMillions(x.total.forecast_cents), note: `Plan ${fmtMillions(x.total.target_cents)}`, tone: "", cents: x.total.forecast_cents },
      { label: "Against plan", text: fmtSignedMillions(diff), note: "", tone: diff < 0 ? "behind" : diff > 0 ? "ahead" : "on", cents: diff },
    ],
    composition: table("Composition", names, parts.map((p) => ({ ...p, get: (n) => of(x)(n, p.key) })), (n) => of(x)(n, "forecast_cents"), amount),
    revision,
    notes,
    neighbors: [at - 1, at + 1].filter((i) => cols[i]).map((i) => ({ id: cols[i].id, label: cols[i].label, earlier: i < at })),
  };
}
