// The Overview page's view model: headline, tiles, burn-up, waterfalls, weeks, walks, drawers, ties. Pure; no DOM.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { headline, tiles, burnUp, forecastWalk, walks, drawerFor, openDealsTie, plain, SHORT_CAUSE, dealResolver } from "./overview-model.js";

const doc = JSON.parse(readFileSync(new URL("./data/demand_limited_1.json", import.meta.url)));
import { fmtMillions as fmtM, fmtSignedMillions, fmtDate, variance } from "./model.js";
import { docs } from "./drawer-sweep.js";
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
  assert.equal(h.text, "New-business bookings: $12.20M forecast vs $13.57M plan, 10% behind");
  assert.equal(
    h.explanation,
    "Booked to date ahead of plan · August to January: $6.38M forecast vs $8.32M plan",
  );
});

test("a forecast above plan reads ahead, and booked behind with a stronger rest says so", () => {
  const h = headline(withFigures({ actual: 500e6, forecast: 1500e6, plan: 1357436600, planToDate: 525172192 }));
  assert.match(h.text, /: \$15\.00M forecast vs \$13\.57M plan, 11% ahead$/);
  assert.match(h.explanation, /^Booked to date behind plan · August to January: \$10\.00M forecast vs \$8\.32M plan$/);
});

test("both parts ahead, both behind, and on plan each read in their own words", () => {
  const ahead = headline(withFigures({ actual: 600e6, forecast: 1500e6, plan: 1357436600, planToDate: 525172192 }));
  assert.match(ahead.explanation, /^Booked to date ahead of plan · August to January: /);
  const behind = headline(withFigures({ actual: 400e6, forecast: 1000e6, plan: 1357436600, planToDate: 525172192 }));
  assert.match(behind.text, /, 26% behind$/);
  assert.match(behind.explanation, /^Booked to date behind plan · August to January: /);
  const on = headline(withFigures({ actual: 525172192, forecast: 1357436600, plan: 1357436600, planToDate: 525172192 }));
  assert.match(on.text, /, on plan$/);
  assert.match(on.explanation, /^Booked to date on plan · August to January: /);
});

test("no plan stated: the headline says so and gives no ratio", () => {
  const h = headline(withFigures({ actual: 582440000, forecast: 1219956147, plan: null, planToDate: null }));
  assert.equal(h.text, "New-business bookings: $12.20M forecast, no annual plan");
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
  assert.match(t[3].note, /^Plan left \$3\.74M$/);
  for (const x of t) assert.ok(x.tip.length > 20, `${x.id} has a rule on hover`);
});

test("the open-pipeline tile says plan met when nothing is left, and drops the plan when none is stated", () => {
  const met = structuredClone(doc.history.bridges);
  assert.ok(met.length === 2);
  const slim = { ...doc, funnel: { ...doc.funnel, rows: structuredClone(doc.funnel.rows.filter((r) => r.level === "total")) } };
  for (const m of slim.funnel.rows[0].cells.bookings.monthly) if (m.month >= "2025-08" && m.month <= "2025-10") m.plan = 0;
  assert.match(tiles(slim)[3].note, /^Plan met$/);
  for (const m of slim.funnel.rows[0].cells.bookings.monthly) m.plan = null;
  assert.equal(tiles(slim)[3].note, "No plan");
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
  assert.equal(jul.tip, "Jul 2025, closed · Booked in the month $0.61M, plan $1.38M");
  const aug = c.marks.find((m) => m.month === "2025-08");
  assert.equal(aug.tip, "Aug 2025, forecast · Forecast for the month $1.12M, plan $1.16M");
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

// ---- what the forecast is made of -----------------------------------------------------------------------

const forecastOf = (d) => d.funnel.rows.find((r) => r.level === "total").cells.bookings.forecast;
const planOf = (d) => d.funnel.rows.find((r) => r.level === "total").cells.bookings.plan;
const slimDoc = () => ({ ...doc, funnel: { ...doc.funnel, rows: structuredClone(doc.funnel.rows.filter((r) => r.level === "total")) }, forecast_composition: structuredClone(doc.forecast_composition) });

test("the forecast card is two walks that both end on the forecast: its four parts, and the plan with one step per segment", () => {
  const w = forecastWalk(doc);
  assert.deepEqual(w.columns.map((c) => c.id), ["booked", "open", "new", "reopen", "forecast", "plan", "gap:Enterprise", "gap:Mid-Market", "gap:SMB", "forecast"]);
  assert.deepEqual(w.columns.map((c) => c.label), ["Booked", "Open deals", "Future pipeline", "Lost deals reopening", "Forecast", "Plan", "Enterprise", "Mid-Market", "SMB", "Forecast"]);
  assert.deepEqual(w.columns.map((c) => c.text), ["$5.82M", "+$2.84M", "+$3.50M", "+$0.03M", "$12.20M", "$13.57M", "−$3.11M", "+$1.28M", "+$0.45M", "$12.20M"]);
  assert.deepEqual(w.walks.map((x) => [x.title, x.columns.length]), [["Booked to forecast", 5], ["Plan to forecast", 5]]);
  assert.deepEqual(w.walks.flatMap((x) => x.columns), w.columns);
  assert.deepEqual(w.columns.slice(6, 9).map((c) => [c.sub, c.tone]), [["Below plan", "behind"], ["Above plan", "ahead"], ["Above plan", "ahead"]]);
  assert.equal(w.columns[1].sub, "151 open deals, $7.50M face value");
  for (const c of w.columns) assert.ok(c.tip.length > 10 && c.aria.includes(c.label), c.id);
});

test("ties: the steps add up to the forecast, and the plan plus the segments' signed gaps is the forecast", () => {
  const w = forecastWalk(doc);
  const by = Object.fromEntries(w.columns.map((c) => [c.id, c]));
  assert.equal(by.booked.cents + by.open.cents + by.new.cents + by.reopen.cents, by.forecast.cents);
  assert.equal(by.forecast.cents, forecastOf(doc));
  assert.equal(by.plan.cents + sum(w.columns.filter((c) => c.kind === "gap").map((c) => c.signed)), by.forecast.cents);
  assert.equal(by.plan.cents, planOf(doc));
  assert.equal(w.columns.filter((c) => c.id === "unitemized").length, 0);
});

for (const { label, doc: d } of docs) {
  test(`${label}: each segment step is that segment's own forecast less its plan, and the steps land the plan on the forecast to the cent`, () => {
    const w = forecastWalk(d);
    const steps = w.columns.filter((c) => c.kind === "gap");
    const names = Object.keys(d.grid).filter((k) => k !== "Total");
    assert.deepEqual(steps.map((c) => c.label), names);
    for (const s of steps) {
      const g = d.grid[s.label];
      assert.equal(s.signed, g.forecast_cents - g.target_cents, s.label);
      assert.equal(s.signed, variance(g.gap_cents), "the document's own gap, in the screen's sign");
      assert.equal(s.text, fmtSignedMillions(s.signed));
      assert.equal(s.tone, s.signed < 0 ? "behind" : s.signed > 0 ? "ahead" : "neutral");
      assert.equal(s.segment, s.label);
    }
    const by = Object.fromEntries(w.columns.map((c) => [c.id, c]));
    assert.equal(sum(steps.map((s) => s.signed)), by.forecast.cents - by.plan.cents, "reconciles to the total gap");
    assert.equal(sum(steps.map((s) => s.signed)), variance(d.grid.Total.gap_cents));
    // the bars walk from the plan to the forecast: each starts where the one before ended, and moves the way its sign says
    let level = by.plan.cents;
    for (const s of steps) {
      assert.equal(s.from, level, s.label);
      level += s.signed;
      assert.equal(s.to, level, s.label);
      assert.equal(Math.sign(s.to - s.from), Math.sign(s.signed), `${s.label} ${s.text} moves with its sign`);
    }
    assert.equal(level, by.forecast.cents);
    const ends = w.walks.map((x) => x.columns.at(-1));
    assert.deepEqual(ends.map((c) => [c.label, c.cents, c.height, c.connOn]), [["Forecast", by.forecast.cents, ends[0].height, 0], ["Forecast", by.forecast.cents, ends[0].height, 0]], "one figure, drawn to one scale");
  });
}

test("a segment above plan and another below: the shortfall's bar goes down and the lead's goes up, each between its two levels, inside the box", () => {
  const w = forecastWalk(doc);
  const [ent, mm] = w.columns.filter((c) => c.kind === "gap");
  assert.ok(ent.to < ent.from, "a shortfall steps down from the plan");
  assert.ok(mm.to > mm.from, "a lead climbs");
  for (const c of [ent, mm]) {
    assert.ok(c.bottom >= 0 && c.bottom + c.height <= 100, c.id);
    assert.ok(c.labelBottom <= 100);
  }
  assert.ok(Math.abs(mm.bottom - ent.bottom) < 0.01, "the lead starts where the shortfall ended");
  assert.ok(ent.color !== mm.color, "short and ahead are drawn apart");
});

test("segments that do not add up to the total gap fall back to the one gap step, so the walk still lands on the forecast", () => {
  const d = structuredClone(slimDoc());
  d.grid = structuredClone(doc.grid);
  d.grid.Enterprise.gap_cents += 1;
  const w = forecastWalk(d);
  assert.deepEqual(w.columns.slice(4).map((c) => c.id), ["forecast", "plan", "gap", "forecast"]);
});

test("a forecast above plan reads Ahead of plan, drawn between plan and forecast", () => {
  const d = slimDoc();
  d.funnel.rows[0].cells.bookings.plan = 1100e6;
  const w = forecastWalk(d);
  const gap = w.columns.find((c) => c.id === "gap");
  assert.equal(gap.label, "Ahead of plan");
  assert.equal(gap.text, fmtSignedMillions(forecastOf(d) - 1100e6));
  assert.equal(gap.signed, forecastOf(d) - 1100e6);
  const forecast = w.columns.find((c) => c.id === "forecast");
  assert.ok(Math.abs(gap.bottom + gap.height - forecast.height) < 0.01, "the gap's top is the forecast");
  assert.equal(gap.tone, "ahead");
});

test("a forecast that does not equal the composition's parts shows the difference as its own column, so the walk still closes", () => {
  const d = slimDoc();
  d.forecast_composition.Total.from_open_deals_cents -= 500000;
  const w = forecastWalk(d);
  const rest = w.columns.find((c) => c.id === "unitemized");
  assert.equal(rest.cents, 500000);
  const by = Object.fromEntries(w.columns.map((c) => [c.id, c]));
  assert.equal(by.booked.cents + by.open.cents + by.new.cents + by.reopen.cents + rest.cents, by.forecast.cents);
});

test("the walk's geometry stays inside its box and its connectors sit at each running level", () => {
  const w = forecastWalk(doc);
  for (const c of w.columns) {
    assert.ok(c.bottom >= 0 && c.bottom + c.height <= 100, `${c.id} fits`);
    assert.ok(c.labelBottom <= 100);
  }
  const forecast = w.columns.find((c) => c.id === "forecast");
  const booked = w.columns[0];
  assert.ok(Math.abs(forecast.height / booked.height - forecastOf(doc) / 582440000) < 0.02);
  assert.equal(w.columns.at(-1).connOn, 0);
  assert.equal(w.columns[0].connOn, 1);
});

// ---- quarter walks ------------------------------------------------------------------------------------------

test("two walks, this quarter and next, from the document's bridges in its own order", () => {
  const [now, next] = walks(doc);
  assert.equal(now.title, "This quarter: May 1 to Jul 31");
  assert.equal(next.title, "Next quarter: Aug 1 to Oct 31");
  assert.equal(now.sub, "Open face value by CRM close date, change from Apr 30 to Jul 31");
  assert.deepEqual(now.columns.map((c) => c.id), ["opening", "new", "won", "lost", "close_date_out", "reopened", "closing"]);
  assert.deepEqual(now.columns.map((c) => c.text), ["$5.30M", "+$0.26M", "−$1.95M", "−$1.89M", "−$0.19M", "+$0.14M", "$1.67M"]);
  assert.equal(now.columns[4].label, "Close date moved out");
  assert.equal(now.columns[4].fullLabel, "Close date moved out of the quarter");
  assert.equal(now.columns[0].sub, "128 deals");
  assert.equal(now.columns[2].sub, "60 deals");
  assert.deepEqual(next.columns.map((c) => c.id), ["opening", "new", "lost", "close_date_in", "closing"]);
  assert.equal(next.columns.at(-1).label, "At Jul 31");
  assert.equal(next.columns.at(-1).sub, "123 deals");
});

test("the walk colors: totals gray (red for a closing balance past its quarter), won green, lost red, new and reopened blue, the rest orange", () => {
  const [now, next] = walks(doc);
  const color = (w) => Object.fromEntries(w.columns.map((c) => [c.id, c.color]));
  assert.deepEqual(color(now), { opening: "#8b9a92", new: "#4fa5c6", won: "#42c17e", lost: "#e23b37", close_date_out: "#f48d2f", reopened: "#4fa5c6", closing: "#e23b37" });
  assert.equal(color(next).closing, "#8b9a92");
  assert.equal(color(next).close_date_in, "#f48d2f");
});

test("ties: each walk's opening plus its causes (and what is unexplained) is its closing", () => {
  for (const w of walks(doc)) {
    const cents = (id) => w.columns.find((c) => c.id === id).cents;
    const causes = w.columns.filter((c) => c.kind === "step");
    assert.equal(cents("opening") + sum(causes.map((c) => c.signed)), cents("closing"), w.title);
    assert.equal(w.ties, true);
  }
  assert.ok(doc.history.bridges.every((b) => b.bridge.closes && b.bridge.unexplained.cents === 0));
});

test("causes the demo does not have are drawn in the document's order, and an unexplained remainder gets a column", () => {
  const d = { ...doc, history: { ...doc.history, bridges: structuredClone(doc.history.bridges) } };
  const b = d.history.bridges[1].bridge;
  b.causes.splice(1, 0, { cause: "amount_increased", label: "Amount increased", deals: 4, cents: 5000000 }, { cause: "amount_decreased", label: "Amount decreased", deals: 3, cents: -2000000 });
  b.closing.face_cents += 3000000;
  b.unexplained = { deals: 1, cents: 7000000 };
  b.closing.face_cents += 7000000;
  const next = walks(d)[1];
  assert.deepEqual(next.columns.map((c) => c.id), ["opening", "new", "amount_increased", "amount_decreased", "lost", "close_date_in", "unexplained", "closing"]);
  assert.equal(next.columns[2].color, "#f48d2f");
  assert.equal(next.columns.find((c) => c.id === "unexplained").text, "+$0.07M");
  assert.equal(next.ties, true);
  b.closing.face_cents += 1;
  assert.equal(walks(d)[1].ties, false);
});

test("a walk says what it adds: late deals in a closed quarter, and the plan beside the next one's forecast", () => {
  const [now, next] = walks(doc);
  assert.deepEqual(now.foot, []);
  assert.deepEqual(next.foot, ["Plan $3.74M · forecast $3.24M"]);
  const late = now.columns.at(-1);
  assert.deepEqual([late.sub, late.color], ["23 deals, past close date", "#e23b37"], "a quarter that has ended shows its leftover deals as a miss");
  assert.notEqual(next.columns.at(-1).color, "#e23b37");
  const d = { ...doc, history: { ...doc.history, bridges: structuredClone(doc.history.bridges) } };
  d.history.bridges[0].bridge.without_amount = { opening: 0, closing: 2, deals: ["a", "b"] };
  assert.match(walks(d)[0].foot.join(" "), /2 deals have no amount and are left out of the dollar figures/);
});

test("every walk column has a tip with its figures and rule, and a place to click", () => {
  const [now] = walks(doc);
  const won = now.columns.find((c) => c.id === "won");
  assert.equal(won.tip, "Won: 60 deals, −$1.95M");
  assert.equal(won.drawerId, "walk:0:won");
  assert.match(now.columns[0].tip, /^Opening: 128 deals, \$5\.30M at Apr 30[^\n]*$/);
  assert.ok(now.columns.every((c) => c.aria.includes(c.label)));
});

// ---- drawers ---------------------------------------------------------------------------------------------------

const box = (d, label) => d.boxes.find((b) => b.label === label)?.text;
const NO_LIST = "No deal list is available for this figure.";

test("the Booked drawer lists the closed-won deals, and they add up to the figure", () => {
  for (const id of ["tile:booked", "wf:booked"]) {
    const d = drawerFor(doc, id);
    assert.equal(d.title, "Booked: closed-won deals");
    assert.equal(d.table.sort.key, "amount");
    assert.equal(d.table.sort.dir, "desc");
    assert.equal(d.table.table.rows.length, doc.deals.closed_won.length);
    assert.equal(sum(d.table.table.rows.map((r) => r.cents)), doc.forecast_composition.Total.closed_to_date_cents);
    assert.equal(box(d, "Booked"), "$5.82M");
    assert.equal(box(d, "Listed deals"), "$5.82M");
    assert.equal(d.listed.ties, true);
  }
});

test("the won-deals tile lists the same deals, with the count against plan to date", () => {
  const d = drawerFor(doc, "tile:won");
  assert.equal(box(d, "Won deals"), "212");
  assert.equal(box(d, "Plan to date"), "140");
  assert.equal(d.table.table.rows.length, 212);
});

test("the open-deals drawer lists every open deal, and its expected bookings tie to the column within the document's tolerance", () => {
  const tie = openDealsTie(doc);
  assert.equal(tie.column, doc.forecast_composition.Total.from_open_deals_cents);
  assert.equal(tie.listed, sum(doc.deals.open.map((x) => x.expected_cents_fiscal_year)));
  assert.ok(Math.abs(tie.listed - tie.column) <= tie.tolerance, `${tie.listed} vs ${tie.column} within ${tie.tolerance}`);
  assert.ok(tie.tolerance < 1000, "the tolerance is a few cents a deal, not a loose bound");
  assert.equal(tie.ties, true);
  const wf = drawerFor(doc, "wf:open");
  assert.equal(wf.table.table.rows.length, 151);
  assert.equal(wf.table.sort.key, "expected");
  assert.equal(wf.table.sort.dir, "desc");
  assert.equal(box(wf, "Open deals"), "151");
  assert.equal(box(wf, "Face value"), "$7.50M");
  assert.equal(box(wf, "Expected bookings this fiscal year"), "$2.84M");
  assert.ok(!wf.table.table.columns.some((c) => c.key === "closed"), "the Open deals table is as it was");
  const f = drawerFor(doc, "tile:forecast");
  assert.equal(f.kind, "forecast");
  assert.equal(f.title, "Forecast $12.20M vs plan $13.57M");
  assert.deepEqual(f.boxes.map((b) => b.label), ["Booked", "From future pipeline", "Top 10 open deals"]);
  assert.equal(f.table.table.rows.length, 151);
  assert.deepEqual([f.table.sort.key, f.table.sort.dir], ["expected", "desc"]);
  const cols = f.table.table.columns.map((c) => c.key);
  assert.equal(cols[cols.indexOf("stage") + 1], "closed", "Close date follows Stage");
  assert.equal(f.table.table.columns.find((c) => c.key === "closed").label, "Close date");
  const late = f.table.table.rows.filter((r) => r.cells.closed.detail);
  assert.equal(late.length, doc.deals.open.filter((d) => d.close_date < doc.funnel.window.as_of).length);
  const one = f.table.table.rows[0];
  const deal = doc.deals.open.find((d) => d.id === one.id);
  assert.equal(one.cells.closed.text, fmtDate(deal.close_date, true));
  assert.equal(one.sort.closed, deal.close_date);
  const off = { ...doc, forecast_composition: { ...doc.forecast_composition, Total: { ...doc.forecast_composition.Total, from_open_deals_cents: doc.forecast_composition.Total.from_open_deals_cents + 5000 } } };
  assert.equal(openDealsTie(off).ties, false);
});

test("a month's drawer: closed gives booked, the gap to plan and deals won; a forecast month splits what the document splits", () => {
  const jul = drawerFor(doc, "month:2025-07");
  assert.equal(jul.title, "July 2025, closed");
  assert.deepEqual([box(jul, "Booked in the month"), box(jul, "Against plan"), box(jul, "Deals won")], ["$0.61M", "−$0.77M", "31"]);
  const aug = drawerFor(doc, "month:2025-08");
  assert.equal(aug.title, "August 2025, forecast");
  const book = doc.deal_forecast.open_book;
  const open = book.current_cents[0] + book.reopen_cents[0];
  assert.equal(box(aug, "Forecast for the month"), "$1.12M");
  assert.equal(box(aug, "From open deals"), fmtM(open));
  assert.equal(aug.table, null);
  assert.equal(aug.kind, "month");
  assert.equal(aug.month.deals.rows.length, 5);
});

test("a walk column's drawer has its cause, deals, dollars, the basis, the precedence and its deal list", () => {
  const d = drawerFor(doc, "walk:0:close_date_out");
  assert.equal(d.title, "Close date moved out of the quarter");
  assert.equal([...d.notes, ...d.method].some((n) => /`|bridge_precedence|amount_differs/.test(n)), false);
  assert.equal(box(d, "Deals"), "2");
  assert.equal(box(d, "Change in open face value"), "−$0.19M");
  assert.equal(box(d, "With amount change"), "0 deals, $0.00M");
  assert.ok(d.method.includes(plain(doc.history.bridge_basis.split(/\.\s+/)[0])) && !d.notes.includes(NO_LIST));
  assert.ok(d.method.some((n) => n.startsWith("Each deal's whole change goes to one cause")), "the tip's rule moved here");
  assert.deepEqual(d.notes, [], "no prose beside the figures");
  assert.equal(d.lists[0].listed.ties, true);
  assert.deepEqual(d.list.items.map((i) => i.cause), doc.history.bridge_precedence);
  assert.equal(d.list.items[3].label, "Close date moved out");
  assert.equal(d.list.current, "close_date_out");
  const open = drawerFor(doc, "walk:1:opening");
  assert.equal(box(open, "Open deals"), "9");
  assert.equal(box(open, "Face value"), "$1.41M");
  assert.ok(!drawerFor(doc, "walk:1:lost").boxes.some((b) => b.label === "With amount change"));
});

test("the other columns give their figures and the document's definition; a column with no deals says why", () => {
  const c = doc.forecast_composition.Total;
  const created = drawerFor(doc, "wf:new");
  assert.equal(box(created, "Future pipeline"), "$3.50M");
  assert.ok(created.method.includes(plain(c.definitions.from_future_pipeline_not_yet_created_cents)));
  assert.ok(!created.notes.includes(NO_LIST));
  assert.ok(drawerFor(doc, "wf:reopen").method.includes(plain(c.definitions.from_lost_deals_reopening_cents)));
  assert.ok(drawerFor(doc, "wf:reopen").method.includes("Deals open today are counted separately."), "the tip's second sentence moved here");
  assert.equal(drawerFor(doc, "wf:new").kind, "part");
  assert.equal(drawerFor(doc, "wf:reopen").kind, "part");
  for (const id of ["wf:gap", "wf:plan"]) {
    const gap = drawerFor(doc, id);
    assert.equal(gap.kind, "gap", id);
    assert.equal(gap.title, "Gap to plan");
    assert.deepEqual([box(gap, "Forecast"), box(gap, "Plan"), box(gap, "Gap")], ["$12.20M", "$13.57M", "−$1.37M"]);
    assert.ok(gap.method.some((n) => n.includes("Sum of the stated bookings lines")), "the plan's basis");
  }
  assert.equal(drawerFor(doc, "wf:forecast").kind, "forecast", "the Forecast column opens the Forecast drawer");
  assert.equal(drawerFor(doc, "wf:gap:Enterprise"), null, "a segment step goes to Plan assumptions, not to a drawer");
  const noPlan = withFigures({ actual: 1, forecast: 2, plan: null, planToDate: null });
  assert.equal(drawerFor(noPlan, "wf:plan"), null);
  assert.equal(drawerFor(doc, "wf:nonsense"), null);
  for (const id of ["week:2025-02-09", "open:2025-02-09", "week:1999-01-01"]) assert.equal(drawerFor(doc, id), null, `${id}: a retired drawer kind has none`);
});

test("the bridge definition the page footer carried is in every quarter-walk drawer's method", () => {
  for (const id of ["walk:0:opening", "walk:0:new", "walk:0:won", "walk:1:closing"]) {
    assert.match(drawerFor(doc, id).method.join(" "), /change in the balance of open face value with a CRM close date in the quarter, between two dates/i, id);
  }
  assert.match(drawerFor(doc, "walk:0:won").method.join(" "), /Opening deals that closed between the walk's two dates/);
});

// ---- readable words ----------------------------------------------------------------------------------------------

test("every cause in the precedence has a short label; an unknown cause keeps the document's own", () => {
  for (const code of doc.history.bridge_precedence) assert.ok(SHORT_CAUSE[code] && SHORT_CAUSE[code].length < 30, code);
  assert.equal(SHORT_CAUSE.amount_first_recorded, "Amount first recorded");
  const d = { ...doc, history: { ...doc.history, bridges: structuredClone(doc.history.bridges) } };
  d.history.bridges[1].bridge.causes.push({ cause: "brand_new_cause", label: "A cause from a later engine", deals: 1, cents: 0 });
  d.history.bridges[1].bridge.closing.face_cents += 0;
  const col = walks(d)[1].columns.find((c) => c.id === "brand_new_cause");
  assert.equal(col.label, "A cause from a later engine");
  assert.ok(col.tip.startsWith("A cause from a later engine:"));
  assert.ok(walks(doc)[0].columns[4].tip.startsWith("Close date moved out of the quarter:"));
});

test("plain prose: sentence case, no backticks, no field names", () => {
  assert.equal(plain("a change in balance (`bridge_precedence`): new, won"), "A change in balance: new, won.");
  assert.equal(plain("counted beside it (`amount_differs`), outside"), "Counted beside it, outside.");
  assert.equal(plain("the sum of `won_without_amount` rows."), "The sum of won without amount rows.");
  assert.equal(plain("each row carries a chance (win_probability_fiscal_year) of winning."), "Each row carries a chance of winning.");
});

test("no drawer prints a backtick or a field name", () => {
  const ids = [
    ...tiles(doc).map((t) => `tile:${t.id}`),
    ...burnUp(doc).marks.map((m) => m.id),
    ...forecastWalk(doc).columns.filter((c) => !c.segment).map((c) => `wf:${c.id}`),
    ...walks(doc).flatMap((w) => w.columns.map((c) => c.drawerId)),
  ];
  assert.ok(ids.length > 25);
  for (const id of ids) {
    const d = drawerFor(doc, id);
    for (const text of [...d.notes, ...d.boxes.map((b) => b.text), d.title, d.subtitle]) {
      assert.ok(!/`/.test(text) && !/\b[a-z]+_[a-z_]+\b/.test(text), `${id}: ${text}`);
    }
    for (const n of d.notes) assert.ok(/^[A-Z0-9$]/.test(n), `${id}: ${n}`);
  }
});

// ---- a missing plan is not a zero plan ----------------------------------------------------------------------------

const planMonths = (d) => d.funnel.rows[0].cells.bookings.monthly;

test("a stated zero plan reads as a dollar difference with no percentage; a missing one makes no comparison", () => {
  const zero = withFigures({ actual: 582440000, forecast: 1219956147, plan: 0, planToDate: 0, won: 212, wonPlanToDate: 0 });
  const h = headline(zero);
  assert.equal(h.text, "New-business bookings: $12.20M forecast vs $0.00M plan, $12.20M ahead");
  assert.match(h.explanation, /^Booked to date ahead of plan · August to January: \$6\.38M forecast vs \$0\.00M plan$/);
  assert.equal(tiles(zero)[0].delta, "+$5.82M vs plan to date");
  assert.equal(tiles(zero)[2].delta, "+212 vs plan to date");
  const missing = headline(withFigures({ actual: 582440000, forecast: 1219956147, plan: 1357436600, planToDate: null }));
  assert.match(missing.text, /10% behind$/);
  assert.equal(missing.explanation, "");
});

test("a month with no plan stops the cumulative plan line, and nothing is compared against it", () => {
  const d = withFigures({ actual: 582440000, forecast: 1219956147, plan: 1357436600, planToDate: 525172192 });
  for (const m of planMonths(d)) if (m.month >= "2025-10") m.plan = null;
  const c = burnUp(d);
  assert.equal(c.months.find((m) => m.month === "2025-09").cumPlan > 0, true);
  assert.equal(c.months.find((m) => m.month === "2025-10").cumPlan, null);
  assert.equal(c.lines.plan.length, 9);
  assert.equal(c.endLabels.some((l) => l.key === "plan"), false);
  const oct = c.marks.find((m) => m.month === "2025-10").tip;
  assert.match(oct, /plan no plan|no plan/);
  assert.ok(!/ahead by|behind by/.test(oct));
  d.monthly.Total.find((r) => r.month === "2025-10").target_cents = null;
  assert.equal(drawerFor(d, "month:2025-10").boxes.find((b) => b.label === "Against plan").text, "No plan");
});

test("a missing plan to date or won-deal plan says no plan in the drawers, not zero", () => {
  const d = withFigures({ actual: 582440000, forecast: 1219956147, plan: 1357436600, planToDate: null, won: 212, wonPlanToDate: null });
  assert.equal(drawerFor(d, "tile:won").boxes.find((b) => b.label === "Plan to date").text, "No plan");
  assert.equal(drawerFor(d, "wf:booked").boxes.find((b) => b.label === "Plan to date").text, "No plan");
});

test("a quarter whose plan is only partly stated has no plan, and says so", () => {
  const d = withFigures({ actual: 582440000, forecast: 1219956147, plan: 1357436600, planToDate: 525172192 });
  planMonths(d).find((m) => m.month === "2025-08").plan = null;
  assert.equal(tiles(d)[3].note, "No plan");
  assert.deepEqual(walks(d)[1].foot, ["No plan · forecast $3.24M"]);
});

// ---- a walk that does not reconcile says so -------------------------------------------------------------------

test("a forecast the parts do not explain shows an unexplained difference and says the walk is not reconciled", () => {
  const d = slimDoc();
  d.forecast_composition.Total.from_open_deals_cents -= 500000;
  const w = forecastWalk(d);
  assert.equal(w.reconciled, false);
  assert.equal(w.columns.find((c) => c.id === "unitemized").label, "Unexplained difference");
  assert.match(w.note, /leave \$0\.01M of the forecast unexplained/);
  assert.match(w.columns.find((c) => c.id === "forecast").tip, /leave \$0\.01M of the forecast unexplained/);
  assert.match(drawerFor(d, "wf:forecast").notes.join(" "), /of the forecast unexplained/);
  const ok = forecastWalk(doc);
  assert.equal(ok.reconciled, true);
  assert.equal(ok.note, "");
  assert.match(ok.columns.find((c) => c.id === "forecast").tip, /Booked to date plus/);
});

test("a year with nothing booked or forecast still draws, with no NaN", () => {
  const d = withFigures({ actual: 0, forecast: 0, plan: 0, planToDate: 0 });
  for (const m of planMonths(d)) Object.assign(m, { plan: 0, actual: m.actual === null ? null : 0, forecast: m.forecast === null ? null : 0 });
  const c = burnUp(d);
  const coords = [...c.lines.plan, ...c.lines.actual, ...c.lines.forecast, ...c.ticks.map((t) => [0, t.y])].flat().concat(c.marks.flatMap((m) => [m.x, m.y]), c.endLabels.map((l) => l.y));
  assert.ok(coords.every(Number.isFinite));
  assert.ok(c.ticks.length >= 2);
});

test("the reopening column says it is for deals already lost", () => {
  assert.equal(forecastWalk(doc).columns.find((c) => c.id === "reopen").sub, "Lost, then reopened and won");
});

test("plain removes only the document's own field aliases in parentheses", () => {
  assert.equal(plain("Excluded (not_booked)."), "Excluded (not booked).");
  assert.equal(plain("held in order (`bridge_precedence`), then rest"), "Held in order, then rest.");
  assert.equal(plain("a chance (win_probability_fiscal_year) of winning"), "A chance of winning.");
});

test("this and next quarter are the ones that fit the as-of date; any other bridges keep their own labels", () => {
  assert.deepEqual(walks(doc).map((w) => w.title.split(":")[0]), ["This quarter", "Next quarter"]);
  const d = { ...doc, funnel: { ...doc.funnel, window: { ...doc.funnel.window, as_of: "2025-03-15" } } };
  assert.deepEqual(walks(d).map((w) => w.title.split(":")[0]), ["FY2025 Q2", "FY2025 Q3"]);
  assert.equal(tiles(d).some((t) => t.id === "pipeline"), false);
  const mid = { ...doc, funnel: { ...doc.funnel, window: { ...doc.funnel.window, as_of: "2025-06-30" } } };
  assert.deepEqual(walks(mid).map((w) => w.title.split(":")[0]), ["This quarter", "Next quarter"]);
});

test("every forecast walk tooltip reads as product text: sentence case, no field names", () => {
  for (const col of forecastWalk(doc).columns) {
    assert.match(col.tip, /^[A-Z]/, `${col.id}: ${col.tip}`);
    assert.doesNotMatch(col.tip, /_|`| cents\b/, `${col.id}: ${col.tip}`);
  }
});

// ---- the deals behind the figures (schema 10) ---------------------------------------------------------------------

const A = doc.deals.closed_won[0];
const B = doc.deals.open[0];
const INDEXED = { id: "X1", segment: "SMB", source_lane: "segment=SMB;source=Events", status: "won", created: "2025-01-05", close_date: "2025-06-30", amount_cents: 45330000 };
/** The document as schema 9 had it: no lists, no index, no close dates on open deals. */
function withoutLists() {
  const d = { ...doc, history: structuredClone(doc.history), deals: { ...doc.deals, open: doc.deals.open.map(({ close_date, ...rest }) => rest) } };
  delete d.history.deal_index;
  for (const w of d.history.weeks) delete w.deals;
  for (const { bridge } of d.history.bridges) for (const c of [...bridge.causes, bridge.unexplained, bridge.opening, bridge.closing]) delete c.items;
  return d;
}
const rowsOf = (d) => d.lists.flatMap((l) => l.table.rows.map((r) => [l.title, r.id, r.cents]));

/** A small document shaped like the engine's schema 10 output: lists on some causes, ends and weeks, absent on others. */
function withDealLists() {
  const d = { ...doc, history: structuredClone(doc.history), deals: { ...doc.deals, open: doc.deals.open.map((x, i) => ({ ...x, close_date: i < 3 ? "2025-09-15" : "2025-12-01" })) } };
  const [now, next] = d.history.bridges;
  delete now.bridge.causes.find((c) => c.cause === "new").items;
  const won = now.bridge.causes.find((c) => c.cause === "won");
  Object.assign(won, { deals: 2, items: [{ id: A.id, cents: -150000000 }, { id: "X1", cents: -45330000 }] });
  const lost = now.bridge.causes.find((c) => c.cause === "lost");
  Object.assign(lost, { deals: 1, items: [{ id: "GHOST", cents: -188720000 }] });
  Object.assign(now.bridge.opening, { count: 1, face_cents: 530410000, items: [{ id: B.id, face_cents: 530410000 }] });
  Object.assign(now.bridge.closing, { count: 1, face_cents: 150000000, items: [{ id: "X1", face_cents: 149999999 }] });
  const w = d.history.weeks[1];
  Object.assign(w, {
    admissions: 2, admissions_cents: 78660000, admissions_without_amount: 0,
    won: 2, won_cents: 1000, won_without_amount: 1,
    lost: 0, lost_cents: 0, lost_without_amount: 0,
    deals: { admissions: [{ id: A.id, cents: 50000000 }, { id: "X1", cents: 28660000 }], won: [{ id: A.id, cents: 1000 }, { id: "GHOST", cents: null }], lost: [] },
  });
  d.history.deal_index = [INDEXED];
  d.history.deal_index_basis = "the deals the lists name that the deals block does not describe";
  return d;
}

test("one resolver describes a deal from the closed-won rows, the open rows or the index, and keeps what it cannot find", () => {
  const d = withDealLists();
  const find = dealResolver(d);
  assert.deepEqual([find(A.id).status, find(A.id).close, find(A.id).segment], ["won", A.closed, A.segment]);
  assert.deepEqual([find(B.id).status, find(B.id).close], ["open", "2025-09-15"]);
  assert.deepEqual([find("X1").status, find("X1").close, find("X1").source_lane], ["won", "2025-06-30", INDEXED.source_lane]);
  assert.deepEqual(find("GHOST"), { id: "GHOST", described: false });
  assert.equal(dealResolver(withoutLists())(B.id).close, null, "schema 9 open rows have no close date");
});

test("a cause's drawer lists its deals with their signed figures, and says when they add up to the figure", () => {
  const d = drawerFor(withDealLists(), "walk:0:won");
  assert.equal(d.lists.length, 1);
  assert.deepEqual(d.lists[0].table.rows.map((r) => [r.id, r.cents]), [[A.id, -150000000], ["X1", -45330000]]);
  assert.equal(d.lists[0].listed.cents, -195330000);
  assert.ok(!d.notes.includes(NO_LIST));
  assert.equal(d.lists[0].line, "", "a list that ties says nothing");
  assert.equal(d.lists[0].table.rows[1].cells.status.text, "Won");
});

test("a deal found nowhere is listed under its id and says it is not described", () => {
  const d = drawerFor(withDealLists(), "walk:0:lost");
  const row = d.lists[0].table.rows[0];
  assert.equal(row.id, "GHOST");
  assert.deepEqual([row.cells.status.text, row.cells.status.detail], ["Unknown", "Not described in this document"]);
  assert.equal(row.cents, -188720000);
});

test("the two ends list their deals by face value; a list that does not add up shows the difference", () => {
  const open = drawerFor(withDealLists(), "walk:0:opening");
  assert.equal(open.lists[0].table.rows[0].id, B.id);
  assert.equal(open.lists[0].line, "");
  const close = drawerFor(withDealLists(), "walk:0:closing");
  assert.equal(close.lists[0].listed.ties, false);
  assert.ok(close.lists[0].warn && close.lists[0].line.includes("$1.50M") && close.lists[0].line.includes("a difference of $0.01."), close.lists[0].line);
  assert.ok(!close.notes.includes(NO_LIST));
});

test("a cause without a list keeps the old line, in the same document", () => {
  const d = drawerFor(withDealLists(), "walk:0:new");
  assert.ok(d.notes.includes(NO_LIST));
  assert.deepEqual(d.lists, []);
});

test("the pipeline tile lists the open deals whose close date is in the quarter, and shows both figures when they differ", () => {
  const d = withDealLists();
  const listed = doc.deals.open.slice(0, 3);
  const cents = listed.reduce((a, x) => a + x.amount_cents, 0);
  const out = drawerFor(d, "tile:pipeline");
  assert.deepEqual(out.lists[0].table.rows.map((r) => r.id).sort(), listed.map((x) => x.id).sort());
  assert.equal(out.lists[0].listed.cents, cents);
  assert.equal(out.lists[0].listed.ties, false);
  const line = out.lists[0].line;
  assert.equal(out.lists[0].warn, true);
  assert.ok(line.includes(fmtM(cents)) && line.includes("$4.73M") && /a difference of/.test(line), line);
  d.history.bridges[1].bridge.closing.face_cents = cents;
  d.history.bridges[1].bridge.closing.count = 3;
  const same = drawerFor(d, "tile:pipeline");
  assert.equal(same.lists[0].listed.ties, true);
  assert.equal(same.lists[0].line, "");
  assert.ok(!same.notes.includes(NO_LIST));
});

test("the pipeline tile keeps its old drawer where the open rows carry no close date", () => {
  const d = drawerFor(withoutLists(), "tile:pipeline");
  assert.deepEqual(d.lists, []);
  assert.ok(d.notes.includes(NO_LIST));
});

test("the pipeline tile names the deals with outside the segments and sources the forecast covers when they account for the difference exactly", () => {
  const d = withDealLists();
  const cents = doc.deals.open.slice(0, 3).reduce((a, x) => a + x.amount_cents, 0);
  const closing = d.history.bridges[1].bridge.closing;
  Object.assign(closing, { count: 4, face_cents: cents + 777, items: [{ id: "L1", face_cents: 777 }] });
  d.history.bridges[1].population.closing.without_lane_ids = ["L1"];
  const note = drawerFor(d, "tile:pipeline").lists[0].line;
  assert.ok(note && note.includes("L1") && note.includes("leaves them out"), note);
  closing.face_cents += 1;
  assert.ok(!drawerFor(d, "tile:pipeline").lists[0].line.includes("outside the segments and sources the forecast covers"));
});

// The same ties against the committed document, which carries the lists: they fail, not skip, if the lists go missing.

test("real document: every cause and both ends list deals that add up to their figures", () => {
  doc.history.bridges.forEach((q, i) => {
    for (const c of [...q.bridge.causes, { cause: "unexplained", ...q.bridge.unexplained }].filter((x) => x.items)) {
      const d = drawerFor(doc, `walk:${i}:${c.cause}`);
      if (!d) continue;
      assert.equal(d.lists[0].listed.ties, true, `${i} ${c.cause}`);
      assert.equal(d.lists[0].listed.cents, c.cents);
    }
    for (const end of ["opening", "closing"]) {
      const d = drawerFor(doc, `walk:${i}:${end}`);
      assert.equal(d.lists[0].listed.ties, true, `${i} ${end}`);
      assert.equal(d.lists[0].listed.cents, q.bridge[end].face_cents);
    }
  });
});

test("real document: every id the lists name is described, in the deals block or the index, and never in both", () => {
  const find = dealResolver(doc);
  const ids = new Set([...doc.history.weeks.flatMap((w) => Object.values(w.deals).flat().map((i) => i.id)), ...doc.history.bridges.flatMap((q) => [...q.bridge.causes, q.bridge.unexplained, q.bridge.opening, q.bridge.closing].flatMap((c) => c.items.map((i) => i.id)))]);
  for (const id of ids) assert.equal(find(id).described !== false, true, id);
  const block = new Set([...doc.deals.closed_won, ...doc.deals.open].map((x) => x.id));
  for (const x of doc.history.deal_index) assert.equal(block.has(x.id), false, x.id);
});

test("real document: the pipeline tile lists open deals whose close date is in the quarter, its total tying to the tile or showing the difference", () => {
  const d = drawerFor(doc, "tile:pipeline");
  assert.equal(d.lists.length, 1);
  const closing = doc.history.bridges[1].bridge.closing.face_cents;
  assert.equal(d.lists[0].listed.ties, d.lists[0].listed.cents === closing);
});

test("every list of deals is one line a deal: five columns, the amount last, segment a filter, the full amount wording on hover", () => {
  const d = withDealLists();
  const tables = ["walk:0:won", "walk:0:opening", "tile:pipeline"].flatMap((id) => drawerFor(d, id).lists.map((l) => [id, l.table]));
  assert.ok(tables.length >= 3);
  for (const [id, t] of tables) {
    assert.deepEqual(t.columns.map((c) => c.key), ["id", "source", "status", "closed", "amount"], id);
    assert.equal(t.columns.at(-1).label, "Amount", id);
    assert.equal(t.columns.at(-1).align, "r", id);
    assert.ok(t.columns.at(-1).hint.length > 6, id);
    assert.ok(t.fields.some((f) => f.id === "segment"), id);
    assert.ok(t.rows.every((r) => !r.cells.segment), id);
  }
  assert.equal(drawerFor(d, "walk:0:won").lists[0].table.columns.at(-1).hint, "Change in open face value");
});

test("a quarter walk says deals closed between the walk's two dates, not during the named quarter", async () => {
  const src = await (await import("node:fs/promises")).readFile(new URL("./overview-model.js", import.meta.url), "utf8");
  assert.ok(!src.includes("closed during the quarter"));
  assert.ok(src.includes("closed between the walk's two dates"));
});

test("the booked label sits above both lines at the as-of month, in every company, so it never lies on a line", () => {
  for (const [file, behind] of [["demand_limited_1.json", false], ["capacity_constrained_9.json", true], ["demand_limited_4.json", true]]) {
    const c = burnUp(JSON.parse(readFileSync(new URL(`./data/${file}`, import.meta.url))));
    const label = c.endLabels.find((l) => l.key === "booked");
    const month = c.months.filter((m) => m.closed).at(-1);
    const mark = c.marks.find((m) => m.month === month.month);
    assert.equal(month.cumActual < month.cumPlan, behind, file);
    if (behind) assert.ok(label.y < mark.y - 8, `${file}: the label clears the plan line above the booked point`);
    else assert.equal(label.y, mark.y - 8, file);
  }
});

// ---- operator labels: short noun phrases -----------------------------------------------------------------

test("the forecast parts are named Open deals and Future pipeline in the walk, its drawers and the sub-label", () => {
  assert.equal(drawerFor(doc, "wf:open").title, "Open deals");
  assert.equal(drawerFor(doc, "wf:new").title, "Future pipeline");
  assert.equal(forecastWalk(doc).columns.find((c) => c.id === "new").sub, "Not yet created");
  assert.equal(drawerFor(doc, "wf:reopen").title, "Lost deals reopening");
});


test("segments whose own forecast, plan and gap disagree are not drawn, even when the gaps still add up", () => {
  const d = structuredClone(doc);
  d.grid.Enterprise.gap_cents += 10000000;
  d.grid.SMB.gap_cents -= 10000000;
  assert.deepEqual(forecastWalk(d).columns.filter((c) => c.kind === "gap").map((c) => c.id), ["gap"]);
});

test("an unexplained remainder names its direction, and a cent of it is not written as nothing", () => {
  const off = (cents) => {
    const d = structuredClone(doc);
    d.forecast_composition.Total.from_open_deals_cents -= cents;
    const w = forecastWalk(d);
    return { rest: w.columns.find((c) => c.id === "unitemized"), note: w.note };
  };
  assert.deepEqual([off(1).rest.text, off(1).rest.sub], ["+$0.01", "In the forecast, not in the parts"]);
  assert.match(off(1).note, /^The parts leave \$0\.01 of the forecast unexplained\.$/);
  assert.deepEqual([off(-10000000).rest.text, off(-10000000).rest.sub], ["−$0.10M", "In the parts, not in the forecast"]);
  assert.match(off(-10000000).note, /^The parts exceed the forecast by \$0\.10M\.$/);
});
