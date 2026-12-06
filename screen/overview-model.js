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
