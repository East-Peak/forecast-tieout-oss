// The Overview page's view model: the headline, the tiles, the charts' geometry and the drawers' figures.
// Pure: no DOM, no I/O. Every number comes from the document; money is integer cents.
import { fmtMillions, fmtDate } from "./model.js";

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

/** How a figure stands against its plan: whole percent, and ahead, behind or on (a rounded zero is on). */
function standing(value, plan) {
  if (!isNumber(value) || !isNumber(plan) || plan <= 0) return null;
  const pct = Math.round(Math.abs(value / plan - 1) * 100);
  return { pct, dir: pct === 0 ? "on" : value > plan ? "ahead" : "behind" };
}

const standWords = (s) => (s.dir === "on" ? "on plan" : `${s.pct}% ${s.dir}`);
const signedPct = (s) => (s.dir === "on" ? "on plan" : `${s.dir === "ahead" ? "+" : MINUS}${s.pct}%`);

// ---- headline ----------------------------------------------------------------------------------------

const BOOKED = { ahead: "Booked to date is ahead of plan", behind: "Booked to date is behind plan", on: "Booked to date is on plan" };
const REST = {
  ahead: "the months still to come are forecast ahead of plan",
  behind: "the months still to come are forecast behind plan",
  on: "the months still to come are forecast on plan",
};

function monthRange(months) {
  const first = monthName(months[0].month);
  const last = monthName(months.at(-1).month);
  return first === last ? first : `${first} to ${last}`;
}

/** The sentence for the fiscal year and the one under it, with the sign of each part worked out, never assumed. */
export function headline(doc) {
  const b = bookings(doc);
  const rest = openMonths(doc);
  const all = standing(b.forecast, b.plan);
  const lead = rest.length ? `New-business bookings are forecast at ${fmtMillions(b.forecast)}` : `New-business bookings are ${fmtMillions(b.actual)}`;
  if (!all) return { text: `${lead}. No annual plan stated.`, explanation: "" };
  const text = `${lead} against a plan of ${fmtMillions(b.plan)}, ${standWords(all)}.`;
  const booked = standing(b.actual, b.plan_to_date);
  const left = { forecast: b.forecast - b.actual, plan: b.plan - b.plan_to_date };
  const later = rest.length && booked ? standing(left.forecast, left.plan) : null;
  if (!later) return { text, explanation: "" };
  const figures = `the forecast for ${monthRange(rest)} is ${fmtMillions(left.forecast)} against ${fmtMillions(left.plan)} of plan.`;
  const explanation =
    booked.dir === "ahead" && later.dir === "behind"
      ? `${BOOKED.ahead}. The shortfall is in the months still to come: ${figures}`
      : booked.dir === later.dir
        ? `${BOOKED[booked.dir]}, and ${REST[later.dir]}: ${figures}`
        : `${BOOKED[booked.dir]}; ${REST[later.dir]}: ${figures}`;
  return { text, explanation };
}

// ---- quarters ----------------------------------------------------------------------------------------

/** The document's quarter bridges, earliest first: this fiscal quarter, then the next. */
export const quarters = (doc) => [...(doc.history?.bridges ?? [])].sort((a, b) => (a.quarter.start < b.quarter.start ? -1 : 1));

/** The plan, and the bookings so far, of the months that fall inside a quarter. */
function quarterPlan(doc, quarter) {
  const inside = bookings(doc).monthly.filter((m) => m.month >= quarter.start.slice(0, 7) && m.month <= quarter.end.slice(0, 7));
  const planned = inside.filter((m) => isNumber(m.plan));
  const booked = sum(inside.filter((m) => isNumber(m.actual)).map((m) => m.actual));
  const forecast = sum(inside.map((m) => (isNumber(m.actual) ? m.actual : (m.forecast ?? 0))));
  return { plan: planned.length ? sum(planned.map((m) => m.plan)) : null, booked, forecast, left: planned.length ? sum(planned.map((m) => m.plan)) - booked : null };
}

// ---- tiles -------------------------------------------------------------------------------------------

const TONE = { ahead: "ahead", behind: "behind", on: "neutral" };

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
      delta: vsToDate ? `${signedPct(vsToDate)}${vsToDate.dir === "on" ? "" : " vs plan to date"}` : "",
      tone: vsToDate ? TONE[vsToDate.dir] : "neutral",
      note: isNumber(b.plan_to_date) ? `Plan to date ${fmtMillions(b.plan_to_date)}` : "No plan to date stated",
      tip: `Closed-won new-business bookings in the fiscal year's months closed by ${fmtDate(asOf, true)}, as measured. Plan to date is the plan for those same months. Click for the deals.`,
    },
    {
      id: "forecast",
      label: "Forecast, full year",
      value: fmtMillions(b.forecast),
      delta: vsPlan ? `${signedPct(vsPlan)}${vsPlan.dir === "on" ? "" : " vs plan"}` : "",
      tone: vsPlan ? TONE[vsPlan.dir] : "neutral",
      note: isNumber(b.plan) ? `Plan ${fmtMillions(b.plan)}` : "No annual plan stated",
      tip: "Bookings to date plus the expectation run's bookings for the months still ahead: from deals open today, from deals not yet created, and from lost deals reopening. Click for the open deals.",
    },
    {
      id: "won",
      label: "Won deals to date",
      value: String(won.actual),
      delta: vsWon ? `${signedPct(vsWon)}${vsWon.dir === "on" ? "" : " vs plan to date"}` : "",
      tone: vsWon ? TONE[vsWon.dir] : "neutral",
      note: isNumber(won.plan_to_date) ? `Plan to date ${Math.round(won.plan_to_date)}` : "No plan to date stated",
      tip: "Deals closed won in the fiscal year to the as-of date, by effective close date. Plan to date is the plan's won-deal count for the months closed. Click for the deals.",
    },
  ];
  const next = quarters(doc)[1];
  if (!next) return out;
  const q = quarterPlan(doc, next.quarter);
  const left = q.left === null ? "" : q.left <= 0 ? "Plan met for those months" : `Plan left for those months ${fmtMillions(q.left)}`;
  out.push({
    id: "pipeline",
    label: `Open, CRM close date ${fmtDate(next.quarter.start)} to ${fmtDate(next.quarter.end)}`,
    value: fmtMillions(next.bridge.closing.face_cents),
    delta: `${next.bridge.closing.count} deals`,
    tone: "neutral",
    note: left ? `Unweighted face value. ${left}` : "Unweighted face value",
    tip: `Face value of every open deal whose CRM close date falls in ${next.quarter.label}, at ${fmtDate(next.bridge.window.closing_date, true)}, not weighted by chance of winning. Plan left is the quarter's plan less its bookings so far.`,
  });
  return out;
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

/** "ahead by $0.53M", "behind by …" or "on plan", for a figure against its plan. */
function against(value, plan) {
  const gap = value - plan;
  return gap === 0 ? "on plan" : `${gap > 0 ? "ahead" : "behind"} by ${fmtMillions(Math.abs(gap))}`;
}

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
  let actual = 0;
  let forecast = 0;
  const months = rows.map((m) => {
    const closed = isNumber(m.actual);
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
      cumPlan: plan,
      cumActual: closed ? actual : null,
      cumForecast: forecast,
    };
  });
  const shut = months.filter((m) => m.closed).length;
  const step = axisStep(Math.max(plan, forecast));
  const axisMax = Math.ceil(Math.max(plan, forecast) / step) * step;
  const X = (i) => left + (i * (right - left)) / n;
  const Y = (v) => zero - (v / axisMax) * (zero - top);
  const line = (from, to, pick) => Array.from({ length: to - from + 1 }, (_, k) => [X(from + k), Y(from + k === 0 ? 0 : pick(months[from + k - 1]))]);
  const lines = {
    plan: line(0, n, (m) => m.cumPlan),
    actual: line(0, shut, (m) => m.cumActual),
    forecast: shut < n ? line(shut, n, (m) => (m.closed ? m.cumActual : m.cumForecast)) : [],
  };
  const marks = months.map((m, i) => {
    const value = m.closed ? m.cumActual : m.cumForecast;
    const what = m.closed ? "booked" : "forecast";
    const own = m.closed ? m.actualCents : m.forecastCents;
    const tip = [
      `${monthShort(m.month)} ${m.month.slice(0, 4)}, ${m.closed ? "closed" : "forecast"}`,
      `${m.closed ? "Booked in the month" : "Forecast for the month"} ${fmtMillions(own)}; plan ${fmtMillions(m.planCents)}`,
      `Cumulative: ${what} ${fmtMillions(value)}; plan ${fmtMillions(m.cumPlan)}, ${against(value, m.cumPlan)}`,
      "Plan is the plan's bookings for the months to this one. Click for the month's figures.",
    ].join("\n");
    return { id: `month:${m.month}`, month: m.month, x: X(i + 1), y: Y(value), tip, label: `${monthShort(m.month)}: ${what} ${fmtMillions(value)} cumulative, plan ${fmtMillions(m.cumPlan)}` };
  });
  const asOfIso = doc.funnel.window.as_of;
  const here = shut ? months[shut - 1] : null;
  const endLabels = [];
  if (here) endLabels.push({ key: "booked", text: `${fmtMillions(here.cumActual)} booked`, x: X(shut) - 8, anchor: "end", y: Y(here.cumActual) + (here.cumActual >= here.cumPlan ? -8 : 18) });
  const ends = [{ key: "plan", text: `Plan ${fmtMillions(plan)}`, x: right + 8, anchor: "start", y: Y(plan) + 4 }];
  if (shut < n) ends.push({ key: "forecast", text: fmtMillions(forecast), x: right + 8, anchor: "start", y: Y(forecast) + 4 });
  if (ends.length === 2) spread(ends[0], ends[1]);
  endLabels.push(...ends);
  const aria = `Cumulative bookings: ${here ? `booked ${fmtMillions(here.cumActual)} at ${fmtDate(asOfIso)}, ` : ""}forecast ${fmtMillions(forecast)} and plan ${fmtMillions(plan)} at year end`;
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
