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

// ---- the grid key's popover: it closes on mouse leave, on Escape and on a click elsewhere ------------------------
import { installInfoClose } from "./tip.js";

function fakeDoc() {
  const handlers = {};
  const info = { open: true, contains: (n) => n === info || n === inside, matches: () => false };
  const inside = { closest: (sel) => (sel === "details.info" ? info : null) };
  const outside = { closest: () => null };
  return {
    info, inside, outside, handlers,
    addEventListener: (type, fn) => (handlers[type] = fn),
    querySelectorAll: () => [info],
  };
}

test("the key closes when the pointer leaves it, not while it moves within it", () => {
  const d = fakeDoc();
  installInfoClose(d);
  d.handlers.mouseout({ target: d.inside, relatedTarget: d.inside });
  assert.equal(d.info.open, true);
  d.handlers.mouseout({ target: d.inside, relatedTarget: d.outside });
  assert.equal(d.info.open, false);
});

test("the key closes on Escape and on a click that lands elsewhere, and stays for a click inside it", () => {
  const d = fakeDoc();
  installInfoClose(d);
  d.handlers.click({ target: d.inside });
  assert.equal(d.info.open, true);
  d.handlers.click({ target: d.outside });
  assert.equal(d.info.open, false);
  d.info.open = true;
  d.handlers.keydown({ key: "a" });
  assert.equal(d.info.open, true);
  d.handlers.keydown({ key: "Escape" });
  assert.equal(d.info.open, false);
});
