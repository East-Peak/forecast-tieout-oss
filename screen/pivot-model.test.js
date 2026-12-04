// The row pivot: the dimension chips, the two orders the data carries, and the legal moves between them.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { orderOf, hierarchyOf, moveDimension, nudge, expandAll, expandedChips, expandLabel, SNAP_NOTE, orderText } from "./pivot-model.js";
import { hierarchyView } from "./period-model.js";
import { funnelRows } from "./funnel-model.js";

const doc = JSON.parse(readFileSync(new URL("./data/demand_limited_1.json", import.meta.url)));
const funnel = doc.funnel;

test("each hierarchy is one order of the three dimensions", () => {
  assert.deepEqual(orderOf("segment"), ["segment", "source_group", "source"]);
  assert.deepEqual(orderOf("source_group"), ["source_group", "segment", "source"]);
  assert.equal(hierarchyOf(["source_group", "segment", "source"]), "source_group");
  assert.equal(hierarchyOf(["segment", "source", "source_group"]), null);
});

test("dragging Source group ahead of Segment switches the order, and back", () => {
  const a = moveDimension(orderOf("segment"), "source_group", 0);
  assert.deepEqual(a, { order: ["source_group", "segment", "source"], hierarchy: "source_group", note: null });
  const b = moveDimension(orderOf("source_group"), "segment", 0);
  assert.deepEqual(b, { order: ["segment", "source_group", "source"], hierarchy: "segment", note: null });
});

test("dragging Segment behind Source group is the same switch", () => {
  assert.equal(moveDimension(orderOf("segment"), "segment", 1).hierarchy, "source_group");
});

test("Source is always last: moved elsewhere it snaps back with a plain note", () => {
  const r = moveDimension(orderOf("segment"), "source", 0);
  assert.deepEqual(r.order, orderOf("segment"));
  assert.equal(r.hierarchy, "segment");
  assert.equal(r.note, SNAP_NOTE);
  assert.equal(SNAP_NOTE, "Source is always the last split");
  assert.equal(moveDimension(orderOf("segment"), "segment", 2).note, SNAP_NOTE);
  assert.equal(moveDimension(orderOf("source_group"), "source", 1).note, SNAP_NOTE);
});

test("a move that changes nothing says nothing", () => {
  assert.deepEqual(moveDimension(orderOf("segment"), "segment", 0), { order: orderOf("segment"), hierarchy: "segment", note: null });
  assert.equal(moveDimension(orderOf("segment"), "source", 2).note, null);
});

test("the keyboard moves one place left or right", () => {
  assert.equal(nudge(orderOf("segment"), "source_group", -1).hierarchy, "source_group");
  assert.equal(nudge(orderOf("source_group"), "source_group", 1).hierarchy, "segment");
  assert.equal(nudge(orderOf("segment"), "source", -1).note, SNAP_NOTE);
  assert.equal(nudge(orderOf("segment"), "segment", -1).note, null);
});

test("the order reads aloud as a list", () => {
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
