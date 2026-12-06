// The Overview page's view model: the headline, the tiles, the charts' geometry and the drawers' figures.
// Pure: no DOM, no I/O. Every number comes from the document; money is integer cents.
import { fmtMillions, fmtSignedMillions, fmtDate } from "./model.js";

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

/** The booked-to-plan walk of the full-year forecast, and the gap to plan, from the forecast's own composition. */
export function forecastWalk(doc) {
  const c = doc.forecast_composition.Total;
  const defs = c.definitions ?? {};
  const b = bookings(doc);
  const open = doc.history?.open_balance?.as_of ?? { count: doc.deals.open.length, face_cents: sum(doc.deals.open.map((d) => d.amount_cents ?? 0)) };
  const steps = [
    { id: "booked", label: "Booked", cents: c.closed_to_date_cents, total: true, color: "#123d2b", sub: `Closed won by ${fmtDate(doc.funnel.window.as_of)}`, tip: `${defs.closed_to_date_cents ?? "Bookings of the fiscal year's months closed by the as-of date."} Click for the deals.` },
    { id: "open", label: "Deals open today", cents: c.from_open_deals_cents, color: "#4fa5c6", sub: `Expected from ${open.count} open deals, ${fmtMillions(open.face_cents)} face value`, tip: `${defs.from_open_deals_cents ?? "Expected bookings this fiscal year from the deals open at the as-of date."} Click for the open deals.` },
    { id: "new", label: "Deals not yet created", cents: c.from_future_pipeline_not_yet_created_cents, color: "#f48d2f", sub: "Depends on pipeline that does not exist yet", tip: defs.from_future_pipeline_not_yet_created_cents ?? "Expected bookings from deals not yet created at the as-of date." },
    { id: "reopen", label: "Reopening", cents: c.from_lost_deals_reopening_cents, color: "#c16bc6", sub: "Lost deals expected to reopen and win", tip: defs.from_lost_deals_reopening_cents ?? "Expected bookings from deals lost before the as-of date that reopen and win." },
  ];
  const itemized = sum(steps.map((s) => s.cents));
  const rest = b.forecast - itemized;
  if (rest !== 0) steps.push({ id: "unitemized", label: "Not itemized", cents: rest, color: GRAY, sub: "In the forecast, not in the composition", tip: "The forecast figure less the composition's parts. The document's composition and forecast differ by this much." });
  const cols = [];
  let run = 0;
  for (const s of steps) {
    cols.push({ ...s, from: s.total ? 0 : run, to: run + s.cents, kind: s.total ? "total" : "step", text: s.total ? fmtMillions(s.cents) : fmtSignedMillions(s.cents), tone: "neutral" });
    run += s.cents;
  }
  const signed = isNumber(b.plan) ? b.plan - b.forecast : null;
  cols.push({ id: "forecast", label: "Forecast", cents: b.forecast, from: 0, to: b.forecast, total: true, kind: "total", color: "#123d2b", text: fmtMillions(b.forecast), sub: "Full year", tone: "neutral", tip: "Booked to date plus the expected bookings of the three parts before it." });
  if (signed !== null) {
    const short = signed > 0;
    cols.push({
      id: "gap",
      label: signed === 0 ? "On plan" : short ? "Short of plan" : "Ahead of plan",
      cents: Math.abs(signed),
      signed,
      from: b.forecast,
      to: b.plan,
      kind: "gap",
      color: short ? "#fdecea" : "#e9f7ef",
      outline: short ? "#e23b37" : "#42c17e",
      tone: short ? "behind" : signed === 0 ? "neutral" : "ahead",
      text: fmtMillions(Math.abs(signed)),
      sub: short ? "Plan less forecast" : "Forecast less plan",
      tip: `${short ? "The plan exceeds the forecast" : signed === 0 ? "The forecast equals the plan" : "The forecast exceeds the plan"} by ${fmtMillions(Math.abs(signed))}. Plan ${fmtMillions(b.plan)}, forecast ${fmtMillions(b.forecast)}. Click for the figures.`,
    });
    cols.push({ id: "plan", label: "Plan", cents: b.plan, from: 0, to: b.plan, total: true, kind: "total", color: GRAY, text: fmtMillions(b.plan), sub: "Full year", tone: "neutral", tip: `${b.plan_note ?? "The year's bookings plan."} Click for the figures.` });
  }
  const { columns, zero } = walkGeometry(cols);
  return { zero, columns: columns.map((col) => ({ ...col, aria: `${col.label} ${col.text}, ${col.sub}` })) };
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
    const without = [
      w.admissions_without_amount ? `${w.admissions_without_amount} created` : "",
      w.won_without_amount ? `${w.won_without_amount} won` : "",
      w.lost_without_amount ? `${w.lost_without_amount} lost` : "",
    ].filter(Boolean);
    const lines = [
      `${fmtDate(w.start)} to ${fmtDate(w.end, true)}${w.days < 7 ? ` (${w.days} days)` : ""}`,
      `Created ${plural(w.admissions, "deal", "deals")}, ${fmtMillions(w.admissions_cents)}`,
      `Won ${w.won}, ${fmtMillions(w.won_cents)}; lost ${w.lost}, ${fmtMillions(w.lost_cents)}`,
      ...(without.length ? [`${without.join(", ")} without an amount, counted but not in the dollars`] : []),
      ...(open ? [`Open at week end ${plural(open.count, "deal", "deals")}, ${fmtMillions(open.face_cents)}`] : []),
      "Won and lost follow each deal's latest recorded outcome. Click for the week.",
    ];
    return {
      id: `week:${w.end}`,
      start: w.start,
      end: w.end,
      days: w.days,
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
      tip: lines.join("\n"),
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
      ...(p.without_amount ? [`${p.without_amount} without an amount, counted but not in the face value`] : []),
      ...(p.without_lane ? [`${p.without_lane} without a known lane, ${fmtMillions(p.without_lane_face_cents)}, counted here and left out of the forecast's open book`] : []),
      "Every commercially open new-business deal at the end of the day. Click for the figures.",
    ].join("\n"),
    label: `${fmtDate(p.date)}: ${plural(p.count, "deal", "deals")}, ${fmtMillions(p.face_cents)} open face value`,
  }));
  const at = (i, lead = "") => ({ text: `${lead}${fmtMillions(points[i].cents)}, ${fmtDate(points[i].date)}`, x: points[i].x });
  const last = points.length - 1;
  const labels = [at(0, peak === 0 ? "Peak " : ""), ...(peak > 0 && peak < last ? [at(peak, "Peak ")] : []), at(last, peak === last ? "Peak " : "")];
  const months = [...new Set(h.weeks.flatMap((w) => [w.start.slice(0, 7), w.end.slice(0, 7)]))].map((month) => {
    const at = h.weeks.findIndex((w) => w.start.slice(0, 7) === month || (w.start <= `${month}-01` && w.end >= `${month}-01`));
    return { text: monthShort(month), x: (at / h.weeks.length) * 100 };
  });
  const aria = `Open pipeline face value by week, from ${labels[0].text} to ${labels.at(-1).text}`;
  return { half: HALF, scale, weeks, months, line: { points, labels, aria }, aria: `Deals created, won and lost per week, ${weeks.length} weeks` };
}

// ---- quarter walks -----------------------------------------------------------------------------------

const CAUSE_COLOR = { won: "#42c17e", lost: "#e23b37", new: "#4fa5c6", reopened: "#4fa5c6" };
const MOVES_COLOR = "#f48d2f"; // close-date moves, amount causes and anything else the document lists
const LEFT_BY_CLOSING = "Opening pipeline that left by closing, valued at the amount on record at the opening date, not booked dollars.";

/** One cause's rule for its tip: the valuation for won and lost, its place in the precedence for the rest. */
function causeRule(doc, c) {
  if (c.cause === "won" || c.cause === "lost") return LEFT_BY_CLOSING;
  const order = doc.history.bridge_precedence ?? [];
  const at = order.indexOf(c.cause);
  const place = at < 0 ? "" : ` This cause is ${at + 1} of ${order.length} in the order of precedence.`;
  return `Each deal's whole change in open face value goes to one cause, taken from its state at the two ends.${place}`;
}

/** The deals of a close-date move whose amount also differed are counted beside it, outside the walk's arithmetic. */
const differs = (c) => (c.amount_differs?.deals ? `${plural(c.amount_differs.deals, "deal", "deals")} of this move also changed amount (${fmtMillions(c.amount_differs.cents)}); counted beside the walk, not in it.` : "");

/** The quarter pipeline walks: opening balance, each cause the document lists in its order, closing balance. */
export function walks(doc) {
  const as = doc.funnel.window.as_of;
  return quarters(doc).map((q, i) => {
    const b = q.bridge;
    const day = (iso) => fmtDate(iso);
    const causes = [...b.causes];
    if (b.unexplained?.cents) causes.push({ cause: "unexplained", label: "Unexplained", deals: b.unexplained.deals, cents: b.unexplained.cents });
    const cols = [{ id: "opening", label: "Opening", cents: b.opening.face_cents, from: 0, to: b.opening.face_cents, total: true, kind: "total", color: GRAY, text: fmtMillions(b.opening.face_cents), sub: plural(b.opening.count, "deal", "deals"), tip: `Opening: ${plural(b.opening.count, "deal", "deals")}, ${fmtMillions(b.opening.face_cents)} at ${day(b.window.opening_date)}\nOpen face value with a CRM close date in the quarter. Click for the figures.` }];
    let run = b.opening.face_cents;
    for (const c of causes) {
      const extra = differs(c);
      cols.push({
        id: c.cause,
        label: c.label,
        cents: c.cents,
        signed: c.cents,
        from: run,
        to: run + c.cents,
        kind: "step",
        color: c.cause === "unexplained" ? "#fdecea" : (CAUSE_COLOR[c.cause] ?? MOVES_COLOR),
        outline: c.cause === "unexplained" ? "#e23b37" : null,
        text: fmtSignedMillions(c.cents),
        sub: plural(c.deals, "deal", "deals"),
        tip: [`${c.label}: ${plural(c.deals, "deal", "deals")}, ${fmtSignedMillions(c.cents)}`, c.cause === "unexplained" ? "Change in the balance no cause accounts for." : causeRule(doc, c), ...(extra ? [extra] : []), "Click for the figures."].join("\n"),
      });
      run += c.cents;
    }
    cols.push({ id: "closing", label: `At ${day(b.window.closing_date)}`, cents: b.closing.face_cents, from: 0, to: b.closing.face_cents, total: true, kind: "total", color: GRAY, text: fmtMillions(b.closing.face_cents), sub: plural(b.closing.count, "deal", "deals"), tip: `At ${day(b.window.closing_date)}: ${plural(b.closing.count, "deal", "deals")}, ${fmtMillions(b.closing.face_cents)}\nOpen face value with a CRM close date in the quarter. Click for the figures.` });
    const plan = quarterPlan(doc, q.quarter);
    const foot = [];
    if (q.quarter.end <= as && b.closing.count > 0) foot.push(`${plural(b.closing.count, "deal", "deals")} worth ${fmtMillions(b.closing.face_cents)} still carry a close date in a quarter that ended on ${day(q.quarter.end)}.`);
    if (q.quarter.start > as && isNumber(plan.plan)) foot.push(`Plan for the quarter is ${fmtMillions(plan.plan)}. The forecast expects ${fmtMillions(plan.forecast)} to book in it.`);
    const noAmount = (b.without_amount?.opening ?? 0) + (b.without_amount?.closing ?? 0);
    if (noAmount) foot.push(`${plural(Math.max(b.without_amount.opening, b.without_amount.closing), "deal", "deals")} without an amount sit outside the money.`);
    const { columns, zero } = walkGeometry(cols);
    const title = quarters(doc).length === 2 ? `${i ? "Next" : "This"} quarter: ${day(q.quarter.start)} to ${day(q.quarter.end)}` : `${q.quarter.label}: ${day(q.quarter.start)} to ${day(q.quarter.end)}`;
    return {
      id: `walk:${i}`,
      quarter: q.quarter,
      title,
      sub: `Open face value with a CRM close date in the quarter, from ${day(b.window.opening_date)} to ${day(b.window.closing_date)}`,
      zero,
      columns: columns.map((c) => ({ ...c, drawerId: `walk:${i}:${c.id}`, aria: `${c.label} ${c.text}, ${c.sub}` })),
      foot,
      ties: cols[0].cents + sum(cols.filter((c) => c.kind === "step").map((c) => c.signed)) === b.closing.face_cents,
    };
  });
}
