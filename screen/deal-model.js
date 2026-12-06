// One deal, looked up across the document's collections, and what its drawer says about it. Pure: no DOM, no I/O.
import { fmtDollars, fmtDate, fmtMillions, fmtThousands, sourceName } from "./model.js";
import { slug } from "./deals-model.js";
import { laneTarget, segmentTarget } from "./rate-grid-model.js";

const MONTH_NAMES = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const sum = (list) => list.reduce((a, b) => a + b, 0);
const num = (v) => (typeof v === "number" ? v : null);
const capital = (s) => `${s.charAt(0).toUpperCase()}${s.slice(1)}`;
const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
const MISSING = "This deal is not in this company’s data.";

const defined = (o) => Object.fromEntries(Object.entries(o).filter(([, v]) => v !== undefined));

// each collection, read into one shape; a later collection fills in only what it knows
const fromHistory = (r) => defined({ id: r.id, segment: r.segment, source: sourceName(r.source_lane), status: r.status, created: r.created, crmClose: r.close_date, amount: r.amount_cents });
const fromEvidence = (r) => defined({ id: r.id, segment: r.source_lane.split(";")[0].split("=")[1], source: sourceName(r.source_lane), status: r.outcome, created: r.created, closed: r.closed, amount: r.amount_cents });
const fromRecord = (r) => defined({ id: r.id, segment: r.segment, source: r.source, region: r.region, sourcing_rep: r.sourcing_rep, campaign: r.campaign, owner: r.owner, created: r.created, status: r.status, closed: r.closed, amount: r.amount_cents });
const fromDeal = (kind) => (r) => defined({ ...r, kind, source: sourceName(r.source_lane), status: kind === "open" ? "open" : "won", crmClose: r.close_date, amount: r.amount_cents });

const lookups = new WeakMap();

/**
 * `find(id)` returns the merged deal or null; it takes the hash's lower-case word as well as the id. Open and won deals
 * come from `deals`, and what the funnel's records, the history and the evidence behind the plan's rates know fills in under them. A deal known only there is kind "other".
 */
export function dealLookup(doc) {
  if (lookups.has(doc)) return lookups.get(doc);
  const byKey = new Map();
  const add = (read, record) => {
    const key = slug(record.id);
    byKey.set(key, { ...(byKey.get(key) ?? { kind: "other" }), ...read(record) });
  };
  const evidence = [doc.evidence, ...Object.values(doc.evidence_by_item ?? {})].flatMap((e) => e?.deals ?? []);
  for (const r of evidence) add(fromEvidence, r);
  for (const r of doc.history?.deal_index ?? []) add(fromHistory, r);
  for (const r of doc.funnel?.records?.opportunities ?? []) add(fromRecord, r);
  for (const r of doc.deals.closed_won) add(fromDeal("won"), r);
  for (const r of doc.deals.open) add(fromDeal("open"), r);
  const find = (key) => byKey.get(slug(key)) ?? null;
  lookups.set(doc, find);
  return find;
}

const unknownish = (text) => text === "Unknown" || text === "None";
const fact = (label, text) => ({ label, text, muted: unknownish(text) });

/** The bars: this deal's expected bookings by month (current attempt and reopen together) for the fiscal year, and what falls after it. */
function forecastView(doc, deal) {
  const f = doc.deal_forecast;
  const row = f?.deals.find((d) => slug(d.id) === slug(deal.id));
  if (!row) return null;
  const end = doc.funnel.window.fiscal_year_end.slice(0, 7);
  const cents = f.months.map((_, i) => row.expected_cents[i] + row.reopen_expected_cents[i]);
  const n = f.months.filter((m) => m <= end).length;
  const most = Math.max(0, ...cents.slice(0, n));
  const top = most > 0 ? cents.indexOf(most) : -1;
  const months = f.months.slice(0, n).map((month, i) => {
    const [y, m] = month.split("-").map(Number);
    return { month, label: MONTH_NAMES[m - 1].slice(0, 3), title: `${MONTH_NAMES[m - 1]} ${y}: ${fmtDollars(cents[i])}`, cents: cents[i], text: fmtThousands(cents[i]), pct: most ? (cents[i] / most) * 100 : 0, top: i === top };
  });
  const after = sum(cents.slice(n));
  return { months, after: { cents: after }, afterLine: after >= 50 ? `${fmtDollars(after)} more is expected after the fiscal year.` : null, row };
}

function openBoxes(doc, deal, forecast, lane) {
  const o = deal;
  const imputed = o.expected_uses_lane_average_size || forecast?.row.amount_imputed;
  const basis = forecast && doc.deal_forecast.bases[forecast.row.basis];
  const total = sum(doc.deals.open.map((d) => d.expected_cents_fiscal_year));
  const share = total ? (o.expected_cents_fiscal_year / total) * 100 : 0;
  const shareText = share > 0 && share < 0.05 ? "<0.1%" : `${share < 10 ? share.toFixed(1) : Math.round(share)}%`;
  const win = Math.round(o.win_probability_fiscal_year * 100);
  return [
    { label: "Amount", ...(num(o.amount) === null ? { text: "None", na: true } : { text: fmtDollars(o.amount) }), note: imputed ? "none recorded: expected size of its segment and source used" : "" },
    { label: "Win chance this fiscal year", text: win === 0 && o.win_probability_fiscal_year > 0 ? "<1%" : `${win}%`, note: basis ? capital(basis.split(",")[0]) : "", lane },
    { label: "Expected bookings", text: fmtDollars(o.expected_cents_fiscal_year), note: `${shareText} of the ${fmtMillions(total)}` },
  ];
}

function wonBoxes(deal) {
  const recorded = num(deal.recorded_amount_cents);
  return [
    { label: "Bookings", text: fmtDollars(deal.amount), note: "" },
    { label: "Sales cycle", text: plural(deal.cycle_days, "day"), note: "" },
    ...(recorded !== null && recorded !== deal.amount ? [{ label: "Recorded amount", text: fmtDollars(recorded), note: "" }] : []),
  ];
}

function factsOf(d) {
  const person = [fact("Owner", d.owner ?? "Unknown"), fact("Sourced by", d.sourcing_rep ?? "Unknown"), fact("Campaign", d.campaign ?? "None")];
  const known = (label, text) => (text ? [fact(label, text)] : []);
  if (d.kind === "open") return [fact("Created", fmtDate(d.created, true)), fact("Age", plural(d.age_days, "day")), fact("CRM close date", fmtDate(d.crmClose, true)), ...person];
  if (d.kind === "won") return [fact("Created", fmtDate(d.created, true)), fact("Closed", fmtDate(d.closed, true)), fact("Cycle", plural(d.cycle_days, "day")), ...person];
  return [
    ...known("Created", d.created && fmtDate(d.created, true)),
    ...known(d.closed ? "Closed" : "Close date", (d.closed ?? d.crmClose) && fmtDate(d.closed ?? d.crmClose, true)),
    ...(d.owner ? person : []),
  ];
}

function methodOf(doc, d, forecast) {
  if (!forecast) return [];
  const f = doc.deal_forecast;
  const split = d.expected_cents_after_reopen_fiscal_year > 0
    ? `Of the ${fmtDollars(d.expected_cents_fiscal_year)} expected this fiscal year, ${fmtDollars(d.expected_cents_current_spell_fiscal_year)} is from winning in its current attempt and ${fmtDollars(d.expected_cents_after_reopen_fiscal_year)} from being lost, reopened and won.`
    : `All of the ${fmtDollars(d.expected_cents_fiscal_year)} expected this fiscal year is from winning in its current attempt.`;
  return [`${capital(f.basis)}.`, `${capital(f.bases[forecast.row.basis])}.`, split];
}

/** What the deal drawer shows for one deal, or `{ missing }` where the document has no such deal. */
export function dealView(doc, key) {
  const d = dealLookup(doc)(key);
  if (!d) return { id: key, missing: MISSING };
  const forecast = d.kind === "open" ? forecastView(doc, d) : null;
  const status = d.kind === "open" ? "Open" : d.kind === "won" ? "Won" : capital(d.status ?? "unknown");
  const winLane = laneTarget(doc.funnel, d.segment, d.source);
  const boxes = d.kind === "open" ? openBoxes(doc, d, forecast, winLane) : d.kind === "won" ? wonBoxes(d) : [{ label: "Amount", ...(num(d.amount) === null ? { text: "None", na: true } : { text: fmtDollars(d.amount) }), note: "" }];
  const passed = d.kind === "open" && d.crmClose < doc.funnel.window.as_of;
  const chips = [[status], ...(d.kind === "open" ? [[d.stage]] : []), [d.segment, "segment"], [d.source, "lane"], [d.region]].filter(([c]) => c && c !== "Unknown");
  const segment = segmentTarget(doc.funnel, d.segment);
  const targets = { segment, lane: winLane };
  return {
    id: d.id,
    kind: d.kind,
    chips: chips.map(([c]) => c),
    chipLinks: chips.map(([, kind]) => (kind && targets[kind] ? { kind, target: targets[kind] } : null)),
    winLane: d.kind === "open" ? winLane : null,
    boxes,
    forecast: forecast && { months: forecast.months, after: forecast.after, afterLine: forecast.afterLine },
    fact: passed ? `CRM close date ${fmtDate(d.crmClose, true)} has passed.` : null,
    facts: factsOf(d),
    method: methodOf(doc, d, forecast),
  };
}
