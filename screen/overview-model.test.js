// The Overview page's view model: headline, tiles, burn-up, waterfalls, weeks, walks, drawers, ties. Pure; no DOM.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { headline, tiles, burnUp } from "./overview-model.js";

const doc = JSON.parse(readFileSync(new URL("./data/demand_limited_1.json", import.meta.url)));
const sum = (xs) => xs.reduce((a, b) => a + b, 0);

/** The real document with the funnel's company-wide bookings and won-deal cells replaced, for the other signs. */
function withFigures({ actual, forecast, plan, planToDate, won, wonPlanToDate }) {
  const slim = { ...doc, funnel: { ...doc.funnel, rows: structuredClone(doc.funnel.rows.filter((r) => r.level === "total")) } };
  const cells = slim.funnel.rows[0].cells;
  Object.assign(cells.bookings, { actual, forecast, plan, plan_to_date: planToDate });
  if (won !== undefined) Object.assign(cells.won_deals, { actual: won, plan_to_date: wonPlanToDate });
  return slim;
}

// ---- headline ---------------------------------------------------------------------------------------

test("the headline and its explanation, from the real document", () => {
  const h = headline(doc);
  assert.equal(h.text, "New-business bookings are forecast at $12.20M against a plan of $13.57M, 10% behind.");
  assert.equal(
    h.explanation,
    "Booked to date is ahead of plan. The shortfall is in the months still to come: the forecast for August to January is $6.38M against $8.32M of plan.",
  );
});

test("a forecast above plan reads ahead, and booked behind with a stronger rest says so", () => {
  const h = headline(withFigures({ actual: 500e6, forecast: 1500e6, plan: 1357436600, planToDate: 525172192 }));
  assert.match(h.text, /forecast at \$15\.00M against a plan of \$13\.57M, 11% ahead\.$/);
  assert.match(h.explanation, /^Booked to date is behind plan; the months still to come are forecast ahead of plan: the forecast for August to January is \$10\.00M against \$8\.32M of plan\.$/);
});

test("both parts ahead, both behind, and on plan each read in their own words", () => {
  const ahead = headline(withFigures({ actual: 600e6, forecast: 1500e6, plan: 1357436600, planToDate: 525172192 }));
  assert.match(ahead.explanation, /^Booked to date is ahead of plan, and the months still to come are forecast ahead of plan: /);
  const behind = headline(withFigures({ actual: 400e6, forecast: 1000e6, plan: 1357436600, planToDate: 525172192 }));
  assert.match(behind.text, /, 26% behind\.$/);
  assert.match(behind.explanation, /^Booked to date is behind plan, and the months still to come are forecast behind plan: /);
  const on = headline(withFigures({ actual: 525172192, forecast: 1357436600, plan: 1357436600, planToDate: 525172192 }));
  assert.match(on.text, /, on plan\.$/);
  assert.match(on.explanation, /^Booked to date is on plan, and the months still to come are forecast on plan: /);
});

test("no plan stated: the headline says so and gives no ratio", () => {
  const h = headline(withFigures({ actual: 582440000, forecast: 1219956147, plan: null, planToDate: null }));
  assert.equal(h.text, "New-business bookings are forecast at $12.20M. No annual plan stated.");
  assert.equal(h.explanation, "");
});

// ---- tiles ------------------------------------------------------------------------------------------

test("the four tiles carry the document's figures, signs and tones", () => {
  const t = tiles(doc);
  assert.deepEqual(t.map((x) => x.id), ["booked", "forecast", "won", "pipeline"]);
  assert.deepEqual([t[0].label, t[0].value, t[0].delta, t[0].tone, t[0].note], ["Booked, Feb 1 to Jul 31", "$5.82M", "+11% vs plan to date", "ahead", "Plan to date $5.25M"]);
  assert.deepEqual([t[1].label, t[1].value, t[1].delta, t[1].tone, t[1].note], ["Forecast, full year", "$12.20M", "−10% vs plan", "behind", "Plan $13.57M"]);
  assert.deepEqual([t[2].label, t[2].value, t[2].delta, t[2].tone, t[2].note], ["Won deals to date", "212", "+52% vs plan to date", "ahead", "Plan to date 140"]);
  assert.deepEqual([t[3].label, t[3].value, t[3].delta, t[3].tone], ["Open, CRM close date Aug 1 to Oct 31", "$4.73M", "123 deals", "neutral"]);
  assert.match(t[3].note, /^Unweighted face value\. Plan left for those months \$3\.74M$/);
  for (const x of t) assert.ok(x.tip.length > 20, `${x.id} has a rule on hover`);
});

test("the open-pipeline tile says plan met when nothing is left, and drops the plan when none is stated", () => {
  const met = structuredClone(doc.history.bridges);
  assert.ok(met.length === 2);
  const slim = { ...doc, funnel: { ...doc.funnel, rows: structuredClone(doc.funnel.rows.filter((r) => r.level === "total")) } };
  for (const m of slim.funnel.rows[0].cells.bookings.monthly) if (m.month >= "2025-08" && m.month <= "2025-10") m.plan = 0;
  assert.match(tiles(slim)[3].note, /Plan met for those months$/);
  for (const m of slim.funnel.rows[0].cells.bookings.monthly) m.plan = null;
  assert.equal(tiles(slim)[3].note, "Unweighted face value");
});

// ---- burn-up ----------------------------------------------------------------------------------------

test("the burn-up's cumulative series tie to the funnel's figures", () => {
  const c = burnUp(doc);
  const b = doc.funnel.rows.find((r) => r.level === "total").cells.bookings;
  assert.equal(c.months.length, 12);
  assert.equal(c.months.at(-1).cumPlan, b.plan);
  assert.equal(c.months.at(-1).cumForecast, b.forecast);
  assert.equal(c.months.filter((m) => m.closed).at(-1).cumActual, b.actual);
  assert.equal(c.months.filter((m) => m.closed).at(-1).cumPlan, b.plan_to_date);
  assert.ok(c.months.filter((m) => !m.closed).every((m) => m.cumActual === null));
  assert.equal(c.months[0].label, "Feb");
});

test("the burn-up draws plan from the start, actual to the as-of date and the forecast from it", () => {
  const c = burnUp(doc);
  assert.equal(c.lines.plan.length, 13);
  assert.equal(c.lines.actual.length, 7);
  assert.equal(c.lines.forecast.length, 7);
  assert.deepEqual(c.lines.forecast[0], c.lines.actual.at(-1));
  assert.equal(c.asOf.x, c.lines.actual.at(-1)[0]);
  assert.equal(c.asOf.label, "As of Jul 31");
  const ys = [...c.lines.plan, ...c.lines.actual, ...c.lines.forecast].map((p) => p[1]);
  assert.ok(Math.min(...ys) >= c.top && Math.max(...ys) <= c.zero, "every point is inside the plot");
  assert.equal(c.ticks[0].label, "$0M");
  assert.ok(c.ticks.at(-1).value >= doc.funnel.rows[0].cells.bookings.plan);
});

test("every month has a mark with its figures and a place to click", () => {
  const c = burnUp(doc);
  assert.equal(c.marks.length, 12);
  const jul = c.marks.find((m) => m.month === "2025-07");
  assert.match(jul.tip, /^Jul 2025, closed\n/);
  assert.match(jul.tip, /Booked in the month \$0\.61M; plan \$1\.38M/);
  assert.match(jul.tip, /Cumulative: booked \$5\.82M; plan \$5\.25M, ahead by \$0\.57M/);
  const aug = c.marks.find((m) => m.month === "2025-08");
  assert.match(aug.tip, /^Aug 2025, forecast\n/);
  assert.match(aug.tip, /Forecast for the month \$1\.12M; plan \$1\.16M/);
  assert.match(aug.tip, /Cumulative: forecast \$6\.94M; plan \$6\.41M, ahead by \$0\.53M/);
  assert.equal(aug.id, "month:2025-08");
  assert.ok(jul.label.includes("$5.82M") && jul.label.includes("Jul"));
});

test("end labels stay inside the drawing and do not sit on each other, in either order", () => {
  for (const [forecast, plan] of [[1219956147, 1357436600], [1500e6, 1357436600], [1357436600, 1357436600]]) {
    const slim = { ...doc, funnel: { ...doc.funnel, rows: structuredClone(doc.funnel.rows.filter((r) => r.level === "total")) } };
    const months = slim.funnel.rows[0].cells.bookings.monthly;
    const was = sum(months.filter((m) => m.forecast !== null).map((m) => m.forecast));
    for (const m of months) if (m.forecast !== null) m.forecast = Math.round((m.forecast / was) * (forecast - 582440000));
    for (const m of months) m.plan = Math.round(m.plan * (plan / 1357436600));
    const c = burnUp(slim);
    assert.equal(c.endLabels.length, 3);
    for (const l of c.endLabels) assert.ok(l.x + l.text.length * 6.6 <= c.width || l.anchor === "end", `${l.text} fits`);
    const [low, high] = c.endLabels.filter((l) => l.key !== "booked").map((l) => l.y).sort((a, b) => a - b);
    assert.ok(high - low >= 14.99, "the two year-end labels do not overlap");
    assert.ok(c.endLabels.every((l) => l.y >= 10 && l.y <= c.height));
  }
});
