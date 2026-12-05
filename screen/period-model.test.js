// The period control's model: which periods exist, what each covers, and what a cell shows for one.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fiscalMonths, periodList, resolvePeriod, periodValues, periodWord, readPeriodWord, hierarchyView } from "./period-model.js";

const doc = JSON.parse(readFileSync(new URL("./data/demand_limited_1.json", import.meta.url)));
const funnel = doc.funnel;
const W = funnel.window; // fiscal year from Feb 1, 2025; as of Jul 31, 2025
const stage = (id) => funnel.stages.find((s) => s.id === id);
const cells = (rowId) => hierarchyView(funnel).rows.find((r) => r.id === rowId).cells;

test("the fiscal months run twelve from the window's start", () => {
  const m = fiscalMonths(W);
  assert.equal(m.length, 12);
  assert.equal(m[0], "2025-02");
  assert.equal(m[11], "2026-01");
});

test("the list: year to date, full year, four quarters, twelve months", () => {
  const list = periodList(W);
  assert.deepEqual(list.map((p) => p.id), ["todate", "full", "q1", "q2", "q3", "q4", ...fiscalMonths(W).map((m) => m.replace("-", ""))]);
});

test("each period says what it covers, in dates", () => {
  const p = (id) => resolvePeriod(W, id);
  assert.equal(p("todate").dates, "Feb 1 to Jul 31, 2025");
  assert.equal(p("full").dates, "Feb 2025 to Jan 2026");
  assert.equal(p("q2").dates, "May to Jul 2025");
  assert.equal(p("q4").dates, "Nov 2025 to Jan 2026");
  assert.equal(p("202506").dates, "Jun 2025");
});

test("months split into closed and ahead by the as-of date", () => {
  const p = (id) => resolvePeriod(W, id);
  assert.deepEqual(p("todate").months, ["2025-02", "2025-03", "2025-04", "2025-05", "2025-06", "2025-07"]);
  assert.deepEqual(p("q2").ahead, []);
  assert.deepEqual(p("q3").closed, []);
  assert.equal(p("full").ahead.length, 6);
  assert.equal(p("202508").ahead.length, 1);
});

test("a period not yet closed is marked in its label", () => {
  const p = (id) => resolvePeriod(W, id);
  assert.equal(p("q2").label, "Q2 · May to Jul 2025");
  assert.equal(p("q3").label, "Q3 · Aug to Oct 2025, forecast");
  assert.equal(p("full").label, "Full year · Feb 2025 to Jan 2026, with forecast");
  assert.equal(p("todate").label, "Year to date · Feb 1 to Jul 31, 2025");
  assert.equal(p("202508").label, "Aug 2025 · forecast");
});

test("an as-of date inside a quarter makes it in progress, with forecast", () => {
  const w = { ...W, as_of: "2025-06-30" };
  assert.equal(resolvePeriod(w, "q2").label, "Q2 · May to Jul 2025, in progress, with forecast");
});

test("an unknown id falls back to the full year", () => {
  assert.equal(resolvePeriod(W, "nope").id, "full");
  assert.equal(resolvePeriod(W, undefined).id, "full");
});

test("year to date and full year give back the cell's own figures, for every volume and money cell", () => {
  for (const row of funnel.rows) {
    for (const id of ["mqls", "opportunities_created", "won_deals", "bookings", "average_deal"]) {
      const c = row.cells[id];
      const ytd = periodValues(row.cells, stage(id), resolvePeriod(W, "todate"));
      const full = periodValues(row.cells, stage(id), resolvePeriod(W, "full"));
      assert.equal(ytd.value, c.actual, `${row.id} ${id} actual`);
      assert.equal(ytd.plan, c.plan_to_date, `${row.id} ${id} plan to date`);
      assert.equal(full.value, c.actual, `${row.id} ${id} full actual`);
      assert.equal(full.forecast, c.forecast, `${row.id} ${id} forecast`);
      assert.equal(full.plan, c.plan, `${row.id} ${id} plan`);
    }
  }
});

test("the months add up to the cell's own figures wherever the plan is present (no disagreement hidden)", () => {
  for (const row of hierarchyView(funnel).rows) {
    for (const id of ["mqls", "opportunities_created", "won_deals", "bookings"]) {
      const c = row.cells[id];
      if (!c.monthly) continue;
      const full = periodValues(row.cells, stage(id), { ...resolvePeriod(W, "full"), kind: "span" });
      const near = (a, b) => Math.abs(a - b) <= 1e-6 * Math.max(1, Math.abs(b)) + 1;
      if (c.actual !== null) assert.ok(near(full.value, c.actual), `${row.id} ${id} actual ${full.value} ${c.actual}`);
      if (c.forecast !== null) assert.ok(near(full.forecast, c.forecast), `${row.id} ${id} forecast`);
      if (c.plan !== null) assert.ok(near(full.plan, c.plan), `${row.id} ${id} plan ${full.plan} ${c.plan}`);
      const ytd = periodValues(row.cells, stage(id), { ...resolvePeriod(W, "todate"), kind: "span" });
      if (c.plan_to_date !== null) assert.ok(near(ytd.plan, c.plan_to_date), `${row.id} ${id} plan to date ${ytd.plan} ${c.plan_to_date}`);
    }
  }
});

test("a closed quarter is its closed months added: actual, plan, no forecast", () => {
  const c = cells("Enterprise");
  const m = c.bookings.monthly;
  const q2 = periodValues(c, stage("bookings"), resolvePeriod(W, "q2"));
  assert.equal(q2.value, m[3].actual + m[4].actual + m[5].actual);
  assert.equal(q2.plan, m[3].plan + m[4].plan + m[5].plan);
  assert.equal(q2.forecast, null);
  assert.equal(q2.open, false);
});

test("a quarter ahead is its forecast, with the plan of its months; its figure is the forecast", () => {
  const c = cells("Enterprise");
  const m = c.bookings.monthly;
  const q3 = periodValues(c, stage("bookings"), resolvePeriod(W, "q3"));
  assert.equal(q3.value, null);
  assert.equal(q3.forecast, m[6].forecast + m[7].forecast + m[8].forecast);
  assert.equal(q3.plan, m[6].plan + m[7].plan + m[8].plan);
  assert.equal(q3.open, true);
});

test("a period with one month of plan missing has no plan, and says so (null is not zero)", () => {
  const c = structuredClone(cells("Enterprise"));
  c.won_deals.monthly[3].plan = null;
  const q2 = periodValues(c, stage("won_deals"), resolvePeriod(W, "q2"));
  assert.equal(q2.plan, null);
  assert.ok(q2.value > 0);
  const q1 = periodValues(c, stage("won_deals"), resolvePeriod(W, "q1"));
  assert.notEqual(q1.plan, null);
});

test("a rate keeps the year's figure in a sub-year period and is marked as such", () => {
  const c = cells("Enterprise/Marketing");
  const q2 = periodValues(c, stage("win_rate"), resolvePeriod(W, "q2"));
  assert.equal(q2.fy, true);
  assert.equal(q2.plan, c.win_rate.plan);
  assert.equal(periodValues(c, stage("win_rate"), resolvePeriod(W, "full")).fy, false);
});

test("an average deal is the period's bookings over its won deals, never an average of monthly averages", () => {
  const c = cells("Mid-Market");
  const q2 = periodValues(c, stage("average_deal"), resolvePeriod(W, "q2"));
  const b = periodValues(c, stage("bookings"), resolvePeriod(W, "q2"));
  const w = periodValues(c, stage("won_deals"), resolvePeriod(W, "q2"));
  assert.equal(q2.value, b.value / w.value);
  assert.equal(q2.plan, b.plan / w.plan);
  assert.equal(q2.fy, false);
});

test("an average deal with no won deals in the period has no figure", () => {
  const c = structuredClone(cells("Enterprise"));
  for (const k of [3, 4, 5]) { c.won_deals.monthly[k].actual = 0; }
  const q2 = periodValues(c, stage("average_deal"), resolvePeriod(W, "q2"));
  assert.equal(q2.value, null);
});

test("the hash words: the full year is the rest state, year to date keeps its old word, others say period", () => {
  assert.deepEqual(periodWord("full"), []);
  assert.deepEqual(periodWord("todate"), ["todate"]);
  assert.deepEqual(periodWord("q2"), ["period", "q2"]);
  assert.deepEqual(periodWord("202506"), ["period", "202506"]);
  assert.equal(readPeriodWord(["period", "q2"], 0, W), 1);
  assert.equal(readPeriodWord(["period", "zzz"], 0, W), 0);
});

test("the hierarchy view keeps one order's rows", () => {
  const seg = hierarchyView(funnel, "segment");
  const grp = hierarchyView(funnel, "source_group");
  assert.ok(seg.rows.every((r) => r.hierarchy === "segment"));
  assert.ok(grp.rows.every((r) => r.hierarchy === "source_group"));
  assert.equal(hierarchyView(funnel).rows.length, seg.rows.length);
  for (const h of ["source_group-source-segment", "source-segment", "segment-source"]) {
    assert.ok(hierarchyView(funnel, h).rows.every((r) => r.hierarchy === h), h);
  }
});

test("the hierarchy view stops at the depth of the chips in use", () => {
  const depthOf = (view, r) => (r.parent === null ? 0 : 1 + depthOf(view, view.rows.find((x) => x.id === r.parent)));
  for (const [h, depth] of [["segment", 1], ["segment", 2], ["source_group", 2], ["source-segment", 1], ["segment-source", 2]]) {
    const view = hierarchyView(funnel, h, depth);
    assert.ok(view.rows.length > 1 && view.rows.every((r) => depthOf(view, r) <= depth), `${h} ${depth}`);
    assert.equal(Math.max(...view.rows.map((r) => depthOf(view, r))), depth, `${h} ${depth}`);
  }
  assert.equal(hierarchyView(funnel, "segment", 1).rows.length, 1 + 3);
  assert.equal(hierarchyView(funnel, "segment").rows.length, 40);
  assert.equal(hierarchyView(funnel, "source_group").rows[0].id, "group:total");
});
