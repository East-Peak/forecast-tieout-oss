// The Month, Open-pipeline-week and Forecast drawers' view models. Pure: no DOM, no I/O. Every figure comes from the
// document; money is integer cents, and each mark carries the cents it is drawn from so a test can tie it to the document.
import { fmtMillions, fmtSignedMillions, fmtDollars, fmtThousands, fmtDate, sourceName } from "./model.js";
import { fiscalMonths } from "./period-model.js";

const MONTH_NAMES = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const isNumber = (v) => typeof v === "number";
const sum = (xs) => xs.reduce((a, b) => a + b, 0);
const monthName = (month) => MONTH_NAMES[Number(month.slice(5)) - 1];
const toneOf = (cents) => (cents < 0 ? "behind" : cents > 0 ? "ahead" : "on");
const dollars = (cents) => (isNumber(cents) ? fmtDollars(cents) : "–");
/** A bar's length as a share of the largest value on its scale (none where the scale is empty). */
const share = (cents, top) => (top > 0 ? Math.min(100, (Math.abs(cents) / top) * 100) : 0);

const monthValue = (r) => (r.closed ? r.actual_closed_cents : r.forecast_cents);
const segmentNames = (doc) => Object.keys(doc.monthly).filter((k) => k !== "Total");

// ---- the month drawer --------------------------------------------------------------------------------

/** How far a month is from its plan, in words: "12% under plan", "On plan", "No plan". */
function againstPlan(value, plan) {
  if (!isNumber(plan)) return "No plan";
  if (value === plan) return "On plan";
  const pct = plan === 0 ? null : Math.round((Math.abs(value - plan) / plan) * 100);
  return `${pct === null ? fmtMillions(Math.abs(value - plan)) : pct === 0 ? "<1%" : `${pct}%`} ${value < plan ? "under" : "over"} plan`;
}

/** The segment's own bookings cell for a month in the Funnel, or null where the Funnel has no such row, stage or month. */
function funnelLink(doc, segment, month) {
  const f = doc.funnel;
  const known = f?.rows.some((r) => r.id === segment && r.level === "segment" && r.hierarchy === "segment") && f.stages.some((s) => s.id === "bookings") && fiscalMonths(f.window).includes(month);
  return known ? { row: segment, stage: "bookings", period: month.replace("-", "") } : null;
}

/** The open deals expected to book most in one forecast month, by expected dollars in that month. */
function topOpenDeals(doc, month, at) {
  const open = new Map(doc.deals.open.map((d) => [d.id, d]));
  const name = monthName(month).slice(0, 3);
  const rows = [...doc.deal_forecast.deals]
    .filter((t) => open.has(t.id))
    .sort((a, b) => b.expected_cents[at] - a.expected_cents[at])
    .slice(0, 5)
    .map((t) => {
      const d = open.get(t.id);
      return { id: t.id, segment: d.segment, source: sourceName(d.source_lane), stage: d.stage, amount: dollars(d.amount_cents), win: t.win_probability[at], cents: t.expected_cents[at], expected: fmtDollars(t.expected_cents[at]) };
    });
  return {
    kind: "open",
    title: `Top expected deals, ${monthName(month)}`,
    right: `${doc.deal_forecast.deals.length} open deals`,
    columns: [{ key: "id", label: "Opportunity" }, { key: "segment", label: "Segment" }, { key: "source", label: "Source" }, { key: "stage", label: "Stage" }, { key: "amount", label: "Amount", align: "r" }, { key: "win", label: `Win chance in ${name}` }, { key: "expected", label: `Expected in ${name}`, align: "r" }],
    rows,
  };
}

/** The deals won in one closed month, the largest first. */
function wonDeals(doc, month) {
  const won = doc.deals.closed_won.filter((d) => d.closed.startsWith(month));
  const rows = won
    .map((d) => ({ id: d.id, segment: d.segment, source: sourceName(d.source_lane), closed: fmtDate(d.closed, true), cents: d.amount_cents, bookings: dollars(d.amount_cents) }))
    .sort((a, b) => (b.cents ?? 0) - (a.cents ?? 0));
  return {
    kind: "won",
    title: `Deals won in ${monthName(month)}`,
    right: `${rows.length} deals, ${fmtMillions(sum(rows.map((r) => r.cents ?? 0)))}`,
    columns: [{ key: "id", label: "Opportunity" }, { key: "segment", label: "Segment" }, { key: "source", label: "Source" }, { key: "closed", label: "Close date" }, { key: "bookings", label: "Bookings", align: "r" }],
    rows,
  };
}

/** What the month drawer shows for one month (`yyyy-mm`): three figures, the twelve months against plan, the segments, the deals. */
export function monthView(doc, month) {
  const total = doc.monthly.Total;
  const row = total.find((r) => r.month === month);
  if (!row) return null;
  const value = monthValue(row);
  const plan = row.target_cents;
  const diff = isNumber(plan) ? value - plan : null;
  const f = doc.deal_forecast;
  const at = !row.closed && f ? f.months.indexOf(month) : -1;
  const won = row.closed ? doc.deals.closed_won.filter((d) => d.closed.startsWith(month)) : [];
  const open = at < 0 ? null : f.open_book.current_cents[at] + f.open_book.reopen_cents[at];
  const third = row.closed
    ? [{ label: "Deals won", text: String(won.length), note: "", tone: "", cents: null }]
    : open === null
      ? []
      : [{ label: "From open deals", text: fmtMillions(open), note: `${value ? Math.round((open / value) * 100) : 0}% of the month`, tone: "", cents: open }];
  const figures = [
    { label: row.closed ? "Booked in the month" : "Forecast for the month", text: fmtMillions(value), note: isNumber(plan) ? `Plan ${fmtMillions(plan)}` : "No plan", tone: "", cents: value },
    { label: "Against plan", text: diff === null ? "No plan" : fmtSignedMillions(diff), note: diff === null ? "" : againstPlan(value, plan), tone: diff === null ? "" : toneOf(diff), cents: diff },
    ...third,
  ];
  const diffs = total.map((r) => (isNumber(r.target_cents) ? monthValue(r) - r.target_cents : null));
  const top = Math.max(0, ...diffs.map((c) => (c === null ? 0 : Math.abs(c))));
  const chart = total.map((r, i) => {
    const c = diffs[i];
    const text = c === null ? "–" : fmtSignedMillions(c).replace("$", "").replace("M", "");
    const what = r.closed ? "booked" : "forecast";
    return {
      id: `month:${r.month}`,
      month: r.month,
      label: monthName(r.month).slice(0, 3),
      cents: c,
      pct: c === null ? 0 : share(c, top),
      text,
      closed: r.closed,
      selected: r.month === month,
      tone: c === null ? "on" : toneOf(c),
      tip: c === null ? `${monthName(r.month)}: no plan` : `${monthName(r.month)}: ${fmtSignedMillions(c)} against plan, ${what}`,
      aria: c === null ? `${monthName(r.month)}, ${what}, no plan` : `${monthName(r.month)}, ${what}: ${fmtSignedMillions(c)} against plan`,
    };
  });
  const segs = segmentNames(doc).map((name) => {
    const m = doc.monthly[name].find((x) => x.month === month);
    const v = monthValue(m);
    const d = isNumber(m.target_cents) ? v - m.target_cents : null;
    return { name, cents: v, planCents: m.target_cents, diffCents: d, text: fmtMillions(v), diffText: d === null ? "No plan" : `${fmtSignedMillions(d)} vs plan`, tone: d === null ? "on" : toneOf(d), link: funnelLink(doc, name, month) };
  });
  const scale = Math.max(0, ...segs.flatMap((s) => [s.cents, s.planCents ?? 0]));
  return {
    month,
    name: monthName(month),
    closed: row.closed,
    figures,
    chart,
    segments: segs.map((s) => ({ ...s, pct: share(s.cents, scale), planPct: isNumber(s.planCents) ? share(s.planCents, scale) : null })),
    deals: row.closed ? wonDeals(doc, month) : at < 0 ? null : topOpenDeals(doc, month, at),
  };
}

// ---- the open-pipeline week drawer -------------------------------------------------------------------

const MINUS = "−";
const countChange = (d) => (d === 0 ? "No change on the week before" : `${d > 0 ? "+" : MINUS}${Math.abs(d)} on the week before`);
/** The average of the open deals that have an amount, in cents; null where none has. */
const average = (w) => (w.count - w.without_amount > 0 ? Math.round(w.face_cents / (w.count - w.without_amount)) : null);
const averageText = (w) => (average(w) === null ? "–" : fmtThousands(average(w)));

/** One small line chart over every week end: each point's place as a share of the width and of the height. Higher is higher. */
function lineChart(weeks, key, label, selected) {
  const values = weeks.map((w) => w[key]);
  const hi = Math.max(...values);
  const lo = Math.min(...values);
  return {
    label,
    points: weeks.map((w, i) => ({
      id: `open:${w.date}`,
      date: w.date,
      value: w[key],
      selected: w.date === selected,
      x: weeks.length > 1 ? (i / (weeks.length - 1)) * 100 : 50,
      y: hi === lo ? 50 : 100 - ((w[key] - lo) / (hi - lo)) * 90 - 5,
      tip: key === "count" ? `${fmtDate(w.date, true)} · ${w.count} open deals` : `${fmtDate(w.date, true)} · ${fmtMillions(w.face_cents)} open face value`,
      aria: key === "count" ? `${fmtDate(w.date)}: ${w.count} open deals` : `${fmtDate(w.date)}: ${fmtMillions(w.face_cents)} open face value`,
    })),
  };
}

/** What the open-pipeline drawer shows for one week end: three figures, two charts over all weeks, what moved that week, the deals created. */
export function openWeekView(doc, date) {
  const weeks = doc.history.open_balance.weeks;
  const at = weeks.findIndex((w) => w.date === date);
  if (at < 0) return null;
  const w = weeks[at];
  const prev = weeks[at - 1];
  const first = weeks[0];
  const figures = [
    { label: "Open deals", text: String(w.count), note: prev ? countChange(w.count - prev.count) : "First week shown", tone: "", cents: null },
    { label: "Face value", text: fmtMillions(w.face_cents), note: prev ? `${fmtSignedMillions(w.face_cents - prev.face_cents)} on the week before` : "First week shown", tone: "", cents: w.face_cents },
    { label: "Average open deal", text: averageText(w), note: `${averageText(first)} at ${fmtDate(first.date)}`, tone: "", cents: average(w) },
  ];
  const h = doc.history.weeks.find((x) => x.end === date);
  const biggest = h ? Math.max(h.admissions_cents, h.won_cents, h.lost_cents) : 0;
  const moved = h
    ? [["Created", "admissions", "blue", "+"], ["Won", "won", "peak", MINUS], ["Lost", "lost", "grey", MINUS]].map(([name, key, color, sign]) => ({
        name,
        id: `week:${date}`,
        color,
        cents: h[`${key}_cents`],
        count: h[key],
        text: `${sign}${fmtMillions(h[`${key}_cents`])}`,
        countText: `${h[key]} ${h[key] === 1 ? "deal" : "deals"}`,
        pct: share(h[`${key}_cents`], biggest),
      }))
    : null;
  const admissions = h?.deals?.admissions;
  const created = admissions
    ? {
        title: "Deals created",
        right: `${admissions.length} ${admissions.length === 1 ? "deal" : "deals"}`,
        columns: [{ key: "id", label: "Opportunity" }, { key: "event", label: "Event" }, { key: "amount", label: "Amount", align: "r" }],
        rows: [...admissions].sort((a, b) => (b.cents ?? -1) - (a.cents ?? -1)).map((d) => ({ id: d.id, event: "Created", cents: d.cents ?? null, amount: dollars(d.cents) })),
      }
    : null;
  const months = `${MONTH_NAMES[Number(first.date.slice(5, 7)) - 1].slice(0, 3)} to ${MONTH_NAMES[Number(weeks.at(-1).date.slice(5, 7)) - 1].slice(0, 3)}`;
  return { date, title: `Value and count, ${months}`, figures, charts: [lineChart(weeks, "face_cents", "Face value", date), lineChart(weeks, "count", "Open deals", date)], moved, created };
}

// ---- the forecast drawer -----------------------------------------------------------------------------

const STAGES = ["Discovery", "Evaluation", "Proposal", "Negotiation"];
/** The forecast's four parts, in the order the Overview's forecast walk steps through them. Hatched parts are not yet booked. */
const PARTS = [
  { id: "wf:booked", key: "closed_to_date_cents", label: "Booked", color: "peak", hatched: false },
  { id: "wf:open", key: "from_open_deals_cents", label: "Open deals", color: "blue", hatched: false },
  { id: "wf:new", key: "from_future_pipeline_not_yet_created_cents", label: "Future pipeline", color: "orange", hatched: true },
  { id: "wf:reopen", key: "from_lost_deals_reopening_cents", label: "Lost deals reopening", color: "violet", hatched: true },
];
const wholePct = (part, whole) => (whole ? Math.round((part / whole) * 100) : 0);

const SCATTER = { width: 692, height: 174, left: 22, right: 688, top: 6, base: 150 };
const daysLate = (asOf, iso) => Math.round((Date.parse(asOf) - Date.parse(iso)) / 864e5);
/** A step of 1, 2 or 5 times a power of ten that is at least `raw`. */
function niceStep(raw) {
  const mag = 10 ** Math.floor(Math.log10(raw));
  return [1, 2, 5, 10].map((m) => m * mag).find((s) => s >= raw);
}

/** Open deals as dots: days past their CRM close date across (zero is the as-of date), expected dollars up. */
function scatterView(doc) {
  const asOf = doc.funnel.window.as_of;
  const dated = doc.deals.open.filter((o) => o.close_date);
  if (!dated.length) return null;
  const all = dated.map((o) => daysLate(asOf, o.close_date));
  const lo = Math.min(0, ...all);
  const hi = Math.max(0, ...all);
  const span = hi - lo || 1;
  const top = Math.max(0, ...dated.map((o) => o.expected_cents_fiscal_year));
  const S = SCATTER;
  const X = (days) => S.left + ((days - lo) / span) * (S.right - S.left);
  const Y = (cents) => S.base - (top ? (cents / top) * (S.base - S.top - 8) : 0);
  const dots = [...dated]
    .sort((a, b) => b.expected_cents_fiscal_year - a.expected_cents_fiscal_year)
    .map((o) => {
      const days = daysLate(asOf, o.close_date);
      return { id: o.id, stage: o.stage, days, cents: o.expected_cents_fiscal_year, x: X(days), y: Y(o.expected_cents_fiscal_year), aria: `${o.id}: ${o.stage}, close date ${fmtDate(o.close_date, true)}, ${fmtDollars(o.expected_cents_fiscal_year)} expected`, tip: `${o.id} · ${o.stage} · ${fmtDollars(o.expected_cents_fiscal_year)} expected` };
    });
  const late = dated.filter((o) => daysLate(asOf, o.close_date) > 0);
  const lateCents = sum(late.map((o) => o.expected_cents_fiscal_year));
  const step = [30, 60, 90, 180, 365].find((s) => span / s <= 6) ?? 365;
  const xTicks = [];
  for (let t = Math.ceil(lo / step) * step; t <= hi; t += step) xTicks.push({ x: X(t), text: t === 0 ? "due today" : t > 0 ? `${t} d late` : `${-t} d left` });
  const yStep = top ? niceStep(top / 100 / 3) : 0;
  const yTicks = [];
  for (let k = 1; yStep && k * yStep * 100 <= top; k++) yTicks.push({ y: Y(k * yStep * 100), text: fmtThousands(k * yStep * 100) });
  const seen = new Set(dated.map((o) => o.stage));
  const stages = [...STAGES.filter((s) => seen.has(s)), ...[...seen].filter((s) => !STAGES.includes(s))];
  return { ...S, dots, zeroX: X(0), late: { count: late.length, cents: lateCents, text: `${late.length} past close date, ${fmtMillions(lateCents)} expected` }, xTicks, yTicks, stages };
}

/** What the forecast drawer shows: three figures, the forecast's four parts, each segment's parts against its plan, the open deals by lateness. */
export function forecastView(doc) {
  const c = doc.forecast_composition.Total;
  const total = sum(PARTS.map((p) => c[p.key]));
  const topTen = [...doc.deals.open].sort((a, b) => b.expected_cents_fiscal_year - a.expected_cents_fiscal_year).slice(0, 10);
  const carried = sum(topTen.map((d) => d.expected_cents_fiscal_year));
  const figures = [
    { label: "Booked", text: `${wholePct(c.closed_to_date_cents, total)}%`, note: fmtMillions(c.closed_to_date_cents), tone: "", cents: c.closed_to_date_cents },
    { label: "From future pipeline", text: `${wholePct(c.from_future_pipeline_not_yet_created_cents, total)}%`, note: fmtMillions(c.from_future_pipeline_not_yet_created_cents), tone: "", cents: c.from_future_pipeline_not_yet_created_cents },
    { label: "Top 10 open deals", text: fmtMillions(carried), note: `${wholePct(carried, c.from_open_deals_cents)}% of the open-deal part`, tone: "", cents: carried },
  ];
  const composition = {
    total,
    parts: PARTS.map((p) => ({ id: p.id, label: p.label, color: p.color, hatched: p.hatched, cents: c[p.key], pct: share(c[p.key], total), text: fmtMillions(c[p.key]), shareText: `${wholePct(c[p.key], total)}%`, tip: `${p.label}: ${fmtMillions(c[p.key])}, ${wholePct(c[p.key], total)}% of the forecast` })),
  };
  const names = Object.keys(doc.grid).filter((n) => n !== "Total");
  const scale = Math.max(0, ...names.flatMap((n) => [doc.grid[n].forecast_cents, doc.grid[n].target_cents ?? 0]));
  const segments = names.map((name) => {
    const g = doc.grid[name];
    const k = doc.forecast_composition[name];
    const gap = isNumber(g.target_cents) ? g.forecast_cents - g.target_cents : null;
    return {
      name,
      cents: g.forecast_cents,
      text: fmtMillions(g.forecast_cents),
      planCents: g.target_cents,
      gapCents: gap,
      gapText: gap === null ? "No plan" : `${fmtSignedMillions(gap)} vs plan`,
      tone: gap === null ? "on" : toneOf(gap),
      planPct: isNumber(g.target_cents) ? share(g.target_cents, scale) : null,
      parts: PARTS.map((p) => ({ id: p.id, color: p.color, hatched: p.hatched, cents: k[p.key], pct: share(k[p.key], scale) })),
    };
  });
  const plan = doc.grid.Total.target_cents;
  return { figures, composition, segments, scatter: scatterView(doc), heading: isNumber(plan) ? `Forecast ${fmtMillions(doc.grid.Total.forecast_cents)} vs plan ${fmtMillions(plan)}` : `Forecast ${fmtMillions(doc.grid.Total.forecast_cents)}` };
}

// ---- the future pipeline and lost deals reopening drawers --------------------------------------------

const PART_KEYS = {
  new: { key: "from_future_pipeline_not_yet_created_cents", label: "Future pipeline", color: "orange" },
  reopen: { key: "from_lost_deals_reopening_cents", label: "Lost deals reopening", color: "violet" },
};
/** A whole percent, "<1%" for a part that is something but under half a percent. */
const wholeOrLess = (part, whole) => {
  const n = wholePct(part, whole);
  return part > 0 && n === 0 ? "<1%" : `${n}%`;
};
const monthShort = (month) => monthName(month).slice(0, 3);
/** A part's amount: thousands under $100K, so a small part never reads $0.00M. */
export const fmtPart = (cents) => (Math.abs(cents) < 1e7 ? fmtThousands(cents) : fmtMillions(cents));

/** What the drawer of a part the forecast books but has no deals for shows: its amount, the months it covers, each segment's share, where its inputs live. Null for any other id. */
export function partView(doc, id) {
  const p = PART_KEYS[id];
  if (!p) return null;
  const total = doc.forecast_composition.Total[p.key];
  const forecast = doc.grid.Total.forecast_cents;
  const names = Object.keys(doc.grid).filter((n) => n !== "Total");
  const open = doc.monthly.Total.filter((r) => !r.closed);
  const largest = Math.max(0, ...names.map((n) => doc.forecast_composition[n][p.key]));
  const figures = [
    { label: p.label, text: fmtPart(total), note: `${wholeOrLess(total, forecast)} of the ${fmtMillions(forecast)} forecast`, tone: "", cents: total },
    ...(open.length ? [{ label: "Months ahead", text: String(open.length), note: `${monthShort(open[0].month)} to ${monthShort(open.at(-1).month)}`, tone: "", cents: null }] : []),
  ];
  const segments = names.map((name) => {
    const cents = doc.forecast_composition[name][p.key];
    const own = doc.grid[name].forecast_cents;
    return { name, cents, text: fmtPart(cents), pct: share(cents, largest), shareText: `${wholeOrLess(cents, own)} of its forecast`, color: p.color, tip: `${name}: ${fmtPart(cents)}, ${wholeOrLess(cents, own)} of its forecast` };
  });
  const funnel = (label, stage) => ({ label, action: "funnelcell", row: "total", stage });
  const inputs = [...(id === "new" ? [funnel("Opportunities created", "opportunities_created")] : []), funnel("Win rate", "win_rate"), { label: "Plan assumptions", action: "assump", value: "Total" }];
  return { id, label: p.label, color: p.color, figures, segments, inputs };
}

// ---- the gap to plan drawer --------------------------------------------------------------------------

/** What the Gap to plan drawer shows: forecast, plan and the signed gap, then each segment's forecast against its plan. */
export function gapView(doc) {
  const g = doc.grid.Total;
  const gap = isNumber(g.target_cents) ? g.forecast_cents - g.target_cents : null;
  const figures = [
    { label: "Forecast", text: fmtMillions(g.forecast_cents), note: "", tone: "", cents: g.forecast_cents },
    { label: "Plan", text: isNumber(g.target_cents) ? fmtMillions(g.target_cents) : "No plan", note: "", tone: "", cents: g.target_cents ?? null },
    {
      label: "Gap",
      text: gap === null ? "No plan" : fmtSignedMillions(gap),
      note: gap === null ? "" : gap === 0 ? "On plan" : `${wholeOrLess(Math.abs(gap), g.target_cents)} ${gap < 0 ? "below" : "above"} plan`,
      tone: gap === null ? "" : toneOf(gap),
      cents: gap,
    },
  ];
  const names = Object.keys(doc.grid).filter((n) => n !== "Total");
  const scale = Math.max(0, ...names.flatMap((n) => [doc.grid[n].forecast_cents, doc.grid[n].target_cents ?? 0]));
  const segments = names.map((name) => {
    const s = doc.grid[name];
    const d = isNumber(s.target_cents) ? s.forecast_cents - s.target_cents : null;
    return {
      name,
      cents: s.forecast_cents,
      text: fmtMillions(s.forecast_cents),
      planCents: s.target_cents ?? null,
      gapCents: d,
      gapText: d === null ? "No plan" : fmtSignedMillions(d),
      tone: d === null ? "on" : toneOf(d),
      pct: share(s.forecast_cents, scale),
      planPct: isNumber(s.target_cents) ? share(s.target_cents, scale) : null,
      aria: `${name}: forecast ${fmtMillions(s.forecast_cents)}, ${d === null ? "no plan" : `plan ${fmtMillions(s.target_cents)}, ${fmtSignedMillions(d)}`}`,
    };
  });
  return { figures, segments };
}
