// Headings, legends, captions, tooltips and empty states are terse operator labels, never clauses or instructions.
import { test } from "node:test";
import assert from "node:assert/strict";
import { docs } from "./drawer-sweep.js";
import { overviewHtml, overviewDrawerHtml } from "./overview-view.js";
import { drawerFor } from "./overview-model.js";
import { renderTable, ui, drawerModel, drawerHtml } from "./drawer.js";
import { drawerFor as funnelDrawerFor } from "./funnel-model.js";
import { resolvePeriod, hierarchyView } from "./period-model.js";
import { dealsHtml, checksHtml, assumptionsHtml } from "./views.js";
import { emptyDeals } from "./deals-model.js";

const { doc } = docs[0];

test("the Pipeline page is titled as the sidebar names it", () => {
  ui.page = emptyDeals();
  ui.table = {};
  assert.match(dealsHtml(doc), /<h1>Pipeline<\/h1>/);
});

test("the Checks subtitle is a count label", () => {
  assert.match(checksHtml(doc), /<p class="small"[^>]*>\d+ independent source comparisons<\/p>/);
});

test("the Overview's reconciliation warning is a label", () => {
  const off = structuredClone(doc);
  off.history.bridges[0].bridge.closing.face_cents += 123456;
  assert.ok(overviewHtml(off).includes("Closing balance unreconciled"), "off by a figure");
  assert.ok(!overviewHtml(doc).includes("Closing balance unreconciled"), "ties");
});

test("the burn-up footer is one label line linking to Forecast accuracy", () => {
  assert.match(overviewHtml(doc, { accuracyHref: "scorecard.html" }), /<div class="ov-sub">No forecast range shown · Past misses: <a href="scorecard\.html">Forecast accuracy<\/a><\/div>/);
});

test("empty states in the forecast drawers are labels", () => {
  const four = (id) => overviewDrawerHtml(drawerFor(doc, id));
  assert.ok(four("wf:new").includes("No records: deals not yet created"));
  assert.ok(four("wf:reopen").includes("Group estimate: no deal rows"));
});

test("the forecast composition names the booked part Booked", () => {
  const f = drawerFor(doc, "tile:forecast");
  assert.equal(f.boxes[0].label, "Booked");
});

test("drawer chart captions do not instruct the reader to click", () => {
  const month = overviewDrawerHtml(drawerFor(doc, "month:2025-03"));
  assert.ok(month.includes("$M vs plan") && !/Click a month/i.test(month));
  const week = overviewDrawerHtml(drawerFor(doc, [...overviewHtml(doc).matchAll(/data-ov="(open:[^"]+)"/g)][0][1]));
  assert.ok(!/click any week|click a bar/i.test(week));
  const fc = overviewDrawerHtml(drawerFor(doc, "tile:forecast"));
  assert.ok(fc.includes("Tick: plan") && !/click to open|Click a dot/i.test(fc));
});

test("a table with no matching rows says so in a label", () => {
  const t = drawerFor(doc, "wf:booked").table.table;
  ui.table = { filters: { segment: ["enterprise"], source: ["paid"] } };
  const html = renderTable(t, "drawer");
  ui.table = {};
  assert.match(html, /<div class="fempty">No matching deals <button/);
});

test("a page-filter chip carries a short tooltip", () => {
  const funnel = doc.funnel;
  const period = resolvePeriod(funnel.window, "full");
  const grid = hierarchyView(funnel, "segment");
  const row = grid.rows.find((r) => r.level === "total");
  const stage = funnel.stages.find((s) => s.id === "win_rate");
  const drawer = funnelDrawerFor(row, stage.id, { evidence: new Set(), grid: new Set() }, grid);
  const filters = { segment: ["Enterprise"] };
  const html = drawerHtml(drawer, drawerModel(doc, grid, drawer, { row, stage, period, filters }));
  assert.match(html, /<span class="chip fixed" title="Page-level filter">/);
});

test("on the All segments tab no two rows share a name and sublabel; each sublabel names its segment", () => {
  for (const { label, doc: d } of docs) {
    ui.segment = "Total";
    ui.small = true;
    ui.active = null;
    const html = assumptionsHtml(d);
    ui.small = false;
    ui.segment = null;
    const rows = [...html.matchAll(/<span class="nm[^"]*">([^<]*)<\/span>[\s\S]*?<span class="imeta">([^<]*)<\/span>/g)].map((m) => `${m[1]} / ${m[2]}`);
    assert.ok(rows.length > 10, `${label} rows`);
    assert.deepEqual(rows.filter((r, i) => rows.indexOf(r) !== i), [], label);
    assert.ok(/ · /.test(rows[0].split(" / ")[1]), `${label} first row names its segment`);
  }
});
