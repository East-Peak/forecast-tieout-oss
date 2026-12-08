// The Overview page's view model: the headline, the tiles, the charts' geometry and the drawers' figures.
// Pure: no DOM, no I/O. Every number comes from the document; money is integer cents.
import { fmtMillions, fmtSignedMillions, fmtDate, cellDrawer, listedDealsTable, variance } from "./model.js";
import { monthView, openWeekView, forecastView, partView, gapView } from "./overview-drawers-model.js";
import { vintageView } from "./vintage-drawer-model.js";

const MINUS = "−";
const MONTH_NAMES = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const isNumber = (v) => typeof v === "number";
const sum = (xs) => xs.reduce((a, b) => a + b, 0);

// ---- what the document holds -----------------------------------------------------------------------

const totalRow = (doc) => doc.funnel.rows.find((r) => r.level === "total");
/** The company-wide bookings cell of the funnel: actual, forecast, plan, plan to date and the months. */
const bookings = (doc) => totalRow(doc).cells.bookings;
const closedMonths = (doc) => bookings(doc).monthly.filter((m) => isNumber(m.actual));
const openMonths = (doc) => bookings(doc).monthly.filter((m) => !isNumber(m.actual));
const monthName = (month) => MONTH_NAMES[Number(month.slice(5)) - 1];
const monthShort = (month) => monthName(month).slice(0, 3);

// ---- standing against plan ---------------------------------------------------------------------------

/** How a figure stands against its plan: the gap, whole percent (none against a zero plan), and ahead, behind or on. A missing plan gives null. */
export function standing(value, plan) {
  if (!isNumber(value) || !isNumber(plan) || plan < 0) return null;
  const pct = plan === 0 ? null : Math.round(Math.abs(value / plan - 1) * 100);
  return { pct, diff: value - plan, dir: pct === 0 || value === plan ? "on" : value > plan ? "ahead" : "behind" };
}

export const standWords = (s) => (s.dir === "on" ? "on plan" : s.pct === null ? `${fmtMillions(Math.abs(s.diff))} ${s.dir}` : `${s.pct}% ${s.dir}`);
const countFmt = (n) => `${n > 0 ? "+" : MINUS}${Math.abs(n)}`;
/** A tile's delta: signed percent, signed dollars against a zero plan; `unit` formats those (dollars unless counts). */
export const delta = (s, suffix, unit = fmtSignedMillions) =>
  !s ? "" : s.dir === "on" ? "on plan" : `${s.pct === null ? unit(s.diff) : `${s.dir === "ahead" ? "+" : MINUS}${s.pct}%`} ${suffix}`;
const planBox = (v, fmt = fmtMillions) => (isNumber(v) ? fmt(v) : "No plan");

// ---- headline ----------------------------------------------------------------------------------------

const BOOKED = { ahead: "Booked to date ahead of plan", behind: "Booked to date behind plan", on: "Booked to date on plan" };

function monthRange(months) {
  const first = monthName(months[0].month);
  const last = monthName(months.at(-1).month);
  return first === last ? first : `${first} to ${last}`;
}

/** The label for the fiscal year and the line under it, with the sign of each part worked out, never assumed. */
export function headline(doc) {
  const b = bookings(doc);
  const rest = openMonths(doc);
  const all = standing(b.forecast, b.plan);
  const lead = `New-business bookings: ${fmtMillions(rest.length ? b.forecast : b.actual)} ${rest.length ? "forecast" : "actual"}`;
  if (!all) return { text: `${lead}, no annual plan`, explanation: "" };
  const text = `${lead} vs ${fmtMillions(b.plan)} plan, ${standWords(all)}`;
  const booked = standing(b.actual, b.plan_to_date);
  const left = { forecast: b.forecast - b.actual, plan: b.plan - b.plan_to_date };
  const later = rest.length && booked ? standing(left.forecast, left.plan) : null;
  if (!later) return { text, explanation: "" };
  const explanation = `${BOOKED[booked.dir]} · ${monthRange(rest)}: ${fmtMillions(left.forecast)} forecast vs ${fmtMillions(left.plan)} plan`;
  return { text, explanation };
}

// ---- quarters ----------------------------------------------------------------------------------------

/** The document's quarter bridges, earliest first: this fiscal quarter, then the next. */
export const quarters = (doc) => [...(doc.history?.bridges ?? [])].sort((a, b) => (a.quarter.start < b.quarter.start ? -1 : 1));

const dayAfter = (iso) => new Date(Date.parse(iso) + 864e5).toISOString().slice(0, 10);

/** Which bridges are this quarter (holds the as-of date) and the next (starts the day after it ends); -1 where none fits. */
function quarterRoles(doc) {
  const qs = quarters(doc);
  const as = doc.funnel.window.as_of;
  const now = qs.findIndex((q) => q.quarter.start <= as && as <= q.quarter.end);
  return { now, next: now < 0 ? -1 : qs.findIndex((q) => q.quarter.start === dayAfter(qs[now].quarter.end)) };
}

/** The plan, and the bookings so far, of the months that fall inside a quarter. */
function quarterPlan(doc, quarter) {
  const inside = bookings(doc).monthly.filter((m) => m.month >= quarter.start.slice(0, 7) && m.month <= quarter.end.slice(0, 7));
  const planned = inside.filter((m) => isNumber(m.plan));
  const booked = sum(inside.filter((m) => isNumber(m.actual)).map((m) => m.actual));
  const forecast = sum(inside.map((m) => (isNumber(m.actual) ? m.actual : (m.forecast ?? 0))));
  const plan = inside.length && planned.length === inside.length ? sum(planned.map((m) => m.plan)) : null;
  return { plan, booked, forecast, left: plan === null ? null : plan - booked };
}

// ---- tiles -------------------------------------------------------------------------------------------

export const TONE = { ahead: "ahead", behind: "behind", on: "neutral" };

/** A tile's hover: what it is and its figure on one line; the sentences it used to carry are in `more`, for its drawer. */
const oneLine = (t) => ({ ...t, tip: `${t.label}: ${t.value}, ${t.id === "pipeline" ? t.delta : t.note}` });

/** The four figure tiles: booked, full-year forecast, won deals, and next quarter's open pipeline beside its plan left. */
export function tiles(doc) {
  const b = bookings(doc);
  const won = totalRow(doc).cells.won_deals;
  const { fiscal_year_start: from, as_of: asOf } = doc.funnel.window;
  const vsToDate = standing(b.actual, b.plan_to_date);
  const vsPlan = standing(b.forecast, b.plan);
  const vsWon = standing(won.actual, won.plan_to_date);
  const out = [
    {
      id: "booked",
      label: `Booked, ${fmtDate(from)} to ${fmtDate(asOf)}`,
      value: fmtMillions(b.actual),
      delta: delta(vsToDate, "vs plan to date"),
      tone: vsToDate ? TONE[vsToDate.dir] : "neutral",
      note: isNumber(b.plan_to_date) ? `Plan to date ${fmtMillions(b.plan_to_date)}` : "No plan to date",
      more: [`Closed-won new-business bookings for the fiscal year's closed months, through ${fmtDate(asOf, true)}.`, "Plan to date covers the same months."],
    },
    {
      id: "forecast",
      label: "Forecast, full year",
      value: fmtMillions(b.forecast),
      delta: delta(vsPlan, "vs plan"),
      tone: vsPlan ? TONE[vsPlan.dir] : "neutral",
      note: isNumber(b.plan) ? `Plan ${fmtMillions(b.plan)}` : "No annual plan",
      more: ["Booked to date plus expected bookings for the months still ahead."],
    },
    {
      id: "won",
      label: "Won deals to date",
      value: String(won.actual),
      delta: delta(vsWon, "vs plan to date", countFmt),
      tone: vsWon ? TONE[vsWon.dir] : "neutral",
      note: isNumber(won.plan_to_date) ? `Plan to date ${Math.round(won.plan_to_date)}` : "No plan to date",
      more: ["Deals closed won this fiscal year through the as-of date, by effective close date.", "Plan to date is the planned deal count for the months closed."],
    },
  ];
  const pipeline = pipelineTile(doc);
  return (pipeline ? [...out, pipeline] : out).map(oneLine);
}

/** Next quarter's open pipeline as a tile. `narrow` (a bridge to the selection's own deals) drops the plan left: the plan is the company's. Null with no next quarter. */
export function pipelineTile(doc, narrow = null) {
  const next = quarters(doc)[quarterRoles(doc).next];
  if (!next) return null;
  const closing = (narrow ? narrow(next.bridge) : next.bridge).closing;
  const q = quarterPlan(doc, next.quarter);
  const left = narrow ? "" : q.left === null ? "No plan" : q.left <= 0 ? "Plan met" : `Plan left ${fmtMillions(q.left)}`;
  return {
    id: "pipeline",
    label: `Open, CRM close date ${fmtDate(next.quarter.start)} to ${fmtDate(next.quarter.end)}`,
    value: fmtMillions(closing.face_cents),
    delta: `${closing.count} deals`,
    tone: "neutral",
    note: left,
    more: [`Full, unweighted value of every open deal with a CRM close date in ${next.quarter.label}, as of ${fmtDate(next.bridge.window.closing_date, true)}.`],
  };
}

// ---- burn-up -----------------------------------------------------------------------------------------

const SIZE = { width: 820, height: 270, left: 44, right: 700, top: 18, zero: 240 };

/** A round step for an axis topping out near `max` (cents), in $M: 1, 2 or 5 times a power of ten, about four steps. */
function axisStep(max) {
  const raw = Math.max(max / 1e8, 0.1) / 4;
  const pow = 10 ** Math.floor(Math.log10(raw));
  return ([1, 2, 5, 10].map((k) => k * pow).find((s) => s >= raw) ?? pow * 10) * 1e8;
}

const axisLabel = (cents) => `$${Number((cents / 1e8).toFixed(2))}M`;

/** "plan $1.38M", or "no plan" where the document states none. */
const planPart = (v) => (isNumber(v) ? `plan ${fmtMillions(v)}` : "no plan");

/** Two labels at the right edge stay 15 apart: the pair is pushed apart from its middle. */
function spread(a, b, gap = 15) {
  const [up, down] = a.y <= b.y ? [a, b] : [b, a];
  const short = gap - (down.y - up.y);
  if (short > 0) {
    up.y -= short / 2;
    down.y += short / 2;
  }
}

/**
 * The cumulative bookings chart: one point per fiscal month end, plan from the start, actual to the as-of date and the
 * forecast on from it. Coordinates are in the drawing's own units (`width` by `height`).
 */
export function burnUp(doc) {
  const { width, height, left, right, top, zero } = SIZE;
  const rows = bookings(doc).monthly;
  const n = rows.length;
  let plan = 0;
  let planned = true; // the cumulative plan runs only while every month so far has one
  let actual = 0;
  let forecast = 0;
  const months = rows.map((m) => {
    const closed = isNumber(m.actual);
    planned = planned && isNumber(m.plan);
    plan += m.plan ?? 0;
    forecast += closed ? m.actual : (m.forecast ?? 0);
    if (closed) actual += m.actual;
    return {
      month: m.month,
      label: monthShort(m.month),
      closed,
      planCents: m.plan,
      actualCents: closed ? m.actual : null,
      forecastCents: closed ? null : (m.forecast ?? null),
      cumPlan: planned ? plan : null,
      cumActual: closed ? actual : null,
      cumForecast: forecast,
    };
  });
  const shut = months.filter((m) => m.closed).length;
  const planEnd = months.findLast((m) => m.cumPlan !== null)?.cumPlan ?? 0;
  const plannedCount = months.filter((m) => m.cumPlan !== null).length;
  const step = axisStep(Math.max(planEnd, forecast));
  const axisMax = Math.max(Math.ceil(Math.max(planEnd, forecast) / step) * step, step);
  const X = (i) => left + (i * (right - left)) / n;
  const Y = (v) => zero - (v / axisMax) * (zero - top);
  const line = (from, to, pick) => Array.from({ length: to - from + 1 }, (_, k) => [X(from + k), Y(from + k === 0 ? 0 : pick(months[from + k - 1]))]);
  const lines = {
    plan: line(0, plannedCount, (m) => m.cumPlan),
    actual: line(0, shut, (m) => m.cumActual),
    forecast: shut < n ? line(shut, n, (m) => (m.closed ? m.cumActual : m.cumForecast)) : [],
  };
  const marks = months.map((m, i) => {
    const value = m.closed ? m.cumActual : m.cumForecast;
    const what = m.closed ? "booked" : "forecast";
    const own = m.closed ? m.actualCents : m.forecastCents;
    const tip = [
      `${monthShort(m.month)} ${m.month.slice(0, 4)}, ${m.closed ? "closed" : "forecast"}`,
      `${m.closed ? "Booked in the month" : "Forecast for the month"} ${fmtMillions(own)}, ${planPart(m.planCents)}`,
    ].join(" · ");
    return { id: `month:${m.month}`, month: m.month, x: X(i + 1), y: Y(value), tip, label: `${monthShort(m.month)}: ${what} ${fmtMillions(value)} cumulative, ${planPart(m.cumPlan)}` };
  });
  const asOfIso = doc.funnel.window.as_of;
  const here = shut ? months[shut - 1] : null;
  const endLabels = [];
  if (here) endLabels.push({ key: "booked", text: `${fmtMillions(here.cumActual)} booked`, x: X(shut) - 8, anchor: "end", y: Y(Math.max(here.cumActual, here.cumPlan ?? here.cumActual)) - 8 }); // above the higher line: both lines only fall away to the left
  const ends = plannedCount === n ? [{ key: "plan", text: `Plan ${fmtMillions(plan)}`, x: right + 8, anchor: "start", y: Y(plan) + 4 }] : [];
  if (shut < n) ends.push({ key: "forecast", text: fmtMillions(forecast), x: right + 8, anchor: "start", y: Y(forecast) + 4 });
  if (ends.length === 2) spread(ends[0], ends[1]);
  endLabels.push(...ends);
  const aria = `Cumulative bookings: ${here ? `booked ${fmtMillions(here.cumActual)} at ${fmtDate(asOfIso)}, ` : ""}forecast ${fmtMillions(forecast)}${plannedCount === n ? ` and plan ${fmtMillions(plan)}` : ""} at year end`;
  return {
    width,
    height,
    left,
    right,
    top,
    zero,
    months,
    lines,
    marks,
    endLabels,
    aria,
    ticks: Array.from({ length: Math.round(axisMax / step) + 1 }, (_, k) => ({ value: k * step, label: axisLabel(k * step), y: Y(k * step) })),
    monthLabels: months.map((m, i) => ({ x: (X(i) + X(i + 1)) / 2, text: m.label })),
    asOf: { x: X(shut), label: `As of ${fmtDate(asOfIso)}` },
  };
}

// ---- column waterfalls -------------------------------------------------------------------------------

const GRAY = "#8b9a92";
const HEADROOM = 0.86; // the tallest column leaves this share of the box; the rest is for its label

/**
 * Where each column of a waterfall stands, in percent of the box: its bottom and height, where its label goes, and the
 * level its connector runs at. A column is a `from` to `to` step; a balance that dips below zero moves the axis up.
 */
function walkGeometry(cols) {
  const levels = cols.flatMap((c) => [c.from, c.to]);
  const floor = Math.min(0, ...levels);
  const range = (Math.max(...levels) - floor) / HEADROOM || 1;
  const pct = (v) => ((v - floor) / range) * 100;
  return {
    zero: Number(pct(0).toFixed(2)),
    columns: cols.map((c, i) => {
      const lo = Math.min(c.from, c.to);
      const hi = Math.max(c.from, c.to);
      return {
        ...c,
        bottom: Number(pct(lo).toFixed(2)),
        height: Number(Math.max(pct(hi) - pct(lo), 0.8).toFixed(2)),
        labelBottom: Number(Math.max(pct(hi), pct(lo) + 0.8).toFixed(2)),
        conn: Number(pct(c.to).toFixed(2)),
        connOn: i === cols.length - 1 ? 0 : 1,
        weight: c.total ? 600 : 400,
      };
    }),
  };
}

/** The forecast's four parts: the name and color every chart of them shares. */
export const PART = {
  booked: { label: "Booked", color: "#123d2b" },
  open: { label: "Open deals", color: "#4fa5c6" },
  new: { label: "Future pipeline", color: "#f48d2f" },
  reopen: { label: "Lost deals reopening", color: "#c16bc6" },
};

/** Each segment's gap to plan as the document states it, signed forecast minus plan; null unless the segments add up to the company-wide gap. */
function segmentGaps(doc, b, only = null) {
  const names = Object.keys(doc.grid ?? {}).filter((k) => k !== "Total" && (!only || only.includes(k)));
  const gaps = names.map((name) => ({ id: `gap:${name}`, label: name, segment: name, signed: variance(doc.grid[name].gap_cents), forecast: doc.grid[name].forecast_cents, plan: doc.grid[name].target_cents }));
  const whole = gaps.length && gaps.every((g) => isNumber(g.signed) && isNumber(g.plan));
  return whole && sum(gaps.map((g) => g.signed)) === b.forecast - b.plan ? gaps : null;
}

const SHORT = { color: "#fdecea", outline: "#e23b37" };
const AHEAD = { color: "#e9f7ef", outline: "#42c17e" };
/** One step from the running level toward the plan: a signed gap (forecast less plan), its bar between the level it starts and ends at. */
function gapStep(g, level, b) {
  const signed = g.signed;
  const tone = signed < 0 ? "behind" : signed > 0 ? "ahead" : "neutral";
  const word = signed < 0 ? "below plan" : signed > 0 ? "above plan" : "on plan";
  const whole = g.label === null;
  const label = whole ? (signed < 0 ? "Short of plan" : signed > 0 ? "Ahead of plan" : "On plan") : g.label;
  const text = fmtSignedMillions(signed);
  const detail = whole ? `Forecast ${fmtMillions(b.forecast)}, plan ${fmtMillions(b.plan)}` : `Forecast ${fmtMillions(g.forecast)}, plan ${fmtMillions(g.plan)}`;
  return {
    id: g.id,
    label,
    segment: g.segment ?? null,
    cents: Math.abs(signed),
    signed,
    from: level,
    to: level - signed,
    kind: "gap",
    ...(signed < 0 ? SHORT : signed > 0 ? AHEAD : { color: GRAY }),
    tone,
    text,
    sub: whole ? "Forecast less plan" : `${word.charAt(0).toUpperCase()}${word.slice(1)}`,
    tip: whole ? `Forecast vs plan: ${text}. ${detail}` : `${label}: ${text} vs plan. ${detail}`,
  };
}

/** What the company's walk stands on: the composition's total, the bookings cell, the open deals, every segment, and a plan where the cell has one. */
const companyScope = (doc) => ({ c: doc.forecast_composition.Total, b: bookings(doc), open: doc.history?.open_balance?.as_of ?? { count: doc.deals.open.length, face_cents: sum(doc.deals.open.map((d) => d.amount_cents ?? 0)) }, segments: null, stated: isNumber(bookings(doc).plan) });

/** The booked-to-plan walk of the full-year forecast, and the gap to plan, from the forecast's own composition (or a `scope` of chosen segments). */
export function forecastWalk(doc, scope = companyScope(doc)) {
  const { c, b, open } = scope;
  const steps = [
    { id: "booked", label: PART.booked.label, cents: c.closed_to_date_cents, total: true, color: PART.booked.color, sub: `Closed won by ${fmtDate(doc.funnel.window.as_of)}` },
    { id: "open", label: PART.open.label, cents: c.from_open_deals_cents, color: PART.open.color, sub: `${open.count} open deals, ${fmtMillions(open.face_cents)} face value` },
    { id: "new", label: PART.new.label, cents: c.from_future_pipeline_not_yet_created_cents, color: PART.new.color, sub: "Not yet created" },
    { id: "reopen", label: PART.reopen.label, cents: c.from_lost_deals_reopening_cents, color: PART.reopen.color, sub: "Lost, then reopened and won", more: ["Deals open today are counted separately."] },
  ];
  const itemized = sum(steps.map((s) => s.cents));
  const rest = b.forecast - itemized;
  if (rest !== 0) steps.push({ id: "unitemized", label: "Unexplained difference", cents: rest, color: GRAY, sub: "In the forecast, not in the breakdown", tip: "Forecast less the listed parts" });
  const cols = [];
  let run = 0;
  for (const s of steps) {
    const text = s.total ? fmtMillions(s.cents) : fmtSignedMillions(s.cents);
    cols.push({ ...s, from: s.total ? 0 : run, to: run + s.cents, kind: s.total ? "total" : "step", text, tone: "neutral", tip: s.tip ?? `${s.label}: ${text}` });
    run += s.cents;
  }
  cols.push({ id: "forecast", label: "Forecast", cents: b.forecast, from: 0, to: b.forecast, total: true, kind: "total", color: PART.booked.color, text: fmtMillions(b.forecast), sub: "Full year", tone: "neutral", tip: rest === 0 ? "Booked to date plus the three expected parts" : `The parts before it leave ${fmtMillions(Math.abs(rest))} unexplained.` });
  if (scope.stated) {
    const segments = segmentGaps(doc, b, scope.segments);
    let level = b.forecast;
    for (const g of segments ?? [{ id: "gap", label: null, signed: b.forecast - b.plan }]) {
      const step = gapStep(g, level, b);
      cols.push(step);
      level = step.to;
    }
    cols.push({ id: "plan", label: "Plan", cents: b.plan, from: 0, to: b.plan, total: true, kind: "total", color: GRAY, text: fmtMillions(b.plan), sub: "Full year", tone: "neutral", tip: `Plan: ${fmtMillions(b.plan)}` });
  }
  const { columns, zero } = walkGeometry(cols);
  return {
    zero,
    reconciled: rest === 0,
    note: rest === 0 ? "" : `The parts leave ${fmtMillions(Math.abs(rest))} of the forecast unexplained.`,
    columns: columns.map((col) => ({ ...col, aria: `${col.label} ${col.text}, ${col.sub}` })),
  };
}

// ---- pipeline build by week --------------------------------------------------------------------------

const HALF = 84; // pixels above and below the axis
const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;

/** The weekly columns on one shared scale, and the open pipeline's face value at each week end as a line. */
export function weekly(doc) {
  const h = doc.history;
  const openAt = new Map(h.open_balance.weeks.map((w) => [w.date, w]));
  const peakOf = Math.max(...h.weeks.map((w) => w.admissions), ...h.weeks.map((w) => w.won + w.lost));
  const scale = HALF / (peakOf || 1);
  const weeks = h.weeks.map((w) => {
    const open = openAt.get(w.end) ?? null;
    const lines = [
      `${fmtDate(w.start)} to ${fmtDate(w.end, true)}${w.days < 7 ? ` (${w.days} days)` : ""}`,
      `Created ${plural(w.admissions, "deal", "deals")}, ${fmtMillions(w.admissions_cents)}`,
      `Won ${w.won} (${fmtMillions(w.won_cents)}), lost ${w.lost} (${fmtMillions(w.lost_cents)})`,
    ];
    return {
      id: `week:${w.end}`,
      start: w.start,
      end: w.end,
      days: w.days,
      cut: w.days < 7,
      created: w.admissions,
      won: w.won,
      lost: w.lost,
      createdCents: w.admissions_cents,
      wonCents: w.won_cents,
      lostCents: w.lost_cents,
      createdPx: w.admissions * scale,
      wonPx: w.won * scale,
      lostPx: w.lost * scale,
      openCount: open?.count ?? null,
      openCents: open?.face_cents ?? null,
      tip: lines.join(" · "),
      label: `Week ending ${fmtDate(w.end)}: ${w.admissions} created, ${w.won} won, ${w.lost} lost`,
    };
  });
  const open = h.open_balance.weeks;
  const hi = Math.max(...open.map((p) => p.face_cents));
  const lo = Math.min(...open.map((p) => p.face_cents));
  const peak = open.findIndex((p) => p.face_cents === hi);
  const points = open.map((p, i) => ({
    id: `open:${p.date}`,
    date: p.date,
    cents: p.face_cents,
    count: p.count,
    peak: i === peak,
    x: open.length > 1 ? (i / (open.length - 1)) * 100 : 50,
    y: hi === lo ? 50 : 100 - ((p.face_cents - lo) / (hi - lo)) * 90 - 5,
    tip: [
      fmtDate(p.date, true),
      `${plural(p.count, "deal", "deals")}, ${fmtMillions(p.face_cents)} face value, unweighted`,
    ].join(" · "),
    label: `${fmtDate(p.date)}: ${plural(p.count, "deal", "deals")}, ${fmtMillions(p.face_cents)} open face value`,
  }));
  const at = (i, lead = "") => ({ text: `${lead}${fmtMillions(points[i].cents)}, ${fmtDate(points[i].date)}`, x: points[i].x });
  const last = points.length - 1;
  const ends = [at(0, peak === 0 ? "Peak " : ""), at(last, peak === last ? "Peak " : "")];
  const mid = peak > 0 && peak < last ? at(peak, "Peak ") : null;
  // An end label within a quarter of the width of the peak's would print over it: the peak wins.
  const clear = (end) => !mid || Math.abs(end.x - mid.x) >= 25;
  const labels = [...(clear(ends[0]) ? [ends[0]] : []), ...(mid ? [mid] : []), ...(clear(ends[1]) ? [ends[1]] : [])];
  const months = [...new Set(h.weeks.flatMap((w) => [w.start.slice(0, 7), w.end.slice(0, 7)]))].map((month) => {
    const at = h.weeks.findIndex((w) => w.start.slice(0, 7) === month || (w.start <= `${month}-01` && w.end >= `${month}-01`));
    return { text: monthShort(month), x: (at / h.weeks.length) * 100 };
  });
  const aria = `Open pipeline face value by week, from ${ends[0].text} to ${ends[1].text}`;
  return { half: HALF, scale, weeks, months, line: { points, labels, aria, now: `${fmtMillions(points[last].cents)}, ${plural(points[last].count, "deal", "deals")} at ${fmtDate(points[last].date)}` }, aria: `Deals created, won and lost per week, ${weeks.length} weeks` };
}

// ---- quarter walks -----------------------------------------------------------------------------------

/** Short column names for the causes the engine knows; any other cause keeps the document's own label. */
export const SHORT_CAUSE = {
  new: "New",
  won: "Won",
  lost: "Lost",
  close_date_out: "Close date moved out",
  close_date_in: "Close date moved in",
  amount_first_recorded: "Amount first recorded",
  amount_no_longer_recorded: "Amount no longer recorded",
  amount_increased: "Amount increased",
  amount_decreased: "Amount decreased",
  reopened: "Reopened",
  deleted_or_restored: "Deleted or restored",
  close_date_known_or_unknown: "Close date known or unknown",
  unexplained: "Unexplained",
};

const MISS = "#e23b37";
const CAUSE_COLOR = { won: "#42c17e", lost: MISS, new: "#4fa5c6", reopened: "#4fa5c6" };
const MOVES_COLOR = "#f48d2f"; // close-date moves, amount causes and anything else the document lists
const LEFT_BY_CLOSING = "Opening deals that closed between the walk's two dates, valued at their amount on record at the opening date, not booked dollars.";

/** One cause's rule for its tip: the valuation for won and lost, its place in the precedence for the rest. */
function causeRule(doc, c) {
  if (c.cause === "won" || c.cause === "lost") return LEFT_BY_CLOSING;
  const order = doc.history.bridge_precedence ?? [];
  const at = order.indexOf(c.cause);
  const place = at < 0 ? "" : ` Cause ${at + 1} of ${order.length} in the order of precedence.`;
  return `Each deal's whole change goes to one cause, based on its state at both ends.${place}`;
}

/** The deals of a close-date move whose amount also differed are counted beside it, outside the walk's arithmetic. */
const differs = (c) => (c.amount_differs?.deals ? `${plural(c.amount_differs.deals, "deal", "deals")} of this move also changed amount (${fmtMillions(c.amount_differs.cents)}), counted beside the walk.` : "");

/** The quarter pipeline walks: opening balance, each cause the document lists in its order, closing balance. */
export function walks(doc, narrow = null) {
  const as = doc.funnel.window.as_of;
  const roles = quarterRoles(doc);
  return quarters(doc).map((q, i) => {
    const b = narrow ? narrow(q.bridge) : q.bridge;
    const day = (iso) => fmtDate(iso);
    const causes = [...b.causes];
    if (b.unexplained?.cents) causes.push({ cause: "unexplained", label: "Unexplained", deals: b.unexplained.deals, cents: b.unexplained.cents });
    const cols = [{ id: "opening", label: "Opening", cents: b.opening.face_cents, from: 0, to: b.opening.face_cents, total: true, kind: "total", color: GRAY, text: fmtMillions(b.opening.face_cents), sub: plural(b.opening.count, "deal", "deals"), tip: `Opening: ${plural(b.opening.count, "deal", "deals")}, ${fmtMillions(b.opening.face_cents)} at ${day(b.window.opening_date)}` }];
    let run = b.opening.face_cents;
    for (const c of causes) {
      cols.push({
        id: c.cause,
        label: SHORT_CAUSE[c.cause] ?? c.label,
        fullLabel: c.label,
        cents: c.cents,
        signed: c.cents,
        from: run,
        to: run + c.cents,
        kind: "step",
        color: c.cause === "unexplained" ? "#fdecea" : (CAUSE_COLOR[c.cause] ?? MOVES_COLOR),
        outline: c.cause === "unexplained" ? "#e23b37" : null,
        text: fmtSignedMillions(c.cents),
        sub: plural(c.deals, "deal", "deals"),
        tip: `${c.label}: ${plural(c.deals, "deal", "deals")}, ${fmtSignedMillions(c.cents)}`,
      });
      run += c.cents;
    }
    // deals still carrying a close date in a quarter that has ended are the quarter's misses: the column says so
    const late = q.quarter.end <= as && b.closing.count > 0;
    cols.push({ id: "closing", label: `At ${day(b.window.closing_date)}`, cents: b.closing.face_cents, from: 0, to: b.closing.face_cents, total: true, kind: "total", color: late ? MISS : GRAY, text: fmtMillions(b.closing.face_cents), sub: late ? `${plural(b.closing.count, "deal", "deals")}, past close date` : plural(b.closing.count, "deal", "deals"), tip: `At ${day(b.window.closing_date)}: ${plural(b.closing.count, "deal", "deals")}, ${fmtMillions(b.closing.face_cents)}` });
    const plan = quarterPlan(doc, q.quarter);
    const foot = [];
    if (!narrow && q.quarter.start > as) foot.push(`${plan.plan === null ? "No plan" : `Plan ${fmtMillions(plan.plan)}`} · forecast ${fmtMillions(plan.forecast)}`);
    const noAmount = (b.without_amount?.opening ?? 0) + (b.without_amount?.closing ?? 0);
    if (noAmount) foot.push(`${plural(Math.max(b.without_amount.opening, b.without_amount.closing), "deal", "deals")} have no amount and are left out of the dollar figures.`);
    const { columns, zero } = walkGeometry(cols);
    const role = i === roles.now ? "This quarter" : i === roles.next ? "Next quarter" : q.quarter.label;
    const title = `${role}: ${day(q.quarter.start)} to ${day(q.quarter.end)}`;
    return {
      id: `walk:${i}`,
      quarter: q.quarter,
      title,
      sub: `Open face value by CRM close date, change from ${day(b.window.opening_date)} to ${day(b.window.closing_date)}`,
      zero,
      columns: columns.map((c) => ({ ...c, drawerId: `walk:${i}:${c.id}`, aria: `${c.fullLabel ?? c.label} ${c.text}, ${c.sub}` })),
      foot,
      ties: cols[0].cents + sum(cols.filter((c) => c.kind === "step").map((c) => c.signed)) === b.closing.face_cents,
    };
  });
}

// ---- drawers -----------------------------------------------------------------------------------------

const NO_DEAL_LIST = "No deal list is available for this figure.";
const BY_AMOUNT = { key: "amount", dir: "desc" };
const BY_EXPECTED = { key: "expected", dir: "desc" };

/**
 * The open deals' expected bookings against the composition's column. The document says each deal's month is rounded to
 * a whole cent (half a cent a deal) and its own figure to one more, in each month; the year is that many months.
 */
export function openDealsTie(doc) {
  const column = doc.forecast_composition.Total.from_open_deals_cents;
  const listed = sum(doc.deals.open.map((d) => d.expected_cents_fiscal_year ?? 0));
  const f = doc.deal_forecast;
  const end = doc.funnel.window.fiscal_year_end.slice(0, 7);
  const months = f ? f.months.filter((m) => m <= end).length : 1;
  const tolerance = months * ((f?.counts?.supported ?? doc.deals.open.length) * 0.5 + 1);
  return { column, listed, difference: listed - column, tolerance, ties: Math.abs(listed - column) <= tolerance };
}

/** The first `n` sentences of a document's explanation, as product text: the disclosure keeps what the drawer needs, not the whole paragraph. */
const firstSentences = (text, n = 1) => (text ? plain(String(text).split(/\.\s+/).slice(0, n).join(". ")) : "");

/**
 * The sentences of the document's bridge definition a drawer needs. Every one keeps what a bridge is; a cause adds the
 * rule that applies to it (its precedence is the list beside it, its valuation is in its own rule).
 */
const BRIDGE_ABOUT = [
  [/deletion/i, ["won", "lost"]],
  [/moved quarter and changed amount/i, ["close_date_out", "close_date_in"]],
  [/^Increases and decreases/i, ["amount_increased", "amount_decreased"]],
];
function bridgeSentences(doc, cause) {
  const parts = String(doc.history.bridge_basis ?? "").split(/\.\s+/);
  const kept = parts.filter((s, i) => i === 0 || (i === 1 && (cause === "opening" || cause === "closing")) || BRIDGE_ABOUT.some(([re, causes]) => re.test(s) && causes.includes(cause)));
  return kept.map((s) => plain(s));
}

const box = (label, text) => ({ label, text });
const dealsAnd = (n, cents) => `${plural(n, "deal", "deals")}, ${fmtMillions(cents)}`;
/** Field names the document's basis strings put in parentheses; only parentheses made of these are dropped. */
const FIELD_ALIASES = /\s*\((?:`?(?:bridge_precedence|amount_differs|win_probability_fiscal_year)`?(?:,\s*|\s+and\s+)?)+\)/g;

/** Document prose as product text: no backticks or field names, sentence case, a full stop. */
export function plain(text) {
  const s = String(text)
    .replace(FIELD_ALIASES, "")
    .replace(/`([^`]*)`/g, (_, w) => w.replace(/_/g, " "))
    .replace(/\b[a-z]+(?:_[a-z]+)+\b/g, (w) => w.replace(/_/g, " "))
    .trim();
  const cap = s.charAt(0).toUpperCase() + s.slice(1);
  return /[.!?]$/.test(cap) ? cap : `${cap}.`;
}

/**
 * A drawer's descriptor. `notes` and `warnings` are the few short lines shown with the figures (a warning is a mismatch
 * the reader should see); `method` is every sentence of explanation, kept behind one closed disclosure at the bottom.
 */
const base = (d) => ({ subtitle: "", boxes: [], table: null, lists: [], list: null, listed: null, ...d, notes: (d.notes ?? []).map(plain), warnings: (d.warnings ?? []).map(plain), method: [...new Set((d.method ?? []).filter(Boolean).map(plain))] });

/** One drawer row for an id, from the closed-won rows, the open rows or the history's index; an id found nowhere stays, undescribed. */
export function dealResolver(doc) {
  const by = new Map();
  const put = (d, status, close) => by.set(d.id, { id: d.id, segment: d.segment, source_lane: d.source_lane, status, close });
  for (const d of doc.history?.deal_index ?? []) put(d, d.status, d.close_date);
  for (const d of doc.deals.open) put(d, "open", d.close_date ?? null);
  for (const d of doc.deals.closed_won) put(d, "won", d.closed);
  return (id) => by.get(id) ?? { id, described: false };
}

const exact = (c) => `${c < 0 ? MINUS : ""}$${(Math.abs(c) / 100).toLocaleString("en-US", { minimumFractionDigits: 2 })}`;

/** A list of deals for one figure, with its total checked against that figure and its deal count, in words. */
function dealList(doc, { title, items, key, label, figure, count, fmt = fmtMillions, what = "the figure", unpriced = null }) {
  const find = dealResolver(doc);
  const rows = items.map((i) => ({ ...find(i.id), cents: i[key] ?? null }));
  const listed = sum(rows.map((r) => r.cents ?? 0));
  const none = rows.filter((r) => r.cents === null).length;
  const ties = listed === figure && rows.length === count && (unpriced === null || none === unpriced);
  const off = [`The listed deals add up to ${fmt(listed)}`, `${what.charAt(0).toUpperCase()}${what.slice(1)} is ${fmt(figure)}, a difference of ${exact(Math.abs(listed - figure))}`, ...(rows.length === count ? [] : [`${plural(rows.length, "deal", "deals")} are listed against ${count}`])];
  // a list that ties says nothing: its table's own count and total already do; a mismatch is a warning
  const line = [ties ? "" : `${off.join(". ")}.`, none ? `${none} with no amount, counted as deals and left out of dollars.` : ""].filter(Boolean).join(" ");
  return { title: title ?? plural(rows.length, "deal", "deals"), table: listedDealsTable(rows, label), sort: BY_AMOUNT, line, warn: !ties, listed: { cents: listed, ties } };
}

function closedWonDrawer(doc, title, lead, more = []) {
  const table = cellDrawer(doc, "Total", "closed").table;
  const c = doc.forecast_composition.Total;
  const listed = sum(table.rows.map((r) => r.cents ?? 0));
  const recon = doc.deals.reconciliation?.Total;
  return base({
    title,
    subtitle: `New-business bookings, fiscal year to ${fmtDate(doc.funnel.window.as_of, true)}`,
    boxes: [...lead, box("Listed deals", fmtMillions(listed))],
    method: [...more, c.definitions?.closed_to_date_cents, recon && recon.residual_cents === 0 ? `The listed deals add up to the booked figure to the cent (${plural(recon.closed_won_count, "deal", "deals")}).` : ""],
    table: { table, sort: BY_AMOUNT },
    listed: { cents: listed, ties: listed === c.closed_to_date_cents },
  });
}

const PAST_CLOSE = "Past its close date";

/** The open-deal table with each deal's CRM close date after its stage; a date before the as-of date carries `PAST_CLOSE`. */
function withCloseDate(doc, table) {
  const close = new Map(doc.deals.open.map((d) => [d.id, d.close_date ?? null]));
  const asOf = doc.funnel.window.as_of;
  table.columns.splice(table.columns.findIndex((c) => c.key === "stage") + 1, 0, { key: "closed", label: "Close date" });
  for (const r of table.rows) {
    const iso = close.get(r.id);
    r.cells.closed = { kind: "value", text: iso ? fmtDate(iso, true) : "–", ...(iso && iso < asOf ? { detail: PAST_CLOSE } : {}) };
    r.sort.closed = iso;
  }
  return table;
}

function openDealsDrawer(doc, title, lead, more = [], { closeDate = false } = {}) {
  const table = closeDate ? withCloseDate(doc, cellDrawer(doc, "Total", "forecast").table) : cellDrawer(doc, "Total", "forecast").table;
  const c = doc.forecast_composition.Total;
  const tie = openDealsTie(doc);
  const face = sum(table.rows.map((r) => r.cents ?? 0));
  const tieSentence = `The listed deals' expected bookings are ${fmtMillions(tie.listed)}. They differ from the column by ${Math.abs(tie.difference)} cents, ${tie.ties ? "within" : "outside"} the rounding tolerance of ${Math.round(tie.tolerance)} cents.`;
  return base({
    title,
    subtitle: `Deals open at ${fmtDate(doc.funnel.window.as_of, true)}`,
    boxes: [...lead, box("Open deals", String(table.rows.length)), box("Face value", fmtMillions(face)), box("Expected bookings this fiscal year", fmtMillions(c.from_open_deals_cents))],
    method: [...more, ...(more.length ? [] : [firstSentences(c.definitions?.from_open_deals_cents)]), firstSentences(doc.deals.expected_by_deal?.basis), ...(tie.ties ? [tieSentence] : [])],
    warnings: tie.ties ? [] : [tieSentence],
    table: { table, sort: BY_EXPECTED },
    listed: { cents: tie.listed, ties: tie.ties },
  });
}

/** The forecast tile's drawer: what the forecast is made of, by segment, the open deals by lateness, then the open-deal table. */
function forecastDrawer(doc, more) {
  const view = forecastView(doc);
  const open = openDealsDrawer(doc, "", [], more, { closeDate: true });
  return { ...open, kind: "forecast", title: view.heading, subtitle: `Full year, as of ${fmtDate(doc.funnel.window.as_of, true)}`, boxes: view.figures, forecast: view };
}

function monthDrawer(doc, month) {
  const view = monthView(doc, month);
  if (!view) return null;
  const title = `${view.name} ${month.slice(0, 4)}, ${view.closed ? "closed" : "forecast"}`;
  const book = doc.deal_forecast?.open_book;
  const covered = !view.closed && doc.deal_forecast?.months.includes(month);
  return base({
    kind: "month",
    title,
    subtitle: `Bookings burn-up, month ${view.chart.findIndex((c) => c.selected) + 1} of ${view.chart.length}`,
    boxes: view.figures,
    month: view,
    method: view.closed
      ? ["Bookings measured for this closed month. Plan is the plan's bookings for the month."]
      : covered
        ? [book.basis, "Not yet open: deals not yet created plus lost deals reopening, the rest of the forecast."]
        : ["Forecast bookings for a month still ahead."],
  });
}

function weekDrawer(doc, end) {
  const w = weekly(doc).weeks.find((x) => x.end === end);
  if (!w) return null;
  const raw = doc.history.weeks.find((x) => x.end === end);
  const lists = raw.deals
    ? [["admissions", "Created"], ["won", "Won"], ["lost", "Lost"]].map(([s, name]) => ({
        ...dealList(doc, { title: `${name}: ${dealsAnd(raw[s], raw[`${s}_cents`])}`, items: raw.deals[s], key: "cents", label: name === "Created" ? "Amount at creation" : "Amount in week", figure: raw[`${s}_cents`], count: raw[s], unpriced: raw[`${s}_without_amount`] }),
        inline: true,
      }))
    : [];
  return base({
    title: `Week of ${fmtDate(w.start)} to ${fmtDate(w.end, true)}`,
    subtitle: w.days < 7 ? `Partial week, ${w.days} days` : "",
    boxes: [
      box("Created", dealsAnd(w.created, w.createdCents)),
      box("Won", dealsAnd(w.won, w.wonCents)),
      box("Lost", dealsAnd(w.lost, w.lostCents)),
      box("No amount", `${raw.admissions_without_amount} created, ${raw.won_without_amount} won, ${raw.lost_without_amount} lost`),
      ...(w.openCount === null ? [] : [box("Open at week end", dealsAnd(w.openCount, w.openCents))]),
    ],
    notes: lists.length ? [] : [NO_DEAL_LIST],
    method: [firstSentences(doc.history.activity_basis, 2), doc.history.series?.admissions],
    lists,
  });
}

function openPointDrawer(doc, date) {
  const view = openWeekView(doc, date);
  if (!view) return null;
  const p = doc.history.open_balance.weeks.find((x) => x.date === date);
  const e = doc.history.open_balance.evidence_weeks?.find((x) => x.date === date);
  const peak = p.face_cents === Math.max(...doc.history.open_balance.weeks.map((x) => x.face_cents));
  return base({
    kind: "openweek",
    title: `Week ending ${fmtDate(date, true)}${peak ? ", the peak" : ""}`,
    subtitle: "Open pipeline by week end",
    boxes: view.figures,
    open: view,
    method: [
      firstSentences(doc.history.open_balance.basis, p.without_lane ? 2 : 1),
      e ? firstSentences(doc.history.open_balance.evidence_basis) : "",
      e ? `Independent count: ${dealsAnd(e.count, e.face_cents)}.` : "",
      p.without_amount ? `${plural(p.without_amount, "open deal", "open deals")} without an amount.` : "",
      p.without_lane ? `Outside forecast coverage: ${dealsAnd(p.without_lane, p.without_lane_face_cents)}.` : "",
      "Deals open at past week ends are not listed.",
    ],
  });
}

function walkDrawer(doc, index, cause) {
  const q = quarters(doc)[index];
  if (!q) return null;
  const b = q.bridge;
  const end = cause === "opening" || cause === "closing";
  const pop = q.population?.[cause];
  if (end) {
    const side = b[cause];
    const list = side.items && dealList(doc, { items: side.items, key: "face_cents", label: "Face value", figure: side.face_cents, count: side.count });
    return base({
      title: cause === "opening" ? `Opening, ${fmtDate(b.window.opening_date, true)}` : `At ${fmtDate(b.window.closing_date, true)}`,
      subtitle: `${q.quarter.label}: ${fmtDate(q.quarter.start)} to ${fmtDate(q.quarter.end, true)}`,
      boxes: [box("Open deals", String(side.count)), box("Face value", fmtMillions(side.face_cents)), ...(pop?.without_amount ? [box("No amount", String(pop.without_amount))] : []), ...(pop?.without_lane ? [box("Outside forecast coverage", String(pop.without_lane))] : [])],
      notes: list ? [] : [NO_DEAL_LIST],
      method: bridgeSentences(doc, cause),
      lists: list ? [list] : [],
    });
  }
  const c = b.causes.find((x) => x.cause === cause) ?? (cause === "unexplained" && b.unexplained?.cents ? { cause, label: "Unexplained", ...b.unexplained } : null);
  if (!c) return null;
  const list = c.items && dealList(doc, { items: c.items, key: "cents", label: "Change in open face value", figure: c.cents, count: c.deals, fmt: fmtSignedMillions });
  return base({
    title: c.label,
    subtitle: `${q.quarter.label}: ${fmtDate(q.quarter.start)} to ${fmtDate(q.quarter.end, true)}`,
    boxes: [box("Deals", String(c.deals)), box("Change in open face value", fmtSignedMillions(c.cents)), ...(c.amount_differs ? [box("With amount change", dealsAnd(c.amount_differs.deals, c.amount_differs.cents))] : [])],
    notes: list ? [] : [NO_DEAL_LIST],
    method: [...bridgeSentences(doc, cause), c.cause === "unexplained" ? "Change in the balance that no cause explains." : causeRule(doc, c), differs(c)],
    lists: list ? [list] : [],
    list: { title: "Order of precedence", items: (doc.history.bridge_precedence ?? []).map((code) => ({ cause: code, label: SHORT_CAUSE[code] ?? code.replace(/_/g, " ") })), current: cause },
  });
}

/** The drawer of the forecast's amount that no breakdown explains: the figure and what it is. */
function figuresDrawer(doc, id) {
  const col = forecastWalk(doc).columns.find((c) => c.id === id);
  return col && id === "unitemized"
    ? base({ title: col.label, subtitle: "Full-year new-business bookings", boxes: [box("Not itemized", col.text)], method: ["The forecast less the listed parts. This is the amount the breakdown does not explain."] })
    : null;
}

/** Future pipeline or lost deals reopening: amounts the forecast books without deal rows behind them. */
function partDrawer(doc, id) {
  const view = partView(doc, id);
  const defs = doc.forecast_composition.Total.definitions ?? {};
  const col = forecastWalk(doc).columns.find((c) => c.id === id);
  return base({
    kind: "part",
    title: view.label,
    subtitle: `Full year, as of ${fmtDate(doc.funnel.window.as_of, true)}`,
    boxes: view.figures,
    part: view,
    notes: [id === "new" ? "No records: deals not yet created" : "Group estimate: no deal rows"],
    method: [id === "new" ? defs.from_future_pipeline_not_yet_created_cents : defs.from_lost_deals_reopening_cents, ...(col.more ?? [])],
  });
}

/** One forecast vintage: its parts by segment, its revision from the one before, the first sentence of the document's note on how vintages are made. */
function vintageDrawer(doc, asOf) {
  const view = vintageView(doc, asOf);
  if (!view) return null;
  return base({ kind: "vintage", title: view.title, subtitle: view.subtitle, boxes: view.figures, vintage: view, notes: view.notes, method: [doc.forecast_vintages.basis.split(/(?<=\.)\s/)[0]] });
}

function gapDrawer(doc) {
  const b = bookings(doc);
  if (!isNumber(b.plan)) return null;
  const view = gapView(doc);
  return base({
    kind: "gap",
    title: "Gap to plan",
    subtitle: `Full year, as of ${fmtDate(doc.funnel.window.as_of, true)}`,
    boxes: view.figures,
    gap: view,
    method: [b.plan_note, "The plan is the sum of the monthly plans.", "The gap is the forecast less the plan, so a shortfall is negative."],
  });
}

/** The Forecast column opens the Forecast drawer, with a warning where the parts before it leave something unexplained. */
function forecastColumnDrawer(doc) {
  const w = forecastWalk(doc);
  const d = forecastDrawer(doc, tiles(doc).find((t) => t.id === "forecast").more);
  return w.reconciled ? d : { ...d, notes: [...d.notes, plain(w.note)] };
}

function pipelineTileDrawer(doc, tile) {
  const next = quarters(doc)[quarterRoles(doc).next];
  if (!next) return null;
  const q = quarterPlan(doc, next.quarter);
  const inQuarter = doc.deals.open.some((d) => "close_date" in d)
    ? doc.deals.open.filter((d) => d.close_date && d.close_date >= next.quarter.start && d.close_date <= next.quarter.end).map((d) => ({ id: d.id, cents: d.amount_cents ?? null }))
    : null;
  const list = inQuarter && dealList(doc, { items: inQuarter, key: "cents", label: "Face value", figure: next.bridge.closing.face_cents, count: next.bridge.closing.count, what: "the bridge's closing figure" });
  // deals with no known lane are in the bridge's balance and left out of the open rows: when they are the whole difference, say so
  const noLane = next.population?.closing?.without_lane_ids ?? [];
  const face = new Map((next.bridge.closing.items ?? []).map((i) => [i.id, i.face_cents]));
  const noLaneCents = sum(noLane.map((id) => face.get(id) ?? 0));
  const explained = list && !list.listed.ties && noLane.length && noLane.every((id) => face.has(id)) && list.listed.cents + noLaneCents === next.bridge.closing.face_cents && list.table.rows.length + noLane.length === next.bridge.closing.count;
  const reason = explained ? `The difference is ${plural(noLane.length, "deal", "deals")} outside the segments and sources the forecast covers (${noLane.join(", ")}), ${fmtMillions(noLaneCents)}. The bridge counts them. The open deal list leaves them out.` : "";
  return base({
    title: `Open pipeline for ${next.quarter.label}`,
    subtitle: `CRM close date ${fmtDate(next.quarter.start)} to ${fmtDate(next.quarter.end, true)}`,
    boxes: [
      box("Open face value", fmtMillions(next.bridge.closing.face_cents)),
      box("Open deals", String(next.bridge.closing.count)),
      ...(q.left === null ? [] : [box("Plan left", fmtMillions(Math.max(q.left, 0))), box("Quarter plan", fmtMillions(q.plan))]),
    ],
    notes: list ? [] : [NO_DEAL_LIST],
    method: [...tile("pipeline").more, "Plan left is the quarter's plan less its bookings so far.", ...bridgeSentences(doc, "tile")],
    lists: list ? [{ ...list, line: [list.line, reason].filter(Boolean).join(" ") }] : [],
  });
}

/** What the document holds behind one mark or figure of the page, by the mark's id; null for an id it does not know. */
export function drawerFor(doc, id) {
  const [kind, ...rest] = id.split(":");
  const key = rest.join(":");
  const t = tiles(doc);
  const tile = (name) => t.find((x) => x.id === name);
  switch (kind) {
    case "tile":
      if (key === "booked") return closedWonDrawer(doc, "Booked: closed-won deals", [box("Booked", tile("booked").value), box("Plan to date", planBox(bookings(doc).plan_to_date))], tile("booked").more);
      if (key === "won") return closedWonDrawer(doc, "Won deals to date", [box("Won deals", tile("won").value), box("Plan to date", planBox(totalRow(doc).cells.won_deals.plan_to_date, (v) => String(Math.round(v))))], tile("won").more);
      if (key === "forecast") return forecastDrawer(doc, tile("forecast").more);
      return key === "pipeline" ? pipelineTileDrawer(doc, tile) : null;
    case "wf":
      if (key === "booked") return closedWonDrawer(doc, "Booked: closed-won deals", [box("Booked", tile("booked").value), box("Plan to date", planBox(bookings(doc).plan_to_date))]);
      if (key === "open") return openDealsDrawer(doc, "Open deals", []);
      if (key === "new" || key === "reopen") return partDrawer(doc, key);
      if (key === "gap" || key === "plan") return gapDrawer(doc);
      return key === "forecast" ? forecastColumnDrawer(doc) : figuresDrawer(doc, key);
    case "vintage":
      return vintageDrawer(doc, key);
    case "month":
      return monthDrawer(doc, key);
    case "week":
      return weekDrawer(doc, key);
    case "open":
      return openPointDrawer(doc, key);
    case "walk": {
      const [index, cause] = key.split(":");
      return walkDrawer(doc, Number(index), cause);
    }
    default:
      return null;
  }
}
