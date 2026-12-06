// The rate drawers' lane figures: the scope a row stands for, how its deals resolved, and the segment by source grid. Pure; no DOM.
import { test } from "node:test";
import assert from "node:assert/strict";
import { docs } from "./drawer-sweep.js";
import { hierarchyView } from "./period-model.js";
import { rateScope, resolution } from "./rate-grid-model.js";

const view = (doc, h = "segment") => hierarchyView(doc.funnel, h);
const rowOf = (doc, id, h = "segment") => view(doc, h).rows.find((r) => r.id === id);

test("a row's scope is the segment and the sources it stands for, null where it is all of them", () => {
  const { doc } = docs[0];
  assert.deepEqual(rateScope(doc.funnel, rowOf(doc, "total")), { segments: null, sources: null });
  assert.deepEqual(rateScope(doc.funnel, rowOf(doc, "Enterprise")), { segments: ["Enterprise"], sources: null });
  assert.deepEqual(rateScope(doc.funnel, rowOf(doc, "Enterprise/Marketing/Paid")), { segments: ["Enterprise"], sources: ["Paid"] });
  assert.deepEqual(rateScope(doc.funnel, rowOf(doc, "Mid-Market/Marketing")), { segments: ["Mid-Market"], sources: ["Paid", "Events", "Inbound", "ABM"] });
  assert.deepEqual(rateScope(doc.funnel, rowOf(doc, "source-segment:Paid", "source-segment")), { segments: null, sources: ["Paid"] });
  assert.deepEqual(rateScope(doc.funnel, rowOf(doc, "group:Sales", "source_group")), { segments: null, sources: ["BDR Outbound", "AE Self-Sourced"] });
});

test("a page filter narrows the scope to the segments and sources it leaves", () => {
  const { doc } = docs[0];
  const scope = rateScope(doc.funnel, rowOf(doc, "total"), { segment: ["SMB"] });
  assert.deepEqual(scope.segments, ["SMB"]);
});

test("the resolution is the won, lost and unresolved deals of the scope, adding up to its deals", () => {
  for (const { label, doc } of docs) {
    const total = rowOf(doc, "total");
    const a = total.cells.win_rate.aggregate;
    const r = resolution(doc.funnel, rateScope(doc.funnel, total));
    assert.deepEqual([r.won, r.lost, r.unresolved, r.deals], [a.won, a.lost, a.unresolved, a.deals], label);
    assert.equal(r.won + r.lost + r.unresolved, r.deals, label);
    for (const seg of view(doc).rows.filter((x) => x.level === "segment")) {
      const s = seg.cells.win_rate.aggregate;
      const q = resolution(doc.funnel, rateScope(doc.funnel, seg));
      assert.deepEqual([q.won, q.lost, q.unresolved, q.deals], [s.won, s.lost, s.unresolved, s.deals], `${label} ${seg.id}`);
    }
  }
});

test("the parts are drawn in proportion, a part with no deals is left out, and the shares fill the bar", () => {
  const { doc } = docs[0];
  const r = resolution(doc.funnel, rateScope(doc.funnel, rowOf(doc, "total")));
  assert.deepEqual(r.parts.map((p) => [p.key, p.label, p.count]), [["won", "Won", 578], ["lost", "Lost", 1852], ["unresolved", "Unresolved", 142]]);
  assert.ok(Math.abs(r.parts.reduce((n, p) => n + p.share, 0) - 100) < 1e-9);
  assert.ok(Math.abs(r.parts[0].share - (578 / 2572) * 100) < 1e-9);
  const none = resolution(doc.funnel, { segments: ["Enterprise"], sources: ["Paid"] });
  assert.equal(none.deals, 0);
  assert.deepEqual(none.parts, []);
});

// ---- the segment by source grid -----------------------------------------------------------------------------------

import { rateGrid } from "./rate-grid-model.js";

const stageOf = (doc, id) => doc.funnel.stages.find((s) => s.id === id);
const gridOf = (doc, rowId, stageId = "win_rate", h = "segment", filters = {}) => {
  const row = rowOf(doc, rowId, h);
  return rateGrid(doc.funnel, row, stageOf(doc, stageId), rateScope(doc.funnel, row, filters));
};
const cellOf = (g, source, segment) => g.rows.find((r) => r.source === source).cells[g.columns.indexOf(segment)];

test("the total row's grid has a column per segment and a row per source, the busiest source first, the unrecorded source left out", () => {
  const { doc } = docs[0];
  const g = gridOf(doc, "total");
  assert.deepEqual(g.columns, ["Enterprise", "Mid-Market", "SMB"]);
  assert.deepEqual(g.rows.map((r) => r.source), ["Paid", "BDR Outbound", "Inbound", "Events", "Partner", "AE Self-Sourced", "ABM"]);
});

test("a cell has its lane's rate, its counts, and a bar scaled to the largest rate shown", () => {
  const { doc } = docs[0];
  const g = gridOf(doc, "total");
  const c = cellOf(g, "Inbound", "Mid-Market");
  assert.deepEqual([c.text, c.sub, c.deals, c.won, c.resolved, c.thin], ["30.8%", "32 won of 117", 129, 32, 117, false]);
  const best = Math.max(...g.rows.flatMap((r) => r.cells).filter((x) => x?.deals > 0).map((x) => x.value));
  assert.equal(c.share, 100);
  assert.ok(Math.abs(cellOf(g, "Paid", "SMB").share - (cellOf(g, "Paid", "SMB").value / best) * 100) < 1e-9);
});

test("a lane with no deals says so, a lane with no rate is left out, and a thin lane is flagged", () => {
  const { doc } = docs[0];
  const g = gridOf(doc, "total");
  assert.equal(cellOf(g, "Paid", "Enterprise").none, true);
  assert.equal(cellOf(g, "Paid", "Enterprise").text, undefined);
  assert.equal(cellOf(g, "Inbound", "Enterprise").thin, true);
  assert.equal(cellOf(g, "Inbound", "Enterprise").sub, "0 won of 1");
  assert.ok(!g.rows.some((r) => r.source === "Unknown"));
});

test("the tick is the scope's overall rate on the bar's scale; a lane clear above it is good, clear below it bad", () => {
  const { doc } = docs[0];
  const g = gridOf(doc, "total");
  const overall = rowOf(doc, "total").cells.win_rate.modeled;
  assert.equal(g.overall, overall);
  const best = Math.max(...g.rows.flatMap((r) => r.cells).filter((x) => x?.deals > 0).map((x) => x.value));
  assert.ok(Math.abs(g.tick - (overall / best) * 100) < 1e-9);
  for (const c of g.rows.flatMap((r) => r.cells).filter((x) => x && !x.none)) assert.equal(c.tone, Math.abs(c.value - overall) <= overall * 0.05 ? "near" : c.value >= overall ? "good" : "bad");
});

test("for the sales cycle, days are the bar and a lane at or under the overall cycle is good", () => {
  const { doc } = docs[0];
  const g = gridOf(doc, "total", "sales_cycle_median");
  const overall = rowOf(doc, "total").cells.sales_cycle_median.modeled;
  assert.equal(g.overall, overall);
  const c = cellOf(g, "Paid", "Mid-Market");
  assert.deepEqual([c.text, c.sub], ["76 d", "62 won"]);
  for (const x of g.rows.flatMap((r) => r.cells).filter((x) => x && !x.none)) assert.equal(x.tone, x.value <= overall ? "good" : "bad");
});

test("a segment row shows its own column, a source row its own sources, a lane no grid", () => {
  const { doc } = docs[0];
  const seg = gridOf(doc, "Mid-Market");
  assert.deepEqual(seg.columns, ["Mid-Market"]);
  assert.equal(seg.rows.length, 7);
  const grp = gridOf(doc, "group:Sales", "win_rate", "source_group");
  assert.deepEqual(grp.columns, ["Enterprise", "Mid-Market", "SMB"]);
  assert.deepEqual(grp.rows.map((r) => r.source).sort(), ["AE Self-Sourced", "BDR Outbound"]);
  assert.equal(gridOf(doc, "Mid-Market/Marketing/Paid"), null);
});

test("every grid's counts add up to the deals of its scope, for all three companies, every row, both rates", () => {
  for (const { label, doc } of docs) {
    for (const h of ["segment", "source_group", "source-segment"]) {
      for (const row of hierarchyView(doc.funnel, h).rows) {
        const scope = rateScope(doc.funnel, row);
        const r = resolution(doc.funnel, scope);
        for (const stageId of ["win_rate", "sales_cycle_median"]) {
          const g = rateGrid(doc.funnel, row, stageOf(doc, stageId), scope);
          if (!g) continue;
          const cells = g.rows.flatMap((x) => x.cells).filter(Boolean);
          assert.equal(cells.reduce((n, c) => n + c.deals, 0), r.deals, `${label} ${row.id} ${stageId}`);
          assert.equal(cells.reduce((n, c) => n + c.won, 0), r.won, `${label} ${row.id} ${stageId}`);
          for (const c of cells.filter((x) => !x.none)) assert.ok(c.share >= 0 && c.share <= 100 + 1e-9, `${label} ${row.id}`);
        }
      }
    }
  }
});

test("every cell and header of every grid opens the row of its own lane, source or segment, in the row order that has it", () => {
  const scopeOf = (doc, t) => {
    const row = hierarchyView(doc.funnel, t.hierarchy).rows.find((r) => r.id === t.row);
    assert.ok(row, `${t.hierarchy} ${t.row} exists`);
    return rateScope(doc.funnel, row);
  };
  let cells = 0;
  for (const { label, doc } of docs) {
    for (const row of hierarchyView(doc.funnel, "segment").rows) {
      const g = rateGrid(doc.funnel, row, stageOf(doc, "win_rate"), rateScope(doc.funnel, row));
      if (!g) continue;
      g.columns.forEach((seg, i) => assert.deepEqual(scopeOf(doc, g.columnTargets[i]), { segments: [seg], sources: null }, `${label} ${seg}`));
      for (const r of g.rows) {
        assert.deepEqual(scopeOf(doc, r.target), { segments: null, sources: [r.source] }, `${label} ${r.source}`);
        r.cells.forEach((c, i) => {
          if (!c || c.none) return;
          cells++;
          assert.deepEqual(scopeOf(doc, c.target), { segments: [g.columns[i]], sources: [r.source] }, `${label} ${g.columns[i]} ${r.source}`);
        });
      }
    }
  }
  assert.ok(cells > 100);
});

test("a lane is a source row under its segment's source group; a source across segments is a row of the source-first order", () => {
  const { doc } = docs[0];
  const g = gridOf(doc, "total");
  assert.deepEqual(cellOf(g, "Paid", "Mid-Market").target, { hierarchy: "segment", row: "Mid-Market/Marketing/Paid" });
  assert.deepEqual(g.rows[0].target, { hierarchy: "source-segment", row: "source-segment:Paid" });
  assert.deepEqual(g.columnTargets[1], { hierarchy: "segment", row: "Mid-Market" });
});

// ---- opening a target ---------------------------------------------------------------------------------------------

import { decodeRoute } from "./route.js";
import { openTarget } from "./rate-grid-model.js";

test("opening a lane from the total opens its drawer on the page, its segment and group open above it, the period kept", () => {
  const { doc } = docs[0];
  const state = decodeRoute("#cell-total-winrate-todate", doc.funnel);
  const next = openTarget(state, doc.funnel, { hierarchy: "segment", row: "Mid-Market/Marketing/Paid" }, "win_rate");
  assert.deepEqual(next.cell, { row: "Mid-Market/Marketing/Paid", stage: "win_rate" });
  assert.equal(next.period, "todate");
  assert.ok(next.lanes.includes("Mid-Market") && next.lanes.includes("Mid-Market/Marketing"));
});

test("opening a source across segments switches the rows to the order that states it; a row too deep for the splits in use opens them", () => {
  const { doc } = docs[0];
  const state = decodeRoute("#cell-total-winrate", doc.funnel);
  const bySource = openTarget(state, doc.funnel, { hierarchy: "source-segment", row: "source-segment:Paid" }, "win_rate");
  assert.equal(bySource.hierarchy, "source-segment");
  assert.deepEqual(bySource.cell, { row: "source-segment:Paid", stage: "win_rate" });
  const shallow = decodeRoute("#rows-segment-cell-total-winrate", doc.funnel);
  assert.equal(shallow.dims.length, 1);
  const lane = openTarget(shallow, doc.funnel, { hierarchy: "segment", row: "SMB/Marketing/Paid" }, "win_rate");
  assert.deepEqual(lane.cell, { row: "SMB/Marketing/Paid", stage: "win_rate" });
  assert.equal(lane.dims.length, 3);
});

// ---- the strongest and weakest lane -------------------------------------------------------------------------------

import { extremes } from "./rate-grid-model.js";

test("the strongest and weakest lane are the best and worst rates among lanes with 20 resolved deals or more", () => {
  const { doc } = docs[0];
  const row = rowOf(doc, "total");
  const e = extremes(doc.funnel, stageOf(doc, "win_rate"), rateScope(doc.funnel, row));
  assert.deepEqual([e.strongest.name, e.strongest.sub, e.strongest.target.row], ["Inbound", "Mid-Market, 30.8%", "Mid-Market/Marketing/Inbound"]);
  assert.deepEqual([e.weakest.name, e.weakest.sub, e.weakest.target.row], ["AE Self-Sourced", "Enterprise, 6.8%", "Enterprise/Sales/AE Self-Sourced"]);
});

test("for the sales cycle the shortest is the strongest, and a scope of one segment names the source alone, of one source the segment", () => {
  const { doc } = docs[0];
  const total = rowOf(doc, "total");
  const c = extremes(doc.funnel, stageOf(doc, "sales_cycle_median"), rateScope(doc.funnel, total));
  assert.equal(c.strongest.sub.split(", ").at(-1), "34 d");
  assert.equal(c.weakest.sub.split(", ").at(-1), "246 d");
  const seg = rowOf(doc, "Mid-Market");
  const e = extremes(doc.funnel, stageOf(doc, "win_rate"), rateScope(doc.funnel, seg));
  assert.deepEqual([e.strongest.name, e.strongest.sub], ["Inbound", "30.8%"]);
  const src = rowOf(doc, "source-segment:Paid", "source-segment");
  const p = extremes(doc.funnel, stageOf(doc, "win_rate"), rateScope(doc.funnel, src));
  assert.deepEqual([p.strongest.name, p.strongest.sub], ["Mid-Market", "24.5%"]);
});

test("under two lanes with 20 resolved deals there is neither a strongest nor a weakest, and a lane is never both", () => {
  const { doc } = docs[0];
  assert.equal(extremes(doc.funnel, stageOf(doc, "win_rate"), { segments: ["Enterprise"], sources: ["Events"] }), null);
  for (const { doc: d } of docs) {
    for (const row of hierarchyView(d.funnel, "segment").rows) {
      const e = extremes(d.funnel, stageOf(d, "win_rate"), rateScope(d.funnel, row));
      if (e) assert.notDeepEqual(e.strongest.target, e.weakest.target);
    }
  }
});

test("a lane within a twentieth of the overall figure reads as level, neither above nor below", () => {
  const g = gridOf(docs[0].doc, "total");
  assert.equal(cellOf(g, "Paid", "Mid-Market").tone, "near"); // 24.5% beside 24.6%
  assert.equal(cellOf(g, "Inbound", "Mid-Market").tone, "good");
  assert.equal(cellOf(g, "Events", "Enterprise").tone, "bad");
});
