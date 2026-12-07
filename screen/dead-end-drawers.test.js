// The Funnel's MQL-to-opportunity, sales cycle and win rate drawers on a row or source that used to end at two figures and Method.
import { test } from "node:test";
import assert from "node:assert/strict";
import { docs, visibleBlocks } from "./drawer-sweep.js";
import { ui, drawerModel, drawerHtml } from "./drawer.js";
import { hierarchyView, resolvePeriod, periodValues } from "./period-model.js";
import { drawerFor } from "./funnel-model.js";
import { conversionBySource } from "./conversion-model.js";
import { cycleDeals } from "./cycle-deals-model.js";
import { filteredView } from "./filter-model.js";

const { doc } = docs[0];
const funnel = doc.funnel;
const stageOf = (id) => funnel.stages.find((s) => s.id === id);
const known = { evidence: new Set([...Object.keys(doc.evidence_by_item ?? {}), ...Object.keys(doc.scenario_by_item ?? {})]), grid: new Set() };

const open = (rowId, stageId, { hierarchy = "segment", period = "todate", filters = {} } = {}) => {
  const grid = hierarchyView(funnel, hierarchy);
  const row = grid.rows.find((r) => r.id === rowId);
  const stage = stageOf(stageId);
  const drawer = drawerFor(row, stageId, known);
  ui.how = false;
  const p = resolvePeriod(funnel.window, period);
  const model = drawerModel(doc, grid, drawer, { row, stage, period: p, filters });
  return { row, stage, period: p, model, html: drawerHtml(drawer, model) };
};
const cellOf = (row, id, period) => periodValues(row.cells, stageOf(id), period).value ?? 0;
const sum = (list) => list.reduce((n, x) => n + x, 0);
const PAID = "Enterprise/Marketing/Paid";

// ---- Conversion by source ------------------------------------------------------------------------------------------

test("the total row: a row per source, MQLs descending, each on opportunities created over MQLs", () => {
  const { row, stage, period } = open("total", "mql_to_opportunity");
  const v = conversionBySource(funnel, row, stage, period);
  assert.equal(v.title, "Conversion by source");
  assert.deepEqual(v.rows.map((r) => r.name), ["Paid", "Inbound", "Events", "Unknown", "ABM", "BDR Outbound", "AE Self-Sourced", "Partner"].map((n) => (n === "Unknown" ? "No source recorded" : n)));
  const paid = v.rows[0];
  assert.deepEqual([paid.mqls, paid.opportunities], [1330, 288]);
  assert.equal(paid.rate, 288 / 1330);
  assert.deepEqual(v.rows.map((r) => r.mqls), [...v.rows.map((r) => r.mqls)].sort((a, b) => b - a));
});

test("sources with no MQLs show a dash and no dot; they still count their opportunities", () => {
  const { row, stage, period } = open("total", "mql_to_opportunity");
  const v = conversionBySource(funnel, row, stage, period);
  const bdr = v.rows.find((r) => r.name === "BDR Outbound");
  assert.equal(bdr.mqls, 0);
  assert.equal(bdr.opportunities, 176);
  assert.equal(bdr.rate, null);
  assert.equal(bdr.text, "–");
  assert.equal(bdr.at, null);
});

test("per-source MQLs and opportunities add up to the row's own cells on every row above a single source, both periods", () => {
  for (const hierarchy of ["segment", "source_group", "source-segment"]) {
    const grid = hierarchyView(funnel, hierarchy);
    for (const row of grid.rows) {
      for (const pid of ["todate", "full"]) {
        const period = resolvePeriod(funnel.window, pid);
        const v = conversionBySource(funnel, row, stageOf("mql_to_opportunity"), period);
        if (!v) continue;
        assert.deepEqual(v.tie, { mqls: 0, opportunities: 0 }, `${hierarchy} ${row.id} ${pid}`);
        assert.equal(sum(v.rows.map((r) => r.mqls)), cellOf(row, "mqls", period));
        assert.equal(sum(v.rows.map((r) => r.opportunities)), cellOf(row, "opportunities_created", period));
      }
    }
  }
});

test("a single source has no source rows; a source group and a segment do", () => {
  const stage = stageOf("mql_to_opportunity");
  const period = resolvePeriod(funnel.window, "todate");
  const grid = hierarchyView(funnel, "segment");
  const at = (id) => conversionBySource(funnel, grid.rows.find((r) => r.id === id), stage, period);
  assert.equal(at(PAID), null);
  assert.ok(at("Enterprise/Marketing").rows.length > 1);
  assert.ok(at("Enterprise").rows.length > 1);
});

test("the axis starts at zero and ends at the next ten above the largest conversion; each dot sits at its share of it", () => {
  const { row, stage, period } = open("total", "mql_to_opportunity");
  const v = conversionBySource(funnel, row, stage, period);
  const top = Math.max(...v.rows.map((r) => r.rate ?? 0)) * 100;
  assert.equal(v.axis.max, (Math.floor(top / 10) + 1) * 10);
  assert.equal(v.axis.ticks[0].text, "0%");
  const paid = v.rows[0];
  assert.equal(paid.at, ((paid.rate * 100) / v.axis.max) * 100);
});

test("each row opens its source's MQL-to-opportunity cell; a segment's rows are its own lanes, the total's the source-first rows", () => {
  const { row, stage, period } = open("total", "mql_to_opportunity");
  const v = conversionBySource(funnel, row, stage, period);
  assert.deepEqual(v.rows[0].target, { hierarchy: "source-segment", row: "source-segment:Paid" });
  const seg = open("Mid-Market", "mql_to_opportunity");
  const w = conversionBySource(funnel, seg.row, seg.stage, seg.period);
  assert.deepEqual(w.rows.find((r) => r.name === "Paid").target, { hierarchy: "segment", row: "Mid-Market/Marketing/Paid" });
});

test("the column is labeled by the period it counts: actual to date, since the headline rate is a model's", () => {
  const { row, stage } = open("total", "mql_to_opportunity");
  assert.equal(conversionBySource(funnel, row, stage, resolvePeriod(funnel.window, "todate")).caption, "Actual to date");
  assert.equal(conversionBySource(funnel, row, stage, resolvePeriod(funnel.window, "full")).caption, "Actual to date");
});

test("under a page filter the rows are the selection's own and still add up", () => {
  const filters = { segment: ["Enterprise"] };
  const { row, stage, period } = open("total", "mql_to_opportunity", { filters });
  const v = conversionBySource(funnel, row, stage, period, filters);
  const own = filteredView(funnel, "segment", Infinity, filters).rows.find((r) => r.level === "total");
  assert.equal(sum(v.rows.map((r) => r.mqls)), cellOf(own, "mqls", period));
  assert.equal(sum(v.rows.map((r) => r.opportunities)), cellOf(own, "opportunities_created", period));
});

test("the drawer: a section of source buttons on one labeled axis, a dash where there is no rate, no new sentence", () => {
  for (const [id, hierarchy] of [["total", "segment"], ["Enterprise", "segment"], ["Enterprise/Marketing", "segment"]]) {
    const { html } = open(id, "mql_to_opportunity", { hierarchy });
    assert.ok(html.includes("<h3>Conversion by source</h3>"), id);
    assert.ok(/data-action="openlane"[^>]*data-stage="mql_to_opportunity"/.test(html), id);
    assert.ok(html.includes('class="aaxis"') && html.includes("atick"), id);
  }
  const { html } = open("total", "mql_to_opportunity");
  assert.ok(html.includes("Actual to date"));
  const bdr = html.split("<button").find((b) => b.includes("BDR Outbound"));
  assert.ok(bdr.includes("–") && !bdr.includes("adot"), "a dash and no dot");
  const paid = html.split("<button").find((b) => b.includes(">Paid<"));
  assert.ok(paid.includes("adot") && paid.includes("21.7%"));
  assert.ok(visibleBlocks(html).includes("1,330"));
});

test("the Plan assumption link opens the source's assumption where there is one, and only for one source", () => {
  const paid = open(PAID, "mql_to_opportunity").html;
  assert.ok(paid.includes('data-action="item" data-item-id="mql_to_opportunity|source=Paid"'));
  assert.ok(visibleBlocks(paid).includes("Plan assumption"));
  assert.ok(!paid.includes("Conversion by source"));
  assert.ok(!open("total", "mql_to_opportunity").html.includes("Plan assumption"));
  assert.ok(!open("Enterprise/Sales/BDR Outbound", "mql_to_opportunity").html.includes("Plan assumption"), "no assumption for that source");
});

// ---- Won deals of a source's sales cycle -----------------------------------------------------------------------------

const LANE = "Mid-Market/Marketing/Inbound";

test("a lane's won deals, longest cycle first, from the won deals of the document", () => {
  const { row, stage, model } = open(LANE, "sales_cycle_median");
  const v = cycleDeals(doc, funnel, row);
  const mine = doc.deals.closed_won.filter((d) => d.source_lane === "segment=Mid-Market;source=Inbound");
  assert.ok(mine.length > 0);
  assert.equal(v.rows.length, mine.length);
  assert.deepEqual(v.rows.map((r) => r.cycle), [...v.rows.map((r) => r.cycle)].sort((a, b) => b - a));
  assert.equal(v.rows[0].id, [...mine].sort((a, b) => b.cycle_days - a.cycle_days)[0].id);
  assert.equal(model.cycleDeals.rows.length, mine.length);
  assert.equal(stage.id, "sales_cycle_median");
});

test("the caption is the won deals' own window, closed in the fiscal year to the as-of date: not the median's cohort", () => {
  const v = cycleDeals(doc, funnel, open(LANE, "sales_cycle_median").row);
  assert.equal(v.caption, "closed Feb 1 to Jul 31");
  assert.ok(!/created/.test(v.caption));
});

test("the table's header and rows: Opportunity, Created, Closed, Cycle days, Bookings; each id opens its deal", () => {
  const { html } = open(LANE, "sales_cycle_median");
  assert.ok(html.includes("<h3>Won deals</h3>"));
  for (const h of ["Opportunity", "Created", "Closed", "Cycle days", "Bookings"]) assert.ok(html.includes(`<div${h === "Opportunity" || h === "Created" || h === "Closed" ? "" : ' class="r"'}>${h}</div>`), h);
  assert.ok(/data-action="deal" data-deal-id="006/.test(html));
  assert.ok(html.includes("closed Feb 1 to Jul 31"));
});

test("a source without won deals says so in plain words", () => {
  const { html, model } = open(PAID, "sales_cycle_median");
  assert.deepEqual(model.cycleDeals.rows, []);
  assert.ok(visibleBlocks(html).includes("No won deals"));
  assert.ok(!html.includes('data-action="deal"'));
});

test("rows above a single source have no won-deal table", () => {
  assert.equal(open("Mid-Market", "sales_cycle_median").model.cycleDeals ?? null, null);
});

// ---- Win rate on a source with no deals --------------------------------------------------------------------------------

test("a source with no deals in the window says so", () => {
  const { html } = open(PAID, "win_rate");
  assert.ok(visibleBlocks(html).includes("No deals in window"));
  assert.ok(!visibleBlocks(open(LANE, "win_rate").html).includes("No deals in window"));
});
