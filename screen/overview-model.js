// The Overview page's view model: the headline, the tiles, the charts' geometry and the drawers' figures.
// Pure: no DOM, no I/O. Every number comes from the document; money is integer cents.
import { fmtMillions, fmtSignedMillions, fmtDate, cellDrawer, listedDealsTable } from "./model.js";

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
function standing(value, plan) {
  if (!isNumber(value) || !isNumber(plan) || plan < 0) return null;
  const pct = plan === 0 ? null : Math.round(Math.abs(value / plan - 1) * 100);
  return { pct, diff: value - plan, dir: pct === 0 || value === plan ? "on" : value > plan ? "ahead" : "behind" };
}

const standWords = (s) => (s.dir === "on" ? "on plan" : s.pct === null ? `${fmtMillions(Math.abs(s.diff))} ${s.dir}` : `${s.pct}% ${s.dir}`);
const countFmt = (n) => `${n > 0 ? "+" : MINUS}${Math.abs(n)}`;
/** A tile's delta: signed percent, signed dollars against a zero plan; `unit` formats those (dollars unless counts). */
const delta = (s, suffix, unit = fmtSignedMillions) =>
  !s ? "" : s.dir === "on" ? "on plan" : `${s.pct === null ? unit(s.diff) : `${s.dir === "ahead" ? "+" : MINUS}${s.pct}%`} ${suffix}`;
const planBox = (v, fmt = fmtMillions) => (isNumber(v) ? fmt(v) : "No plan");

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
  if (!all) return { text: `${lead}. No annual plan.`, explanation: "" };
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
        : `${BOOKED[booked.dir]}, but ${REST[later.dir]}: ${figures}`;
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
      delta: delta(vsToDate, "vs plan to date"),
      tone: vsToDate ? TONE[vsToDate.dir] : "neutral",
      note: isNumber(b.plan_to_date) ? `Plan to date ${fmtMillions(b.plan_to_date)}` : "No plan to date",
      tip: `Closed-won new-business bookings for the fiscal year's closed months, through ${fmtDate(asOf, true)}. Plan to date covers the same months. Click for the deals.`,
    },
    {
      id: "forecast",
      label: "Forecast, full year",
      value: fmtMillions(b.forecast),
      delta: delta(vsPlan, "vs plan"),
      tone: vsPlan ? TONE[vsPlan.dir] : "neutral",
      note: isNumber(b.plan) ? `Plan ${fmtMillions(b.plan)}` : "No annual plan",
      tip: "Bookings to date plus expected bookings for the months still ahead, from deals open today, deals not yet created and lost deals reopening. Click for the open deals.",
    },
    {
      id: "won",
      label: "Won deals to date",
      value: String(won.actual),
      delta: delta(vsWon, "vs plan to date", countFmt),
      tone: vsWon ? TONE[vsWon.dir] : "neutral",
      note: isNumber(won.plan_to_date) ? `Plan to date ${Math.round(won.plan_to_date)}` : "No plan to date",
      tip: "Deals closed won this fiscal year through the as-of date, by effective close date. Plan to date is the planned deal count for the months closed. Click for the deals.",
    },
  ];
  const next = quarters(doc)[quarterRoles(doc).next];
  if (!next) return out;
  const q = quarterPlan(doc, next.quarter);
  const left = q.left === null ? "No plan for those months" : q.left <= 0 ? "Plan met for those months" : `Plan left for those months ${fmtMillions(q.left)}`;
  out.push({
    id: "pipeline",
    label: `Open, CRM close date ${fmtDate(next.quarter.start)} to ${fmtDate(next.quarter.end)}`,
    value: fmtMillions(next.bridge.closing.face_cents),
    delta: `${next.bridge.closing.count} deals`,
    tone: "neutral",
    note: left ? `Unweighted face value. ${left}` : "Unweighted face value",
    tip: `Full, unweighted value of every open deal with a CRM close date in ${next.quarter.label}, as of ${fmtDate(next.bridge.window.closing_date, true)}. Plan left is the quarter's plan less its bookings so far.`,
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

/** "plan $1.38M", or "no plan" where the document states none. */
const planPart = (v) => (isNumber(v) ? `plan ${fmtMillions(v)}` : "no plan");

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
      `Cumulative: ${what} ${fmtMillions(value)}, ${planPart(m.cumPlan)}${isNumber(m.cumPlan) ? `, ${against(value, m.cumPlan)}` : ""}`,
      "Plan is cumulative through this month. Click for the month's figures.",
    ].join("\n");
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

/** The booked-to-plan walk of the full-year forecast, and the gap to plan, from the forecast's own composition. */
export function forecastWalk(doc) {
  const c = doc.forecast_composition.Total;
  const defs = c.definitions ?? {};
  const b = bookings(doc);
  const open = doc.history?.open_balance?.as_of ?? { count: doc.deals.open.length, face_cents: sum(doc.deals.open.map((d) => d.amount_cents ?? 0)) };
  const steps = [
    { id: "booked", label: "Booked", cents: c.closed_to_date_cents, total: true, color: "#123d2b", sub: `Closed won by ${fmtDate(doc.funnel.window.as_of)}`, tip: `${lead(defs.closed_to_date_cents ?? "Bookings of the fiscal year's months closed by the as-of date.")} Click for the deals.` },
    { id: "open", label: "Deals open today", cents: c.from_open_deals_cents, color: "#4fa5c6", sub: `Expected from ${open.count} open deals, ${fmtMillions(open.face_cents)} face value`, tip: `${lead(defs.from_open_deals_cents ?? "Expected bookings this fiscal year from the deals open at the as-of date.")} Click for the open deals.` },
    { id: "new", label: "Deals not yet created", cents: c.from_future_pipeline_not_yet_created_cents, color: "#f48d2f", sub: "Depends on future pipeline", tip: "Expected bookings this fiscal year from deals not yet created at the as-of date. Click for the figures." },
    { id: "reopen", label: "Lost deals reopening", cents: c.from_lost_deals_reopening_cents, color: "#c16bc6", sub: "Lost deals expected to reopen and win", tip: "Expected bookings this fiscal year from deals lost before the as-of date that reopen and win. Deals open today are counted separately. Click for the figures." },
  ];
  const itemized = sum(steps.map((s) => s.cents));
  const rest = b.forecast - itemized;
  if (rest !== 0) steps.push({ id: "unitemized", label: "Unexplained difference", cents: rest, color: GRAY, sub: "In the forecast, not in the breakdown", tip: "The forecast less the listed parts. This is the amount the breakdown does not explain." });
  const cols = [];
  let run = 0;
  for (const s of steps) {
    cols.push({ ...s, from: s.total ? 0 : run, to: run + s.cents, kind: s.total ? "total" : "step", text: s.total ? fmtMillions(s.cents) : fmtSignedMillions(s.cents), tone: "neutral" });
    run += s.cents;
  }
  const signed = isNumber(b.plan) ? b.plan - b.forecast : null;
  cols.push({ id: "forecast", label: "Forecast", cents: b.forecast, from: 0, to: b.forecast, total: true, kind: "total", color: "#123d2b", text: fmtMillions(b.forecast), sub: "Full year", tone: "neutral", tip: rest === 0 ? "Booked to date plus the expected bookings from the three parts before it." : `The full-year forecast. The parts before it leave ${fmtMillions(Math.abs(rest))} unexplained.` });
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
    cols.push({ id: "plan", label: "Plan", cents: b.plan, from: 0, to: b.plan, total: true, kind: "total", color: GRAY, text: fmtMillions(b.plan), sub: "Full year", tone: "neutral", tip: `Plan: ${plain(b.plan_note ?? "the year's bookings plan.").replace(/^./, (ch) => ch.toLowerCase())} Click for the figures.` });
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
    const without = [
      w.admissions_without_amount ? `${w.admissions_without_amount} created` : "",
      w.won_without_amount ? `${w.won_without_amount} won` : "",
      w.lost_without_amount ? `${w.lost_without_amount} lost` : "",
    ].filter(Boolean);
    const lines = [
      `${fmtDate(w.start)} to ${fmtDate(w.end, true)}${w.days < 7 ? ` (${w.days} days)` : ""}`,
      `Created ${plural(w.admissions, "deal", "deals")}, ${fmtMillions(w.admissions_cents)}`,
      `Won ${w.won} (${fmtMillions(w.won_cents)}), lost ${w.lost} (${fmtMillions(w.lost_cents)})`,
      ...(without.length ? [`No amount for ${without.join(", ")}: counted as deals, left out of dollars`] : []),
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
      ...(p.without_amount ? [`${p.without_amount} with no amount, counted as deals and left out of the face value`] : []),
      ...(p.without_lane ? [`${p.without_lane} outside the segments and sources the forecast covers (${fmtMillions(p.without_lane_face_cents)}), counted here and left out of the forecast's open deals`] : []),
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

const CAUSE_COLOR = { won: "#42c17e", lost: "#e23b37", new: "#4fa5c6", reopened: "#4fa5c6" };
const MOVES_COLOR = "#f48d2f"; // close-date moves, amount causes and anything else the document lists
const LEFT_BY_CLOSING = "Opening deals that closed between the walk's two dates, valued at their amount on record at the opening date rather than booked dollars.";

/** One cause's rule for its tip: the valuation for won and lost, its place in the precedence for the rest. */
function causeRule(doc, c) {
  if (c.cause === "won" || c.cause === "lost") return LEFT_BY_CLOSING;
  const order = doc.history.bridge_precedence ?? [];
  const at = order.indexOf(c.cause);
  const place = at < 0 ? "" : ` This is cause ${at + 1} of ${order.length} in the order of precedence.`;
  return `Each deal's whole change in open face value is assigned to one cause, based on its state at both ends.${place}`;
}

/** The deals of a close-date move whose amount also differed are counted beside it, outside the walk's arithmetic. */
const differs = (c) => (c.amount_differs?.deals ? `${plural(c.amount_differs.deals, "deal", "deals")} of this move also changed amount (${fmtMillions(c.amount_differs.cents)}). They are counted beside the walk, outside its arithmetic.` : "");

/** The quarter pipeline walks: opening balance, each cause the document lists in its order, closing balance. */
export function walks(doc) {
  const as = doc.funnel.window.as_of;
  const roles = quarterRoles(doc);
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
        tip: [`${c.label}: ${plural(c.deals, "deal", "deals")}, ${fmtSignedMillions(c.cents)}`, c.cause === "unexplained" ? "Change in the balance that no cause explains." : causeRule(doc, c), ...(extra ? [extra] : []), "Click for the figures."].join("\n"),
      });
      run += c.cents;
    }
    cols.push({ id: "closing", label: `At ${day(b.window.closing_date)}`, cents: b.closing.face_cents, from: 0, to: b.closing.face_cents, total: true, kind: "total", color: GRAY, text: fmtMillions(b.closing.face_cents), sub: plural(b.closing.count, "deal", "deals"), tip: `At ${day(b.window.closing_date)}: ${plural(b.closing.count, "deal", "deals")}, ${fmtMillions(b.closing.face_cents)}\nOpen face value with a CRM close date in the quarter. Click for the figures.` });
    const plan = quarterPlan(doc, q.quarter);
    const foot = [];
    if (q.quarter.end <= as && b.closing.count > 0) foot.push(`${plural(b.closing.count, "deal", "deals")} worth ${fmtMillions(b.closing.face_cents)} still carry a close date in a quarter that ended on ${day(q.quarter.end)}.`);
    if (q.quarter.start > as) foot.push(`${plan.plan === null ? "No plan for the quarter." : `Plan for the quarter is ${fmtMillions(plan.plan)}.`} The forecast expects ${fmtMillions(plan.forecast)} to book in it.`);
    const noAmount = (b.without_amount?.opening ?? 0) + (b.without_amount?.closing ?? 0);
    if (noAmount) foot.push(`${plural(Math.max(b.without_amount.opening, b.without_amount.closing), "deal", "deals")} have no amount and are left out of the dollar figures.`);
    const { columns, zero } = walkGeometry(cols);
    const role = i === roles.now ? "This quarter" : i === roles.next ? "Next quarter" : q.quarter.label;
    const title = `${role}: ${day(q.quarter.start)} to ${day(q.quarter.end)}`;
    return {
      id: `walk:${i}`,
      quarter: q.quarter,
      title,
      sub: `Open face value with a CRM close date in the quarter, from ${day(b.window.opening_date)} to ${day(b.window.closing_date)}`,
      zero,
      columns: columns.map((c) => ({ ...c, drawerId: `walk:${i}:${c.id}`, aria: `${c.fullLabel ?? c.label} ${c.text}, ${c.sub}` })),
      foot,
      ties: cols[0].cents + sum(cols.filter((c) => c.kind === "step").map((c) => c.signed)) === b.closing.face_cents,
    };
  });
}

// ---- the page's own words ---------------------------------------------------------------------------

/** The weekly chart's subtitle and the footnote on basis, in the document's own strings where it has them. */
export function notes(doc) {
  const h = doc.history ?? {};
  const bridge = h.bridge_basis ?? "";
  const wonLost = /Won and lost[^.:]*/.exec(bridge);
  const footnote = [
    doc.meta.synthetic ? "Synthetic company." : "",
    h.basis ? `History is ${h.basis}.` : "",
    bridge ? `A bridge is ${bridge.split(". ")[0]}.` : "",
    wonLost ? `${wonLost[0]}.` : "",
  ].filter(Boolean).join(" ");
  return {
    weekly: `Deals per week (${h.week_rule ?? "weeks end on Sunday"}). Created above the line, won and lost below.`,
    footnote,
  };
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

/** The first sentence of a document definition as tip text: the tip leads, the drawer keeps the rest. */
const lead = (text) => plain(String(text).split(/\.\s/)[0]);

const base = (d) => ({ subtitle: "", boxes: [], notes: [], table: null, lists: [], list: null, listed: null, ...d, notes: (d.notes ?? []).map(plain) });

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
  const line = [ties ? "The listed deals add up to the figure." : `${off.join(". ")}.`, none ? `${none} with no amount, counted as deals and left out of dollars.` : ""].filter(Boolean).join(" ");
  return { title: title ?? plural(rows.length, "deal", "deals"), table: listedDealsTable(rows, label), sort: BY_AMOUNT, line, listed: { cents: listed, ties } };
}

function closedWonDrawer(doc, title, lead) {
  const table = cellDrawer(doc, "Total", "closed").table;
  const c = doc.forecast_composition.Total;
  const listed = sum(table.rows.map((r) => r.cents ?? 0));
  const recon = doc.deals.reconciliation?.Total;
  return base({
    title,
    subtitle: `New-business bookings, fiscal year to ${fmtDate(doc.funnel.window.as_of, true)}`,
    boxes: [...lead, box("Listed deals", fmtMillions(listed))],
    notes: [c.definitions?.closed_to_date_cents, recon && recon.residual_cents === 0 ? `The listed deals add up to the booked figure to the cent (${plural(recon.closed_won_count, "deal", "deals")}).` : ""].filter(Boolean),
    table: { table, sort: BY_AMOUNT },
    listed: { cents: listed, ties: listed === c.closed_to_date_cents },
  });
}

function openDealsDrawer(doc, title, lead) {
  const table = cellDrawer(doc, "Total", "forecast").table;
  const c = doc.forecast_composition.Total;
  const tie = openDealsTie(doc);
  const face = sum(table.rows.map((r) => r.cents ?? 0));
  return base({
    title,
    subtitle: `Deals open at ${fmtDate(doc.funnel.window.as_of, true)}`,
    boxes: [...lead, box("Open deals", String(table.rows.length)), box("Face value", fmtMillions(face)), box("Expected bookings this fiscal year", fmtMillions(c.from_open_deals_cents))],
    notes: [
      c.definitions?.from_open_deals_cents,
      doc.deals.expected_by_deal?.basis,
      `The listed deals' expected bookings are ${fmtMillions(tie.listed)}. They differ from the column by ${Math.abs(tie.difference)} cents, ${tie.ties ? "within" : "outside"} the rounding tolerance of ${Math.round(tie.tolerance)} cents.`,
    ].filter(Boolean),
    table: { table, sort: BY_EXPECTED },
    listed: { cents: tie.listed, ties: tie.ties },
  });
}

function monthDrawer(doc, month) {
  const m = burnUp(doc).months.find((x) => x.month === month);
  if (!m) return null;
  const title = `${monthName(month)} ${month.slice(0, 4)}, ${m.closed ? "closed" : "forecast"}`;
  if (m.closed) {
    return base({ title, boxes: [box("Booked in the month", fmtMillions(m.actualCents)), box("Plan for the month", planBox(m.planCents)), box("Cumulative booked", fmtMillions(m.cumActual)), box("Cumulative plan", planBox(m.cumPlan))], notes: ["Bookings measured for this closed month. Plan is the plan's bookings for the month."] });
  }
  const f = doc.deal_forecast;
  const at = f ? f.months.indexOf(month) : -1;
  const fromOpen = at < 0 ? null : f.open_book.current_cents[at] + f.open_book.reopen_cents[at];
  return base({
    title,
    boxes: [
      box("Forecast for the month", fmtMillions(m.forecastCents)),
      box("Plan for the month", planBox(m.planCents)),
      box("Cumulative forecast", fmtMillions(m.cumForecast)),
      box("Cumulative plan", planBox(m.cumPlan)),
      ...(fromOpen === null ? [] : [box("From deals open today", fmtMillions(fromOpen)), box("From deals not yet open", fmtMillions(m.forecastCents - fromOpen))]),
    ],
    notes: [
      "Forecast bookings for a month still ahead.",
      ...(fromOpen === null ? [] : [f.open_book.basis, "Deals not yet open are deals not yet created plus lost deals reopening. By month, that part is the remainder of the forecast."]),
    ],
  });
}

function weekDrawer(doc, end) {
  const w = weekly(doc).weeks.find((x) => x.end === end);
  if (!w) return null;
  const raw = doc.history.weeks.find((x) => x.end === end);
  const lists = raw.deals
    ? [["admissions", "Created"], ["won", "Won"], ["lost", "Lost"]].map(([s, name]) => ({
        ...dealList(doc, { title: `${name}: ${dealsAnd(raw[s], raw[`${s}_cents`])}`, items: raw.deals[s], key: "cents", label: name === "Created" ? "Amount on the day created" : "Amount counted in the week", figure: raw[`${s}_cents`], count: raw[s], unpriced: raw[`${s}_without_amount`] }),
        inline: true,
      }))
    : [];
  return base({
    title: `Week of ${fmtDate(w.start)} to ${fmtDate(w.end, true)}`,
    subtitle: w.days < 7 ? `${w.days} days: the week is cut off at the edge of the history window` : "",
    boxes: [
      box("Created", dealsAnd(w.created, w.createdCents)),
      box("Won", dealsAnd(w.won, w.wonCents)),
      box("Lost", dealsAnd(w.lost, w.lostCents)),
      box("Without an amount", `${raw.admissions_without_amount} created, ${raw.won_without_amount} won, ${raw.lost_without_amount} lost`),
      ...(w.openCount === null ? [] : [box("Open at week end", dealsAnd(w.openCount, w.openCents))]),
    ],
    notes: [doc.history.activity_basis, doc.history.series?.admissions, ...(lists.length ? [] : [NO_DEAL_LIST])].filter(Boolean),
    lists,
  });
}

function openPointDrawer(doc, date) {
  const p = doc.history.open_balance.weeks.find((x) => x.date === date);
  if (!p) return null;
  const e = doc.history.open_balance.evidence_weeks?.find((x) => x.date === date);
  return base({
    title: `Open pipeline at ${fmtDate(date, true)}`,
    boxes: [
      box("Open deals", String(p.count)),
      box("Face value", fmtMillions(p.face_cents)),
      ...(p.without_amount ? [box("Without an amount", String(p.without_amount))] : []),
      ...(p.without_lane ? [box("Outside forecast coverage", `${p.without_lane}, ${fmtMillions(p.without_lane_face_cents)}`)] : []),
      ...(e ? [box("Independent count", `${plural(e.count, "deal", "deals")}, ${fmtMillions(e.face_cents)}`)] : []),
    ],
    notes: [doc.history.open_balance.basis, doc.history.open_balance.evidence_basis, "Only the count and face value are kept for each week end. The deals open on that date are not listed."].filter(Boolean),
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
      boxes: [box("Open deals", String(side.count)), box("Face value", fmtMillions(side.face_cents)), ...(pop?.without_amount ? [box("Without an amount", String(pop.without_amount))] : []), ...(pop?.without_lane ? [box("Outside forecast coverage", String(pop.without_lane))] : [])],
      notes: [doc.history.bridge_basis, list ? list.line : NO_DEAL_LIST],
      lists: list ? [list] : [],
    });
  }
  const c = b.causes.find((x) => x.cause === cause) ?? (cause === "unexplained" && b.unexplained?.cents ? { cause, label: "Unexplained", ...b.unexplained } : null);
  if (!c) return null;
  const list = c.items && dealList(doc, { items: c.items, key: "cents", label: "Change in open face value", figure: c.cents, count: c.deals, fmt: fmtSignedMillions });
  return base({
    title: c.label,
    subtitle: `${q.quarter.label}: ${fmtDate(q.quarter.start)} to ${fmtDate(q.quarter.end, true)}`,
    boxes: [box("Deals", String(c.deals)), box("Change in open face value", fmtSignedMillions(c.cents)), ...(c.amount_differs ? [box("Also changed amount", dealsAnd(c.amount_differs.deals, c.amount_differs.cents))] : [])],
    notes: [doc.history.bridge_basis, list ? list.line : NO_DEAL_LIST],
    lists: list ? [list] : [],
    list: { title: "Order of precedence", items: (doc.history.bridge_precedence ?? []).map((code) => ({ cause: code, label: SHORT_CAUSE[code] ?? code.replace(/_/g, " ") })), current: cause },
  });
}

function figuresDrawer(doc, id) {
  const w = forecastWalk(doc);
  const col = w.columns.find((c) => c.id === id);
  if (!col) return null;
  const c = doc.forecast_composition.Total;
  const b = bookings(doc);
  const defs = c.definitions ?? {};
  const gapFigures = [box("Plan", planBox(b.plan)), box("Forecast", fmtMillions(b.forecast)), box(col.label, col.text)];
  const expected = [box("Expected bookings", fmtMillions(col.cents))];
  const figures = {
    new: { boxes: expected, notes: [defs.from_future_pipeline_not_yet_created_cents, "No records to list: these deals have not been created."] },
    reopen: { boxes: expected, notes: [defs.from_lost_deals_reopening_cents, "The forecast books this from lost deals as a group, so no deal rows are listed."] },
    unitemized: { boxes: [box("Not itemized", col.text)], notes: [col.tip] },
    forecast: { boxes: w.columns.filter((x) => x.kind !== "gap" && x.id !== "plan" && x.id !== "forecast").map((x) => box(x.label, x.text)).concat(box("Forecast", fmtMillions(b.forecast))), notes: [w.reconciled ? "The forecast is booked to date plus the expected bookings from the parts before it. Each part is defined in its own column." : w.note] },
    gap: { boxes: gapFigures, notes: [b.plan_note ? `Plan basis: ${b.plan_note}.` : "", `The gap is the plan less the forecast, ${planBox(b.plan)} less ${fmtMillions(b.forecast)}.`] },
    plan: { boxes: [box("Plan", planBox(b.plan)), box("Plan to date", planBox(b.plan_to_date)), box("Plan basis", b.plan_basis ?? "not stated")], notes: [b.plan_note, "The plan is the sum of the monthly plans. Plan to date covers the months closed by the as-of date."].filter(Boolean) },
  }[id];
  return figures ? base({ title: col.label, subtitle: "Full-year new-business bookings", boxes: figures.boxes, notes: figures.notes.filter(Boolean) }) : null;
}

function pipelineTileDrawer(doc) {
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
    notes: ["Unweighted: the full amount of every open deal, whatever its chance of winning. Plan left is the quarter's plan less its bookings so far.", doc.history.bridge_basis, list ? list.line : NO_DEAL_LIST, reason].filter(Boolean),
    lists: list ? [list] : [],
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
      if (key === "booked") return drawerFor(doc, "wf:booked");
      if (key === "won") return closedWonDrawer(doc, "Won deals to date", [box("Won deals", tile("won").value), box("Plan to date", planBox(totalRow(doc).cells.won_deals.plan_to_date, (v) => String(Math.round(v))))]);
      if (key === "forecast") return openDealsDrawer(doc, "Forecast: the deals open today", [box("Forecast", tile("forecast").value), box("Plan", planBox(bookings(doc).plan))]);
      return key === "pipeline" ? pipelineTileDrawer(doc) : null;
    case "wf":
      if (key === "booked") return closedWonDrawer(doc, "Booked: closed-won deals", [box("Booked", tile("booked").value), box("Plan to date", planBox(bookings(doc).plan_to_date))]);
      return key === "open" ? openDealsDrawer(doc, "Deals open today", []) : figuresDrawer(doc, key);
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
