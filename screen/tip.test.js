import { test } from "node:test";
import assert from "node:assert/strict";
import { placeTip } from "./tip.js";

const view = { width: 1000, height: 800 };
const size = { width: 200, height: 60 };

test("the tip sits below its anchor, left edges aligned, with a small gap", () => {
  const at = placeTip({ left: 100, right: 300, top: 100, bottom: 140 }, size, view);
  assert.deepEqual(at, { left: 100, top: 146 });
});

test("the tip flips above when it would run off the bottom", () => {
  const at = placeTip({ left: 100, right: 300, top: 760, bottom: 790 }, size, view);
  assert.deepEqual(at, { left: 100, top: 760 - 60 - 6 });
});

test("the tip is pulled back inside the right and left edges", () => {
  assert.equal(placeTip({ left: 950, right: 990, top: 100, bottom: 140 }, size, view).left, 1000 - 200 - 8);
  assert.equal(placeTip({ left: -40, right: 10, top: 100, bottom: 140 }, size, view).left, 8);
});
