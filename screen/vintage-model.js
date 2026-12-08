// The forecast by vintage: the full-year forecast as it ran at each month end, in four parts, against plan. Pure: no DOM,
// no I/O. Every figure comes from the document's `forecast_vintages`; money is integer cents.
import { fmtMillions, fmtDate, fmtSignedThousands } from "./model.js";
import { PART, plain } from "./overview-model.js";

const HEADROOM = 0.86; // the tallest column leaves this share of the box; the rest is for its label
/** The parts bottom to top, as the document names them in each vintage's total. */
export const STACK = [
  ["booked", "booked_cents"],
  ["open", "open_deals_cents"],
  ["reopen", "lost_reopening_cents"],
  ["new", "future_pipeline_cents"],
];
const pct = (n) => Number(n.toFixed(2));
export const toneOf = (cents) => (cents < 0 ? "behind" : cents > 0 ? "ahead" : "neutral");
const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;

/** One column per vintage (the plan freeze, then each month end), the signed change in total from the one before, and the shared scale. Null where the document has no vintages. */
export function vintageSeries(doc) {
  const v = doc.forecast_vintages;
  if (!v?.vintages?.length) return null;
  const plan = v.vintages.at(-1).total.target_cents;
  const top = Math.max(plan, ...v.vintages.map((x) => x.total.forecast_cents));
  const at = (cents) => pct((cents / (top / HEADROOM)) * 100);
  const columns = v.vintages.map((x, i) => {
    const label = i === 0 ? "Plan freeze" : fmtDate(x.as_of);
    const muted = x.complete === false;
    let level = 0;
    const parts = STACK.map(([id, key]) => {
      const cents = x.total[key];
      const part = { id, label: PART[id].label, color: PART[id].color, cents, text: fmtMillions(cents), bottom: pct(level), height: at(cents) };
      level += part.height;
      return part;
    });
    const total = fmtMillions(x.total.forecast_cents);
    return {
      id: `vintage:${x.as_of}`,
      asOf: x.as_of,
      label,
      cents: x.total.forecast_cents,
      text: total,
      muted,
      parts,
      top: pct(level),
      revision: null,
      tip: `${label}: ${parts.map((p) => `${p.label} ${p.text}`).join(", ")}${muted ? " (not comparable)" : ""}`,
      aria: `${i === 0 ? `${label}, ${fmtDate(x.as_of, true)}` : label}: forecast ${total}${muted ? ", not comparable" : ""}`,
    };
  });
  // a revision needs a complete vintage on both sides: an incomplete one has none of its own, and the next has none from it
  for (let i = 1; i < columns.length; i++) {
    if (columns[i].muted || columns[i - 1].muted) continue;
    const cents = columns[i].cents - columns[i - 1].cents;
    columns[i].revision = { cents, text: fmtSignedThousands(cents), tone: toneOf(cents) };
  }
  const shown = columns.filter((c) => c.revision);
  const net = shown.length ? shown.reduce((a, c) => a + c.revision.cents, 0) : null;
  const excluded = columns.filter((c) => c.muted).length;
  const footer = [net === null ? "" : `Net revision since plan freeze ${fmtSignedThousands(net)}`, excluded ? `${plural(excluded, "vintage", "vintages")} not compared` : ""].filter(Boolean).join(" · ");
  return {
    fiscalYear: v.fiscal_year,
    columns,
    legend: STACK.map(([id]) => ({ label: PART[id].label, color: PART[id].color })),
    plan: { cents: plan, text: `Plan ${fmtMillions(plan)}`, bottom: at(plan) },
    net: net === null ? null : { cents: net, text: fmtSignedThousands(net), tone: toneOf(net) },
    excluded,
    footer,
    method: v.basis ? [plain(v.basis)] : [],
  };
}
