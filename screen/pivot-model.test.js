// The row pivot: the dimension chips, the two orders the data carries, and the legal moves between them.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { orderOf, hierarchyOf, moveDimension, nudge, expandAll, expandedChips, expandLabel, orderText, dropSpot } from "./pivot-model.js";
import { hierarchyView } from "./period-model.js";
import { funnelRows } from "./funnel-model.js";

const doc = JSON.parse(readFileSync(new URL("./data/demand_limited_1.json", import.meta.url)));
const funnel = doc.funnel;

test("each hierarchy is one order of the dimensions", () => {
  assert.deepEqual(orderOf("segment"), ["segment", "source_group", "source"]);
  assert.deepEqual(orderOf("source_group"), ["source_group", "segment", "source"]);
  assert.deepEqual(orderOf("source-segment"), ["source", "segment"]);
  assert.equal(hierarchyOf(["source_group", "segment", "source"]), "source_group");
  assert.equal(hierarchyOf(["source", "segment"]), "source-segment");
  assert.equal(hierarchyOf(["segment", "source", "source_group"]), "segment-source");
});

test("the moves are the orders module's: any order of the chips is allowed", () => {
  assert.deepEqual(moveDimension(orderOf("segment"), "source_group", 0), { dims: ["source_group", "segment", "source"], hierarchy: "source_group", note: null });
  assert.equal(moveDimension(orderOf("segment"), "source", 0).hierarchy, "source-segment");
  assert.equal(nudge(orderOf("segment"), "source", -1).hierarchy, "segment-source");
  assert.equal(orderText(orderOf("source_group")), "Rows: Source group, Segment, Source");
});

test("expand all opens every top row to the next level, in either order", () => {
  const seg = hierarchyView(funnel, "segment");
  assert.deepEqual(expandAll(seg), ["Enterprise", "Mid-Market", "SMB"]);
  assert.equal(expandLabel(seg), "Expand all to source group");
  const grp = hierarchyView(funnel, "source_group");
  assert.deepEqual(expandAll(grp), ["group:Marketing", "group:Sales", "group:Partner", "group:Unknown"]);
  assert.equal(expandLabel(grp), "Expand all to segment");
  assert.equal(funnelRows(grp, expandAll(grp)).length, 1 + 4 + 12);
});

test("an expanded row is a chip that names what it was split by, with the last one marked", () => {
  const seg = hierarchyView(funnel, "segment");
  const chips = expandedChips(seg, ["Enterprise", "Enterprise/Marketing"]);
  assert.deepEqual(chips.map((c) => c.label), ["Enterprise by source group", "Enterprise, Marketing by source"]);
  assert.deepEqual(chips.map((c) => c.last), [false, true]);
  assert.deepEqual(expandedChips(seg, []), []);
  const grp = hierarchyView(funnel, "source_group");
  assert.deepEqual(expandedChips(grp, ["group:Marketing"]).map((c) => c.label), ["Marketing by segment"]);
  assert.deepEqual(expandedChips(grp, ["group:Marketing", "group:Marketing/Enterprise"]).map((c) => c.label), ["Marketing by segment", "Marketing, Enterprise by source"]);
});

test("expansion follows the chips in use: a segment opens straight to its sources, one chip opens nothing", () => {
  const bySource = hierarchyView(funnel, "segment-source", 2);
  assert.deepEqual(expandAll(bySource), ["segment-source:Enterprise", "segment-source:Mid-Market", "segment-source:SMB"]);
  assert.equal(expandLabel(bySource), "Expand all to source");
  assert.deepEqual(expandedChips(bySource, ["segment-source:Enterprise"]).map((c) => c.label), ["Enterprise by source"]);
  const one = hierarchyView(funnel, "segment", 1);
  assert.deepEqual(expandAll(one), []);
  assert.equal(expandLabel(one), null);
  assert.equal(funnelRows(one, ["Enterprise"]).length, 1 + 3);
  assert.ok(funnelRows(one, []).every((r) => !r.expandable));
});

test("source first: every source opens to the segments that bring it in", () => {
  const view = hierarchyView(funnel, "source-segment", 2);
  assert.equal(expandAll(view).length, 8);
  assert.equal(expandLabel(view), "Expand all to segment");
  assert.equal(funnelRows(view, expandAll(view)).length, 1 + 8 + 24);
  assert.deepEqual(expandedChips(view, ["source-segment:Paid"]).map((c) => c.label), ["Paid by segment"]);
  const rows = funnelRows(view, ["source-segment:Paid"]);
  assert.match(rows.find((r) => r.id === "source-segment:Paid").tip, /^Hide the segments of Paid$/);
  assert.match(funnelRows(view, []).find((r) => r.id === "source-segment:Events").tip, /^Split Events by segment$/);
});

test("group then source then segment opens group, then its sources, then each source's segments", () => {
  const view = hierarchyView(funnel, "source_group-source-segment", 3);
  assert.equal(expandLabel(view), "Expand all to source");
  const rows = funnelRows(view, ["source_group-source-segment:Marketing", "source_group-source-segment:Marketing/Paid"]).map((r) => [r.id, r.indent]);
  assert.deepEqual(rows.slice(0, 4), [["source_group-source-segment:total", 0], ["source_group-source-segment:Marketing", 0], ["source_group-source-segment:Marketing/Paid", 1], ["source_group-source-segment:Marketing/Paid/Enterprise", 2]]);
});

test("a chip dropped where the chips wrap lands after the ones on its own line, not after those below", () => {
  const box = (left, top) => ({ left, right: left + 100, top, bottom: top + 28 });
  const others = [box(110, 0), box(0, 34)]; // Source group beside the dragged Segment, Source on the next line
  assert.deepEqual(dropSpot(others, { x: 180, y: 14 }), { to: 1, edge: 214, top: 0, bottom: 28 });
  assert.deepEqual(dropSpot(others, { x: 20, y: 14 }), { to: 0, edge: 106, top: 0, bottom: 28 });
  assert.deepEqual(dropSpot(others, { x: 90, y: 50 }), { to: 2, edge: 104, top: 34, bottom: 62 });
  assert.deepEqual(dropSpot(others, { x: 10, y: 50 }), { to: 1, edge: -4, top: 34, bottom: 62 });
  assert.equal(dropSpot([], { x: 1, y: 1 }), null, "the only chip has nowhere to go");
  assert.equal(dropSpot([box(0, 0), box(110, 0)], { x: 100, y: 200 }).to, 1, "one line reads as it always did, however far the pointer strays");
});
