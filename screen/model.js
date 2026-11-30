// The document -> view model. Pure: no DOM, no I/O. Money is integer cents throughout.

const MINUS = "−";
const NA = "not available";

// The bar's stacking order, outward from zero. The list below the bar reads in LIST_ORDER.
export const PARTS = [
  "plan_never_tied",
  "state_against_phasing",
  "evidence_refresh_of_unstated_inputs",
  "assumptions_not_holding",
];
const LIST_ORDER = [
  "plan_never_tied",
  "state_against_phasing",
  "assumptions_not_holding",
  "evidence_refresh_of_unstated_inputs",
];
export const PART_COLORS = {
  plan_never_tied: "#1f2328",
  state_against_phasing: "#b42318",
  assumptions_not_holding: "#d97706",
  evidence_refresh_of_unstated_inputs: "#8c959f",
};

const BAR_ZERO = 27; // percent from the left where the grid bar's zero line sits
const BAR_RIGHT = 97.5;
const ITEM_ZERO = 33.3; // the same for the item bars
const ITEM_LEFT = 2;
const ITEM_RIGHT = 98.5;
const TIES_WITHIN = 0.01; // the plan "ties in total" inside this share of target
const NEAR_TARGET = 0.02; // a plan or forecast this near target reads as neutral
const SHOWN_ITEMS = 6;
const TICK_MAX = 99.6;

// ---- formatting ------------------------------------------------------------------------------

const sign = (cents, text) => (cents < 0 && text !== "0" ? MINUS : "");

function millions(cents) {
  return (Math.abs(cents) / 1e8).toFixed(2);
}

export function fmtMillions(cents) {
  const m = millions(cents);
  return `${Number(m) === 0 ? "" : sign(cents, "x")}$${m}M`;
}

export function fmtSignedMillions(cents) {
  if (Number(millions(cents)) === 0) return fmtMillions(0);
  return `${cents > 0 ? "+" : MINUS}$${millions(cents)}M`;
}

function thousands(cents) {
  const dollars = Math.abs(cents) / 100;
  if (dollars >= 1e6) return `$${(dollars / 1e6).toFixed(2)}M`;
  if (dollars === 0) return "$0";
  const k = Math.round(dollars / 1000);
  return k === 0 ? "<$1K" : `$${k}K`;
}

export function fmtThousands(cents) {
  const t = thousands(cents);
  return t === "$0" || t === "<$1K" ? t : `${cents < 0 ? MINUS : ""}${t}`;
}

export function fmtSignedThousands(cents) {
  const t = thousands(cents);
  if (t === "$0") return t;
  return `${cents < 0 ? MINUS : "+"}${t}`;
}

export function fmtDollars(cents) {
  const whole = Math.round(Math.abs(cents) / 100);
  return `${whole === 0 ? "" : sign(cents, "x")}$${whole.toLocaleString("en-US")}`;
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export function fmtDate(iso, withYear) {
  const [y, m, d] = iso.split("-").map(Number);
  return `${MONTHS[m - 1]} ${d}${withYear ? `, ${y}` : ""}`;
}

const plain = (n, digits) => String(Number(n.toFixed(digits)));

export function fmtValue(v, unit) {
  if (v === null || v === undefined) return null;
  switch (unit) {
    case "ratio":
      return `${plain(v * 100, 1)}%`;
    case "days":
      return `${Math.round(v)} d`;
    case "cents":
      return fmtThousands(v);
    default:
      return plain(v, 2);
  }
}

function daysBetween(a, b) {
  const t = (s) => Date.UTC(...s.split("-").map((x, i) => (i === 1 ? x - 1 : +x)));
  return Math.round((t(b) - t(a)) / 864e5);
}

const ACRONYMS = { ae: "AE", bdr: "BDR", mql: "MQL", sql: "SQL" };
const METRIC_NAMES = { sales_cycle_median: "Sales cycle", average_deal: "Average deal" };

export function metricLabel(metric) {
  if (METRIC_NAMES[metric]) return METRIC_NAMES[metric];
  const words = metric.replace(/^provisional_/, "").split("_");
  const text = words.map((w) => ACRONYMS[w] ?? w).join(" ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

export function laneLabel(planLane) {
  return planLane
    .split(";")
    .map((kv) => kv.split("="))
    .filter(([k]) => k !== "segment")
    .map(([k, v]) => (k === "source.group" ? `${v.toLowerCase()}-sourced` : v))
    .join(", ");
}

const sourceName = (lane) => lane.split(";").pop().split("=")[1];

// ---- unavailable cells -----------------------------------------------------------------------

const isStatus = (v) => v !== null && typeof v === "object" && "status" in v;

/** A document cell as a view value: a value, a substituted value, or an explicit not-available. */
export function cellView(v, fmt) {
  if (v === null || v === undefined) return { kind: "na", text: NA, reason: "no value in the document" };
  if (isStatus(v)) {
    if (v.status === "substituted") {
      return { kind: "substituted", text: fmt(v.cents), cents: v.cents, reason: v.reason };
    }
    return { kind: "na", text: NA, reason: v.reason };
  }
  return { kind: "value", text: fmt(v), cents: v };
}

const centsOf = (part) => (isStatus(part) ? (part.cents ?? null) : part);

// ---- tone -------------------------------------------------------------------------------------

const gapTone = (gap) => (gap > 0 ? "bad" : gap < 0 ? "good" : "neutral");

function shareTone(value, target) {
  if (!target || Math.abs(value / target - 1) <= NEAR_TARGET) return "neutral";
  return value < target ? "bad" : "good";
}

const pct = (value, target) => `${Math.round((value / target) * 100)}%`;

// ---- the diverging bar ------------------------------------------------------------------------

/** One bar's segments: negative parts stack left from the zero line, positive parts right, in PARTS order. */
export function barSegments(parts, unit, zero = BAR_ZERO) {
  let right = zero;
  let left = zero;
  return PARTS.map((key) => {
    const cents = centsOf(parts[key]);
    const base = { key, color: PART_COLORS[key], cents };
    if (cents === null) return { ...base, left: zero, width: 0, unavailable: true };
    const width = Math.abs(cents) * unit;
    if (cents < 0) {
      left -= width;
      return { ...base, left, width };
    }
    const seg = { ...base, left: right, width };
    right += width;
    return seg;
  });
}

function barUnit(allParts) {
  let neg = 0;
  let pos = 0;
  for (const parts of allParts) {
    const cents = PARTS.map((k) => centsOf(parts[k]) ?? 0);
    neg = Math.max(neg, -sum(cents.filter((c) => c < 0)));
    pos = Math.max(pos, sum(cents.filter((c) => c > 0)));
  }
  const limits = [];
  if (neg > 0) limits.push(BAR_ZERO / neg);
  if (pos > 0) limits.push((BAR_RIGHT - BAR_ZERO) / pos);
  return limits.length ? Math.min(...limits) : 0;
}

const sum = (xs) => xs.reduce((a, b) => a + b, 0);

// ---- the document's shape ----------------------------------------------------------------------

const segmentNames = (doc) => Object.keys(doc.grid).filter((k) => k !== "Total");
const usable = (v) => v && typeof v === "object" && v.status !== "unavailable";

function focusItem(doc) {
  const sc = doc.scenario;
  const source = usable(sc) ? sc.item : usable(doc.evidence) ? doc.evidence : null;
  const focus = doc.meta.focus_segment;
  if (!source || !focus) return null;
  return (
    doc.bridge[focus].assumptions.items.find(
      (i) => i.metric === source.metric && i.plan_lane === source.plan_lane,
    ) ?? null
  );
}

// ---- checks, unused inputs ---------------------------------------------------------------------

const readable = (name) => name.replace(/_/g, " ").replace(":", " · ");

export function checksView(doc) {
  const total = doc.checks.length;
  const failing = doc.checks.filter((c) => !c.ok);
  const independent = doc.checks.filter((c) => c.kind === "independent").length;
  return {
    total,
    passing: total - failing.length,
    independent,
    text: `${total - failing.length} of ${total} checks pass (${independent} independent)`,
    items: doc.checks.map((c) => ({
      name: readable(c.name),
      ok: c.ok,
      kind: c.kind,
      basis: c.basis,
      difference: c.difference_cents,
      unit: c.unit,
    })),
    failing: failing.map((c) => ({ name: c.name, label: readable(c.name), difference: c.difference_cents, unit: c.unit })),
  };
}

export function unusedView(doc) {
  const byKey = new Map();
  for (const u of doc.unused_plan_inputs) {
    const key = `${u.metric}|${u.lane}`;
    const found = byKey.get(key) ?? {
      metric: metricLabel(u.metric),
      lane: laneLabel(u.lane ?? ""),
      reason: u.reason,
      whens: [],
    };
    found.whens.push(u.when);
    byKey.set(key, found);
  }
  const items = [...byKey.values()].map(({ whens, ...rest }) => ({
    ...rest,
    when: whens.length > 1 ? "now and at the freeze" : whens[0] === "freeze" ? "at the freeze" : "now",
  }));
  const count = items.length;
  return {
    count,
    text: `${count} plan inputs not used by the forecast`,
    items,
    notes: [...doc.notes],
  };
}

// ---- assumption items --------------------------------------------------------------------------

function rangeView(item) {
  const a = item.removal_cents;
  const b = item.add_back_cents;
  if (isStatus(a) || isStatus(b)) {
    const bad = isStatus(a) ? a : b;
    return { kind: "na", text: NA, reason: bad.reason, low: null, high: null, tone: "neutral" };
  }
  const [low, high] = a <= b ? [a, b] : [b, a];
  return rangeOf(low, high);
}

function rangeOf(low, high) {
  const text = low === high ? fmtSignedThousands(low) : `${fmtSignedThousands(low)} to ${fmtSignedThousands(high)}`;
  const mid = (low + high) / 2;
  return { kind: "value", text, low, high, tone: mid > 0 ? "bad" : mid < 0 ? "good" : "neutral" };
}

const extent = (r) => (r.low === null ? 0 : Math.max(Math.abs(r.low), Math.abs(r.high)));

function itemUnit(ranges) {
  const neg = Math.max(0, ...ranges.filter((r) => r.low !== null).map((r) => -r.low));
  const pos = Math.max(0, ...ranges.filter((r) => r.low !== null).map((r) => r.high));
  const limits = [];
  if (neg > 0) limits.push((ITEM_ZERO - ITEM_LEFT) / neg);
  if (pos > 0) limits.push((ITEM_RIGHT - ITEM_ZERO) / pos);
  return limits.length ? Math.min(...limits) : 0;
}

function placeRange(r, unit) {
  if (r.low === null) return { ...r, left: ITEM_ZERO, width: 0 };
  const lo = Math.min(r.low, 0) === r.low ? r.low : Math.min(r.low, r.high);
  return { ...r, left: ITEM_ZERO + lo * unit, width: (r.high - r.low) * unit };
}

function itemView(doc, item) {
  const ev = usable(doc.evidence) ? doc.evidence : null;
  const evidenceText = fmtValue(item.evidence_value, item.unit);
  const evidence =
    evidenceText === null
      ? { kind: "na", text: NA, reason: item.evidence_note ?? "no evidence value" }
      : { kind: "value", text: evidenceText, note: item.evidence_note };
  const whole = (x) => x !== null && Number.isInteger(x);
  return {
    metric: item.metric,
    planLane: item.plan_lane,
    name: metricLabel(item.metric),
    lane: laneLabel(item.plan_lane),
    owner: item.owner,
    plan: { text: fmtValue(item.plan_value, item.unit) },
    evidence,
    // Only a win rate's evidence is a count of deals, won out of created; other metrics' exposure is another unit.
    count:
      item.metric === "win_rate" && whole(item.evidence_count) && whole(item.evidence_exposure)
        ? `${item.evidence_count} won of ${item.evidence_exposure} deals`
        : "",
    range: rangeView(item),
    hasEvidence: !!ev && ev.metric === item.metric && ev.plan_lane === item.plan_lane,
  };
}

// ---- one segment expanded ----------------------------------------------------------------------

function partRows(doc, name) {
  const b = doc.bridge[name];
  const g = doc.grid[name];
  const first = name === "Total" ? "the plan" : name;
  const items = b.assumptions.items;
  const largest = [...items].sort((x, y) => extent(rangeView(y)) - extent(rangeView(x)))[0];
  const touching = `${items.length} touch ${name === "Total" ? "the plan" : first}`;
  const notes = {
    plan_never_tied: `Target ${fmtMillions(b.runs.A)}. Its own rates and volumes give ${fmtMillions(b.runs.B)}.`,
    state_against_phasing: `${fmtMillions(g.closed_to_date_cents)} closed. ${g.open_deal_count} open deals list ${
      isStatus(g.open_amount_cents) ? "an amount that is not available" : fmtMillions(g.open_amount_cents)
    }.`,
    assumptions_not_holding: `${touching}.${largest ? ` ${metricLabel(largest.metric)} is the largest.` : ""}`,
    evidence_refresh_of_unstated_inputs: "Inputs the plan does not state, re-estimated on newer evidence.",
  };
  const titles = {
    plan_never_tied: "The plan never tied",
    state_against_phasing: "Behind on closed and open deals",
    assumptions_not_holding: "Plan assumptions not holding",
    evidence_refresh_of_unstated_inputs: `Model refresh since ${MONTH_FULL[Number(doc.meta.freeze_date.slice(5, 7)) - 1]}`,
  };
  return LIST_ORDER.map((key) => {
    const part = b.parts[key];
    const cents = centsOf(part);
    return {
      key,
      color: PART_COLORS[key],
      title: titles[key],
      note: notes[key],
      cents,
      text: cents === null ? NA : fmtSignedMillions(cents),
      tone: cents === null ? "neutral" : gapTone(cents),
      substituted: isStatus(part) && part.status === "substituted",
      reason: isStatus(part) ? part.reason : null,
    };
  });
}

const MONTH_FULL = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

export function segmentDetail(doc, name, { scenario = "observed" } = {}) {
  const gap = doc.grid[name].gap_cents;
  const parts = partRows(doc, name);
  const known = parts.map((p) => p.cents ?? 0);
  const a = doc.bridge[name].assumptions;
  const views = a.items.map((i) => itemView(doc, i));
  const ranked = views
    .map((v, i) => ({ v, size: extent(v.range), i }))
    .sort((x, y) => y.size - x.size || x.i - y.i)
    .map((x) => x.v);
  const unit = itemUnit(ranked.map((v) => v.range));
  const place = (v) => ({ ...v, range: placeRange(v.range, unit) });
  const shown = ranked.slice(0, SHOWN_ITEMS).map(place);
  const rest = ranked.slice(SHOWN_ITEMS).map(place);
  const remainder = rangeOf(
    Math.min(a.removal_remainder_cents, a.add_back_remainder_cents),
    Math.max(a.removal_remainder_cents, a.add_back_remainder_cents),
  );
  const state = gap > 0 ? "short of target" : "ahead of target";
  const verb = scenario === "plan" ? "was" : "is";
  return {
    name,
    heading: `${name === "Total" ? "All segments" : name} ${verb} ${fmtMillions(Math.abs(gap))} ${state}`,
    parts,
    total: { cents: gap, text: fmtMillions(gap), tone: gapTone(gap) },
    reconciles: sum(known) === gap,
    difference: gap - sum(known),
    items: shown,
    smaller: {
      items: rest,
      count: rest.length,
      range: remainder,
      text: `${rest.length} smaller items, and what the items share between them`,
    },
    itemLeft: ITEM_ZERO,
  };
}

// ---- the evidence drawer ------------------------------------------------------------------------

export function evidenceView(doc) {
  const ev = doc.evidence;
  if (!usable(ev)) return null;
  const item = focusItem(doc);
  const unit = item?.unit ?? "ratio";
  const resolved = ev.raw_resolved_rate.won + ev.raw_resolved_rate.lost;
  const estimator = usable(ev.estimator) ? ev.estimator : null;
  const total = (c) => c.won + c.lost + c.censored;
  const tallest = Math.max(...ev.by_fiscal_quarter_of_creation.map(total));
  const share = (c, of) => (of ? (c / of) * 100 : 0);
  const deals = ev.deals.map((d) => ({
    id: d.id,
    source: sourceName(d.source_lane),
    outcome: d.outcome,
    created: fmtDate(d.created, true),
    closed: fmtDate(d.closed, true),
    days: `${daysBetween(d.created, d.closed)} d`,
    amount:
      d.amount_cents === null
        ? { kind: "na", text: NA, reason: "no amount recorded by the as-of date" }
        : cellView(d.amount_cents, fmtDollars),
    cents: d.amount_cents,
  }));
  const booked = (outcome) => {
    const cents = sum(deals.filter((d) => d.outcome === outcome && d.cents !== null).map((d) => d.cents));
    return { cents, text: fmtMillions(cents) };
  };
  const w = ev.estimation_window;
  return {
    title: item ? metricLabel(item.metric) : metricLabel(ev.metric),
    subtitle: `${doc.meta.focus_segment} · ${laneLabel(ev.plan_lane)}`,
    plan: {
      text: fmtValue(ev.plan_value, unit),
      source: `${item?.owner ?? ""}, ${fmtDate(doc.meta.freeze_date, false)}`,
    },
    raw: {
      text: fmtValue(ev.raw_resolved_rate.value, unit),
      label: "of resolved deals",
      detail: `${ev.raw_resolved_rate.won} of ${resolved}`,
    },
    modeled: { text: fmtValue(ev.modeled_rate, unit), label: "modeled" },
    counts: {
      won: ev.counts.won,
      lost: ev.counts.lost,
      unresolved: ev.counts.censored,
      text: `${ev.counts.won} won · ${ev.counts.lost} lost · ${ev.counts.censored} unresolved in window`,
    },
    window: `${total(ev.counts)} deals created ${fmtDate(w.created_after, true)} to ${fmtDate(w.created_through, true)}.`,
    estimator: estimator
      ? `Aalen-Johansen cumulative incidence: ${estimator.rate}; ${estimator.aggregation}.`
      : null,
    estimatorLanes: estimator
      ? estimator.by_model_lane.map((l) =>
          isStatus(l)
            ? { name: sourceName(l.lane), text: NA, reason: l.reason }
            : { name: sourceName(l.lane), text: fmtValue(l.modeled_rate, "ratio"), weight: `${Math.round(l.exposure_weight * 100)}%` },
        )
      : [],
    definitions: ev.definitions,
    deals,
    totals: { won: booked("won"), lost: booked("lost") },
    quarters: ev.by_fiscal_quarter_of_creation.map((q) => ({
      label: q.quarter.replace(/^FY20(\d\d)/, "FY$1"),
      sub: `${q.won} of ${total(q)}`,
      won: q.won,
      lost: q.lost,
      unresolved: q.censored,
      heightPct: {
        won: share(q.won, tallest),
        lost: share(q.lost, tallest),
        unresolved: share(q.censored, tallest),
      },
    })),
    sources: ev.by_source_lane.map((s) => ({
      name: sourceName(s.source_lane),
      won: s.won,
      lost: s.lost,
      unresolved: s.censored,
      widthPct: {
        won: share(s.won, total(s)),
        lost: share(s.lost, total(s)),
        unresolved: share(s.censored, total(s)),
      },
    })),
  };
}

// ---- the screen ---------------------------------------------------------------------------------

function scenarioView(doc, on) {
  const sc = doc.scenario;
  const item = focusItem(doc);
  if (!usable(sc) || !item) return null;
  const unit = item.unit;
  return {
    on,
    itemName: metricLabel(item.metric),
    itemLane: laneLabel(item.plan_lane),
    holding: "holding everything else as observed",
    addBack: { cents: sc.add_back_cents, text: fmtSignedThousands(sc.add_back_cents) },
    positions: [
      { key: "observed", label: "as observed", text: fmtValue(sc.item.modeled_rate, unit) },
      { key: "plan", label: "as planned", text: fmtValue(sc.item.plan_value, unit) },
    ],
  };
}

function whySentence(parts) {
  const known = PARTS.map((k) => [k, centsOf(parts[k])]).filter(([, c]) => c !== null);
  const [key, cents] = known.reduce((a, b) => (Math.abs(b[1]) > Math.abs(a[1]) ? b : a));
  const x = fmtMillions(Math.abs(cents));
  const up = cents > 0;
  return {
    plan_never_tied: up ? `The target was ${x} above its own inputs on day one` : `Target set ${x} below its own inputs`,
    state_against_phasing: `Mostly deals: ${x} ${up ? "behind" : "ahead"} on closed and open business`,
    assumptions_not_holding: `Mostly assumptions: ${x} ${up ? "not holding" : "holding better than planned"}`,
    evidence_refresh_of_unstated_inputs: `Mostly the model refresh: ${x} ${up ? "against" : "in favor of"} the plan`,
  }[key];
}

function titleOf(doc) {
  const total = doc.grid.Total;
  const ties = Math.abs(total.target_cents - total.plan_implied_cents) <= TIES_WITHIN * total.target_cents;
  if (!ties) return "The plan does not tie in total.";
  const focus = doc.meta.focus_segment;
  return focus ? `The plan ties in total. ${focus} doesn’t.` : "The plan ties in total.";
}

/** The old figure, only when the what-if is on and the displayed text actually changes. */
function was(on, before, after) {
  return on && fmtMillions(before) !== fmtMillions(after) ? { cents: before, text: fmtMillions(before) } : null;
}

function rowView(doc, name, { sc, on, unit, shareOf }) {
  const g = doc.grid[name];
  const forecastCents = on ? sc.forecast_cents[name] : g.forecast_cents;
  const gapCents = on ? sc.gap_cents[name] : g.gap_cents;
  const target = g.target_cents;
  const scale = Math.max(target, forecastCents, g.forecast_cents);
  const closed = g.closed_to_date_cents;
  const amount = cellView(g.open_amount_cents, fmtMillions);
  const parts = doc.bridge[name].parts;
  const delta = g.plan_implied_cents - target;
  const gap = { cents: gapCents, text: fmtMillions(gapCents), tone: gapTone(gapCents) };
  return {
    name,
    isTotal: name === "Total",
    focus: name === doc.meta.focus_segment,
    tone: gapTone(g.gap_cents),
    target: { cents: target, text: fmtMillions(target) },
    targetShare: name === "Total" ? `FY${String(doc.meta.fiscal_year).slice(-2)} bookings` : `${Math.round((target / shareOf) * 100)}% of target`,
    plan: { cents: g.plan_implied_cents, text: fmtMillions(g.plan_implied_cents), tone: shareTone(g.plan_implied_cents, target) },
    planPct: pct(g.plan_implied_cents, target),
    planDelta: `${fmtMillions(Math.abs(delta))} ${delta < 0 ? "under" : "over"} target`,
    closed: { cents: closed, text: fmtMillions(closed) },
    open: {
      count: g.open_deal_count,
      amount,
      text: amount.kind === "na" ? `${g.open_deal_count} open` : `${g.open_deal_count} open · ${amount.text} listed`,
    },
    forecast: { cents: forecastCents, text: fmtMillions(forecastCents), tone: shareTone(forecastCents, target) },
    forecastWas: was(on, g.forecast_cents, forecastCents),
    forecastRange: cellView(g.forecast_range, fmtMillions),
    forecastPct: pct(forecastCents, target),
    fbar: {
      closed: { left: 0, width: (closed / scale) * 100 },
      rest: { left: (closed / scale) * 100, width: (Math.max(forecastCents - closed, 0) / scale) * 100 },
      tick: Math.min((target / scale) * 100, TICK_MAX),
    },
    gap,
    gapNote: gapCents > 0 ? "short" : "ahead",
    gapWas: was(on, g.gap_cents, gapCents),
    parts: PARTS.map((key) => ({ key, cents: centsOf(parts[key]) ?? 0 })),
    bar: barSegments(parts, unit),
    why: whySentence(parts),
  };
}

export function buildView(doc, { scenario = "observed" } = {}) {
  const sc = scenarioView(doc, false);
  const on = !!sc && scenario === "plan";
  const scenarioDoc = on ? doc.scenario : null;
  const unit = barUnit(Object.values(doc.bridge).map((b) => b.parts));
  const g = doc.grid.Total;
  const shareOf = g.target_cents;
  const opts = { sc: scenarioDoc, on, unit, shareOf };
  const rows = ["Total", ...segmentNames(doc)].map((n) => rowView(doc, n, opts));
  const total = rows[0];
  const checks = checksView(doc);
  const m = doc.meta;
  const shortOf = total.gap.cents > 0;
  return {
    alert: checks.failing.length
      ? {
          failing: checks.failing,
          text: `${checks.failing.length} of ${checks.total} checks fail. Do not rely on these figures.`,
        }
      : null,
    header: {
      name: "Forecast Tieout",
      period: `FY${String(m.fiscal_year).slice(-2)} plan`,
      plan: `Plan ${m.plan_version}, frozen ${fmtDate(m.freeze_date, false)}`,
      asOf: `As of ${fmtDate(m.as_of, true)}`,
      synthetic: m.synthetic ? "Synthetic company" : "",
    },
    title: titleOf(doc),
    headline: {
      target: total.target,
      planImplied: total.plan,
      forecast: total.forecast,
      forecastWas: total.forecastWas,
      forecastRange: total.forecastRange,
      forecastLabel: on ? `Forecast, ${sc.itemName.toLowerCase()} as planned` : "Forecast today",
      gap: total.gap,
      gapWas: total.gapWas,
      gapLabel: on ? (shortOf ? "Still short by" : "Ahead by") : shortOf ? "Gap to target" : "Ahead of target",
    },
    scenario: sc && { ...sc, on },
    barUnit: unit,
    barZero: BAR_ZERO,
    rows,
    checks,
    unused: unusedView(doc),
  };
}
