// The chart behind a cell: twelve fiscal months of actual (closed), forecast (ahead) and plan, monthly or running.
// Pure: no DOM, no I/O. The chosen period's months are marked; the others are drawn dimmed.
import { show } from "./funnel-model.js";
import { fmtThousands } from "./model.js";

const MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const SERIES_STAGES = new Set(["mqls", "opportunities_created", "won_deals", "average_deal", "bookings"]);
const num = (v) => (typeof v === "number" ? v : null);

/** A running total over the months; once a month has no figure the total has none after it (nothing is carried over a gap). */
function running(values, start = 0) {
  let total = start;
  let live = true;
  return values.map((v) => {
    live = live && v !== null;
    total = live ? total + v : null;
    return total;
  });
}

const label = (i, month) => (i % 3 === 0 ? MONTH_NAMES[Number(month.slice(5)) - 1] : MONTH_NAMES[Number(month.slice(5)) - 1][0]);
const long = (month) => `${MONTH_NAMES[Number(month.slice(5)) - 1]} ${month.slice(0, 4)}`;
const STEPS = [1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10];

/** The smallest clean number at or above `max`, for the top of a chart. */
export function niceTop(max) {
  if (!(max > 0)) return 1;
  const power = 10 ** Math.floor(Math.log10(max));
  const step = STEPS.find((k) => k * power >= max - 1e-9 * max);
  return Number((step * power).toPrecision(12));
}

const axisText = (scale, unit) => (unit === "cents" ? (scale >= 1e7 ? `$${(scale / 1e8).toFixed(1)}M` : fmtThousands(scale)) : show(scale, unit));

/** The chart for one cell and period, or null where the cell has no months (a rate or a median). */
export function seriesView(cells, stage, period, mode = "monthly") {
  const cell = cells[stage.id];
  if (!SERIES_STAGES.has(stage.id) || !cell.monthly) return null;
  const unit = stage.unit;
  const fmt = (v) => show(v, unit);
  const closedYear = new Set(period.yearClosed);
  const inPeriod = new Set(period.months);
  const months = cell.monthly.map((m, i) => {
    const closed = closedYear.has(m.month);
    const own = closed ? num(m.actual) : num(m.forecast);
    const role = closed ? "actual" : "forecast";
    const plan = num(m.plan);
    const parts = [own === null ? "no figure" : `${closed ? "Actual" : "Forecast"} ${fmt(own)}`, plan === null ? "no plan" : `plan ${fmt(plan)}`];
    return {
      month: m.month,
      label: label(i, m.month),
      fyTag: i === 0 ? period.fyTag : null,
      closed,
      inPeriod: inPeriod.has(m.month),
      bars: [own === null ? { role, kind: "na", value: null, pct: 0, reason: "No figure for this month" } : { role, kind: "value", value: own, pct: 0 }],
      tick: plan === null ? { kind: "na", value: null, pct: 0, reason: "No plan for this month" } : { kind: "value", value: plan, pct: 0 },
      title: `${long(m.month)}: ${parts.join(", ")}`,
    };
  });
  const scale = niceTop(Math.max(1, ...months.flatMap((m) => [m.bars[0].value, m.tick.value]).filter((v) => v !== null)));
  for (const m of months) {
    for (const b of [m.bars[0], m.tick]) if (b.value !== null) b.pct = (b.value / scale) * 100;
  }
  const key = [
    { shape: "tick", text: "plan", role: "target" },
    { shape: "bar", text: "actual", role: "actual" },
    ...(months.some((m) => !m.closed && m.bars[0].kind === "value") ? [{ shape: "bar", text: "forecast", role: "forecast" }] : []),
  ];
  const out = { unit, mode, scale: { value: scale, text: axisText(scale, unit) }, months, key, cumulative: null };
  if (stage.id === "average_deal") return out; // its months do not add
  out.cumulative = cumulativeOf(cell.monthly, months, closedYear, unit);
  return out;
}

function cumulativeOf(monthly, months, closedYear, unit) {
  const fmt = (v) => show(v, unit);
  const closedTo = running(monthly.map((m) => (closedYear.has(m.month) ? num(m.actual) : null)));
  const targetTo = running(monthly.map((m) => num(m.plan)));
  const last = monthly.reduce((at, m, i) => (closedYear.has(m.month) ? i : at), -1);
  const hasForecast = monthly.some((m, i) => i > last && num(m.forecast) !== null);
  const startAt = last < 0 ? 0 : closedTo[last];
  const ahead = hasForecast ? running(monthly.slice(last + 1).map((m) => num(m.forecast)), startAt) : [];
  const forecastTo = monthly.map((_, i) => (!hasForecast || i < last ? null : i === last ? closedTo[last] : ahead[i - last - 1]));
  const known = [...closedTo, ...targetTo, ...forecastTo].filter((v) => v !== null);
  const scale = niceTop(Math.max(1, ...known));
  const pct = (v) => (v === null ? null : (v / scale) * 100);
  const so = (name, v) => (v === null ? `${name} so far: not available` : `${name} so far ${fmt(v)}`);
  const rows = monthly.map((m, i) => {
    const closed = closedYear.has(m.month);
    const total = [closed ? so("actual", closedTo[i]) : forecastTo[i] !== null ? so("forecast", forecastTo[i]) : null, so("plan", targetTo[i])].filter(Boolean);
    return {
      month: m.month,
      label: months[i].label,
      fyTag: months[i].fyTag,
      closed,
      inPeriod: months[i].inPeriod,
      closedTo: closedTo[i],
      forecastTo: forecastTo[i],
      targetTo: targetTo[i],
      pct: { closed: pct(closedTo[i]), forecast: pct(forecastTo[i]), target: pct(targetTo[i]) },
      title: `${months[i].title}. Running: ${total.join(", ")}`,
    };
  });
  return {
    months: rows,
    hasForecast,
    end: { closed: last < 0 ? null : closedTo[last], forecast: forecastTo.at(-1) ?? null, target: targetTo.at(-1) ?? null },
    scale: { value: scale, text: axisText(scale, unit) },
  };
}
