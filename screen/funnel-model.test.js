// The funnel grid's view model: cell figures, rows, drill, hash state. Pure; no DOM.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { cellFigures, visibleStages } from "./funnel-model.js";

const fixture = JSON.parse(readFileSync(new URL("./funnel.fixture.json", import.meta.url)));
const stage = (id) => fixture.stages.find((s) => s.id === id);
const cell = (over = {}) => ({ actual: null, forecast: null, plan: null, plan_to_date: null, plan_basis: "absent", plan_note: null, basis: null, evidence_id: null, ...over });

// ---- one cell ---------------------------------------------------------------------------------

test("a volume against its full-year plan: the forecast sets the verdict, the bar runs actual then forecast", () => {
  const f = cellFigures(cell({ actual: 40, forecast: 120, plan: 100, plan_to_date: 50, plan_basis: "stated" }), stage("won_deals"), "full");
  assert.equal(f.text, "40");
  assert.equal(f.pct, "+20%");
  assert.equal(f.verdict, "ahead");
  assert.deepEqual(f.bar, { solid: 40, hatch: 100 });
  assert.equal(f.left, "fcst 120");
  assert.equal(f.right, "plan 100");
});

test("to date, the actual is held against the plan to date and nothing is hatched", () => {
  const f = cellFigures(cell({ actual: 40, forecast: 120, plan: 100, plan_to_date: 50, plan_basis: "stated" }), stage("won_deals"), "todate");
  assert.equal(f.pct, "−20%");
  assert.equal(f.verdict, "behind");
  assert.deepEqual(f.bar, { solid: 80, hatch: 0 });
  assert.equal(f.right, "plan to date 50");
});

test("behind by exactly 5% is behind; just inside is ahead", () => {
  const at = (forecast) => cellFigures(cell({ forecast, actual: 1, plan: 100, plan_basis: "stated" }), stage("won_deals"), "full");
  assert.equal(at(95).verdict, "behind");
  assert.equal(at(95.1).verdict, "ahead");
  assert.equal(at(95.1).pct, "−5%");
});

test("a rate is the CRM value against the stated plan, with the deals behind it", () => {
  const f = cellFigures(cell({ actual: 0.14, plan: 0.28, plan_to_date: 0.28, plan_basis: "stated", basis: { count: 56, noun: "deals" } }), stage("win_rate"), "full");
  assert.equal(f.text, "14%");
  assert.equal(f.pct, "−50%");
  assert.equal(f.verdict, "behind");
  assert.deepEqual(f.bar, { solid: 50, hatch: 0 });
  assert.equal(f.left, "56 deals");
  assert.equal(f.right, "plan 28%");
});

test("fewer days is better: the percent keeps its sign, the verdict follows the direction", () => {
  const f = cellFigures(cell({ actual: 207, plan: 250, plan_to_date: 250, plan_basis: "stated", basis: { count: 8, noun: "won deals" } }), stage("sales_cycle_median"), "full");
  assert.equal(f.text, "207 d");
  assert.equal(f.pct, "−17%");
  assert.equal(f.verdict, "ahead");
  assert.equal(f.left, "8 won deals");
  const slow = cellFigures(cell({ actual: 300, plan: 250, plan_basis: "stated" }), stage("sales_cycle_median"), "full");
  assert.equal(slow.pct, "+20%");
  assert.equal(slow.verdict, "behind");
  assert.equal(slow.bar.solid, 100);
});

test("money reads in thousands and millions", () => {
  const f = cellFigures(cell({ actual: 112_260_000, forecast: 236_585_984, plan: 547_555_400, plan_basis: "stated" }), stage("bookings"), "full");
  assert.equal(f.text, "$1.12M");
  assert.equal(f.left, "fcst $2.37M");
  assert.equal(f.right, "plan $5.48M");
  assert.equal(f.pct, "−57%");
});

test("counts: whole numbers stay whole, forecasts keep a decimal under 100", () => {
  assert.equal(cellFigures(cell({ actual: 2345, forecast: 4650.6 }), stage("mqls"), "full").text, "2,345");
  assert.equal(cellFigures(cell({ actual: 7, forecast: 13.2 }), stage("won_deals"), "full").left, "fcst 13.2");
  assert.equal(cellFigures(cell({ actual: 7, forecast: 4650.6 }), stage("mqls"), "full").left, "fcst 4,651");
});

test("no plan: the figure and forecast show, no verdict, no bar, and the reason sits where the plan would", () => {
  const f = cellFigures(cell({ actual: 51, forecast: 95, plan_note: "The plan states MQLs by marketing program only" }), stage("mqls"), "full");
  assert.equal(f.verdict, "none");
  assert.equal(f.pct, "");
  assert.equal(f.bar, null);
  assert.equal(f.left, "fcst 95");
  assert.equal(f.right, "plan not stated");
  assert.equal(f.why, "The plan states MQLs by marketing program only");
});

test("a plan for the window only is not a plan for the year", () => {
  const f = cellFigures(cell({ actual: 2345, forecast: 4651, plan: null, plan_to_date: 1980, plan_basis: "derived" }), stage("mqls"), "full");
  assert.equal(f.verdict, "none");
  const td = cellFigures(cell({ actual: 2345, forecast: 4651, plan: null, plan_to_date: 1980, plan_basis: "derived" }), stage("mqls"), "todate");
  assert.equal(td.pct, "+18%");
});

test("a cell with no actual shows a dash", () => {
  const f = cellFigures(cell({ plan_note: "Only marketing sources have an MQL stage" }), stage("mqls"), "full");
  assert.equal(f.text, "–");
  assert.equal(f.verdict, "none");
  assert.equal(f.left, "");
  assert.equal(f.why, "Only marketing sources have an MQL stage");
});

test("a zero plan gives no ratio", () => {
  assert.equal(cellFigures(cell({ actual: 3, forecast: 3, plan: 0, plan_basis: "stated" }), stage("won_deals"), "full").verdict, "none");
});

// ---- the columns --------------------------------------------------------------------------------

test("six columns by default, all eight on request, always in the funnel's order", () => {
  assert.deepEqual(visibleStages(fixture, false).map((s) => s.id), ["mqls", "opportunities_created", "win_rate", "won_deals", "average_deal", "bookings"]);
  assert.equal(visibleStages(fixture, true).length, 8);
  assert.deepEqual(visibleStages(fixture, true).map((s) => s.id), fixture.stages.map((s) => s.id));
});
