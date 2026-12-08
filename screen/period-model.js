// The period a view covers: the list the control offers, what each says in dates, and what a cell holds for one.
// Pure: no DOM, no I/O. Fiscal months come from the document's window; nothing here knows which month a year starts in.

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const MONTH_STAGES = new Set(["mqls", "opportunities_created", "won_deals", "bookings"]);

/** The twelve fiscal months, "YYYY-MM", from the window's start. */
export function fiscalMonths(window) {
  const [y, m] = window.fiscal_year_start.split("-").map(Number);
  return Array.from({ length: 12 }, (_, i) => {
    const at = m - 1 + i;
    return `${y + Math.floor(at / 12)}-${String((at % 12) + 1).padStart(2, "0")}`;
  });
}

const lastDay = (month) => {
  const [y, m] = month.split("-").map(Number);
  return `${month}-${String(new Date(Date.UTC(y, m, 0)).getUTCDate()).padStart(2, "0")}`;
};
const closedBy = (window, month) => lastDay(month) <= window.as_of;
const nameOf = (month) => MONTHS[Number(month.slice(5)) - 1];
const yearOf = (month) => month.slice(0, 4);

/** "May to Jul 2025", "Nov 2025 to Jan 2026", or one month alone. */
function span(months) {
  const [a, b] = [months[0], months.at(-1)];
  if (a === b) return `${nameOf(a)} ${yearOf(a)}`;
  return yearOf(a) === yearOf(b) ? `${nameOf(a)} to ${nameOf(b)} ${yearOf(b)}` : `${nameOf(a)} ${yearOf(a)} to ${nameOf(b)} ${yearOf(b)}`;
}

const day = (iso) => `${MONTHS[Number(iso.slice(5, 7)) - 1]} ${Number(iso.slice(8))}`;

function build(window, id, kind, name, months, dates, short) {
  const closed = months.filter((m) => closedBy(window, m));
  const ahead = months.filter((m) => !closedBy(window, m));
  const flag =
    kind === "todate" ? "" : !ahead.length ? "" : kind === "full" ? "with forecast" : !closed.length ? "forecast" : "in progress, with forecast";
  const label = kind === "month" ? (ahead.length ? `${name} · forecast` : name) : [`${name} · ${dates}`, flag].filter(Boolean).join(", ");
  const year = fiscalMonths(window);
  return { id, kind, name, dates, short, months, closed, ahead, hasAhead: ahead.length > 0, flag, label, year, yearClosed: year.filter((m) => closedBy(window, m)), fyTag: `FY${year[0].slice(2, 4)}` };
}

/** The period with this id (a preset word, or a fiscal month as "YYYYMM"); anything else is the full year. */
export function resolvePeriod(window, id) {
  const all = fiscalMonths(window);
  const closed = all.filter((m) => closedBy(window, m));
  if (id === "todate") {
    const end = window.as_of;
    return build(window, "todate", "todate", "Year to date", closed, `${day(window.fiscal_year_start)} to ${day(end)}, ${end.slice(0, 4)}`, "the year to date");
  }
  const q = /^q([1-4])$/.exec(id ?? "");
  if (q) {
    const months = all.slice((Number(q[1]) - 1) * 3, Number(q[1]) * 3);
    return build(window, id, "quarter", `Q${q[1]}`, months, span(months), `Q${q[1]}`);
  }
  const month = all.find((m) => m.replace("-", "") === id);
  if (month) return build(window, id, "month", `${nameOf(month)} ${yearOf(month)}`, [month], span([month]), `${nameOf(month)} ${yearOf(month)}`);
  return build(window, "full", "full", "Full year", all, span(all), "the full year");
}

/** Everything the control offers, in order. */
export function periodList(window) {
  const ids = ["todate", "full", "q1", "q2", "q3", "q4", ...fiscalMonths(window).map((m) => m.replace("-", ""))];
  return ids.map((id) => resolvePeriod(window, id));
}

/** The days of a period that have happened: its first day to its last, cut at the as-of date; null for one that has not begun. */
export function periodRange(window, period) {
  const sub = period.kind === "quarter" || period.kind === "month";
  const start = sub ? `${period.months[0]}-01` : window.fiscal_year_start;
  if (start > window.as_of) return null;
  const last = sub ? lastDay(period.months.at(-1)) : window.as_of;
  return { start, end: last < window.as_of ? last : window.as_of };
}

/** Whether the grid's actual for the period covers every day of the range: the year to date and the full year are the cell's own, a quarter or month counts completed months only. */
export function gridCovers(range, period) {
  if (!range || (period.kind !== "quarter" && period.kind !== "month")) return true;
  return range.end === lastDay(range.end.slice(0, 7));
}

// ---- what a cell holds for a period ---------------------------------------------------------------

const sumAll = (values) => (values.some((v) => v === null || v === undefined) ? null : values.reduce((a, b) => a + b, 0));
const ratio = (a, b) => (a === null || b === null || !b ? null : a / b);

/**
 * The figures a cell shows for a period: `value` (the measured part), `forecast` (the whole period including the months
 * ahead, null where none are ahead), `plan` (null where any month of it has none), `open` (months ahead), `fy` (a
 * full-year figure standing in where there are no months). Year to date and the full year are the cell's own figures.
 */
export function periodValues(cells, stage, period) {
  const cell = cells[stage.id];
  const own = (toDate) => ({
    value: stage.kind === "rate" || stage.kind === "days" ? null : cell.actual,
    forecast: toDate ? null : cell.forecast,
    lineForecast: cell.forecast,
    plan: toDate ? cell.plan_to_date : cell.plan,
    open: !toDate && cell.forecast !== null,
    fy: false,
  });
  if (period.kind === "todate") return own(true);
  if (period.kind === "full") return own(false);
  if (stage.id === "average_deal") {
    const b = periodValues(cells, { id: "bookings", kind: "money" }, period);
    const w = periodValues(cells, { id: "won_deals", kind: "volume" }, period);
    const value = b.value !== null && w.value ? b.value / w.value : null;
    const forecast = b.forecast !== null && w.forecast ? b.forecast / w.forecast : null;
    return { value, forecast, lineForecast: forecast, plan: cell.plan_none ? null : ratio(b.plan, w.plan), open: b.open && w.open, fy: false };
  }
  if (!MONTH_STAGES.has(stage.id) || !cell.monthly) return { ...own(false), fy: true };
  const by = new Map(cell.monthly.map((m) => [m.month, m]));
  const months = period.months.map((m) => by.get(m));
  const closed = months.filter((m) => period.closed.includes(m.month));
  const ahead = months.filter((m) => period.ahead.includes(m.month));
  const value = closed.length ? sumAll(closed.map((m) => m.actual)) : null;
  // a month ahead the run has no figure for adds nothing where the cell's own forecast is a number (it is the actual then)
  const aheadValue = (m) => m.forecast ?? (cell.forecast !== null ? 0 : null);
  const total = ahead.length ? sumAll([...closed.map((m) => m.actual), ...ahead.map(aheadValue)]) : null;
  return { value, forecast: total, lineForecast: total, plan: sumAll(months.map((m) => m.plan)), open: ahead.length > 0, fy: false };
}

// ---- the hash -------------------------------------------------------------------------------------

/** Tokens for the hash: the full year is the rest state, year to date keeps its old word. */
export function periodWord(id) {
  return id === "full" ? [] : id === "todate" ? ["todate"] : ["period", id];
}

/** At `tokens[i] === "period"`: how many tokens after it make a period of this window (0 for none). */
export function readPeriodWord(tokens, i, window) {
  const next = tokens[i + 1];
  return next && resolvePeriod(window, next).id === next ? 1 : 0;
}

// ---- the row orders -------------------------------------------------------------------------------

/**
 * The funnel with one row order's rows only (the document carries five), cut to the first `depth` levels below the total:
 * the chips in use say how far a row can open.
 */
export function hierarchyView(funnel, hierarchy = "segment", depth = Infinity) {
  const mine = funnel.rows.filter((r) => (r.hierarchy ?? "segment") === hierarchy);
  const parentOf = new Map(mine.map((r) => [r.id, r.parent]));
  const levels = (id) => (parentOf.get(id) == null ? 0 : 1 + levels(parentOf.get(id)));
  return { ...funnel, rows: depth === Infinity ? mine : mine.filter((r) => levels(r.id) <= depth) };
}
