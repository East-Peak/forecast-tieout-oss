// The rate drawers as a reader sees them: how the deals resolved, the segment by source grid, the strongest and weakest lane.
import { test } from "node:test";
import assert from "node:assert/strict";
import { docs, visibleBlocks } from "./drawer-sweep.js";
import { ui, drawerModel, drawerHtml } from "./drawer.js";
import { hierarchyView, resolvePeriod } from "./period-model.js";

const open = (doc, rowId, stageId, hierarchy = "segment", filters = {}) => {
  const grid = hierarchyView(doc.funnel, hierarchy);
  const row = grid.rows.find((r) => r.id === rowId);
  const stage = doc.funnel.stages.find((s) => s.id === stageId);
  const drawer = { kind: "figures" };
  ui.how = false;
  const model = drawerModel(doc, grid, drawer, { row, stage, period: resolvePeriod(doc.funnel.window, "todate"), filters });
  return { model, html: drawerHtml(drawer, model) };
};

test("the win rate drawer shows how the deals resolved: one bar, the unresolved part hatched, the counts under it", () => {
  const { html } = open(docs[0].doc, "total", "win_rate");
  assert.match(html, /How the deals resolved/);
  assert.match(html, /class="resolve"/);
  assert.equal([...html.matchAll(/class="part (won|lost|unresolved)"/g)].map((m) => m[1]).join(), "won,lost,unresolved");
  const counts = visibleBlocks(html).join(" | ");
  assert.match(counts, /Won \| 578 \| Lost \| 1,852 \| Unresolved \| 142/);
  assert.ok(!/<button[^>]*class="part/.test(html), "no list of those deals exists, so the parts are not controls");
  assert.ok(!/578 won, 1,852 lost/.test(html), "the counts are stated once");
});

test("every win rate drawer's bar adds up to the deals its row counts, for all three companies", () => {
  for (const { label, doc } of docs) {
    for (const row of hierarchyView(doc.funnel, "segment").rows) {
      const a = row.cells.win_rate.aggregate;
      const { model } = open(doc, row.id, "win_rate");
      if (!a || a.deals === 0) continue;
      assert.equal(model.rate?.resolution?.deals, a.deals, `${label} ${row.id}`);
    }
  }
});

test("a rate that is not a win rate has no resolution bar, and a row with no deals has none", () => {
  const { doc } = docs[0];
  assert.ok(!/How the deals resolved/.test(open(doc, "total", "sales_cycle_median").html));
  assert.ok(!/How the deals resolved/.test(open(doc, "Enterprise/Marketing/Paid", "win_rate").html));
});

// ---- the segment by source grid ----------------------------------------------------------------------------------

const laneButtons = (html, action) => [...html.matchAll(/<button[^>]*data-action="openlane"[^>]*>/g)].map((m) => m[0]).filter((b) => b.includes(action));
const buttons = (html, action) => laneButtons(html, action).filter((b) => !b.includes("lanefig"));

test("the win rate drawer for the total row has the grid: a cell button per lane with deals, a header button per segment and per source", () => {
  const { html, model } = open(docs[0].doc, "total", "win_rate");
  assert.match(html, /Win rate by segment and source/);
  const lanes = buttons(html, 'data-hierarchy="segment"');
  assert.equal(lanes.length, 3 + 19, "three segment headers and nineteen lanes with deals");
  assert.ok(lanes.some((b) => b.includes('data-row="Mid-Market/Marketing/Paid"') && b.includes('data-stage="win_rate"')));
  assert.equal(buttons(html, 'data-hierarchy="source-segment"').length, 7);
  assert.equal([...html.matchAll(/no deals/g)].length, 2);
  assert.ok(html.includes("62 won of 276"));
  assert.ok(html.includes('class="lc good'));
  assert.match(html, /class="lc bad thin"/);
  assert.equal(model.rate.grid.rows.length, 7);
});

test("the grid carries its legend as marks, not sentences, and the drawer keeps within its prose budget", () => {
  const { html } = open(docs[0].doc, "total", "win_rate");
  assert.match(html, /overall rate/);
  assert.match(html, /fewer than 20 resolved/);
  const prose = visibleBlocks(html.replace(/<details[\s\S]*?<\/details>/g, "")).filter((t) => t.split(/\s+/).filter((w) => /[A-Za-z]/.test(w) && !/\d/.test(w)).length >= 6);
  assert.ok(prose.every((b) => b.length <= 90), prose.join(" | "));
});

test("the sales cycle drawer's grid is in days, and a segment's drawer shows that segment's column alone, without a segment header", () => {
  const { doc } = docs[0];
  const cycle = open(doc, "total", "sales_cycle_median").html;
  assert.match(cycle, /Sales cycle by segment and source/);
  assert.ok(cycle.includes("76 d"));
  const seg = open(doc, "Mid-Market", "win_rate").html;
  assert.match(seg, /Win rate by source/);
  assert.equal(buttons(seg, 'data-hierarchy="segment"').length, 7, "seven lanes, no segment header");
});

test("a drawer opened on one lane has no grid, and MQL to opportunity keeps its drawer as it was", () => {
  const { doc } = docs[0];
  assert.ok(!/class="rategrid"/.test(open(doc, "Mid-Market/Marketing/Paid", "win_rate").html));
  assert.ok(!/class="rategrid"/.test(open(doc, "total", "mql_to_opportunity").html));
});

// ---- the strongest and weakest lane ------------------------------------------------------------------------------

test("under the estimate and plan, the strongest and weakest lane are figures that open their lane", () => {
  const { html } = open(docs[0].doc, "total", "win_rate");
  assert.ok(html.indexOf("Estimate") < html.indexOf("Strongest lane"));
  assert.ok(html.indexOf("Strongest lane") < html.indexOf("Weakest lane"));
  assert.ok(html.indexOf("Weakest lane") < html.indexOf("How the deals resolved"));
  const strong = laneButtons(html, 'data-row="Mid-Market/Marketing/Inbound"');
  assert.ok(strong.some((b) => b.includes('class="lanefig"')), "the figure is a button to that lane");
  assert.ok(visibleBlocks(html).includes("Mid-Market, 30.8%"));
  const weak = laneButtons(html, 'data-row="Enterprise/Sales/AE Self-Sourced"');
  assert.ok(weak.some((b) => b.includes('class="lanefig"')));
});

test("a drawer with fewer than two lanes of 20 resolved deals has neither figure", () => {
  const { html } = open(docs[0].doc, "Enterprise/Marketing/Events", "win_rate", "segment");
  assert.ok(!/Strongest lane|Weakest lane/.test(html));
  assert.ok(!/Strongest lane/.test(open(docs[0].doc, "total", "mql_to_opportunity").html));
});

// ---- the table the grid replaces -------------------------------------------------------------------------------------

test("the Source, Deals and rate table is gone where the grid shows the same rows, and stays where there is none", () => {
  const { doc } = docs[0];
  for (const [id, stage] of [["total", "win_rate"], ["Mid-Market", "win_rate"], ["total", "sales_cycle_median"]]) assert.ok(!/class="lanelist"/.test(open(doc, id, stage).html), `${id} ${stage}`);
  assert.match(open(doc, "Enterprise/Marketing/Events", "win_rate").html, /class="lanelist"/, "a drawer on one lane has no grid, so its table stays");
});

test("the notes beside the figures stay: the deals left out for having no source", () => {
  const html = open(docs[0].doc, "total", "win_rate").html;
  assert.ok(visibleBlocks(html).includes("67 deals with no source are left out."));
});
