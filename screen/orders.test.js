// The split dimensions and the row orders the document carries: which chips make which hierarchy.
import { test } from "node:test";
import assert from "node:assert/strict";
import { ORDERS, DEFAULT_DIMS, GROUP_NOTE, dimensionName, normalizeDims, hierarchyOf, moveDimension, nudge, removeDim, addDim, addChoices, dimsWords, readDims, orderText } from "./orders.js";

const [SEG, GRP, SRC] = ["segment", "source_group", "source"];

test("five hierarchies, each one order of the dimensions, named as the document names them", () => {
  assert.deepEqual(ORDERS, {
    segment: [SEG, GRP, SRC],
    source_group: [GRP, SEG, SRC],
    "source_group-source-segment": [GRP, SRC, SEG],
    "source-segment": [SRC, SEG],
    "segment-source": [SEG, SRC],
  });
  assert.deepEqual(DEFAULT_DIMS, [SEG, GRP, SRC]);
  assert.equal(dimensionName(GRP), "Source group");
});

test("a source group after its source splits nothing, so it drops out with a note", () => {
  assert.deepEqual(normalizeDims([SRC, GRP, SEG]), { dims: [SRC, SEG], note: GROUP_NOTE });
  assert.deepEqual(normalizeDims([SEG, SRC, GRP]), { dims: [SEG, SRC], note: GROUP_NOTE });
  assert.deepEqual(normalizeDims([SRC, GRP]), { dims: [SRC], note: GROUP_NOTE });
  assert.equal(GROUP_NOTE, "Each source already belongs to one group");
  assert.deepEqual(normalizeDims([GRP, SRC, SEG]), { dims: [GRP, SRC, SEG], note: null });
});

test("a list is cleaned: known dimensions once each, and at least one", () => {
  assert.deepEqual(normalizeDims([SEG, SEG, "nope", GRP]), { dims: [SEG, GRP], note: null });
  assert.deepEqual(normalizeDims([]), { dims: DEFAULT_DIMS, note: null });
});

test("every split the page can ask for is a start of one hierarchy", () => {
  const expected = [
    [[SEG], "segment"], [[SEG, GRP], "segment"], [[SEG, GRP, SRC], "segment"],
    [[GRP], "source_group"], [[GRP, SEG], "source_group"], [[GRP, SEG, SRC], "source_group"],
    [[GRP, SRC], "source_group-source-segment"], [[GRP, SRC, SEG], "source_group-source-segment"],
    [[SRC], "source-segment"], [[SRC, SEG], "source-segment"],
    [[SEG, SRC], "segment-source"],
  ];
  for (const [dims, hierarchy] of expected) assert.equal(hierarchyOf(dims), hierarchy, dims.join());
  assert.equal(hierarchyOf([SEG, SRC, GRP]), "segment-source");
});

test("any order of the chips is allowed; Source is no longer pinned last", () => {
  assert.deepEqual(moveDimension(DEFAULT_DIMS, SRC, 0), { dims: [SRC, SEG], hierarchy: "source-segment", note: GROUP_NOTE });
  assert.deepEqual(moveDimension(DEFAULT_DIMS, SEG, 2), { dims: [GRP, SRC, SEG], hierarchy: "source_group-source-segment", note: null });
  assert.deepEqual(moveDimension(DEFAULT_DIMS, GRP, 0), { dims: [GRP, SEG, SRC], hierarchy: "source_group", note: null });
  assert.deepEqual(moveDimension([SEG, SRC], SRC, 0), { dims: [SRC, SEG], hierarchy: "source-segment", note: null });
  assert.deepEqual(moveDimension(DEFAULT_DIMS, SEG, 0), { dims: DEFAULT_DIMS, hierarchy: "segment", note: null });
});

test("the keyboard moves a chip one place", () => {
  assert.equal(nudge(DEFAULT_DIMS, SRC, -1).hierarchy, "segment-source");
  assert.deepEqual(nudge(DEFAULT_DIMS, SRC, -1).dims, [SEG, SRC]);
  assert.equal(nudge(DEFAULT_DIMS, SEG, -1).note, null);
});

test("a chip is removed, but never the last one", () => {
  assert.deepEqual(removeDim(DEFAULT_DIMS, GRP), { dims: [SEG, SRC], hierarchy: "segment-source", note: null });
  assert.deepEqual(removeDim([SEG, SRC], SEG), { dims: [SRC], hierarchy: "source-segment", note: null });
  assert.deepEqual(removeDim([SEG], SEG), { dims: [SEG], hierarchy: "segment", note: null });
});

test("a dimension added goes to the end, except Source group, which goes before Source", () => {
  assert.deepEqual(addDim([SEG], SRC).dims, [SEG, SRC]);
  assert.deepEqual(addDim([SEG, SRC], GRP).dims, [SEG, GRP, SRC]);
  assert.deepEqual(addDim([SRC], GRP).dims, [GRP, SRC]);
  assert.deepEqual(addDim([SRC, SEG], GRP).dims, [GRP, SRC, SEG]);
  assert.deepEqual(addDim([SRC], SEG), { dims: [SRC, SEG], hierarchy: "source-segment", note: null });
  assert.deepEqual(addDim([SEG], GRP).dims, [SEG, GRP]);
  assert.deepEqual(addDim(DEFAULT_DIMS, SEG).dims, DEFAULT_DIMS);
});

test("the Add split menu lists the dimensions not in use, saying where Source group will go", () => {
  assert.deepEqual(addChoices(DEFAULT_DIMS), []);
  assert.deepEqual(addChoices([SEG, SRC]), [{ dim: GRP, name: "Source group", hint: "goes before Source" }]);
  assert.deepEqual(addChoices([SEG]), [{ dim: GRP, name: "Source group", hint: "" }, { dim: SRC, name: "Source", hint: "" }]);
});

test("the order reads aloud as a list", () => {
  assert.equal(orderText([SRC, SEG]), "Rows: Source, Segment");
});

test("the hash words: the default writes nothing, the old word stays for source group first", () => {
  assert.deepEqual(dimsWords(DEFAULT_DIMS), []);
  assert.deepEqual(dimsWords([GRP, SEG, SRC]), ["rows", "sourcegroup"]);
  assert.deepEqual(dimsWords([SRC, SEG]), ["rows", "source", "segment"]);
  assert.deepEqual(dimsWords([GRP]), ["rows", "group"]);
  assert.deepEqual(dimsWords([GRP, SRC, SEG]), ["rows", "group", "source", "segment"]);
  assert.deepEqual(dimsWords([SEG]), ["rows", "segment"]);
});

test("reading the words after rows: the old word, then dimension words until something else", () => {
  assert.deepEqual(readDims(["rows", "sourcegroup", "lanes", "x"], 0), { dims: [GRP, SEG, SRC], used: 1 });
  assert.deepEqual(readDims(["rows", "source", "segment", "lanes"], 0), { dims: [SRC, SEG], used: 2 });
  assert.deepEqual(readDims(["rows", "group", "source", "segment", "todate"], 0), { dims: [GRP, SRC, SEG], used: 3 });
  assert.deepEqual(readDims(["rows", "source", "source", "segment"], 0), { dims: [SRC], used: 1 });
  assert.deepEqual(readDims(["rows", "lanes"], 0), { dims: DEFAULT_DIMS, used: 0 });
  assert.deepEqual(readDims(["rows", "source", "group"], 0), { dims: [SRC], used: 2 });
});
