// One deal, looked up across the document's collections, and what its drawer says about it. Pure: no DOM, no I/O.
import { fmtDollars, fmtDate, fmtMillions, fmtThousands, sourceName } from "./model.js";
import { slug } from "./deals-model.js";
import { laneTarget, segmentTarget } from "./rate-grid-model.js";
import { registryDeal } from "./registry-model.js";
import { historyView } from "./deal-history-model.js";

const MONTH_NAMES = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const sum = (list) => list.reduce((a, b) => a + b, 0);
const num = (v) => (typeof v === "number" ? v : null);
const capital = (s) => `${s.charAt(0).toUpperCase()}${s.slice(1)}`;
const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
const MISSING = "Deal not found";

const defined = (o) => Object.fromEntries(Object.entries(o).filter(([, v]) => v !== undefined));

// each collection, read into one shape; a later collection fills in only what it knows
const fromHistory = (r) => defined({ id: r.id, segment: r.segment, source: sourceName(r.source_lane), status: r.status, created: r.created, crmClose: r.close_date, amount: r.amount_cents });
const fromEvidence = (r) => defined({ id: r.id, segment: r.source_lane.split(";")[0].split("=")[1], source: sourceName(r.source_lane), status: r.outcome, created: r.created, closed: r.closed, amount: r.amount_cents });
const fromRecord = (r) => defined({ id: r.id, segment: r.segment, source: r.source, region: r.region, sourcing_rep: r.sourcing_rep, campaign: r.campaign, owner: r.owner, created: r.created, status: r.status, closed: r.closed, amount: r.amount_cents });
const fromRegistry = (r) => defined({ id: r.id, segment: r.lane?.split(";")[0].split("=")[1], source: r.lane ? sourceName(r.lane) : undefined, status: r.status, created: r.created, crmClose: r.close_date, closed: r.closed_on ?? undefined, amount: r.amount_cents });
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
  // the registry holds every deal of the as-of state, so a closed deal the collections above leave out still opens; it fills in under them
  const find = (key) => {
    const known = byKey.get(slug(key));
    const registered = registryDeal(doc, key);
    if (!registered) return known ?? null;
    return { kind: "other", ...fromRegistry(registered), ...known };
  };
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
    { label: "FY win chance", text: win === 0 && o.win_probability_fiscal_year > 0 ? "<1%" : `${win}%`, note: basis ? capital(basis.split(",")[0]) : "", lane },
    { label: "Expected bookings", text: fmtDollars(o.expected_cents_fiscal_year), note: `${shareText} of the ${fmtMillions(total)}` },
  ];
}

/** The medians come from the lane context; with it omitted the figures have no sub-line. The recorded amount has its own section. */
function wonBoxes(deal, lane) {
  const median = (label) => lane?.strips.find((s) => s.label === label)?.median.value;
  const note = (m, show) => (m === undefined ? "" : `lane median ${show(Math.round(m))}`);
  return [
    { label: "Bookings", text: fmtDollars(deal.amount), note: note(median("Bookings"), fmtDollars) },
    { label: "Sales cycle", text: plural(deal.cycle_days, "day"), note: note(median("Sales cycle"), (n) => plural(n, "day")) },
  ];
}

const middle = (xs) => {
  const s = [...xs].sort((a, b) => a - b);
  const m = s.length >> 1;
  return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
};
const dayOf = (iso) => Date.parse(iso) / 864e5;

/** The line from created to won, or from created to the as-of date with the CRM close date where it falls on that line. */
function spanOf(d, asOf) {
  if (d.kind === "won") {
    return { kind: "won", points: [{ key: "created", x: 0, label: "Created", date: fmtDate(d.created, true) }, { key: "won", x: 1, label: "Won", date: fmtDate(d.closed, true) }], middle: plural(d.cycle_days, "day"), behind: null };
  }
  const length = dayOf(asOf) - dayOf(d.created);
  const where = (iso) => (length > 0 ? (dayOf(iso) - dayOf(d.created)) / length : 1);
  const inside = d.crmClose && d.crmClose >= d.created && d.crmClose <= asOf;
  const point = (key, x, label, iso) => ({ key, x, label, date: fmtDate(iso, true), text: `${label} ${fmtDate(iso, true)}` });
  const crm = inside ? point("crm", where(d.crmClose), "CRM close", d.crmClose) : null;
  return {
    kind: "open",
    points: [point("created", 0, "Created", d.created), ...(crm ? [crm] : []), point("asof", 1, "As of", asOf)],
    middle: null,
    behind: crm && d.crmClose < asOf ? { from: crm.x, to: 1 } : null,
  };
}

const days = (n) => `${Math.round(n)} d`;
/** Each strip: what a peer's value is, where this deal's value comes from, and how both read. */
const STRIPS = {
  won: [
    { key: "cycle", label: "Sales cycle", peer: (r) => num(r.cycle_days), self: (d) => num(d.cycle_days), full: (n) => plural(n, "day"), short: days },
    { key: "bookings", label: "Bookings", peer: (r) => num(r.amount_cents), self: (d) => num(d.amount_cents), full: fmtDollars, short: fmtThousands },
  ],
  open: [
    { key: "age", label: "Age vs won cycles", peer: (r) => num(r.cycle_days), self: (d) => num(d.age_days), full: (n) => plural(n, "day"), short: days },
    { key: "amount", label: "Amount", peer: (r) => num(r.amount_cents), self: (d) => (d.expected_uses_lane_average_size ? null : num(d.amount_cents)), full: fmtDollars, short: fmtThousands },
  ],
};

function strip(spec, d, wins, peers) {
  const own = spec.self(d);
  if (own === null) return null;
  const values = peers.map(spec.peer);
  const lo = Math.min(own, ...values);
  const hi = Math.max(own, ...values);
  const x = (v) => (hi > lo ? (v - lo) / (hi - lo) : 0);
  const used = new Map([[own, 1]]);
  const dots = peers.map((r, i) => {
    const row = used.get(values[i]) ?? 0;
    used.set(values[i], row + 1);
    return { id: r.id, value: values[i], x: x(values[i]), row, title: `${r.id}: ${spec.full(values[i])}` };
  });
  const mid = middle(wins.map(spec.peer));
  const end = (v) => ({ value: v, x: x(v), text: spec.short(v) });
  return {
    key: spec.key,
    label: spec.label,
    rows: Math.max(...used.values()),
    min: end(lo),
    max: end(hi),
    median: { value: mid, x: x(mid), text: `lane median ${spec.short(mid)}` },
    self: { id: d.id, value: own, x: x(own), row: 0, title: `${d.id}: ${spec.full(own)}` },
    dots,
  };
}

/** This deal against the deals won in its lane; null for a deal with fewer than three peers to stand beside. */
function laneContextOf(doc, d) {
  if (d.kind !== "won" && d.kind !== "open") return null;
  const wins = doc.deals.closed_won.filter((r) => r.source_lane === d.source_lane);
  const peers = wins.filter((r) => r.id !== d.id);
  if (peers.length < 3) return null;
  const strips = STRIPS[d.kind].map((spec) => strip(spec, d, wins, peers)).filter(Boolean);
  return strips.length ? { caption: `${wins.length} ${d.segment} ${d.source} deals won this year`, strips } : null;
}

/** Booked against recorded: the smaller amount solid, the difference hatched, both scaled to the larger. */
function reconcileOf(d) {
  const booked = num(d.amount);
  const recorded = num(d.recorded_amount_cents);
  if (d.kind !== "won" || booked === null || recorded === null || booked === recorded) return null;
  const larger = Math.max(booked, recorded);
  const solid = Math.min(booked, recorded);
  return {
    bookedText: fmtDollars(booked),
    recordedText: fmtDollars(recorded),
    diffText: fmtDollars(larger - solid),
    direction: booked < recorded ? "below" : "above",
    solidPct: (solid / larger) * 100,
    diffPct: ((larger - solid) / larger) * 100,
  };
}

/** The record's gaps, each only when true. */
function flagsOf(d, asOf, reconcile) {
  const live = d.kind === "open";
  const owned = live || d.kind === "won";
  return [
    ...(owned && (!d.sourcing_rep || d.sourcing_rep === "Unknown") ? ["No sourcing rep"] : []),
    ...(reconcile ? ["Booked differs from recorded"] : []),
    ...(live && d.crmClose < asOf ? ["Past close date"] : []),
    ...(live && d.expected_uses_lane_average_size ? ["No amount recorded"] : []),
  ];
}

/** Where the deal's clock starts: an opportunity exists only once sales has accepted the lead. */
const CREATED = "Created · sales accepted";

function factsOf(d) {
  const person = [fact("Owner", d.owner ?? "Unknown"), fact("Sourced by", d.sourcing_rep ?? "Unknown"), fact("Campaign", d.campaign ?? "None")];
  const known = (label, text) => (text ? [fact(label, text)] : []);
  if (d.kind === "open") return [fact(CREATED, fmtDate(d.created, true)), fact("Age", plural(d.age_days, "day")), fact("CRM close date", fmtDate(d.crmClose, true)), ...person];
  if (d.kind === "won") return [fact(CREATED, fmtDate(d.created, true)), fact("Closed", fmtDate(d.closed, true)), fact("Cycle", plural(d.cycle_days, "day")), ...person];
  return [
    ...known(CREATED, d.created && fmtDate(d.created, true)),
    ...known(d.closed ? "Closed" : "Close date", (d.closed ?? d.crmClose) && fmtDate(d.closed ?? d.crmClose, true)),
    ...(d.owner ? person : []),
  ];
}

/** The last sentence of the registry's own basis: what a history row is dated by. */
const historyBasis = (doc) => {
  const sentence = doc.deal_registry?.basis?.split(/\.\s+/).at(-1);
  return sentence ? `${capital(sentence)}.` : null;
};

function methodOf(doc, d, forecast, history) {
  const basis = history ? [historyBasis(doc)].filter(Boolean) : [];
  if (!forecast) return basis;
  const f = doc.deal_forecast;
  const split = d.expected_cents_after_reopen_fiscal_year > 0
    ? `Of the ${fmtDollars(d.expected_cents_fiscal_year)} expected this fiscal year, ${fmtDollars(d.expected_cents_current_spell_fiscal_year)} is from winning in its current attempt and ${fmtDollars(d.expected_cents_after_reopen_fiscal_year)} from being lost, reopened and won.`
    : `All of the ${fmtDollars(d.expected_cents_fiscal_year)} expected this fiscal year is from winning in its current attempt.`;
  return [`${capital(f.basis)}.`, `${capital(f.bases[forecast.row.basis])}.`, split, ...basis];
}

/** What the deal drawer shows for one deal, or `{ missing }` where the document has no such deal. */
export function dealView(doc, key) {
  const d = dealLookup(doc)(key);
  if (!d) return { id: key, missing: MISSING };
  const forecast = d.kind === "open" ? forecastView(doc, d) : null;
  const status = d.kind === "open" ? "Open" : d.kind === "won" ? "Won" : capital(d.status ?? "unknown");
  const winLane = laneTarget(doc.funnel, d.segment, d.source);
  const asOf = doc.funnel.window.as_of;
  const laneContext = laneContextOf(doc, d);
  const reconcile = reconcileOf(d);
  const boxes = d.kind === "open" ? openBoxes(doc, d, forecast, winLane) : d.kind === "won" ? wonBoxes(d, laneContext) : [{ label: "Amount", ...(num(d.amount) === null ? { text: "None", na: true } : { text: fmtDollars(d.amount) }), note: "" }];
  const passed = d.kind === "open" && d.crmClose < asOf;
  const registered = registryDeal(doc, d.id);
  const history = registered ? historyView(registered) : null;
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
    span: d.kind === "won" || d.kind === "open" ? spanOf(d, asOf) : null,
    laneContext,
    reconcile,
    flags: flagsOf(d, asOf, reconcile),
    forecast: forecast && { months: forecast.months, after: forecast.after, afterLine: forecast.afterLine },
    fact: passed ? `CRM close date ${fmtDate(d.crmClose, true)} has passed.` : null,
    facts: factsOf(d),
    history,
    method: methodOf(doc, d, forecast, history),
  };
}
