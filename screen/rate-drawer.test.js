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
