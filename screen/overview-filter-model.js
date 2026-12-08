// The Overview under a filter: the headline and the tiles of the selection, and which cards can say nothing about it.
// Pure: no DOM, no I/O. Figures are the engine's own rows (or their sums), picked by the Funnel's selection logic.
import { fmtMillions } from "./model.js";
import { standing, standWords, delta, TONE, pipelineTile } from "./overview-model.js";
import { FILTER_DIMS, selectionCells, filterChips, valueLabel, laneKept, NOTHING_MATCHES } from "./filter-model.js";
import { dealLane } from "./registry-model.js";

/** What a filter leaves out of the page is said once, in one card that names the cards. */
export const HELD_TITLE = "Company-wide only";
export const HELD_SUB = "Not shown under a filter";
export const NO_PLAN = "No annual plan available for this selection";

const isNumber = (v) => typeof v === "number";
const orList = (values) => (values.length < 2 ? values.join("") : `${values.slice(0, -1).join(", ")} or ${values.at(-1)}`);
const suffixed = (dim, v) => (dim === "segment" || v === "Unknown" ? valueLabel(dim, v) : `${valueLabel(dim, v)}-sourced`);

/** What the selection is called in a headline: "Enterprise", "Marketing-sourced", "Sourced from Paid or Events". */
export function subjectOf(filters) {
  return FILTER_DIMS.filter((d) => filters[d])
    .map((dim) => {
      const values = filters[dim];
      if (dim === "segment" || values.length === 1) return orList(values.map((v) => suffixed(dim, v)));
      return `Sourced from ${orList(values.map((v) => valueLabel(dim, v)))}`;
    })
    .join(" · ");
}

/** The line under the headline: the selection's part of the company forecast, never a forecast of its own. */
function contribution(filters) {
  const chips = filterChips(filters);
  const only = chips.length === 1 && chips[0].values.length === 1 ? chips[0] : null;
  if (only && only.values[0] !== "No source recorded") return `${only.values[0]}'s contribution to the company forecast · full year`;
  return `Contribution to the company forecast · ${chips.map((c) => orList(c.values)).join(" · ")} · full year`;
}

/** A plan is a stated target only for segments; a plan at any source grain is the model's, whatever its basis says. */
export function planKind(filters, cell) {
  if (!isNumber(cell.plan) || cell.plan_basis === "absent") return "none";
  const bySource = Boolean(filters.source_group || filters.source);
  return !bySource && (cell.plan_basis === "stated" || cell.plan_basis === "derived") ? "stated" : "modeled";
}

const sum = (xs) => xs.reduce((a, b) => a + b, 0);
const segmentsOnly = (filters) => Boolean(filters.segment) && !filters.source_group && !filters.source;

// ---- the cards a filter brings back: each figure a sum over the selection's own deals or segments -------------------

/** The cards no filter can honor, in page order: the burn-up and the weeks stand on company-wide months; the forecast's parts and vintages exist by segment only. */
export const heldTitles = (doc, filters) => ["Bookings burn-up", ...(segmentsOnly(filters) ? [] : ["Forecast composition", "Forecast by vintage"]), "Pipeline build by week"];

/** A quarter bridge cut to the deals whose lane the filters keep: counts and cents re-added from the listed deals. */
export function bridgeNarrower(doc, filters) {
  const cut = (items, cents) => {
    const kept = items.filter((i) => laneKept(dealLane(doc, i.id), filters));
    return { items: kept, count: kept.length, [cents]: sum(kept.map((i) => i[cents] ?? 0)) };
  };
  const side = (s) => ({ ...s, ...cut(s.items, "face_cents") });
  const cause = (c) => { const { items, count, cents } = cut(c.items, "cents"); return { ...c, items, deals: count, cents, amount_differs: null }; };
  return (b) => {
    // the lists hold priced deals only: the deals left out for having no amount are named apart, and the selection's are the ones its lanes keep
    const unpriced = (b.without_amount?.deals ?? []).filter((id) => laneKept(dealLane(doc, id), filters));
    const without_amount = { opening: Math.min(b.without_amount?.opening ?? 0, unpriced.length), closing: Math.min(b.without_amount?.closing ?? 0, unpriced.length), deals: unpriced };
    return { ...b, opening: side(b.opening), closing: side(b.closing), causes: b.causes.map(cause), unexplained: b.unexplained && cause(b.unexplained), without_amount };
  };
}

const COMPOSED = ["closed_to_date_cents", "from_open_deals_cents", "from_future_pipeline_not_yet_created_cents", "from_lost_deals_reopening_cents"];

/** What the forecast walk stands on for chosen segments (the composition's parts added, their open deals, their cell); null where a source is named, as the parts are by segment only. */
export function forecastScope(doc, filters) {
  const names = filters.segment;
  if (!segmentsOnly(filters) || !names.every((n) => doc.forecast_composition[n])) return null;
  const b = selectionCells(doc.funnel, filters).bookings;
  const open = doc.deals.open.filter((d) => names.includes(d.segment));
  return { c: Object.fromEntries(COMPOSED.map((k) => [k, sum(names.map((n) => doc.forecast_composition[n][k]))])), b, open: { count: open.length, face_cents: sum(open.map((d) => d.amount_cents ?? 0)) }, segments: names, stated: planKind(filters, b) === "stated" };
}

const VINTAGE_SUMS = ["forecast_cents", "booked_cents", "open_deals_cents", "lost_reopening_cents", "future_pipeline_cents", "target_cents"];

/** The document with each forecast vintage cut to the chosen segments (their parts added); null where a source is named or there are no vintages. */
export function vintageDoc(doc, filters) {
  const v = doc.forecast_vintages;
  const names = filters.segment;
  if (!segmentsOnly(filters) || !v?.vintages?.length || !v.vintages.every((x) => names.every((n) => x.segments[n]))) return null;
  const vintages = v.vintages.map((x) => ({ ...x, total: Object.fromEntries(VINTAGE_SUMS.map((k) => [k, sum(names.map((n) => x.segments[n][k]))])), complete: names.every((n) => !x.segments[n].lanes_without_future?.length) }));
  return { ...doc, forecast_vintages: { ...v, vintages } };
}

const oneLine = (t) => ({ ...t, tip: `${t.label}: ${t.value}, ${t.delta || t.note}` });

/** The headline, the tiles and the raw figures of a filtered Overview; null with no filter (the page is the company's then). */
export function filteredOverview(doc, filters) {
  if (!FILTER_DIMS.some((d) => filters[d])) return null;
  const cells = selectionCells(doc.funnel, filters);
  const b = cells.bookings;
  if (b.actual_note === NOTHING_MATCHES || !isNumber(b.actual)) return { headline: { text: NOTHING_MATCHES, explanation: "" }, plan: { kind: "none" }, figures: null, tiles: [] };
  const open = isNumber(b.forecast);
  const vsPlan = standing(open ? b.forecast : b.actual, b.plan);
  const kind = vsPlan ? planKind(filters, b) : "none";
  const word = kind === "modeled" ? "modeled plan" : "plan";
  const lead = `${subjectOf(filters)}: ${fmtMillions(open ? b.forecast : b.actual)} ${open ? "forecast" : "actual"}`;
  const text = kind === "none" ? `${lead}. ${NO_PLAN}` : `${lead} vs ${fmtMillions(b.plan)} ${word}, ${standWords(vsPlan)}`;
  const ofForecast = open && b.forecast > 0 ? `${Math.round((b.actual / b.forecast) * 100)}% of forecast` : "";
  const won = cells.won_deals;
  const sliver = isNumber(won.plan_to_date) && won.plan_to_date > 0 && Math.round(won.plan_to_date) === 0; // a plan of less than one deal: no percent stands on it
  const wonStanding = kind === "none" || !isNumber(won.actual) || sliver ? null : standing(won.actual, won.plan_to_date);
  const planTile =
    kind === "none"
      ? { value: "None", note: NO_PLAN, label: "Plan" }
      : { value: fmtMillions(b.plan), note: kind === "stated" ? "Stated target" : "No stated target by source", label: kind === "stated" ? "Plan" : "Modeled plan" };
  const out = [
    { id: "booked", label: "Booked to date", value: fmtMillions(b.actual), delta: "", tone: "neutral", note: ofForecast },
    { id: "forecast", label: "Forecast, full year", value: open ? fmtMillions(b.forecast) : "None", delta: kind !== "none" && open ? delta(vsPlan, `vs ${word}`) : "", tone: kind !== "none" && open ? TONE[vsPlan.dir] : "neutral", note: kind === "none" ? NO_PLAN : `${kind === "modeled" ? "Modeled plan" : "Plan"} ${fmtMillions(b.plan)}` },
    { id: "plan", tone: "neutral", delta: "", ...planTile },
    { id: "won", label: "Won deals to date", value: isNumber(won.actual) ? String(won.actual) : "None", delta: wonStanding ? delta(wonStanding, `vs ${kind === "modeled" ? "modeled plan" : "plan"} to date`, (n) => `${n > 0 ? "+" : "−"}${Math.abs(n)}`) : "", tone: wonStanding ? TONE[wonStanding.dir] : "neutral", note: isNumber(won.plan_to_date) && kind !== "none" ? `${kind === "modeled" ? "Modeled plan" : "Plan"} to date ${sliver ? "under 1" : Math.round(won.plan_to_date)}` : "No plan to date" },
  ];
  return {
    headline: { text, explanation: contribution(filters) },
    plan: { kind },
    figures: { booked: b.actual, forecast: b.forecast, plan: b.plan, won: won.actual },
    tiles: [...out, pipelineTile(doc, bridgeNarrower(doc, filters))].filter(Boolean).map(oneLine),
  };
}
