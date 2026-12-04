// The funnel grid's view model: the document's funnel block to what the screen draws. Pure: no DOM, no I/O.
import { fmtThousands, fmtValue } from "./model.js";

const MINUS = "−";
const BEHIND_AT = 0.05; // behind plan by this share or more reads as behind
const HIDDEN_BY_DEFAULT = new Set(["mql_to_opportunity", "sales_cycle_median"]);

const round1 = (n) => Math.round(n * 10) / 10;

function count(n) {
  if (Number.isInteger(n) || n >= 100) return Math.round(n).toLocaleString("en-US");
  return String(round1(n));
}

function show(n, unit) {
  return unit === "count" ? count(n) : unit === "cents" ? fmtThousands(n) : fmtValue(n, unit);
}

const signedPct = (ratio) => {
  const p = Math.round((ratio - 1) * 100);
  return `${p > 0 ? "+" : p < 0 ? MINUS : ""}${Math.abs(p)}%`;
};

/** What one cell draws: the figure, its verdict against plan, a bar, and the two lines beneath. */
export function cellFigures(cell, stage, period) {
  const toDate = period === "todate";
  const plan = toDate ? cell.plan_to_date : cell.plan;
  const fmt = (n) => show(n, stage.unit);
  const hasActual = cell.actual !== null;
  const forecast = cell.forecast;
  const open = forecast !== null && !toDate; // a forecast is held against the plan for the year
  const basis = cell.basis ? `${count(cell.basis.count)} ${cell.basis.noun}` : "";
  const left = forecast !== null ? `fcst ${fmt(forecast)}` : basis;
  const out = { text: hasActual ? fmt(cell.actual) : "–", pct: "", verdict: "none", bar: null, left: hasActual ? left : "", right: "plan not stated", why: cell.plan_note };
  if (!hasActual || plan === null || plan === 0) return out;
  const measured = open ? forecast : cell.actual;
  const ratio = measured / plan;
  const better = stage.kind === "days" ? 1 - ratio : ratio - 1;
  return {
    ...out,
    pct: signedPct(ratio),
    verdict: better <= -BEHIND_AT + 1e-9 ? "behind" : "ahead",
    bar: { solid: round1(Math.min(100, (cell.actual / plan) * 100)), hatch: open ? round1(Math.min(100, (forecast / plan) * 100)) : 0 },
    right: `plan ${toDate && forecast !== null ? "to date " : ""}${fmt(plan)}`,
  };
}

/** The columns to draw: the funnel's order, with the two secondary stages only when asked for. */
export function visibleStages(funnel, all) {
  return funnel.stages.filter((s) => all || !HIDDEN_BY_DEFAULT.has(s.id));
}
