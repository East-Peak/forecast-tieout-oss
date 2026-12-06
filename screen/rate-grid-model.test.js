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
