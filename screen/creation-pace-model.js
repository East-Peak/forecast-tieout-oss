// The Creation pace card: opportunities created per month against the plan's modeled creation counts (the all-company
// Funnel row). Counts only: the plan models no creation dollars. Pure: no DOM, no I/O.
import { toneOf } from "./vintage-model.js";
import { GRAINS, createdPeriods, filterPeriods } from "./pipeline-build-model.js";
import { selectionCells, isFiltered } from "./filter-model.js";
import { emptyFilters } from "./deals-model.js";

export const NO_MODELED = "No modeled creation for this selection.";

const MINUS = "−";
const HEADROOM = 0.86; // the longest bar or tick leaves this share of the track
const sum = (xs) => xs.reduce((a, b) => a + b, 0);
const signed = (n) => (n === 0 ? "0" : `${n < 0 ? MINUS : "+"}${Math.abs(n)}`);

/**
 * Each history month against its modeled creation, and one total over the complete months; null where the document has no Funnel.
 * Under a filter, the months are the selection's deals and the modeled creation is the selection's own cell on the Funnel (the same
 * cell its Selected row shows); where the selection has none, the card keeps its frame and says so, and shows no counts.
 */
export function creationPace(doc, filters = {}) {
  const total = doc.funnel?.rows.find((r) => r.level === "total");
  if (!total) return null;
  const cell = isFiltered(filters) ? selectionCells(doc.funnel, filters).opportunities_created : total.cells.opportunities_created;
  const series = cell?.not_applicable ? [] : (cell?.monthly ?? []);
  const plan = new Map(series.map((m) => [m.month, m.plan]));
  const frame = { title: "Creation pace", sub: "Opportunities created by month against modeled creation", note: "Counts only. The plan models no creation dollars.", createdLabel: "Created", modeledLabel: "Modeled creation" };
  if (isFiltered(filters) && !series.some((m) => m.plan !== null && m.plan !== undefined)) return { ...frame, none: NO_MODELED, rows: [], total: null, aria: "Opportunities created against modeled creation, none for this selection" };

  const months = filterPeriods(createdPeriods(doc, "month"), filters);
  const scale = Math.max(1, ...months.map((m) => m.count), ...[...plan.values()].map((p) => Math.round(p ?? 0))) / HEADROOM;
  const at = (n) => Number(((n / scale) * 100).toFixed(2));
  const rows = months.map((m) => {
    const label = GRAINS.month.label(m);
    const raw = plan.get(m.start.slice(0, 7)) ?? null;
    const modeled = raw === null ? null : Math.round(raw);
    const diff = modeled === null || !m.complete ? null : m.count - modeled;
    const diffText = diff === null ? "" : signed(diff);
    const tip = [`${label}: ${m.count} created`, modeled === null ? "No modeled creation" : `Modeled creation ${modeled}`, diff === null ? (m.complete ? "" : `Partial month, ${m.days} days, no comparison`) : `${signed(diff)} against modeled creation`].filter(Boolean).join(" · ");
    return {
      month: m.start.slice(0, 7), key: GRAINS.month.key(m), label, created: m.count, modeled, diff, diffText, modeledText: modeled === null ? "No modeled creation" : `${modeled} modeled`, tone: diff === null ? "neutral" : toneOf(diff), partial: !m.complete,
      pct: at(m.count), planPct: modeled === null ? null : at(modeled), tip, aria: tip,
    };
  });

  const done = rows.filter((r) => !r.partial);
  const created = sum(done.map((r) => r.created));
  const modeled = done.every((r) => plan.get(r.month) != null) ? Math.round(sum(done.map((r) => plan.get(r.month)))) : null;
  const diff = modeled === null ? null : created - modeled;
  return {
    ...frame,
    rows,
    total: { label: "Complete months to date", created, modeled, diff, diffText: diff === null ? "" : signed(diff), tone: diff === null ? "neutral" : toneOf(diff), modeledText: modeled === null ? "No modeled creation" : `${modeled} modeled` },
    aria: `Opportunities created against modeled creation, ${rows.length} months`,
  };
}

/** The Pipeline page's state after a pace row is pressed: Month grain, Created basis, that month (again, none), and the table's own filters dropped, because the row's count never used them. */
export function pickPaceMonth(deals, key) {
  const was = deals.grain === "month" && deals.basis === "created" ? deals.month : null;
  return { ...deals, basis: "created", grain: "month", week: null, month: key !== was ? key : null, filters: emptyFilters() };
}
