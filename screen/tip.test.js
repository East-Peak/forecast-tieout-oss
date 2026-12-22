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

// ---- when the tip goes away ---------------------------------------------------------------------------------

import { installTips } from "./tip.js";

/** Just enough of a document for installTips: listeners by name, elements that know their ancestors. */
function fakeDocument() {
  globalThis.Element = class Element {
    constructor(tip) {
      this.dataset = tip ? { tip } : {};
      this.isConnected = true;
      this.parent = null;
      this.hidden = false;
      this.style = {};
      this.textContent = "";
    }
    getAttribute() { return null; }
    setAttribute() {}
    hasAttribute() { return false; }
    removeAttribute() {}
    append() {}
    getBoundingClientRect() { return { left: 0, right: 0, top: 0, bottom: 0, width: 10, height: 10 }; }
    contains(other) { for (let n = other; n; n = n.parent) if (n === this) return true; return false; }
    closest() { for (let n = this; n; n = n.parent) if (n.dataset.tip) return n; return null; }
    matches() { return true; }
  };
  const listeners = {};
  const on = (name, fn) => (listeners[name] ??= []).push(fn);
  const created = [];
  const doc = {
    createElement: () => { const el = new Element(); created.push(el); return el; },
    body: new Element(),
    documentElement: { clientWidth: 1000, clientHeight: 800, addEventListener: on },
    defaultView: { addEventListener: on },
    addEventListener: on,
    querySelectorAll: () => [],
  };
  const fire = (name, event = {}) => (listeners[name] ?? []).forEach((fn) => fn(event));
  return { doc, fire, tip: () => created[0], Element };
}

test("a tip closes when the pointer leaves the page by any edge, with no element entered on the way out", () => {
  const { doc, fire, tip, Element } = fakeDocument();
  installTips(doc);
  const bar = new Element("Jul 2025: 40 created");
  fire("mouseover", { target: bar, clientX: 5, clientY: 5 });
  assert.equal(tip().hidden, false);
  fire("mouseout", { target: bar, relatedTarget: null });
  assert.equal(tip().hidden, true);
});

test("a tip closes when the pointer moves on to something that is not its anchor, even if no mouseover came", () => {
  const { doc, fire, tip, Element } = fakeDocument();
  installTips(doc);
  const bar = new Element("Jul 2025: 40 created");
  const elsewhere = new Element();
  fire("mouseover", { target: bar, clientX: 5, clientY: 5 });
  fire("mousemove", { target: bar, clientX: 6, clientY: 6 });
  assert.equal(tip().hidden, false, "still on the bar");
  fire("mousemove", { target: elsewhere, clientX: 90, clientY: 90 });
  assert.equal(tip().hidden, true);
});

test("a tip closes when the window loses focus", () => {
  const { doc, fire, tip, Element } = fakeDocument();
  installTips(doc);
  fire("mouseover", { target: new Element("x"), clientX: 1, clientY: 1 });
  assert.equal(tip().hidden, false);
  fire("blur");
  assert.equal(tip().hidden, true);
});

// ---- reaching a tip without a mouse -------------------------------------------------------------------------------

import { stopsFor, walk } from "./tip.js";

test("a loose tip is a tab stop of its own; a dense group is one stop, walked with the arrow keys", () => {
  const few = { id: "head" };
  const many = { id: "strip" };
  assert.deepEqual(stopsFor([few, few, many, many, many, many]), [0, 0, 0, -1, -1, -1]);
  assert.deepEqual([walk("ArrowDown", 0, 4), walk("ArrowRight", 3, 4), walk("ArrowUp", 0, 4), walk("ArrowLeft", 2, 4), walk("End", 0, 4), walk("Home", 3, 4), walk("Tab", 1, 4)], [1, 3, 0, 1, 3, 0, null]);
});

test("a tap on a figure with a tip shows it, once the press that hides tips has passed; a mouse click does not", async () => {
  const { doc, fire, tip, Element } = fakeDocument();
  installTips(doc);
  const bar = new Element("Not comparable");
  fire("pointerdown", { pointerType: "mouse", target: bar });
  fire("mousedown");
  fire("click", { target: bar });
  await new Promise((r) => setTimeout(r, 5));
  assert.equal(tip().hidden, true);
  fire("pointerdown", { pointerType: "touch", target: bar });
  fire("mousedown");
  fire("click", { target: bar });
  await new Promise((r) => setTimeout(r, 5));
  assert.equal(tip().hidden, false);
  assert.equal(tip().textContent, "Not comparable");
});
