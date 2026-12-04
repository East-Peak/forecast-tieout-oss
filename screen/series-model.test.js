// The chart behind a cell: twelve months of actual, forecast and plan, monthly or running, with the chosen period marked.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { seriesView, niceTop } from "./series-model.js";
import { resolvePeriod, hierarchyView } from "./period-model.js";

const doc = JSON.parse(readFileSync(new URL("./data/demand_limited_1.json", import.meta.url)));
const funnel = doc.funnel;
const W = funnel.window;
const row = (id) => hierarchyView(funnel).rows.find((r) => r.id === id);
const stage = (id) => funnel.stages.find((s) => s.id === id);
const view = (rowId, stageId, periodId = "full", mode = "monthly") => seriesView(row(rowId).cells, stage(stageId), resolvePeriod(W, periodId), mode);

test("twelve months, closed ones carry the actual, the ones ahead the forecast, each with its plan tick", () => {
  const v = view("Enterprise", "bookings");
  const m = row("Enterprise").cells.bookings.monthly;
  assert.equal(v.months.length, 12);
  assert.equal(v.months[0].bars[0].role, "actual");
  assert.equal(v.months[6].bars[0].role, "forecast");
  assert.equal(v.months[0].bars[0].value, m[0].actual);
  assert.equal(v.months[6].bars[0].value, m[6].forecast);
  assert.equal(v.months[0].tick.value, m[0].plan);
});

test("bars and ticks share one scale: a clean top, with the tallest at or under it", () => {
  const v = view("Enterprise", "bookings");
  const all = v.months.flatMap((m) => [...m.bars.map((b) => b.value), m.tick.value]).filter((x) => typeof x === "number");
  assert.ok(v.scale.value >= Math.max(...all));
  assert.equal(v.scale.value, niceTop(Math.max(...all)));
  assert.ok(v.months.every((m) => m.bars.every((b) => b.pct >= 0 && b.pct <= 100)));
  assert.ok(Math.max(...v.months.flatMap((m) => [m.bars[0].pct, m.tick.pct])) > 50, "the tallest mark stays most of the way up");
});

test("the top of the chart is a clean number: 1, 1.5, 2, 2.5, 3, 4, 5, 6 or 8 times a power of ten", () => {
  assert.equal(niceTop(6.6), 8);
  assert.equal(niceTop(176), 200);
  assert.equal(niceTop(54_130_000), 60_000_000);
  assert.equal(niceTop(100), 100);
  assert.equal(niceTop(0.4), 0.4);
  assert.equal(niceTop(0), 1);
  assert.equal(niceTop(7), 8);
});

test("the axis label of a count is a whole clean number, never a fraction like 6.6", () => {
  for (const [r, id] of [["Enterprise", "won_deals"], ["Enterprise/Marketing", "opportunities_created"], ["total", "mqls"]]) {
    assert.match(view(r, id).scale.text, /^[\d,]+$/, `${r} ${id}`);
  }
});

test("counts read as counts on the axis and money as dollars", () => {
  assert.match(view("Enterprise", "won_deals").scale.text, /^\d[\d,.]*$/);
  assert.match(view("Enterprise", "bookings").scale.text, /^\$[\d.]+M$/);
});

test("a month with neither an actual nor a forecast is a gap, not a zero", () => {
  const v = view("Enterprise/Unknown", "mqls");
  assert.equal(v.months[6].bars[0].kind, "na");
  assert.equal(v.months[6].bars[0].pct, 0);
  assert.equal(v.months[0].bars[0].kind, "value");
  assert.match(v.months[6].title, /no figure/i);
});

test("a month with no plan has no tick", () => {
  const v = view("Enterprise/Unknown", "mqls");
  assert.equal(v.months[0].tick.kind, "na");
});

test("the chosen period's months are marked; the rest are not", () => {
  const q2 = view("Enterprise", "bookings", "q2");
  assert.deepEqual(q2.months.map((m) => m.inPeriod), [false, false, false, true, true, true, false, false, false, false, false, false]);
  assert.ok(view("Enterprise", "bookings", "full").months.every((m) => m.inPeriod));
  assert.deepEqual(view("Enterprise", "bookings", "todate").months.map((m) => m.inPeriod).slice(0, 8), [true, true, true, true, true, true, false, false]);
});

test("each month says its values on hover, with the period's month named", () => {
  const v = view("Enterprise", "won_deals");
  const m = row("Enterprise").cells.won_deals.monthly;
  assert.match(v.months[0].title, new RegExp(`^Feb 2025: Actual ${m[0].actual}, plan `));
  assert.match(v.months[7].title, /^Sep 2025: Forecast /);
});

test("the average deal is monthly only", () => {
  const v = view("Mid-Market", "average_deal");
  assert.equal(v.cumulative, null);
  assert.equal(v.months.length, 12);
});

test("cumulative: closed so far to the as-of month, forecast so far from it, plan so far across", () => {
  const v = view("Enterprise", "bookings", "full", "cumulative");
  const m = row("Enterprise").cells.bookings.monthly;
  const closed = m.slice(0, 6).reduce((a, x) => a + x.actual, 0);
  const cum = v.cumulative;
  assert.equal(cum.months[5].closedTo, closed);
  assert.equal(cum.months[11].forecastTo, row("Enterprise").cells.bookings.forecast);
  assert.equal(cum.months[11].targetTo, row("Enterprise").cells.bookings.plan);
  assert.equal(cum.months[2].forecastTo, null);
  assert.equal(cum.hasForecast, true);
});

test("a running plan stops where a month has none, and nothing is carried across the gap", () => {
  const c = structuredClone(row("Enterprise").cells);
  c.bookings.monthly[3].plan = null;
  const v = seriesView(c, stage("bookings"), resolvePeriod(W, "full"), "cumulative");
  assert.equal(v.cumulative.months[2].targetTo !== null, true);
  assert.equal(v.cumulative.months[3].targetTo, null);
  assert.equal(v.cumulative.months[8].targetTo, null);
});

test("every volume and money cell in the document builds a chart; a rate has none", () => {
  for (const r of funnel.rows) {
    for (const id of ["mqls", "opportunities_created", "won_deals", "average_deal", "bookings"]) {
      const v = seriesView(r.cells, stage(id), resolvePeriod(W, "full"), "monthly");
      assert.equal(v.months.length, 12, `${r.id} ${id}`);
    }
    for (const id of ["win_rate", "sales_cycle_median", "mql_to_opportunity"]) {
      assert.equal(seriesView(r.cells, stage(id), resolvePeriod(W, "full"), "monthly"), null, `${r.id} ${id}`);
    }
  }
});
