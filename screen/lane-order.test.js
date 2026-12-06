// Ordering the lanes among their siblings, and promoting a second-level lane to the top.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { applyOrder, moveSibling, nudgeSibling, normalizeOrder, siblingsOf, moveText, promoteOf } from "./lane-order.js";
import { hierarchyView } from "./period-model.js";
import { funnelRows, encodeHash, decodeHash } from "./funnel-model.js";

const doc = JSON.parse(readFileSync(new URL("./data/demand_limited_1.json", import.meta.url)));
const seg = hierarchyView(doc.funnel, "segment");
const grp = hierarchyView(doc.funnel, "source_group");
const ids = (rows) => rows.map((r) => r.id);
const top = (g) => ids(g.rows.filter((r) => r.level !== "total" && r.parent === g.rows[0].id));

test("no order leaves the rows as the data has them", () => {
  assert.deepEqual(ids(applyOrder(seg, []).rows), ids(seg.rows));
});

test("an order puts the listed siblings in that order and leaves other families alone", () => {
  const g = applyOrder(seg, ["SMB", "Mid-Market", "Enterprise"]);
  assert.deepEqual(top(g), ["SMB", "Mid-Market", "Enterprise"]);
  assert.equal(g.rows.length, seg.rows.length);
  // children keep their parents and their own order
  assert.deepEqual(ids(g.rows.filter((r) => r.parent === "Enterprise")), ids(seg.rows.filter((r) => r.parent === "Enterprise")));
});

test("an expanded lane moves with its children when drawn", () => {
  const g = applyOrder(seg, ["SMB", "Mid-Market", "Enterprise"]);
  assert.deepEqual(ids(funnelRows(g, ["Enterprise"])).slice(0, 8), ["total", "SMB", "Mid-Market", "Enterprise", "Enterprise/Marketing", "Enterprise/Sales", "Enterprise/Partner", "Enterprise/Unknown"]);
});

test("an order naming only some siblings fills the slots they hold; unknown ids are ignored", () => {
  assert.deepEqual(top(applyOrder(seg, ["SMB", "Enterprise", "nonsense"])), ["SMB", "Mid-Market", "Enterprise"]);
});

test("moving a lane among its siblings", () => {
  assert.deepEqual(siblingsOf(seg, "SMB"), ["Enterprise", "Mid-Market", "SMB"]);
  assert.deepEqual(moveSibling(seg, [], "SMB", 0), ["SMB", "Enterprise", "Mid-Market"]);
  assert.deepEqual(moveSibling(seg, [], "Enterprise", 1), ["Mid-Market", "Enterprise", "SMB"]);
  assert.deepEqual(moveSibling(seg, [], "Enterprise", 9), ["Mid-Market", "SMB", "Enterprise"]);
});

test("a move works on top of an earlier one, in another family too", () => {
  const first = moveSibling(seg, [], "SMB", 0);
  const second = moveSibling(seg, first, "Enterprise/Sales", 0);
  assert.deepEqual(top(applyOrder(seg, second)), ["SMB", "Enterprise", "Mid-Market"]);
  assert.deepEqual(ids(applyOrder(seg, second).rows.filter((r) => r.parent === "Enterprise")), ["Enterprise/Sales", "Enterprise/Marketing", "Enterprise/Partner", "Enterprise/Unknown"]);
});

test("moving a family back to the data's order drops it from the order", () => {
  const moved = moveSibling(seg, [], "SMB", 0);
  assert.deepEqual(moveSibling(seg, moved, "SMB", 2), []);
  assert.deepEqual(normalizeOrder(seg, ["Enterprise", "Mid-Market", "SMB"]), []);
});

test("one place up or down; at the end it stays", () => {
  assert.deepEqual(nudgeSibling(seg, [], "SMB", -1), ["Enterprise", "SMB", "Mid-Market"]);
  assert.deepEqual(nudgeSibling(seg, [], "SMB", 1), []);
  assert.deepEqual(nudgeSibling(seg, [], "Enterprise", -1), []);
});

test("the total row has no siblings and does not move", () => {
  assert.deepEqual(siblingsOf(seg, "total"), []);
  assert.deepEqual(moveSibling(seg, [], "total", 1), []);
});

test("it works in the source group order too", () => {
  const order = moveSibling(grp, [], "group:Partner", 0);
  assert.deepEqual(top(applyOrder(grp, order)), ["group:Partner", "group:Marketing", "group:Sales", "group:Unknown"]);
  assert.deepEqual(siblingsOf(grp, "group:Marketing/SMB"), ["group:Marketing/Enterprise", "group:Marketing/Mid-Market", "group:Marketing/SMB"]);
});

test("what a screen reader hears", () => {
  assert.equal(moveText(seg, ["SMB", "Enterprise", "Mid-Market"], "SMB"), "SMB moved to position 1 of 3");
  assert.equal(moveText(grp, [], "group:Unknown"), "No source recorded moved to position 4 of 4");
});

test("the order is in the hash as lane words, and default writes nothing", () => {
  const state = { lanes: [], cell: null, period: "full", all: false, view: "funnel", hierarchy: "segment" };
  assert.equal(encodeHash({ ...state, order: [] }, doc.funnel), "");
  assert.equal(encodeHash({ ...state, order: ["SMB", "Enterprise", "Mid-Market"] }, doc.funnel), "order-smb-enterprise-midmarket");
  assert.equal(encodeHash({ ...state, order: ["Enterprise", "Mid-Market", "SMB"] }, doc.funnel), "");
  assert.equal(encodeHash({ ...state, lanes: ["SMB"], order: ["SMB", "Enterprise", "Mid-Market"], period: "todate" }, doc.funnel), "lanes-smb-order-smb-enterprise-midmarket-todate");
});

test("the hash reads back to the same order, in either hierarchy, and survives other words", () => {
  const order = ["SMB", "Enterprise", "Mid-Market", "Enterprise/Sales", "Enterprise/Marketing", "Enterprise/Partner", "Enterprise/Unknown"];
  const state = { lanes: ["Enterprise"], cell: null, period: "full", all: true, view: "funnel", hierarchy: "segment", order };
  const hash = encodeHash(state, doc.funnel);
  assert.equal(hash, "lanes-enterprise-order-smb-enterprise-midmarket-enterprisesales-enterprisemarketing-enterprisepartner-enterpriseunknown-columns");
  const back = decodeHash(`#${hash}`, doc.funnel);
  assert.deepEqual(back.order, order);
  assert.deepEqual(back.lanes, ["Enterprise"]);
  assert.equal(back.all, true);
  const g = { lanes: [], cell: null, period: "full", all: false, view: "funnel", hierarchy: "source_group", order: ["group:Sales", "group:Marketing", "group:Partner", "group:Unknown"] };
  const gh = encodeHash(g, doc.funnel);
  assert.equal(gh, "rows-sourcegroup-order-groupsales-groupmarketing-grouppartner-groupunknown");
  assert.deepEqual(decodeHash(`#${gh}`, doc.funnel).order, g.order);
});

test("an order naming rows of the other hierarchy, or nothing real, is dropped", () => {
  assert.deepEqual(decodeHash("#order-groupsales-groupmarketing", doc.funnel).order, []);
  assert.deepEqual(decodeHash("#order-nonsense", doc.funnel).order, []);
  assert.deepEqual(decodeHash("", doc.funnel).order, []);
});

test("a second-level lane can be promoted to the top, in any order; nothing deeper can", () => {
  const f = doc.funnel;
  const row = (g, id) => g.rows.find((r) => r.id === id);
  assert.deepEqual(promoteOf(row(seg, "Enterprise/Marketing"), seg), { dim: "source_group", label: "Split by source group first" });
  assert.deepEqual(promoteOf(row(grp, "group:Marketing/Enterprise"), grp), { dim: "segment", label: "Split by segment first" });
  assert.equal(promoteOf(row(seg, "Enterprise"), seg), null);
  assert.equal(promoteOf(row(seg, "total"), seg), null);
  assert.equal(promoteOf(row(grp, "group:Marketing"), grp), null);
  const leaf = row(seg, "Enterprise/Marketing/Paid");
  assert.equal(promoteOf(leaf, seg), null);
  assert.equal(promoteOf(row(grp, "group:Marketing/Enterprise/Paid"), grp), null);
  const bySource = hierarchyView(f, "source-segment");
  assert.deepEqual(promoteOf(row(bySource, "source-segment:Paid/Enterprise"), bySource), { dim: "segment", label: "Split by segment first" });
  assert.equal(promoteOf(row(bySource, "source-segment:Paid"), bySource), null);
  const segSource = hierarchyView(f, "segment-source");
  assert.deepEqual(promoteOf(row(segSource, "segment-source:Enterprise/Paid"), segSource), { dim: "source", label: "Split by source first" });
  const three = hierarchyView(f, "source_group-source-segment");
  assert.deepEqual(promoteOf(row(three, "source_group-source-segment:Marketing/Paid"), three), { dim: "source", label: "Split by source first" });
  assert.equal(promoteOf(row(three, "source_group-source-segment:Marketing/Paid/Enterprise"), three), null);
});

test("lanes reorder among their siblings in the source first orders too", () => {
  const view = hierarchyView(doc.funnel, "source-segment");
  const tops = siblingsOf(view, "source-segment:Paid");
  assert.equal(tops.length, 8);
  const moved = moveSibling(view, [], "source-segment:Unknown", 0);
  assert.equal(moved[0], "source-segment:Unknown");
  assert.deepEqual(applyOrder(view, moved).rows.filter((r) => r.parent === "source-segment:total").map((r) => r.id)[0], "source-segment:Unknown");
});
