// The Creation pace card: opportunities created per month against the plan's modeled creation counts (the all-company
// Funnel row). Counts only: the plan models no creation dollars. Pure: no DOM, no I/O.
import { toneOf } from "./vintage-model.js";
import { GRAINS, createdPeriods } from "./pipeline-build-model.js";

const MINUS = "−";
const HEADROOM = 0.86; // the longest bar or tick leaves this share of the track
const sum = (xs) => xs.reduce((a, b) => a + b, 0);
const signed = (n) => (n === 0 ? "0" : `${n < 0 ? MINUS : "+"}${Math.abs(n)}`);

/** Each history month against its modeled creation, and one total over the complete months; null where the document has no Funnel. */
export function creationPace(doc) {
  const total = doc.funnel?.rows.find((r) => r.level === "total");
  const plan = new Map((total?.cells.opportunities_created?.monthly ?? []).map((m) => [m.month, m.plan]));
  if (!total) return null;

  const months = createdPeriods(doc, "month");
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
      month: m.start.slice(0, 7), label, created: m.count, modeled, diff, diffText, modeledText: modeled === null ? "No modeled creation" : `${modeled} modeled`, tone: diff === null ? "neutral" : toneOf(diff), partial: !m.complete,
      pct: at(m.count), planPct: modeled === null ? null : at(modeled), tip, aria: tip,
    };
  });

  const done = rows.filter((r) => !r.partial);
  const created = sum(done.map((r) => r.created));
  const modeled = done.every((r) => plan.get(r.month) != null) ? Math.round(sum(done.map((r) => plan.get(r.month)))) : null;
  const diff = modeled === null ? null : created - modeled;
  return {
    title: "Creation pace",
    sub: "Opportunities created by month against modeled creation",
    note: "Counts only. The plan models no creation dollars.",
    createdLabel: "Created",
    modeledLabel: "Modeled creation",
    rows,
    total: { label: "Complete months to date", created, modeled, diff, diffText: diff === null ? "" : signed(diff), tone: diff === null ? "neutral" : toneOf(diff), modeledText: modeled === null ? "No modeled creation" : `${modeled} modeled` },
    aria: `Opportunities created against modeled creation, ${rows.length} months`,
  };
}
