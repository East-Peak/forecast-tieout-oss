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
    title: `Deals most likely to book in ${monthName(month)}`,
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
      : [{ label: "From deals open today", text: fmtMillions(open), note: `${value ? Math.round((open / value) * 100) : 0}% of the month`, tone: "", cents: open }];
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
        title: "Created that week",
        right: `${admissions.length} ${admissions.length === 1 ? "deal" : "deals"}`,
        columns: [{ key: "id", label: "Opportunity" }, { key: "event", label: "Event" }, { key: "amount", label: "Amount", align: "r" }],
        rows: [...admissions].sort((a, b) => (b.cents ?? -1) - (a.cents ?? -1)).map((d) => ({ id: d.id, event: "Created", cents: d.cents ?? null, amount: dollars(d.cents) })),
      }
    : null;
  const months = `${MONTH_NAMES[Number(first.date.slice(5, 7)) - 1].slice(0, 3)} to ${MONTH_NAMES[Number(weeks.at(-1).date.slice(5, 7)) - 1].slice(0, 3)}`;
  return { date, title: `Value and count, ${months}`, figures, charts: [lineChart(weeks, "face_cents", "Face value", date), lineChart(weeks, "count", "Open deals", date)], moved, created };
}
