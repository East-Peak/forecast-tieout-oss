// The document -> view model. Pure: no DOM, no I/O. Money is integer cents throughout.
import { BANDS, bandOf, slug, normalizeFilters, filterRows, filterBar } from "./deals-model.js";
import { dealLane } from "./registry-model.js";
import { laneKept, valueLabel } from "./filter-model.js";

const MINUS = "−";
const NA = "not available";

// The calculation order of the four parts: the bar stacks them outward from zero in this order, and the walk below it reads the same way.
export const PARTS = [
  "plan_never_tied",
  "state_against_phasing",
  "evidence_refresh_of_unstated_inputs",
  "assumptions_not_holding",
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
    case "rate":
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

/** What a metric's name means on the plan assumptions page, where the page has not been given a note for it: the rate and the cycle start at sales acceptance. */
const METRIC_TIPS = {
  win_rate: "Modeled: won share of resolved opportunities, from sales acceptance, adjusted for deals still open.",
  sales_cycle_median: "Time from sales acceptance to a win.",
};
export const metricTip = (metric) => METRIC_TIPS[metric] ?? null;

const METRIC_NAMES = {
  win_rate: "Win rate",
  mql_to_opportunity: "MQL to opportunity",
  mql_to_opportunity_lag: "MQL to opportunity lag",
  sales_cycle_median: "Sales cycle",
  average_deal: "Average deal",
  provisional_ae_self_sourced_per_ramped_month: "AE self-sourced opportunities per ramped AE-month",
  provisional_bdr_opps_per_ramped_month: "BDR opportunities per ramped BDR-month",
  provisional_carrying_capacity_per_ae: "Carrying capacity per AE",
  provisional_planned_heads: "Planned headcount",
  provisional_ramp_days: "Ramp days",
  provisional_hire_slip_days: "Hiring delay",
  provisional_cost_per_mql: "Cost per MQL",
  provisional_source_mix: "Source mix",
  provisional_spend: "Spend",
  // the fields the input drawers label
  mqls: "MQLs",
  offers: "Offers",
  admissions: "Admissions",
  opportunities: "Opportunities",
  opportunities_created: "Opportunities created",
  opportunities_sourced: "Opportunities sourced",
  opportunities_sourced_by_tenured: "Tenured sourcing",
  person_months: "Person-months",
  tenured_person_months: "Tenured person-months",
  employed_heads: "Employed headcount",
  planned_heads: "Planned headcount",
  ramped_heads: "Ramped headcount",
  short_of_plan: "Short of plan",
  open_end: "Open at end",
  load_end: "Open deals per ramped AE at month end",
  capacity_exits: "Capacity exits",
  used_for_ceiling: "Included in estimate",
  slip_days: "Hiring delay",
  planned_start: "Planned start",
  employment_start: "Employment start",
  current_assignment_start: "Assignment start",
  pooling_support: "Supporting history",
  group: "Group",
  ratio: "Ratio",
  raw_ratio: "Raw ratio",
  floored_at_one: "Floored at one",
};

/** A metric's, or a field's, name from the one map; one the map does not know keeps its id, underscores replaced. */
export function metricLabel(metric) {
  return METRIC_NAMES[metric] ?? metric.replace(/_/g, " ");
}
export const fieldLabel = metricLabel;

export function laneLabel(planLane) {
  return planLane
    .split(";")
    .map((kv) => kv.split("="))
    .filter(([k]) => k !== "segment")
    .map(([k, v]) => (k === "source.group" ? `${v.toLowerCase()}-sourced` : v))
    .join(", ");
}

export const sourceName = (lane) => lane.split(";").pop().split("=")[1];

// ---- unavailable cells -----------------------------------------------------------------------

const isStatus = (v) => v !== null && typeof v === "object" && "status" in v;

/** A document cell as a view value: a value, a substituted value, or an explicit not-available. */
export function cellView(v, fmt) {
  if (v === null || v === undefined) return { kind: "na", text: NA, reason: "no value available" };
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

/**
 * The one sign convention for the gap to plan: variance = forecast minus plan. A shortfall is negative and bad, an
 * outperformance positive and good, zero neutral. The document's `gap_cents` is plan minus forecast and does not change;
 * every figure that shows it passes through here. (`0 -` keeps a zero gap from becoming negative zero.)
 */
export const variance = (gapCents) => 0 - gapCents;
export const varianceTone = (v) => (v < 0 ? "bad" : v > 0 ? "good" : "neutral");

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

const allItems = (doc) => Object.values(doc.bridge).flatMap((b) => b.assumptions.items);

/** An assumption item by its id, from whichever bridge lists it first. */
function itemById(doc, id) {
  return allItems(doc).find((i) => i.item_id === id) ?? null;
}

const evidenceOf = (doc, item) => (item?.evidence_id && usable(doc.evidence_by_item?.[item.evidence_id]) ? doc.evidence_by_item[item.evidence_id] : null);
const scenarioOf = (doc, item) => (item?.scenario_id && usable(doc.scenario_by_item?.[item.scenario_id]) ? doc.scenario_by_item[item.scenario_id] : null);

const planSegment = (planLane) => planLane.split(";").find((p) => p.startsWith("segment="))?.slice(8) ?? null;

function lowerFirst(text) {
  return /^[A-Z]{2}/.test(text) ? text : text.charAt(0).toLowerCase() + text.slice(1);
}

/** "Enterprise win rate (marketing-sourced)": what a what-if chip or a drawer calls an input. */
function itemName(item) {
  const seg = planSegment(item.plan_lane);
  const lane = laneLabel(item.plan_lane);
  return `${seg ? `${seg} ${lowerFirst(metricLabel(item.metric))}` : metricLabel(item.metric)}${lane ? ` (${lane})` : ""}`;
}

// ---- checks, unused inputs ---------------------------------------------------------------------

const readable = (name) => name.replace(/_/g, " ").replace(":", " · ");

export function checksView(doc) {
  const summary = doc.check_summary ?? {
    ok: doc.checks.filter((c) => c.status === "ok").length,
    skipped: doc.checks.filter((c) => c.status === "skipped").length,
    failed: doc.checks.filter((c) => c.status === "failed").length,
  };
  const total = summary.ok + summary.failed; // the checks that compared something; one that could not is counted apart
  const failing = doc.checks.filter((c) => c.status === "failed");
  const independent = doc.checks.filter((c) => c.kind === "independent").length;
  return {
    total,
    passing: summary.ok,
    skipped: summary.skipped,
    notCompared: summary.skipped,
    independent,
    text: `${summary.ok} of ${total} checks pass${summary.skipped > 0 ? ` · ${summary.skipped} not compared` : ""}`,
    items: doc.checks.map((c) => ({
      raw: c.name,
      name: readable(c.name),
      ok: c.ok,
      status: c.status,
      reason: c.reason ?? null,
      kind: c.kind,
      basis: c.basis,
      difference: c.difference_cents,
      unit: c.unit,
    })),
    failing: failing.map((c) => ({ name: c.name, label: readable(c.name), difference: c.difference_cents, unit: c.unit })),
  };
}

/** The sentence templates the document's unused-input reasons come in, each as a short label. */
const REASON_LABELS = [
  [/^MQL-to-opportunity lag/, "No lag input"],
  [/^cost per MQL|^spend/, "No spend response"],
  [/^planned reductions/, "Reductions not modeled"],
  [/^source mix/, "Mix derived"],
];
const reasonLabel = (reason) => REASON_LABELS.find(([re]) => re.test(reason))?.[1] ?? "Not modeled";

export function unusedView(doc) {
  const byKey = new Map();
  for (const u of doc.unused_plan_inputs) {
    const key = `${u.metric}|${u.lane}`;
    const found = byKey.get(key) ?? {
      metric: metricLabel(u.metric),
      lane: laneLabel(u.lane ?? ""),
      reason: u.reason,
      why: reasonLabel(u.reason),
      segment: planSegment(u.lane ?? "") ?? "",
      lines: u.lines,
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
    text: `Unused inputs (${count})`,
    items,
    notes: [...doc.notes],
    unusedAtFreeze: items.filter((i) => i.when !== "now").length, // what the modeled plan, a run at the freeze, never read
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

/** A dollar impact as forecast minus plan, low to high, from the document's ends (which are in the gap's direction). */
function rangeOf(gapLow, gapHigh) {
  const [low, high] = [variance(gapHigh), variance(gapLow)];
  const text = low === high ? fmtSignedThousands(low) : `${fmtSignedThousands(low)} to ${fmtSignedThousands(high)}`;
  return { kind: "value", text, low, high, tone: varianceTone((low + high) / 2) };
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

/** A plan and a model measuring different statistics are not compared; the mark says why. */
function notLikeOf(ev) {
  return ev && ev.comparable === false ? { text: "Different basis", reason: ev.comparable_reason } : null;
}

/** The two measures behind a "Different basis" mark, plan's first, as the row's own line. The document's full sentence is in the drawer. */
const BASIS_LINE = {
  mql_to_opportunity: "Cohort rate vs monthly flow",
  sales_cycle_median: "Closed-won median vs modeled median",
  provisional_ramp_days: "Step ramp vs fitted curve",
  provisional_carrying_capacity_per_ae: "Ramped AEs counted differently",
  provisional_bdr_opps_per_ramped_month: "Ramped months vs tenured months",
  provisional_ae_self_sourced_per_ramped_month: "Ramped months vs tenured months",
  provisional_planned_heads: "No single evidence figure",
  provisional_hire_slip_days: "No evidence median",
};

/**
 * Why a lane row's dollars can point against its two figures. In the model, open deals per AE above a
 * knot slow every close, so a lower capacity can raise the forecast (a ceiling alone could only lower it); a ramp's dollars come from
 * its whole curve, not its days; an MQL rate's evidence is a source's own across the company, its dollars one segment's.
 */
const AGAINST_LINE = {
  provisional_carrying_capacity_per_ae: "Model: higher load, slower closes",
  provisional_ramp_days: "Impact from the full curve",
  mql_to_opportunity: "Company-wide evidence, segment impact",
};

const LOWER_IS_BETTER = new Set(["sales_cycle_median", "provisional_ramp_days", "provisional_hire_slip_days"]);

/** Which way evidence sits against the plan: "above" is the favorable side, so a shorter sales cycle is above plan; null without both. */
function directionOf(metric, evidence, plan) {
  if (typeof evidence !== "number" || typeof plan !== "number") return null;
  const d = (evidence - plan) * (LOWER_IS_BETTER.has(metric) ? -1 : 1);
  return d > 0 ? "above" : d < 0 ? "below" : "at";
}

const DIRECTION_TONE = { above: "good", below: "bad", at: "neutral" };

/** True where a row's dollars do not follow from its figures: they point the other way, or the figures match and the dollars do not. */
const isAgainst = (direction, range) => !!direction && range.kind === "value" && range.tone !== "neutral" && DIRECTION_TONE[direction] !== range.tone;

function itemView(doc, item) {
  const evidenceText = fmtValue(item.evidence_value, item.unit);
  const evidence =
    evidenceText === null
      ? { kind: "na", text: NA, reason: item.evidence_note ?? "no evidence value" }
      : { kind: "value", text: evidenceText, note: item.evidence_note };
  const whole = (x) => x !== null && Number.isInteger(x);
  const range = rangeView(item);
  const against = isAgainst(directionOf(item.metric, item.evidence_value, item.plan_value), range);
  const notLikeForLike = notLikeOf(evidenceOf(doc, item));
  return {
    metric: item.metric,
    planLane: item.plan_lane,
    name: metricLabel(item.metric),
    nameTip: metricTip(item.metric),
    lane: laneLabel(item.plan_lane),
    owner: item.owner,
    plan: { text: fmtValue(item.plan_value, item.unit) },
    evidence,
    // Only a win rate's evidence is a count of deals, won out of created; other metrics' exposure is another unit.
    count:
      item.metric === "win_rate" && whole(item.evidence_count) && whole(item.evidence_exposure)
        ? `${item.evidence_count} won of ${item.evidence_exposure} deals`
        : "",
    range,
    against,
    basis: [notLikeForLike && (BASIS_LINE[item.metric] ?? notLikeForLike.reason), against && AGAINST_LINE[item.metric]].filter(Boolean),
    itemId: item.item_id,
    evidenceId: item.evidence_id ?? null,
    scenarioId: item.scenario_id ?? null,
    hasEvidence: !!evidenceOf(doc, item),
    hasDrawer: !!evidenceOf(doc, item) || !!scenarioOf(doc, item),
    live: false,
    notLikeForLike,
    firmGrade: rowGrade(doc, item),
    soft: rowGrade(doc, item) === "soft",
  };
}

// ---- how firm an item's dollars are ---------------------------------------------------------------

// Spread over the size of the as-modeled figure. In this document the ratios fall in three groups, with gaps
// between 0.22 and 0.28 and between 0.73 and 1.10; the cuts sit in those gaps (the second is "the alternates
// move the figure by more than its whole size").
export const FIRM_BELOW = 0.25;
export const SOFT_FROM = 1;

const SENSITIVITY_ROWS = [
  { key: "best", label: "As modeled" },
  { key: "borrow_least", label: "Least company influence" },
  { key: "borrow_most", label: "Most company influence" },
];

function sensitivityRow(entry, spec) {
  const end = entry[spec.key];
  const base = { key: spec.key, label: spec.label };
  if (end && end.status === "unchanged") return { ...base, kind: "unchanged", text: "no change", reason: end.reason };
  if (typeof end === "number") return { ...base, kind: "value", cents: end, text: fmtSignedThousands(end) };
  return { ...base, kind: "na", text: NA, reason: end?.reason ?? "not available" };
}

/** Where fitted strengths sat on the edge of the search range, one clause per end that had any. */
function boundNote(entry) {
  const clause = (b, end, edge) => (b && b.at_bound > 0 ? ` At the ${end}-influence end, ${b.at_bound} of ${b.moved} fitted strengths that moved ${edge}.` : "");
  return (
    clause(entry.borrow_least_at_bound, "least", "reached the search limit") +
    clause(entry.borrow_most_at_bound, "most", "reached the search limit")
  );
}

const GRADE_RANK = { firm: 0, moderate: 1, soft: 2 };
const SENSITIVITY_HOW = "Three runs set this input to plan. These dots are not confidence intervals or guaranteed bounds.";
const NOT_RUN_LINE = "Assumption sensitivity was not tested.";

const sensitivityRan = (doc) => !!doc.sensitivity?.items && doc.sensitivity.status !== "not_run";

/**
 * One triple (as modeled, leaning least, leaning most) graded by its spread over the size of the as-modeled figure.
 * An alternate that is unavailable (not merely unchanged) makes the grade "incomplete": nothing is said about firmness.
 */
export function firmnessTriple(figures) {
  const rows = SENSITIVITY_ROWS.map((spec) => sensitivityRow(figures, spec));
  const coverage = figures.coverage_differs ?? null;
  if (rows.some((r) => r.kind === "na")) return { rows, grade: "incomplete", spread: null, ratio: null, coverage };
  const known = rows.filter((r) => r.kind === "value").map((r) => r.cents);
  const best = figures.best;
  const spreadCents = Math.max(...known) - Math.min(...known);
  const ratio = spreadCents === 0 ? 0 : best === 0 ? Infinity : spreadCents / Math.abs(best);
  return {
    rows,
    grade: ratio < FIRM_BELOW ? "firm" : ratio < SOFT_FROM ? "moderate" : "soft",
    spread: { cents: spreadCents, text: fmtThousands(spreadCents) },
    ratio,
    coverage,
  };
}

const DOT_PAD = 0.06; // share of the axis kept clear of each end, so a dot never sits on the edge
const DOT_LABEL = 0.45; // a label's width as a share of the axis
const ZERO_NEAR = 0.25; // zero joins the axis when it lies this close, as a share of the span of the values

/**
 * The three sensitivity values as dots on one dollar axis: positions in 0..1, no interval drawn between them (as modeled
 * can lie outside the other two). Zero joins the axis only when it is within a quarter of the span of the values.
 * A label runs right of its dot, or left of it past the middle; dots whose labels would touch go on separate lines.
 */
export function firmnessDots(rows) {
  const shown = rows.filter((r) => r.kind === "value" || r.kind === "unchanged");
  const best = rows.find((r) => r.key === "best");
  const cents = (r) => (r.kind === "value" ? r.cents : best.cents);
  const values = shown.map(cents);
  const lo = Math.min(...values);
  const hi = Math.max(...values);
  const span = hi - lo;
  const withZero = lo <= 0 && hi >= 0 ? true : Math.min(Math.abs(lo), Math.abs(hi)) <= ZERO_NEAR * span;
  const a = withZero ? Math.min(lo, 0) : lo;
  const b = withZero ? Math.max(hi, 0) : hi;
  const at = (c) => (b === a ? 0.5 : DOT_PAD + ((c - a) / (b - a)) * (1 - 2 * DOT_PAD));
  const placed = [];
  const dots = shown.map((r) => {
    const pos = at(cents(r));
    const side = pos < 0.5 ? "right" : "left";
    const labelLeft = side === "right" ? pos : pos - DOT_LABEL;
    const labelRight = labelLeft + DOT_LABEL;
    let line = 0;
    while (placed.some((p) => p.line === line && p.labelLeft < labelRight && labelLeft < p.labelRight)) line++;
    const dot = { key: r.key, label: r.label, cents: cents(r), text: r.text, pos, side, line, filled: r.key === "best", labelLeft, labelRight };
    placed.push(dot);
    return dot;
  });
  return {
    dots,
    lines: dots.length ? Math.max(...dots.map((d) => d.line)) + 1 : 0,
    zero: withZero && b !== a ? at(0) : null,
    missing: rows.filter((r) => r.kind === "na"),
  };
}

/**
 * How firm the add-back dollars shown for an item are: as modeled, and with the model leaning least and most on the
 * wider company. Not a confidence interval. When there is no grade, says which case it is: the block was not run, the item
 * is not in it, the item has no fitted strength, or the entry is for other dollars than `shownCents`.
 */
export function firmness(doc, itemId, shownCents) {
  if (!sensitivityRan(doc)) return { kind: "not_run", text: NOT_RUN_LINE };
  const entry = doc.sensitivity.items[itemId];
  if (!entry) return { kind: "absent", text: "Sensitivity untested" };
  if (entry.not_varied) return { kind: "not_varied", reason: entry.not_varied };
  const figures = entry.add_back_cents;
  if (!figures || figures.best !== shownCents) {
    return { kind: "mismatch", text: "Sensitivity: company total only" };
  }
  const t = firmnessTriple(figures);
  const removal = entry.removal_cents && typeof entry.removal_cents.best === "number" ? firmnessTriple(entry.removal_cents) : null;
  const removalMore = !!removal && t.grade in GRADE_RANK && removal.grade in GRADE_RANK && GRADE_RANK[removal.grade] > GRADE_RANK[t.grade];
  return {
    kind: "varied",
    sentence: "Scenario sensitivity",
    how: SENSITIVITY_HOW + boundNote(entry) + (removalMore ? " The removal figure moves more." : ""),
    dots: firmnessDots(t.rows),
    ...t,
  };
}

/** A bridge row's grade over both of its ends, each counted only against the row's own dollars; null when nothing applies. */
function rowGrade(doc, item) {
  const entry = sensitivityRan(doc) ? doc.sensitivity.items[item.item_id] : null;
  if (!entry || entry.not_varied) return null;
  const grades = [
    [entry.add_back_cents, item.add_back_cents],
    [entry.removal_cents, item.removal_cents],
  ]
    .filter(([e, own]) => e && e.best === own)
    .map(([e]) => firmnessTriple(e).grade);
  if (!grades.length) return null;
  if (grades.includes("soft")) return "soft";
  if (grades.includes("incomplete")) return "incomplete";
  return grades.sort((x, y) => GRADE_RANK[y] - GRADE_RANK[x])[0];
}

// ---- one segment expanded ----------------------------------------------------------------------

function partRows(doc, name) {
  const b = doc.bridge[name];
  const g = doc.grid[name];
  const items = b.assumptions.items;
  const largest = [...items].sort((x, y) => extent(rangeView(y)) - extent(rangeView(x)))[0];
  const notes = {
    plan_never_tied: `Target ${fmtMillions(b.runs.A)}; modeled plan ${fmtMillions(b.runs.B)} at freeze.`,
    state_against_phasing: `${fmtMillions(g.closed_to_date_cents)} bookings; ${g.open_deal_count} open deals, ${
      isStatus(g.open_amount_cents) ? "amount unavailable" : `${fmtMillions(g.open_amount_cents)} listed`
    }.`,
    assumptions_not_holding: `${items.length} inputs${largest ? `; largest: ${metricLabel(largest.metric)}` : ""}.`,
    evidence_refresh_of_unstated_inputs: "Inputs the plan left open, updated to today's evidence.",
  };
  const titles = {
    plan_never_tied: "Modeled plan vs target",
    state_against_phasing: "Results & pipeline",
    assumptions_not_holding: "Plan assumptions vs evidence",
    evidence_refresh_of_unstated_inputs: "Estimates outside the plan",
  };
  return PARTS.map((key) => {
    const part = b.parts[key];
    const cents = centsOf(part) === null ? null : variance(centsOf(part));
    return {
      key,
      color: PART_COLORS[key],
      title: titles[key],
      note: notes[key],
      cents,
      text: cents === null ? NA : fmtSignedMillions(cents),
      tone: cents === null ? "neutral" : varianceTone(cents),
      substituted: isStatus(part) && part.status === "substituted",
      reason: isStatus(part) ? part.reason : null,
    };
  });
}

export const LABEL_CHAR = 0.03; // share of the track one printed character takes
export const LABEL_GAP = 0.02; // share of the track kept between a label and its bar or the axis
const LABEL_ROOM = 0.27; // share of the axis kept free past a bar end that carries its printed value: eight characters and a gap

/**
 * Which end of its bar a walk row's value goes on, from geometry as fractions of the track. The outer end (away from where the bar
 * starts: left for a shortfall, right for a surplus) unless a label there would meet the axis or leave the track, then the other end.
 */
export function labelSide({ cents, left, width, zero, chars }) {
  const w = chars * LABEL_CHAR;
  const box = (side) => (side === "left" ? [left - LABEL_GAP - w, left - LABEL_GAP] : [left + width + LABEL_GAP, left + width + LABEL_GAP + w]);
  const fits = (side) => {
    const [a, b] = box(side);
    return a >= 0 && b <= 1 && (zero <= a - LABEL_GAP || zero >= b + LABEL_GAP);
  };
  const outer = cents < 0 ? "left" : "right";
  const other = outer === "left" ? "right" : "left";
  return fits(outer) || !fits(other) ? outer : other;
}

const HUNDREDTH = 1e6; // cents in the $0.01M the bridge prints to
const hundredths = (cents) => Math.sign(cents) * Math.round(Number(millions(cents)) * 100); // as printed, also at an exact half

/**
 * The parts' figures to $0.01M so that what is printed adds up to the printed total: each rounded on its own, then the one nearest the
 * next hundredth moved over, until they tie. The cents behind them are untouched.
 */
export function tiedCents(parts, total) {
  const out = parts.map(hundredths);
  for (let off = hundredths(total) - out.reduce((n, x) => n + x, 0); off; off -= Math.sign(off)) {
    const lag = parts.map((c, i) => (c / HUNDREDTH - out[i]) * Math.sign(off));
    out[lag.indexOf(Math.max(...lag))] += Math.sign(off);
  }
  return out.map((x) => x * HUNDREDTH);
}

/**
 * The gap bridge as signed steps: each part floats from the running total before it to the running total after it,
 * zero parts left out, then the net as one bar from zero. Positions are fractions (0..1) of one shared dollar axis that
 * keeps room past the bar ends for the printed values: a step that widens the gap prints to its right, one that narrows it to its left.
 */
export function gapSteps(doc, name, { active = null } = {}) {
  const gap = variance(doc.grid[name].gap_cents);
  const moved = scenarioGap(doc, name, active);
  let run = 0;
  const steps = partRows(doc, name)
    .filter((p) => p.cents)
    .map((p) => {
      const from = run;
      run += p.cents;
      return {
        id: p.key,
        label: p.title,
        color: p.color,
        cents: p.cents,
        from,
        to: run,
        text: p.text,
        tone: p.tone,
        substituted: p.substituted,
        reason: p.reason,
        note: p.note,
      };
    });
  if (run === gap) tiedCents(steps.map((s) => s.cents), gap).forEach((cents, i) => (steps[i].text = fmtSignedMillions(cents)));
  const total = { cents: gap, from: 0, to: gap, text: fmtSignedMillions(gap), tone: varianceTone(gap) };
  // the what-if's own gap for this name, drawn on the same scale as the walk; the walk's steps stay the baseline's
  const rowCents = moved ? moved.now.cents : null;
  const scenarioRow = moved ? { cents: rowCents, from: 0, to: rowCents, text: fmtSignedMillions(rowCents), tone: varianceTone(rowCents) } : null;
  const all = [...steps, total, ...(scenarioRow ? [scenarioRow] : [])];
  const ends = [0, ...all.flatMap((s) => [s.from, s.to])];
  const lo = Math.min(...ends);
  const hi = Math.max(...ends);
  const left = lo < 0 || all.some((s) => s.cents < 0) ? LABEL_ROOM : 0;
  const right = hi > 0 || all.some((s) => s.cents > 0) ? LABEL_ROOM : 0;
  const at = (c) => left + ((c - lo) / ((hi - lo) || 1)) * (1 - left - right);
  const place = (s) => {
    const a = at(Math.min(s.from, s.to));
    const width = at(Math.max(s.from, s.to)) - a;
    const side = labelSide({ cents: s.cents, left: a, width, zero: at(0), chars: s.text.length + (s.substituted ? 1 : 0) });
    return { ...s, left: a, width, side, labelAt: side === "left" ? a - LABEL_GAP : a + width + LABEL_GAP };
  };
  return { steps: steps.map(place), total: place(total), scenario: scenarioRow ? place(scenarioRow) : null, zero: at(0) };
}

/** The gap to plan before and after the active what-if for one name, or null when no what-if is on or it leaves this name's shown figure unchanged. */
export function scenarioGap(doc, name, active) {
  const act = activeScenario(doc, active);
  const after = act?.sc.gap_cents?.[name];
  if (typeof after !== "number") return null;
  const was = variance(doc.grid[name].gap_cents);
  const now = variance(after);
  if (fmtMillions(was) === fmtMillions(now) && was < 0 === now < 0) return null;
  const mk = (c) => ({ cents: c, text: fmtMillions(c), state: c < 0 ? "below plan" : "above plan" });
  return { was: mk(was), now: mk(now), item: act.item };
}


// ---- overall rows: the plan's own targets for a name, above the lane rows -------------------------------

const OVERALL_ORDER = ["win_rate", "sales_cycle_median", "average_deal", "mql_to_opportunity"];
const AT_PLAN_MIX = "at plan mix";

/** The evidence's direction against the plan it is compared with: the matched plan when there is one. */
const overallDirection = (e) => directionOf(e.metric, e.evidence_value, e.plan_value_matched ?? e.plan_value);

/** The segments whose own dollars on a metric go up and down: what a company row that points against its figures is made of. */
function segmentPull(doc, metric) {
  const up = [];
  const down = [];
  for (const name of segmentNames(doc)) {
    const e = (doc.bridge[name].assumptions.overall ?? []).find((x) => x.metric === metric);
    const tone = e && overallRange(e).tone;
    if (tone === "good") up.push(name);
    if (tone === "bad") down.push(name);
  }
  return up.length && down.length ? `${up.join(", ")} up; ${down.join(", ")} down` : null;
}

const FROM_LANES = "Impact from each lane's estimate"; // true whichever lanes the reader has filtered to

/** The lines under an overall row's name: how its two figures differ in measure, and where its dollars come from when not from them. */
function overallBasis(doc, name, e, against) {
  if (e.metric === "average_deal") return [FROM_LANES];
  const unlike = notLikeOf(e);
  const pull = against && (name === "Total" ? segmentPull(doc, e.metric) : null);
  return [unlike && (BASIS_LINE[e.metric] ?? unlike.reason), against && (pull ?? FROM_LANES)].filter(Boolean);
}

/** The mark's color: the evidence's direction against plan, unless the lane dollars sum the other way, where no color claims either. */
function markTone(direction, range) {
  if (!direction || range.kind !== "value") return range.tone;
  const tone = DIRECTION_TONE[direction];
  return tone !== "neutral" && range.tone !== "neutral" && tone !== range.tone ? "neutral" : tone;
}

function overallSublabel(e) {
  if (e.metric === "average_deal") return "full-year forecast";
  const c = e.coverage;
  return c && c.members < c.of ? `${AT_PLAN_MIX} · ${c.members} of ${c.of} lanes` : AT_PLAN_MIX;
}

function overallRange(e) {
  const sums = [e.removal_sum_cents, e.add_back_sum_cents];
  if (!sums.every((x) => typeof x === "number")) return { kind: "na", text: NA, reason: "a lane's dollars are not available", low: null, high: null, tone: "neutral" };
  return rangeView({ removal_cents: sums[0], add_back_cents: sums[1] });
}

/** The state of the overall filter after a click on an entry: that entry, or none when it was already the one. */
export const toggleOverall = (current, metric) => (current === metric ? null : metric);

/** The overall rows of a name, display-ready, in the order win rate, sales cycle, average deal, MQL to opportunity. Empty when the document has none. */
export function overallRows(doc, name, { selected = null } = {}) {
  const list = (doc.bridge[name].assumptions.overall ?? []).filter((e) => OVERALL_ORDER.includes(e.metric));
  const entries = [...list].sort((a, b) => OVERALL_ORDER.indexOf(a.metric) - OVERALL_ORDER.indexOf(b.metric));
  const ranges = entries.map(overallRange);
  const unit = itemUnit(ranges);
  return entries.map((e, i) => {
    const text = fmtValue(e.evidence_value, e.unit);
    const todate = e.metric === "average_deal" ? fmtValue(e.actual_to_date, e.unit) : null;
    const direction = overallDirection(e);
    const range = placeRange(ranges[i], unit);
    const against = isAgainst(direction, range);
    return {
      metric: e.metric,
      name: e.label,
      lane: overallSublabel(e),
      plan: { text: fmtValue(e.plan_value, e.unit) },
      evidence: text === null ? { kind: "na", text: NA, reason: e.evidence_note ?? "no evidence value" } : { kind: "value", text },
      evidenceSub: todate === null ? "" : `${todate} to date`,
      notLikeForLike: notLikeOf(e),
      methodNote: e.method_note ?? null,
      nameTip: e.method_note ?? metricTip(e.metric),
      direction,
      against,
      basis: overallBasis(doc, name, e, against),
      impactTone: range.tone, // the figure's own sign, as on a lane row; the mark takes the evidence's direction
      tone: markTone(direction, range),
      range: { ...range, tone: markTone(direction, range) },
      impactSub: "sum of lanes",
      itemIds: e.items ?? [],
      selected: e.metric === selected,
    };
  });
}

/** The segment whose tab owns an input: the one its plan lane names, else the first segment that lists it. */
function ownerSegment(doc, item) {
  return planSegment(item.plan_lane) ?? segmentNames(doc).find((n) => doc.bridge[n].assumptions.items.some((i) => i.item_id === item.item_id)) ?? null;
}

export function segmentDetail(doc, name, { active = null, overall = null } = {}) {
  const gap = variance(doc.grid[name].gap_cents);
  const parts = partRows(doc, name);
  const known = parts.map((p) => p.cents ?? 0);
  const a = doc.bridge[name].assumptions;
  const overallList = overallRows(doc, name, { selected: overall });
  const picked = overallList.find((r) => r.selected);
  const keep = picked ? new Set(picked.itemIds) : null;
  const views = a.items.filter((i) => !keep || keep.has(i.item_id)).map((i) => {
    const v = itemView(doc, i);
    const owner = name === "Total" ? ownerSegment(doc, i) : null;
    // on the roll-up the same input appears once per segment: the sublabel names the segment so no two rows read alike
    return { ...v, live: !!active && i.scenario_id === active, ownerSegment: owner, lane: owner ? `${owner} · ${v.lane}` : v.lane };
  });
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
  const state = gap < 0 ? "below plan" : "above plan";
  const moved = scenarioGap(doc, name, active);
  const label = name === "Total" ? "Overall" : name;
  const figure = (m) => `${fmtMillions(Math.abs(m.cents))}`;
  const heading = moved
    ? moved.was.state === moved.now.state
      ? `${label}: was ${figure(moved.was)}, now ${figure(moved.now)} ${moved.now.state}`
      : `${label}: was ${figure(moved.was)} ${moved.was.state}, now ${figure(moved.now)} ${moved.now.state}`
    : `${label}: ${fmtMillions(Math.abs(gap))} ${state}`;
  return {
    name,
    heading,
    scenario: moved && { was: moved.was, now: moved.now },
    parts,
    total: { cents: gap, text: fmtSignedMillions(gap), tone: varianceTone(gap) },
    reconciles: sum(known) === gap,
    difference: gap - sum(known),
    overall: overallList,
    laneGroup: overallList.length ? (picked ? `By lane · ${picked.name}` : "By lane") : null,
    items: shown,
    smaller: {
      items: rest,
      count: rest.length,
      // the document's range is the shared remainder alone, not a sum over these items: under a filter there is none, so the count stands alone
      range: keep ? null : remainder,
      text: keep ? `${rest.length} smaller items` : `${rest.length} smaller items + shared effects`,
    },
    itemLeft: ITEM_ZERO,
  };
}

// ---- tables: sort, filter, cap -------------------------------------------------------------------

const rank = (order, v) => (order.includes(v) ? order.indexOf(v) : order.length);
const NO_AMOUNT = "no amount recorded by the as-of date";

export function amountCell(v) {
  if (typeof v === "number") return { cell: cellView(v, fmtDollars), cents: v };
  if (isStatus(v)) return { cell: cellView(v, fmtDollars), cents: null };
  return { cell: { kind: "na", text: NA, reason: NO_AMOUNT }, cents: null };
}

const days = (n) => ({ cell: { kind: "value", text: `${n} d` }, sort: n });

/** A table the screen sorts and filters. `rows` hold display cells, a sort value per column, and filter tags. */
export function makeTable({ columns, rows, defaultSort, filterField, allOption = true, defaultFilter = null, note = null, hasAmount = true, order = [], noun = ["deal", "deals"], summary = null, fields = null, breakdown = null }) {
  const hasExpected = rows.some((r) => r.expected !== undefined);
  const withExpected = (option, of) => {
    if (!hasExpected) return option;
    const cents = sum(of.map((r) => r.expected));
    return { ...option, expected: { cents, text: fmtMillions(cents) } };
  };
  const counts = new Map();
  for (const r of rows) counts.set(r.tags[filterField], (counts.get(r.tags[filterField]) ?? 0) + 1);
  const options = [...counts].sort((a, b) => rank(order, a[0]) - rank(order, b[0]) || b[1] - a[1] || String(a[0]).localeCompare(String(b[0]))).map(([value, count]) => withExpected({ value, label: String(value), count }, rows.filter((r) => r.tags[filterField] === value)));
  return {
    columns,
    rows,
    defaultSort,
    filterField,
    filterOptions: allOption ? [withExpected({ value: null, label: "All", count: rows.length }, rows), ...options] : options,
    defaultFilter,
    note,
    hasAmount,
    hasExpected,
    barKey: hasExpected ? "expected" : null,
    noun,
    summary,
    breakdown,
    fields: fields && fields.map((f) => fieldOf(f, rows)),
  };
}

/** One filter field of a deals table: its label and the values its rows have, in their natural order. */
function fieldOf({ id, label, order = [], byValue = false, labelOf = String, all = [] }, rows) {
  const counts = new Map(all.map((v) => [v, 0]));
  for (const r of rows) if (r.tags[id] != null) counts.set(r.tags[id], (counts.get(r.tags[id]) ?? 0) + 1);
  const sorted = [...counts].sort((a, b) => rank(order, a[0]) - rank(order, b[0]) || (byValue ? compare(a[0], b[0]) : b[1] - a[1] || String(a[0]).localeCompare(String(b[0]))));
  return { id, label, values: sorted.map(([raw]) => ({ value: slug(raw), label: labelOf(raw) })) };
}

const compare = (a, b) => (a < b ? -1 : a > b ? 1 : 0);

/**
 * The total row under a page's deal table: how many rows it has, and the sum of each column marked `sum` (an unpriced row
 * adds nothing). Over every row the filters leave, not just the ones painted. `breakdown` words the status column.
 */
function footOf(table, rows) {
  const sums = Object.fromEntries(table.columns.filter((c) => c.sum).map((c) => [c.key, sum(rows.map((r) => r.sort[c.key] ?? 0))]));
  const status = table.breakdown?.(rows);
  return {
    label: `${rows.length} ${table.noun[rows.length === 1 ? 0 : 1]}`,
    sums,
    text: Object.fromEntries(Object.entries(sums).map(([key, cents]) => [key, fmtDollars(cents)])),
    ...(status ? { status } : {}),
  };
}

/** The rows to show: filtered, sorted (rows with no value always last, ties in document order), capped. */
export function arrangeTable(table, { sortKey, dir, filter, filters, limit } = {}) {
  const stale = sortKey !== undefined && !table.columns.some((c) => c.key === sortKey); // a column this table lacks: its default sort
  const key = sortKey === undefined || stale ? table.defaultSort.key : sortKey;
  const direction = stale ? table.defaultSort.dir : (dir ?? (sortKey ? "asc" : table.defaultSort.dir));
  const wanted = filter === undefined ? table.defaultFilter : filter;
  const kept = filters ? new Set(filterRows(table.rows, normalizeFilters(table, filters))) : null;
  const matching = table.rows
    .map((r, i) => ({ r, i }))
    .filter(({ r }) => (kept ? kept.has(r) : wanted === null || r.tags[table.filterField] === wanted));
  const sign = direction === "desc" ? -1 : 1;
  matching.sort((x, y) => {
    const a = x.r.sort[key];
    const b = y.r.sort[key];
    if (a === null || a === undefined || b === null || b === undefined) {
      return (a == null ? 1 : 0) - (b == null ? 1 : 0) || x.i - y.i;
    }
    return sign * compare(a, b) || x.i - y.i;
  });
  const priced = matching.map(({ r }) => r.cents).filter((c) => c !== null);
  const cents = sum(priced);
  const rows = matching.map(({ r }) => r);
  const shown = limit ? rows.slice(0, limit) : rows;
  const top = table.barKey ? Math.max(0, ...shown.map((r) => r.sort[table.barKey] ?? 0)) : 0;
  const painted = table.barKey ? shown.map((r) => ({ ...r, bar: top ? ((r.sort[table.barKey] ?? 0) / top) * 100 : 0 })) : shown;
  const expectedCents = table.hasExpected ? sum(rows.map((r) => r.expected)) : null;
  const count = `${rows.length} ${table.noun[rows.length === 1 ? 0 : 1]}`;
  const money = table.hasAmount && rows.length ? fmtMillions(cents) : "";
  const unknown = table.hasAmount ? rows.length - priced.length : 0;
  const line = table.summary
    ? `${count}, ${table.summary(rows)}`
    : table.hasExpected && rows.length
    ? `${count} · ${money} listed · ${fmtMillions(expectedCents)} annual forecast`
    : `${count}${money ? `, ${money}` : ""}`;
  return {
    columns: table.columns,
    rows: painted,
    matching: rows.length,
    hidden: rows.length - shown.length,
    sortKey: key,
    dir: direction,
    filter: wanted,
    filterOptions: table.filterOptions,
    bar: table.fields ? filterBar(table, filters ?? {}) : null,
    note: table.note,
    foot: rows.length ? footOf(table, rows) : null,
    total: {
      count: rows.length,
      cents,
      text: money,
      unknown,
      expectedCents,
      line: `${line}${unknown ? `, ${unknown} without an amount` : ""}`,
    },
  };
}

// `wide` columns are the ones a narrow drawer can do without
const COL = {
  id: { key: "id", label: "Opportunity", deal: true },
  segment: { key: "segment", label: "Segment" },
  source: { key: "source", label: "Source" },
  stage: { key: "stage", label: "Stage" },
  created: { key: "created", label: "Created", wide: true },
  closed: { key: "closed", label: "Close date" },
  cycle: { key: "cycle", label: "Cycle", align: "r" },
  days: { key: "days", label: "Open", align: "r" },
  age: { key: "age", label: "Age", align: "r", wide: true },
  amount: { key: "amount", label: "Amount", align: "r" },
};

const isoMonth = (iso) => iso.slice(0, 7);

const STAGE_ORDER = ["Discovery", "Evaluation", "Proposal", "Negotiation"];
export const BAND_FIELD = { id: "band", label: "Amount", order: BANDS.map((b) => b.id), labelOf: (id) => BANDS.find((b) => b.id === id).label };

/** The filters a deals table offers. A drawer for one segment has no use for the segment filter. */
const dealFields = (doc, name, last, paged) => [
  ...(name === "Total" && !paged ? [{ id: "segment", label: "Segment", order: segmentNames(doc) }] : []),
  ...(paged ? [] : [{ id: "source", label: "Source" }]),
  last,
  BAND_FIELD,
];
const wideColumns = (columns, segmentColumn) => (segmentColumn ? [columns[0], COL.segment, ...columns.slice(1)] : columns);

function dealRow(d, extra) {
  const amt = amountCell(d.amount_cents);
  const source = sourceName(d.source_lane);
  return {
    id: d.id,
    cents: amt.cents,
    cells: {
      id: { kind: "value", text: d.id },
      segment: { kind: "value", text: d.segment },
      source: { kind: "value", text: valueLabel("source", source) },
      created: { kind: "value", text: fmtDate(d.created, true) },
      amount: amt.cell,
      ...extra.cells,
    },
    sort: { id: d.id, segment: d.segment, source, created: d.created, amount: amt.cents, ...extra.sort },
    tags: { segment: d.segment, source, band: bandOf(amt.cents), ...extra.tags },
  };
}

/** True where no source filter is set, or the deal came through one of the named sources. */
const inSources = (d, sources) => !sources || sources.includes(sourceName(d.source_lane));
const inSegments = (d, segments) => !segments || segments.includes(d.segment);
/** The page filter's deals: those whose lane at creation it keeps. Null (no page filter) keeps every deal. */
const inPage = (doc, d, filters) => !filters || laneKept(dealLane(doc, d.id), filters);

function closedTable(doc, name, { segmentColumn = false, sources = null, segments = null, filters = null } = {}) {
  const months = doc.monthly[name].filter((m) => m.closed);
  const last = months.length ? months[months.length - 1].month : "";
  const mine = doc.deals.closed_won.filter((d) => (name === "Total" || d.segment === name) && inSources(d, sources) && inSegments(d, segments) && inPage(doc, d, filters));
  const inGrid = mine.filter((d) => isoMonth(d.closed) <= last);
  const later = mine.filter((d) => isoMonth(d.closed) > last);
  const laterCents = sum(later.map((d) => (typeof d.amount_cents === "number" ? d.amount_cents : 0)));
  const rows = inGrid.map((d) => {
    const cyc = days(d.cycle_days);
    return dealRow(d, {
      cells: { closed: { kind: "value", text: fmtDate(d.closed, true) }, cycle: cyc.cell },
      sort: { closed: d.closed, cycle: cyc.sort },
      tags: { month: isoMonth(d.closed) },
    });
  });
  return makeTable({
    columns: wideColumns([COL.id, COL.source, COL.created, COL.closed, COL.cycle, { ...COL.amount, label: "Bookings", sum: true }], segmentColumn),
    rows,
    defaultSort: { key: "closed", dir: "desc" },
    filterField: "source",
    fields: dealFields(doc, name, { id: "month", label: "Close month", byValue: true, all: doc.monthly[name].map((m) => m.month), labelOf: (m) => `${MONTHS[Number(m.slice(5)) - 1]} ${m.slice(0, 4)}` }, filters !== null),
    note: later.length ? `${fmtMillions(laterCents)} booked so far in the current, incomplete month is excluded from bookings to date.` : null,
  });
}

const STATUS_WORD = { open: "Open", won: "Won", lost: "Lost", deleted: "Deleted" };

/** The deals a drawer lists beside one figure, one line a deal like the other drawer tables; `figure` names the amount column on hover. */
export function listedDealsTable(deals, figure) {
  const rows = deals.map((d) => {
    const priced = typeof d.cents === "number";
    const amount = priced ? amountCell(d.cents) : { cell: { kind: "na", text: "–", reason: "No amount counted in this figure" }, cents: null };
    const undescribed = d.described === false;
    const status = undescribed ? "Unknown" : (STATUS_WORD[d.status] ?? "–");
    const source = d.source_lane ? sourceName(d.source_lane) : "–";
    const segment = d.segment ?? "–";
    return {
      id: d.id,
      cents: amount.cents,
      cells: { id: { kind: "value", text: d.id }, source: { kind: "value", text: source }, status: undescribed ? { kind: "value", text: status, detail: "Not described in this document" } : { kind: "value", text: status }, closed: { kind: "value", text: d.close ? fmtDate(d.close, true) : "–" }, amount: amount.cell },
      sort: { id: d.id, segment, source, status, closed: d.close ?? "", amount: priced ? Math.abs(d.cents) : null },
      tags: { segment, source, status },
    };
  });
  return makeTable({
    columns: [COL.id, COL.source, { key: "status", label: "Status" }, COL.closed, { ...COL.amount, label: "Amount", hint: figure }],
    rows,
    defaultSort: { key: "amount", dir: "desc" },
    filterField: "status",
    fields: [{ id: "segment", label: "Segment" }, { id: "source", label: "Source" }, { id: "status", label: "Status" }],
  });
}

function openTable(doc, name, { segmentColumn = false, sources = null, segments = null, filters = null } = {}) {
  const basis = doc.deals.expected_by_deal?.available ? doc.deals.expected_by_deal.basis : null;
  const rows = doc.deals.open
    .filter((d) => (name === "Total" || d.segment === name) && inSources(d, sources) && inSegments(d, segments) && inPage(doc, d, filters))
    .map((d) => {
      const age = days(d.age_days);
      const expected = { kind: "value", text: fmtDollars(d.expected_cents_fiscal_year) };
      const prob = { kind: "value", text: `${Math.round(d.win_probability_fiscal_year * 100)}%` };
      if (d.expected_cents_after_reopen_fiscal_year > 0) {
        const p = d.win_probability_after_reopen_fiscal_year * 100;
        prob.detail = `of which ${p < 1 ? plain(p, 1) : Math.round(p)}% after being lost and reopened`;
        expected.detail = `of which ${fmtDollars(d.expected_cents_after_reopen_fiscal_year)} after being lost and reopened`;
      }
      if (d.expected_uses_lane_average_size) {
        expected.imputed = true;
        expected.reason = "Amount missing. Forecast uses this source’s average deal size.";
      }
      const row = dealRow(d, {
        cells: {
          stage: { kind: "value", text: d.stage },
          age: { ...age.cell, detail: `Created ${fmtDate(d.created, true)}` },
          prob,
          expected,
        },
        sort: { stage: d.stage, age: age.sort, prob: d.win_probability_fiscal_year, expected: d.expected_cents_fiscal_year },
        tags: { stage: d.stage },
      });
      return { ...row, expected: d.expected_cents_fiscal_year };
    });
  return makeTable({
    columns: wideColumns([COL.id, COL.source, COL.stage, COL.age, { ...COL.amount, sum: true }, { key: "prob", label: "FY win chance", align: "r", hint: basis, wide: true }, { key: "expected", label: "Forecast", align: "r", sum: true }], segmentColumn),
    rows,
    defaultSort: { key: "expected", dir: "desc" },
    filterField: "stage",
    fields: dealFields(doc, name, { id: "stage", label: "Stage", order: STAGE_ORDER }, filters !== null),
  });
}

/**
 * The opportunities behind an Opportunities created cell: the funnel's records for one row's scope (`segment` or "Total",
 * `sources` or null), with the filters Source, Status, Created month and Amount. `months` are the fiscal months, so a
 * month with no records is still a value a filter can hold.
 */
export function opportunitiesTable(records, scope, months) {
  const status = (s) => `${s.charAt(0).toUpperCase()}${s.slice(1)}`;
  const mine = records.filter((r) => (scope.segment === "Total" || r.segment === scope.segment) && (!scope.segments || scope.segments.includes(r.segment)) && (!scope.sources || scope.sources.includes(r.source)));
  const rows = mine.map((r) => {
    const amt = amountCell(r.amount_cents);
    const counted = r.counted && r.counted !== r.created ? r.counted : null;
    return {
      id: r.id,
      cents: amt.cents,
      cells: {
        id: { kind: "value", text: r.id },
        segment: { kind: "value", text: r.segment },
        source: { kind: "value", text: valueLabel("source", r.source) },
        created: counted ? { kind: "value", text: fmtDate(r.created, true), detail: `Counted in ${MONTHS[Number(counted.slice(5, 7)) - 1]} ${counted.slice(0, 4)}`, mark: true } : { kind: "value", text: fmtDate(r.created, true) },
        status: { kind: "value", text: status(r.status) },
        stage: { kind: "value", text: r.stage },
        amount: amt.cell,
      },
      sort: { id: r.id, segment: r.segment, source: r.source, created: r.created, status: r.status, stage: r.stage, amount: amt.cents },
      tags: { segment: r.segment, source: r.source, status: status(r.status), month: isoMonth(r.counted ?? r.created), band: bandOf(amt.cents) },
    };
  });
  const columns = [
    COL.id,
    COL.source,
    { key: "created", label: "Created" },
    { key: "status", label: "Status" },
    COL.stage,
    COL.amount,
  ];
  return makeTable({
    columns,
    rows,
    defaultSort: { key: "created", dir: "desc" },
    filterField: "source",
    noun: ["opportunity", "opportunities"],
    fields: [
      ...(scope.segment === "Total" ? [{ id: "segment", label: "Segment", order: [...new Set(records.map((r) => r.segment))] }] : []),
      { id: "source", label: "Source" },
      { id: "status", label: "Status", order: ["Open", "Won", "Lost"] },
      { id: "month", label: "Created month", byValue: true, all: months, labelOf: (m) => `${MONTHS[Number(m.slice(5)) - 1]} ${m.slice(0, 4)}` },
      BAND_FIELD,
    ],
  });
}

function evidenceTable(item, ev) {
  const metric = item.metric;
  const rows = ev.deals.map((d) => {
    const base = { cells: { closed: { kind: "value", text: fmtDate(d.closed, true) } }, sort: { closed: d.closed }, tags: { outcome: d.outcome } };
    if (metric === "sales_cycle_median") {
      const c = days(d.cycle_days);
      base.cells.cycle = c.cell;
      base.sort.cycle = c.sort;
    } else if (metric === "win_rate") {
      const c = days(daysBetween(d.created, d.closed));
      base.cells.days = c.cell;
      base.sort.days = c.sort;
    }
    return dealRow(d, base);
  });
  const outcomes = new Set(rows.map((r) => r.tags.outcome));
  const third = metric === "sales_cycle_median" ? COL.cycle : metric === "win_rate" ? COL.days : null;
  const amount = metric === "average_deal" ? { ...COL.amount, label: "Bookings" } : COL.amount;
  return makeTable({
    columns: [COL.id, COL.source, COL.created, COL.closed, third, ...(metric === "sales_cycle_median" ? [] : [amount])].filter(Boolean),
    rows,
    defaultSort: { key: "closed", dir: "desc" },
    filterField: "outcome",
    allOption: false,
    order: ["won", "lost"],
    defaultFilter: outcomes.has("won") && outcomes.size > 1 ? "won" : null,
    hasAmount: metric !== "sales_cycle_median",
  });
}

// ---- the cell drawers -------------------------------------------------------------------------

const monthLabel = (index, month) => (index % 3 === 0 ? MONTHS[month - 1] : MONTHS[month - 1][0]);

function inputsView(doc, name) {
  return doc.bridge[name].assumptions.items.map((i) => {
    const seg = planSegment(i.plan_lane);
    const lane = laneLabel(i.plan_lane);
    return {
      itemId: i.item_id,
      hasDrawer: !!evidenceOf(doc, i) || !!scenarioOf(doc, i),
      metric: metricLabel(i.metric),
      lane: name === "Total" && seg ? `${seg}${lane ? `, ${lane}` : ""}` : lane,
      plan: fmtValue(i.plan_value, i.unit),
    };
  });
}

const COMPOSITION = [
  ["closed_to_date_cents", "Booked"],
  ["from_open_deals_cents", "Open deals"],
  ["from_lost_deals_reopening_cents", "Lost deals reopening"],
  ["from_future_pipeline_not_yet_created_cents", "Future pipeline"],
];

/** A forecast part in millions, or in thousands when it is too small for two decimals of millions. */
const fmtPart = (cents) => (Math.abs(cents) < 1e7 ? fmtThousands(cents) : fmtMillions(cents));

function compositionView(doc, name) {
  const c = doc.forecast_composition[name];
  const defs = Object.values(doc.forecast_composition).find((x) => x.definitions)?.definitions ?? {};
  const total = sum(COMPOSITION.map(([k]) => c[k]));
  let left = 0;
  const parts = COMPOSITION.map(([key, label]) => {
    const width = total ? (c[key] / total) * 100 : 0;
    const detail =
      key === "from_open_deals_cents"
        ? `${fmtThousands(c.from_open_deals_current_spell_cents)} if they win in their current sales attempt, ${fmtThousands(c.from_open_deals_after_reopen_cents)} if they are lost, reopen and win`
        : null;
    const hint = key === "from_open_deals_cents" || key === "from_lost_deals_reopening_cents" ? (defs[key] ?? null) : null;
    const part = { key, label, cents: c[key], text: fmtPart(c[key]), left, width, detail, hint };
    left += width;
    return part;
  });
  const f = doc.grid[name].forecast_cents;
  return { parts, total: { cents: total, text: fmtMillions(total) }, forecast: { cents: f, text: fmtMillions(f) } };
}

const CELL_TITLES = { target: "Plan", plan: "Modeled plan", closed: "Bookings to date", forecast: "Forecast" };

/** What opens behind a grid cell, or null for the gap cell, which opens the row instead. */
export function cellDrawer(doc, name, cell, { active = null, segmentColumn = false, sources = null, segments = null, crumb = null, filters = null } = {}) {
  if (!CELL_TITLES[cell] || !doc.grid[name]) return null;
  if ((sources || segments) && (cell === "closed" || cell === "forecast")) return laneDealsDrawer(doc, name, cell, sources, crumb, segments);
  const g = doc.grid[name];
  const closedTarget = sum(doc.monthly[name].filter((m) => m.closed && typeof m.target_cents === "number").map((m) => m.target_cents));
  const fig = (label, cents, wasCents = null) => ({
    label,
    cents,
    text: fmtMillions(cents),
    was: wasCents !== null && fmtMillions(wasCents) !== fmtMillions(cents) ? { cents: wasCents, text: fmtMillions(wasCents) } : null,
  });
  const what = cell === "forecast" ? activeScenario(doc, active) : null;
  const forecast = what ? fig("Forecast", what.sc.forecast_cents[name], g.forecast_cents) : fig("Forecast", g.forecast_cents);
  const totals = {
    target: [fig("Plan", g.target_cents), fig("Modeled plan", g.plan_implied_cents)],
    plan: [fig("Plan", g.target_cents), fig("Modeled plan", g.plan_implied_cents)],
    closed: [fig("Bookings to date", g.closed_to_date_cents), fig("Plan to date", closedTarget)],
    forecast: [forecast, fig("Plan", g.target_cents)],
  }[cell];
  return {
    cell,
    segment: name,
    title: CELL_TITLES[cell],
    subtitle: name === "Total" ? "All segments" : name,
    totals,
    inputs: cell === "plan" ? inputsView(doc, name) : null,
    table: cell === "closed" ? closedTable(doc, name, { segmentColumn, filters }) : cell === "forecast" ? openTable(doc, name, { segmentColumn, filters }) : null,
    composition: cell === "forecast" ? compositionView(doc, name) : null,
    beforeWhatIf: !!what,
  };
}

/** The deals behind one source group or source: the table alone, with its own counts (the month chart is the segment's). */
function laneDealsDrawer(doc, name, cell, sources, crumb, segments = null) {
  const table = cell === "closed" ? closedTable(doc, name, { sources, segments }) : openTable(doc, name, { sources, segments });
  const cents = sum(table.rows.map((r) => r.cents ?? 0));
  const totals =
    cell === "closed"
      ? [{ label: "Deals won", text: String(table.rows.length) }, { label: "Bookings", text: fmtMillions(cents) }]
      : [{ label: "Open deals", text: String(table.rows.length) }, { label: "Annual forecast", text: fmtMillions(sum(table.rows.map((r) => r.expected))) }];
  return { cell, segment: name, title: CELL_TITLES[cell], subtitle: crumb ?? name, totals, inputs: null, table, composition: null, beforeWhatIf: false };
}

// ---- the item drawers --------------------------------------------------------------------------

// The line under a won-deal figure. With nothing won there is no second statistic to print.
const wonDetail = (name, text, won) => (text === null ? `${won} won` : `${name} ${text}, ${won} won`);

/**
 * The definitions the disclosure keeps: only of the figures this drawer shows, a sentence each. The model's own
 * definition drops its first sentence, which the estimator line above it already says.
 */
const OF_OTHER_METRIC = { win_rate: ["modeled_days", "raw_won_cycle_days", "raw_won_amount_cents"], sales_cycle_median: ["modeled_rate", "raw_resolved_rate", "raw_won_amount_cents"], average_deal: ["modeled_rate", "raw_resolved_rate", "modeled_days", "raw_won_cycle_days"] };
function shownDefinitions(metric, definitions) {
  const drop = OF_OTHER_METRIC[metric] ?? [];
  return Object.fromEntries(
    Object.entries(definitions ?? {})
      .filter(([key]) => !drop.includes(key))
      .map(([key, text]) => {
        const sentences = String(text).split(/\.\s+/);
        return [key, key.startsWith("modeled_") && sentences.length > 1 ? sentences.slice(1).join(". ") : sentences[0]];
      }),
  );
}

export function evidenceView(doc, evidenceId) {
  const item = allItems(doc).find((i) => i.evidence_id === evidenceId);
  const ev = item ? evidenceOf(doc, item) : null;
  if (!ev) return null;
  if (ev.rows_kind) return inputEvidence(doc, item, ev);
  const unit = ev.unit;
  const metric = item.metric;
  const hasLost = ev.counts.lost !== undefined;
  const total = (c) => c.won + (c.lost ?? 0) + (c.censored ?? 0);
  const tallest = Math.max(...ev.by_fiscal_quarter_of_creation.map(total));
  const share = (c, of) => (of ? ((c ?? 0) / of) * 100 : 0);
  const modeledValue = metric === "win_rate" ? ev.modeled_rate : ev.evidence_value;
  const plan = { text: fmtValue(ev.plan_value, unit), source: `${item.owner ?? ""}, ${fmtDate(doc.meta.freeze_date, false)}`, hint: ev.plan_basis ?? null };
  let raw;
  if (metric === "sales_cycle_median") {
    const r = ev.raw_won_cycle_days;
    raw = { text: fmtValue(r.median, unit), label: "median, won deals", detail: wonDetail("mean", fmtValue(r.mean, unit), r.won), hint: ev.definitions.raw_won_cycle_days };
  } else if (metric === "average_deal") {
    const r = ev.raw_won_amount_cents;
    raw = { text: fmtValue(r.mean, unit), label: "mean, won deals", detail: wonDetail("median", fmtValue(r.median, unit), r.won), hint: ev.definitions.raw_won_amount_cents };
  } else {
    const r = ev.raw_resolved_rate;
    raw = { text: fmtValue(r.value, unit), label: "of resolved deals", detail: `${r.won} of ${r.won + r.lost}`, hint: ev.definitions.raw_resolved_rate };
  }
  const modeled = { text: fmtValue(modeledValue, unit), label: "modeled", hint: ev.modeled_basis ?? null };
  const counts = {
    won: ev.counts.won,
    lost: ev.counts.lost ?? null,
    unresolved: ev.counts.censored ?? null,
    text: hasLost ? `${ev.counts.won} won · ${ev.counts.lost} lost · ${ev.counts.censored} unresolved in window` : `${ev.counts.won} won in window`,
  };
  const w = ev.estimation_window;
  const estimator = ev.estimator && usable(ev.estimator)
    ? `${ev.estimator.method === "aalen_johansen_cumulative_incidence" ? "Aalen-Johansen cumulative incidence" : ev.estimator.method.replace(/_/g, " ")}: ${ev.estimator.rate}. ${ev.estimator.aggregation.charAt(0).toUpperCase()}${ev.estimator.aggregation.slice(1)}.`
    : null;
  const low = (v) => metric === "win_rate" && typeof v === "number" && v < ev.plan_value;
  // behind plan by 5% or more reads as behind; fewer days is better
  const tone = (v) => {
    if (typeof v !== "number" || !ev.plan_value) return "neutral";
    const ratio = v / ev.plan_value;
    return (metric === "sales_cycle_median" ? 1 - ratio : ratio - 1) <= -0.05 + 1e-9 ? "behind" : "ahead";
  };
  return {
    metric,
    title: metricLabel(metric),
    subtitle: `${planSegment(item.plan_lane) ?? "All segments"}${laneLabel(item.plan_lane) ? ` · ${laneLabel(item.plan_lane)}` : ""}`,
    plan,
    raw,
    modeled,
    counts,
    boxes: [
      { label: "Plan", text: plan.text, sub: plan.source, hint: plan.hint, low: false, tone: "neutral" },
      { label: "Estimate", text: modeled.text, sub: counts.text, hint: modeled.hint ?? estimator, low: low(modeledValue), tone: tone(modeledValue) },
      { label: "Historical", text: raw.text, sub: raw.detail, hint: raw.hint, low: low(ev.raw_resolved_rate?.value), tone: tone(ev.raw_resolved_rate?.value) },
    ],
    notLikeForLike: notLikeOf(ev),
    hasLost,
    window: w.created_after
      ? `${total(ev.counts)} deals created ${fmtDate(w.created_after, true)} to ${fmtDate(w.created_through, true)}.`
      : `${total(ev.counts)} deals closed ${fmtDate(w.closed_after, true)} to ${fmtDate(w.closed_through, true)}.`,
    estimator,
    estimatorLanes: ev.estimator && usable(ev.estimator)
      ? ev.estimator.by_model_lane.map((l) => {
          if (isStatus(l)) return { name: sourceName(l.lane), text: NA, reason: l.reason };
          const v = l.modeled_rate ?? l.modeled_days ?? l.modeled_cents;
          return { name: sourceName(l.lane), text: fmtValue(v, unit), weight: `${Math.round(l.exposure_weight * 100)}%` };
        })
      : [],
    definitions: shownDefinitions(metric, ev.definitions),
    table: evidenceTable(item, ev),
    quarters: ev.by_fiscal_quarter_of_creation.map((q) => ({
      label: q.quarter.replace(/^FY20(\d\d)/, "FY$1"),
      sub: q.lost === undefined ? `${q.won} won` : `${q.won} of ${total(q)}`,
      won: q.won,
      lost: q.lost ?? 0,
      unresolved: q.censored ?? 0,
      heightPct: { won: share(q.won, tallest), lost: share(q.lost, tallest), unresolved: share(q.censored, tallest) },
    })),
    sources: ev.by_source_lane.map((s) => ({
      lane: s.source_lane,
      name: sourceName(s.source_lane),
      won: s.won,
      lost: s.lost ?? 0,
      unresolved: s.censored ?? 0,
      widthPct: { won: share(s.won, total(s)), lost: share(s.lost, total(s)), unresolved: share(s.censored, total(s)) },
    })),
  };
}

// ---- the plan inputs that are not deals ----------------------------------------------------------
// One drawer per rows_kind. Every sentence on screen is a document field or a field name humanized.

const num = (n, d = 1) => n.toLocaleString("en-US", { maximumFractionDigits: d });
const isNum = (v) => typeof v === "number" && Number.isFinite(v);
const lc = (text) => lowerFirst(text);
const monthName = (m) => `${MONTHS[Number(m.slice(5, 7)) - 1]} ${m.slice(0, 4)}`;
const span = ([a, b]) => `${monthName(a)} to ${monthName(b)}`;
const wholeLane = (lane) => lane.split(";").map((kv) => kv.split("=")[1]).filter((v) => v && v !== "*").join(", ");
const parentName = (p) => (p === "*" ? "all segments" : wholeLane(p));
const signed = (n) => (n < 0 ? `${MINUS}${num(-n, 1)}` : num(n, 1));

const figCell = (v, d = 1, show = (x) => num(x, d)) =>
  isNum(v)
    ? { cell: { kind: "value", text: show(v) }, sort: v }
    : { cell: isStatus(v) ? cellView(v, String) : { kind: "na", text: NA, reason: "no value available" }, sort: null };
const textCell = (text, sort = text) => ({ cell: { kind: "value", text }, sort });

/** A sortable table of rows `{ id, cols: { key: { cell, sort } }, tags }`; no filter row, no money. */
function inputTable({ columns, rows, defaultSort, noun, summary, pick = false }) {
  const table = makeTable({
    columns,
    rows: rows.map(({ id, cols, tags = {} }) => ({
      id,
      cents: null,
      cells: Object.fromEntries(Object.entries(cols).map(([k, c]) => [k, c.cell])),
      sort: Object.fromEntries(Object.entries(cols).map(([k, c]) => [k, c.sort])),
      tags: { all: "all", ...tags },
    })),
    defaultSort,
    filterField: "all",
    allOption: false,
    hasAmount: false,
    noun,
    summary,
  });
  return pick ? { ...table, pick } : table;
}
const sortSum = (rows, key) => sum(rows.map((r) => r.sort[key] ?? 0));

/** Months along the bottom, bars and a tick scaled to the tallest of everything drawn, lines across. */
function finishChart(months, lines, key) {
  const top = Math.max(0, ...months.flatMap((m) => [...m.bars, m.tick ?? {}].map((b) => b.value ?? 0)), ...lines.map((l) => l.value));
  const scale = top || 1;
  const pctOf = (v) => ((v ?? 0) / scale) * 100;
  for (const m of months) {
    for (const b of m.bars) b.pct = pctOf(b.value);
    if (m.tick) m.tick.pct = pctOf(m.tick.value);
  }
  for (const l of lines) l.pct = pctOf(l.value);
  return { months, lines, key, scale: { value: scale, text: num(scale, 1) } };
}

function monthSlot(i, month, n) {
  const mo = Number(month.slice(5, 7));
  return {
    month,
    label: n > 14 ? (mo % 6 === 1 ? MONTHS[mo - 1] : "") : monthLabel(i, mo),
    tag: month.endsWith("-01") || i === 0 ? `’${month.slice(2, 4)}` : null,
  };
}

const naBar = (cls, reason) => ({ cls, value: null, na: true, reason });
const barOfNumber = (cls, v) => (isNum(v) ? { cls, value: v } : naBar(cls, isStatus(v) ? v.reason : "no value available"));

function flowView(ev) {
  const months = [...new Set(ev.rows.map((r) => r.month))].sort();
  const chart = finishChart(
    months.map((month, i) => {
      const mine = ev.rows.filter((r) => r.month === month);
      const mqls = sum(mine.map((r) => r.mqls));
      const opps = sum(mine.map((r) => (isNum(r.opportunities_created) ? r.opportunities_created : 0)));
      const faded = !mine.some((r) => r.in_offers_per_mql_window);
      return {
        ...monthSlot(i, month, months.length),
        faded,
        title: `${monthName(month)}: ${num(mqls)} MQLs, ${num(opps)} opportunities${faded ? ", outside the window" : ""}`,
        bars: [{ cls: "mql", value: mqls }, { cls: "opp", value: opps, overlay: true }],
        tick: null,
        readout: { label: monthName(month), mqls, opps, conversion: mqls === 0 ? "\u2013" : `${((100 * opps) / mqls).toFixed(1)}%`, outside: faded },
      };
    }),
    [],
    [
      { shape: "bar", cls: "mql", text: fieldLabel("mqls") },
      { shape: "bar", cls: "opp", text: lc(fieldLabel("opportunities_created")) },
      { shape: null, text: "Light: outside window" },
    ],
  );
  const rows = ev.by_source_lane.map((l) => {
    const opps = isNum(l.opportunities) ? l.opportunities : null;
    const why = isStatus(l.opportunities) ? l.opportunities.reason : "no value available";
    return {
      name: wholeLane(l.source_lane),
      mqls: l.mqls,
      mqlsText: num(l.mqls),
      opportunities: opps === null ? { kind: "na", text: NA, reason: why, count: null } : { kind: "value", text: num(opps), count: opps },
      rate: opps === null ? NA : fmtValue(opps / l.mqls, "ratio"),
      reason: opps === null ? why : null,
    };
  });
  const included = ev.raw.lanes_included?.length ?? 0;
  const left = ev.raw.lanes_excluded ?? [];
  const ps = ev.pooling_support;
  const supportRow = (l, other) => ({ name: wholeLane(l.lane), numerator: l.offers, denominator: l.mqls, numeratorText: num(l.offers), denominatorText: num(l.mqls), rate: fmtValue(l.offers / l.mqls, "count"), other });
  return {
    chart: { ...chart, pick: true },
    bySource: { rows },
    coverage: ev.raw.complete === false ? { text: `${included} of ${included + left.length} sources included`, hint: left.map((x) => `${wholeLane(x.lane)}: ${x.reason}`).join("; ") } : null,
    pooling: ps && {
      hint: ps.method,
      title: fieldLabel("pooling_support"),
      lines: ps.lanes.map((l) => ({ lane: wholeLane(l.lane), text: `${wholeLane(l.lane)} uses ${parentName(l.parent)} history with ${fmtValue(l.weight_on_parent, "ratio")} weight` })),
      support: { columns: ["Source", fieldLabel("offers"), fieldLabel("mqls"), "Offers per MQL"], rows: [...ps.lanes.map((l) => supportRow(l, false)), ...ps.other_lanes.map((l) => supportRow(l, true))] },
    },
    offerRatio: {
      hint: ev.modeled_basis,
      lines: (ev.offer_ratio_support ?? [])
        .filter((x) => x.group !== "the lane" || x.floored_at_one)
        .map((x) => ({
          text: `${wholeLane(x.lane)}: ${lc(fieldLabel("group"))} ${x.group}, ${lc(fieldLabel("ratio"))} ${num(x.ratio, 2)}${x.floored_at_one ? `, ${lc(fieldLabel("floored_at_one"))}, ${lc(fieldLabel("raw_ratio"))} ${num(x.raw_ratio, 2)}` : ""}`,
        })),
    },
  };
}

function peopleSummary(rows) {
  return `${num(sortSum(rows, "sourced"))} sourced in ${num(sortSum(rows, "tenured"))} tenured person-months`;
}

function sourcingView(ev) {
  const rows = ev.rows;
  const series = (key, cls) => ({
    ...finishChart(
      rows.map((r, i) => ({
        ...monthSlot(i, r.month, rows.length),
        faded: false,
        title: `${monthName(r.month)}: ${num(r[key], 2)}`,
        bars: [{ cls, value: r[key] }],
        tick: null,
      })),
      [],
      [{ shape: "bar", cls, text: lc(fieldLabel(key)) }],
    ),
    title: fieldLabel(key),
  });
  const ps = ev.pooling_support;
  return {
    charts: [series("opportunities_sourced_by_tenured", "mql"), series("tenured_person_months", "used")],
    table: inputTable({
      columns: [
        { key: "id", label: "Person" },
        { key: "start", label: "Start" },
        { key: "months", label: fieldLabel("person_months"), align: "r" },
        { key: "tenured", label: "Tenured months", align: "r" },
        { key: "opps", label: "Sourced", align: "r" },
        { key: "sourced", label: "By tenured", align: "r" },
      ],
      rows: ev.people.map((p) => ({
        id: p.person_id,
        cols: {
          id: textCell(p.person_id),
          start: textCell(fmtDate(p.start_date, true), p.start_date),
          months: figCell(p.person_months),
          tenured: figCell(p.tenured_person_months),
          opps: figCell(p.opportunities_sourced),
          sourced: figCell(p.opportunities_sourced_by_tenured),
        },
      })),
      defaultSort: { key: "id", dir: "asc" },
      noun: ["person", "people"],
      summary: peopleSummary,
    }),
    pooling: ps && {
      hint: ps.method,
      title: fieldLabel("pooling_support"),
      text: `Historical rate ${fmtValue(ps.own_rate, "count")}; broader-group rate ${fmtValue(ps.implied_parent_rate, "count")}, weight ${fmtValue(ps.weight_on_parent, "ratio")}`,
      support: {
        columns: ["Segment", fieldLabel("opportunities_sourced_by_tenured"), fieldLabel("tenured_person_months"), "Rate"],
        rows: ps.other_segments.map((o) => ({
          name: o.segment,
          numerator: o.opportunities_sourced_by_tenured,
          denominator: o.tenured_person_months,
          numeratorText: num(o.opportunities_sourced_by_tenured),
          denominatorText: num(o.tenured_person_months),
          rate: fmtValue(o.opportunities_sourced_by_tenured / o.tenured_person_months, "count"),
        })),
      },
    },
  };
}

/** Month-by-month percentages, a trailing run of one value collapsed: "0%, 0%, 100% from month 3". */
function rampText(ws) {
  const p = (w) => `${Math.round(w * 100)}%`;
  let start = ws.length;
  while (start > 1 && ws[start - 2] === ws.at(-1)) start--;
  return ws.length - start + 1 > 1 ? [...ws.slice(0, start - 1).map(p), `${p(ws.at(-1))} from month ${start}`].join(", ") : ws.map(p).join(", ");
}

function capacityView(ev) {
  const rows = ev.rows;
  const peak = ev.raw.historical_maximum;
  const lines = [
    ...(isNum(ev.evidence_value) ? [{ key: "modeled", value: ev.evidence_value, text: `model ${num(ev.evidence_value, 1)}` }] : []),
    { key: "plan", value: ev.plan_value, dashed: true, text: `plan ${num(ev.plan_value, 1)}` },
    ...(peak ? [{ key: "max", value: peak.value, dotted: true, text: `highest ${num(peak.value, 1)}, ${monthName(peak.month)}` }] : []),
  ];
  const chart = finishChart(
    rows.map((r, i) => {
      const cls = !r.usable ? "off" : r.used_for_ceiling ? "used" : "ok";
      return {
        ...monthSlot(i, r.month, rows.length),
        faded: false,
        title: `${monthName(r.month)}: ${isNum(r.load_end) ? num(r.load_end, 1) : NA}${r.used_for_ceiling ? ", used for the estimate" : r.usable ? "" : ", not usable"}`,
        bars: [{ ...barOfNumber(cls, r.load_end) }],
        tick: null,
      };
    }),
    lines,
    [
      { shape: "bar", cls: "ok", text: lc(fieldLabel("load_end")) },
      { shape: "bar", cls: "used", text: lc(fieldLabel("used_for_ceiling")) },
      { shape: "bar", cls: "off", text: "not usable" },
      ...lines.map((l) => ({ shape: "line", cls: l.key, text: l.text })),
    ],
  );
  const ramp = ev.carry_ramp;
  const used = (r) => (r.used_for_ceiling ? "used" : r.usable ? "" : "unusable");
  return {
    chart: { ...chart, pick: true },
    table: inputTable({
      pick: true,
      columns: [
        { key: "month", label: "Month" },
        { key: "ramped", label: fieldLabel("ramped_heads"), align: "r" },
        { key: "open", label: fieldLabel("open_end"), align: "r" },
        { key: "load", label: "Load", align: "r" },
        { key: "admissions", label: fieldLabel("admissions"), align: "r" },
        { key: "exits", label: fieldLabel("capacity_exits"), align: "r" },
        { key: "used", label: "Used" },
      ],
      rows: rows.map((r) => ({
        id: r.month,
        cols: {
          month: textCell(monthName(r.month), r.month),
          ramped: figCell(r.ramped_heads, 2),
          open: figCell(r.open_end),
          load: figCell(r.load_end),
          admissions: figCell(r.admissions),
          exits: figCell(r.capacity_exits),
          used: textCell(used(r), r.used_for_ceiling ? 1 : 0),
        },
      })),
      defaultSort: { key: "month", dir: "desc" },
      noun: ["month", "months"],
      summary: (rs) => `${rs.filter((r) => r.cells.used.text === "used").length} used for the estimate`,
    }),
    rampLine: ramp && !ramp.identical ? `Plan counts a new AE as ${rampText(ramp.plan)}; the model as ${ramp.modeled ? rampText(ramp.modeled) : NA}` : null,
    howTaken: ev.how_taken,
  };
}

const firstAtHalf = (ws) => {
  const i = ws.findIndex((w) => w >= 0.5);
  return i < 0 ? null : i + 1;
};

function rampView(ev) {
  const curve = ev.curves.find((c) => /^sourcing/.test(c.curve)) ?? ev.curves[0];
  const n = curve.plan_weights.length;
  const yMax = Math.max(1, ...ev.bins.map((b) => b.raw_ratio_to_tenured), ...curve.evidence_weights, ...curve.plan_weights);
  const steps = (ws) => ws.flatMap((w, i) => [[i / n, w / yMax], [(i + 1) / n, w / yMax]]);
  const rawBin = ev.bins.find((b) => b.raw_ratio_to_tenured >= 0.5);
  const crossing = { plan: firstAtHalf(curve.plan_weights), fitted: firstAtHalf(curve.evidence_weights), raw: rawBin ? { first: rawBin.first_tenure_month, last: rawBin.last_tenure_month } : null };
  const binText = (b) => `month${b.last_tenure_month > b.first_tenure_month ? "s" : ""} ${b.first_tenure_month}${b.last_tenure_month > b.first_tenure_month ? ` to ${b.last_tenure_month}` : ""}`;
  return {
    ramp: {
      months: n,
      yMax,
      top: fmtValue(yMax, "ratio"),
      plan: steps(curve.plan_weights),
      fitted: steps(curve.evidence_weights),
      half: 0.5 / yMax,
      dots: ev.bins.map((b) => ({
        x: (b.first_tenure_month - 1 + b.last_tenure_month) / 2 / n,
        y: b.raw_ratio_to_tenured / yMax,
        title: `${binText(b)}: raw ${num(b.raw_ratio_to_tenured, 2)}, fitted ${num(b.fitted_ratio, 2)}, ${num(b.person_months, 1)} person-months`,
      })),
      crossing,
      crossingX: { plan: crossing.plan && (crossing.plan - 0.5) / n, fitted: crossing.fitted && (crossing.fitted - 0.5) / n },
      labels: Array.from({ length: n }, (_, i) => i + 1),
      key: [
        { shape: "line", cls: "plan", text: `plan${crossing.plan ? `, 50% at month ${crossing.plan}` : ""}` },
        { shape: "line", cls: "fitted", text: `Estimate${crossing.fitted ? `, 50% at month ${crossing.fitted}` : ""}` },
        { shape: "dot", cls: "raw", text: `Historical${rawBin ? `, 50% at ${binText(rawBin)}` : ""}` },
      ],
    },
    rawBin: rawBin ? binText(rawBin) : null,
    table: inputTable({
      columns: [
        { key: "id", label: "Person" },
        { key: "employment", label: fieldLabel("employment_start") },
        { key: "assignment", label: "Assignment start" },
        { key: "tenured", label: "Tenured months", align: "r" },
        { key: "opportunities", label: "Opportunities", align: "r" },
      ],
      rows: ev.people.map((p) => ({
        id: p.person_id,
        cols: {
          id: textCell(p.person_id),
          employment: textCell(fmtDate(p.employment_start, true), p.employment_start),
          assignment: textCell(fmtDate(p.current_assignment_start, true), p.current_assignment_start),
          tenured: figCell(p.tenured_person_months),
          opportunities: figCell(p.opportunities_sourced),
        },
      })),
      defaultSort: { key: "id", dir: "asc" },
      noun: ["person", "people"],
      summary: (rs) => `${num(sortSum(rs, "tenured"))} tenured person-months`,
    }),
  };
}

function slipView(ev) {
  const hired = ev.rows.filter((r) => r.kind === "hired");
  const median = isNum(ev.raw.km_median_days) ? ev.raw.km_median_days : null;
  const max = Math.max(1, ...hired.map((r) => r.slip_days));
  const reach = Math.max(max, median ?? 0);
  const seen = new Map();
  const dots = hired.map((r) => {
    const level = seen.get(r.slip_days) ?? 0;
    seen.set(r.slip_days, level + 1);
    return { id: r.id, days: r.slip_days, x: (r.slip_days / reach) * 100, level, title: `${r.id}: ${r.slip_days} d` };
  });
  const start = (r) =>
    r.kind === "hired"
      ? textCell(fmtDate(r.start, true), r.start)
      : r.kind === "open"
        ? { cell: { kind: "value", text: "open", detail: `waiting ${r.waiting_days} d so far` }, sort: null }
        : { cell: { kind: "value", text: "not yet due", detail: "the planned start is after the as-of date" }, sort: null };
  const slip = (r) =>
    r.kind === "hired"
      ? { cell: { kind: "value", text: `${r.slip_days} d` }, sort: r.slip_days }
      : r.kind === "open"
        ? { cell: { kind: "value", text: `${r.waiting_days}+ d`, detail: "Still open. Delay is at least the elapsed wait." }, sort: null }
        : { cell: { kind: "na", text: NA, reason: "not yet due" }, sort: null };
  return {
    strip: {
      dots,
      levels: Math.max(1, ...[...seen.values()]),
      max,
      reach,
      zeroText: fmtValue(0, ev.unit),
      reachText: fmtValue(reach, ev.unit),
      median: median === null ? null : { days: median, x: (median / reach) * 100, text: `median ${median} d`, title: `Estimated median hiring delay: ${median} days.` },
    },
    table: inputTable({
      columns: [
        { key: "id", label: "Requisition" },
        { key: "role", label: "Role" },
        { key: "segment", label: "Segment" },
        { key: "planned", label: fieldLabel("planned_start") },
        { key: "start", label: "Started" },
        { key: "slip", label: fieldLabel("slip_days"), align: "r" },
      ],
      rows: ev.rows.map((r) => ({
        id: r.id,
        cols: { id: textCell(r.id), role: textCell(r.role), segment: textCell(r.segment), planned: textCell(fmtDate(r.planned_start, true), r.planned_start), start: start(r), slip: slip(r) },
        tags: { kind: r.kind },
      })),
      defaultSort: { key: "planned", dir: "desc" },
      noun: ["requisition", "requisitions"],
      summary: (rs) => ["hired", "open", "not_yet_due"].map((k) => [k, rs.filter((r) => r.tags.kind === k).length]).filter(([, c]) => c).map(([k, c]) => `${c} ${k.replace(/_/g, " ")}`).join(", "),
    }),
  };
}

function headsView(ev) {
  const rows = ev.rows;
  const chart = finishChart(
    rows.map((r, i) => {
      const cls = r.employed_source === "roster" ? "roster" : "projected";
      return {
        ...monthSlot(i, r.month, rows.length),
        faded: false,
        title: `${monthName(r.month)}: ${isNum(r.employed_heads) ? num(r.employed_heads, 1) : NA} employed (${r.employed_source}), ${isNum(r.planned_heads) ? num(r.planned_heads, 1) : NA} planned`,
        bars: [barOfNumber(cls, r.employed_heads)],
        tick: isNum(r.planned_heads) ? { value: r.planned_heads } : null,
      };
    }),
    [],
    [
      { shape: "bar", cls: "roster", text: `${lc(fieldLabel("employed_heads"))}, roster` },
      { shape: "bar", cls: "projected", text: `${lc(fieldLabel("employed_heads"))}, projection` },
      { shape: "tick", cls: "plan", text: lc(fieldLabel("planned_heads")) },
    ],
  );
  return {
    chart: { ...chart, pick: true },
    table: inputTable({
      pick: true,
      columns: [
        { key: "month", label: "Month" },
        { key: "planned", label: "Planned", align: "r" },
        { key: "employed", label: "Employed", align: "r" },
        { key: "source", label: "Source" },
        { key: "short", label: fieldLabel("short_of_plan"), align: "r" },
      ],
      rows: rows.map((r) => ({
        id: r.month,
        cols: {
          month: textCell(monthName(r.month), r.month),
          planned: figCell(r.planned_heads),
          employed: figCell(r.employed_heads),
          source: textCell(r.employed_source),
          short: figCell(r.short_of_plan, 1, signed),
        },
      })),
      defaultSort: { key: "month", dir: "asc" },
      noun: ["month", "months"],
      summary: (rs) => `${rs.filter((r) => r.cells.source.text === "roster").length} from the roster`,
    }),
  };
}

const BOXES = {
  // the sub line and label of the modeled box, and the whole raw box, by rows_kind
  monthly_flow: (ev) => ({
    modeled: `over ${ev.estimator.by_model_lane.filter((l) => !isStatus(l)).length} model groups`,
    raw: { label: "historical rate", value: ev.raw.value, sub: `${num(ev.raw.numerator)} of ${num(ev.raw.denominator)} MQLs` },
    window: `${num(ev.raw.offers_per_mql.denominator)} MQLs, ${span(ev.estimation_window.offers_per_mql_months)}.`,
  }),
  person_month: (ev) => ({
    modeled: ev.pooling_support ? `company history weight ${fmtValue(ev.pooling_support.weight_on_parent, "ratio")}` : "",
    raw: { label: "historical, tenured", value: ev.raw.value, sub: `${num(ev.raw.numerator)} in ${num(ev.raw.denominator)} person-months` },
    window: `${num(ev.raw.denominator)} tenured person-months, ${ev.estimation_window.segment}, ${span(ev.estimation_window.months)}.`,
  }),
  team_month: (ev) => ({
    modeled: `Quantile ${ev.estimator.quantile}, ${ev.raw.constrained_months} months`,
    raw: { label: "historical, from rows", value: ev.raw.value, sub: `${ev.raw.constrained_months} constrained of ${ev.raw.usable_months} months`, reason: ev.raw.reason },
    window: `${ev.raw.constrained_months} constrained of ${ev.raw.usable_months} usable months, ${span(ev.estimation_window.months)}.`,
  }),
  person_months: (ev) => {
    const bin = ev.bins.find((b) => b.raw_ratio_to_tenured >= 0.5);
    return {
      modeled: `based on ${num(ev.estimator.tenured_person_months, 0)} tenured person-months`,
      raw: { label: "historical, by tenure", text: bin ? `month${bin.last_tenure_month > bin.first_tenure_month ? "s" : ""} ${bin.first_tenure_month}${bin.last_tenure_month > bin.first_tenure_month ? ` to ${bin.last_tenure_month}` : ""}` : null, sub: "first bin at half the tenured rate", reason: "no tenure bin reaches half the tenured rate" },
      window: `${ev.rows.length} person-months, ${span(ev.estimation_window.months)}.`,
    };
  },
  requisitions: (ev) => ({
    modeled: `Kaplan-Meier, ${ev.raw.completed} completed, ${ev.raw.open} open`,
    raw: { label: "historical median", value: ev.raw.median_completed_days, sub: `mean ${fmtValue(ev.raw.mean_completed_days, ev.unit) ?? NA}, ${ev.raw.completed} completed`, reason: "no completed hire" },
    window: `${ev.raw.completed} completed, ${ev.raw.open} open, ${ev.rows.filter((r) => r.kind === "not_yet_due").length} not yet due, as of ${fmtDate(ev.estimation_window.as_of, true)}.`,
  }),
  month: (ev) => {
    const last = ev.rows.filter((r) => r.employed_source === "roster" && isNum(r.employed_heads)).at(-1);
    return {
      modeled: "",
      raw: { label: "roster, latest month", value: last?.employed_heads, sub: last ? `${monthName(last.month)}` : "", reason: "no month of the roster has a headcount" },
      window: `${ev.rows.length} months, roster through ${fmtDate(ev.estimation_window.roster_through, true)}.`,
    };
  },
};

const KIND_VIEWS = { monthly_flow: flowView, person_month: sourcingView, team_month: capacityView, person_months: rampView, requisitions: slipView, month: headsView };

/** A box of the drawer's top: a figure by unit with its basis on hover, or a quiet absence with its reason. */
function inputBox(label, text, { sub = "", hint = null, absent, reason }) {
  return text === null
    ? { label, text: absent, na: true, reason, sub, hint: null, labelHint: hint, low: false, wide: false }
    : { label, text, na: false, reason: null, sub, hint, labelHint: null, low: false, wide: text.length > 8 };
}

const scalarEntries = (o) =>
  Object.entries(o ?? {})
    .filter(([, v]) => v !== null && typeof v !== "object")
    .map(([k, v]) => ({ label: lc(fieldLabel(k)), text: isNum(v) ? num(v, 3) : String(v) }));

/** The evidence drawer of a plan input that no deal rows stand behind: three boxes, the window, how it is counted, and what its kind charts. */
function inputEvidence(doc, item, ev) {
  const unit = ev.unit;
  const b = BOXES[ev.rows_kind](ev);
  const rawText = b.raw.text !== undefined ? b.raw.text : fmtValue(b.raw.value, unit);
  const seg = planSegment(item.plan_lane);
  const lane = laneLabel(item.plan_lane);
  const lanes = (ev.estimator?.by_model_lane ?? []).map((l) =>
    isStatus(l) ? { name: wholeLane(l.lane), text: NA, reason: l.reason } : { name: wholeLane(l.lane), text: fmtValue(l.modeled_value, unit), weight: fmtValue(l.exposure_weight, "ratio") },
  );
  return {
    rowsKind: ev.rows_kind,
    metric: item.metric,
    title: metricLabel(item.metric),
    subtitle: `${seg ?? "All segments"}${lane ? ` · ${lane}` : ""}`,
    boxes: [
      inputBox("Plan", fmtValue(ev.plan_value, unit), { sub: [item.owner, fmtDate(doc.meta.freeze_date, false)].filter(Boolean).join(", "), hint: ev.plan_basis, absent: NA, reason: "the plan states no value" }),
      inputBox("Estimate", fmtValue(ev.evidence_value, unit), { sub: b.modeled, hint: ev.modeled_basis, absent: "not identified", reason: ev.evidence_note ?? "the evidence has no estimate" }),
      inputBox("Historical", rawText, { sub: b.raw.sub, absent: NA, reason: b.raw.reason ?? ev.raw.reason ?? "no raw figure in the document" }),
    ],
    notLikeForLike: notLikeOf(ev),
    window: b.window,
    how: { entries: [{ label: "formula", text: ev.raw.formula }, ...scalarEntries(ev.estimator), ...scalarEntries(ev.estimation_window)], lanes },
    ...KIND_VIEWS[ev.rows_kind](ev),
  };
}

// ---- the what-if --------------------------------------------------------------------------------

/** The two points of one item's what-if. A compound input (a ramp schedule) has no single number at either point. */
function whatIfView(doc, item, active) {
  const sc = scenarioOf(doc, item);
  if (!sc) return null;
  const { unit, plan_value: plan, evidence_value: observed } = sc.item;
  const compound = sc.kind === "compound";
  const seen = compound ? { text: "" } : cellView(observed, (v) => fmtValue(v, unit));
  if (seen.kind === "na") seen.reason = item.evidence_note ?? seen.reason;
  return {
    id: item.scenario_id,
    on: !!active && active === item.scenario_id,
    elsewhere: !!active && active !== item.scenario_id,
    name: itemName(item),
    conditional: sc.conditional,
    sentence: sc.conditional.charAt(0).toUpperCase() + sc.conditional.slice(1),
    baseline: compound ? sc.baseline : null,
    addBack: { cents: sc.add_back_cents, text: fmtSignedThousands(sc.add_back_cents) },
    positions: [
      { key: "observed", label: "Evidence", ...seen },
      { key: "plan", label: compound ? `Plan: ${sc.label}` : "Plan", text: compound ? "" : fmtValue(plan, unit) },
    ],
  };
}

/** The drawer behind one assumption item, or null when the document has neither evidence nor a scenario for it. */
export function itemDrawer(doc, itemId, { active = null } = {}) {
  const item = itemById(doc, itemId);
  if (!item) return null;
  const toggle = whatIfView(doc, item, active);
  const ev = evidenceView(doc, item.evidence_id);
  if (!ev && !toggle) return null;
  const seg = planSegment(item.plan_lane);
  const lane = laneLabel(item.plan_lane);
  const sc = scenarioOf(doc, item);
  const unit = sc ? sc.item.unit : item.unit;
  const observed = toggle?.positions[0];
  return {
    itemId,
    evidenceId: item.evidence_id ?? null,
    hasEvidence: !!ev,
    title: metricLabel(item.metric),
    subtitle: `${seg ?? "All segments"}${lane ? ` · ${lane}` : ""}`,
    owner: item.owner ?? "",
    planText: fmtValue(item.plan_value, unit),
    observed,
    noRows: ev ? null : "No deal records available",
    ...(ev ?? { boxes: [], quarters: [], sources: [], table: null, hasLost: false, window: "", estimator: null, estimatorLanes: [], definitions: {}, notLikeForLike: null }),
    toggle,
    firmness: sc ? firmness(doc, itemId, sc.add_back_cents) : null,
  };
}

/** The one active what-if after a click: planned turns this one on (and any other off); observed turns off only itself. */
export function toggleScenario(active, id, value) {
  if (value === "plan") return id;
  return active === id ? null : active;
}

// ---- the screen ---------------------------------------------------------------------------------

/** The active what-if's block and item, or null when none is active or the document has none for it. */
function activeScenario(doc, active) {
  const item = active ? allItems(doc).find((i) => i.scenario_id === active) : null;
  const sc = item ? scenarioOf(doc, item) : null;
  return sc ? { sc, item } : null;
}

function whySentence(parts) {
  const known = PARTS.map((k) => [k, centsOf(parts[k])]).filter(([, c]) => c !== null);
  const [key, cents] = known.reduce((a, b) => (Math.abs(b[1]) > Math.abs(a[1]) ? b : a));
  const x = fmtMillions(Math.abs(cents));
  const up = cents > 0;
  return {
    plan_never_tied: up ? `Target exceeded modeled plan by ${x} at freeze` : `Target was ${x} below modeled plan at freeze`,
    state_against_phasing: `Mostly deals: ${x} ${up ? "behind" : "ahead"} on closed and open business`,
    assumptions_not_holding: `Mostly assumptions: ${x} ${up ? "not holding" : "holding better than planned"}`,
    evidence_refresh_of_unstated_inputs: `Mostly the model refresh: ${x} ${up ? "against" : "in favor of"} the plan`,
  }[key];
}

function titleOf(doc) {
  const total = doc.grid.Total;
  const focus = doc.meta.focus_segment;
  const short = (row) => row.target_cents - row.plan_implied_cents;
  if (Math.abs(short(total)) <= TIES_WITHIN * total.target_cents)
    return focus ? `The plan ties in total. ${focus} doesn’t.` : "The plan ties in total.";
  const x = (row) => fmtMillions(Math.abs(short(row)));
  const whole =
    short(total) > 0
      ? `Modeled plan is ${x(total)} below target overall`
      : `Modeled plan is ${x(total)} above target overall`;
  if (!focus) return `${whole}.`;
  const seg = doc.grid[focus];
  const under = short(seg) > 0;
  // the same direction reads on from the first clause; the other one needs its own verb
  const part =
    under === short(total) > 0
      ? `${x(seg)} ${under ? "short" : "above it"}`
      : `${under ? "fall" : "run"} ${x(seg)} ${under ? "short of it" : "above it"}`;
  return `${whole}, and ${part} in ${focus}.`;
}

/** The old figure, only when the what-if is on and the displayed text actually changes. */
function was(on, before, after, fmt = fmtMillions) {
  return on && fmt(before) !== fmt(after) ? { cents: before, text: fmt(before) } : null;
}

/** The bridge's parts as forecast minus plan: each one's cents flipped, a part that is not available left as it is. */
function varianceParts(parts) {
  return Object.fromEntries(Object.entries(parts).map(([k, p]) => [k, isStatus(p) ? (p.cents == null ? p : { ...p, cents: variance(p.cents) }) : variance(p)]));
}

function rowView(doc, name, { sc, on, unit, shareOf }) {
  const g = doc.grid[name];
  const forecastCents = on ? sc.forecast_cents[name] : g.forecast_cents;
  const gapCents = on ? sc.gap_cents[name] : g.gap_cents;
  const gapVariance = variance(gapCents);
  const target = g.target_cents;
  const scale = Math.max(target, forecastCents, g.forecast_cents);
  const closed = g.closed_to_date_cents;
  const amount = cellView(g.open_amount_cents, fmtMillions);
  const parts = doc.bridge[name].parts;
  const vparts = varianceParts(parts);
  const delta = g.plan_implied_cents - target;
  const gap = { cents: gapVariance, text: fmtSignedMillions(gapVariance), tone: varianceTone(gapVariance) };
  return {
    name,
    isTotal: name === "Total",
    focus: name === doc.meta.focus_segment,
    tone: varianceTone(variance(g.gap_cents)),
    target: { cents: target, text: fmtMillions(target) },
    targetShare: name === "Total" ? `FY${String(doc.meta.fiscal_year).slice(-2)} bookings` : `${Math.round((target / shareOf) * 100)}% of plan`,
    plan: { cents: g.plan_implied_cents, text: fmtMillions(g.plan_implied_cents), tone: shareTone(g.plan_implied_cents, target) },
    planPct: pct(g.plan_implied_cents, target),
    planDelta: `${fmtMillions(Math.abs(delta))} ${delta < 0 ? "below" : "above"} plan`,
    closed: { cents: closed, text: fmtMillions(closed) },
    open: {
      count: g.open_deal_count,
      amount,
      expected: `${fmtMillions(doc.forecast_composition[name].from_open_deals_cents)} forecast`,
      text: [`${g.open_deal_count} open`, amount.kind === "na" ? null : `${amount.text} listed`, `${fmtMillions(doc.forecast_composition[name].from_open_deals_cents)} forecast`]
        .filter(Boolean)
        .join(" · "),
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
    gapNote: gapVariance < 0 ? "short" : "ahead",
    gapWas: was(on, variance(g.gap_cents), gapVariance, fmtSignedMillions),
    parts: PARTS.map((key) => ({ key, cents: centsOf(vparts[key]) ?? 0 })),
    bar: barSegments(vparts, unit),
    why: whySentence(parts),
  };
}

export const SCHEMA_VERSION = 12;

function requireSchema(doc) {
  if (doc.schema_version !== SCHEMA_VERSION) {
    throw new Error(`This page reads schema version ${SCHEMA_VERSION}, but the data is version ${doc.schema_version ?? "none"}. Regenerate it (see README.md).`);
  }
}

export function buildView(doc, { active = null } = {}) {
  requireSchema(doc);
  const act = activeScenario(doc, active);
  const on = !!act;
  const scenarioDoc = on ? act.sc : null;
  const name = act ? itemName(act.item) : "";
  const unit = barUnit(Object.values(doc.bridge).map((b) => varianceParts(b.parts)));
  const g = doc.grid.Total;
  const shareOf = g.target_cents;
  const opts = { sc: scenarioDoc, on, unit, shareOf };
  const rows = ["Total", ...segmentNames(doc)].map((n) => rowView(doc, n, opts));
  const total = rows[0];
  const checks = checksView(doc);
  const m = doc.meta;
  const shortOf = total.gap.cents < 0;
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
      synthetic: m.synthetic ? "Demo company" : "",
    },
    title: titleOf(doc),
    headline: {
      target: total.target,
      planImplied: total.plan,
      forecast: total.forecast,
      forecastWas: total.forecastWas,
      forecastRange: total.forecastRange,
      forecastLabel: on ? "Scenario forecast" : "Forecast",
      forecastWhy: on ? `${name} at plan: ${act.sc.conditional}` : "",
      gap: total.gap,
      gapWas: total.gapWas,
      gapLabel: on ? (shortOf ? "Remaining gap" : "Ahead of plan") : shortOf ? "Gap to plan" : "Above plan",
    },
    scenario: act && {
      on: true,
      name,
      chip: `Scenario: ${name} at plan`,
      conditional: act.sc.conditional,
      hint: act.sc.additive_reason,
      addBack: { cents: act.sc.add_back_cents, text: fmtSignedThousands(act.sc.add_back_cents) },
    },
    barUnit: unit,
    barZero: BAR_ZERO,
    rows,
    checks,
    unused: unusedView(doc),
    firmnessLine: sensitivityRan(doc) ? null : NOT_RUN_LINE,
  };
}
