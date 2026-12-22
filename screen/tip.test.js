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
    is(sel) { return sel.includes("[data-tip]") ? !!this.dataset.tip : sel.includes("[data-deal-row]") ? !!this.row : sel.includes("button") ? !!this.control : false; }
    closest(sel) { for (let n = this; n; n = n.parent) if (n.is(sel)) return n; return null; }
    matches(sel) { return sel === ":focus-visible" || this.is(sel); }
    querySelectorAll() { return this.inside ?? []; }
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

import { HOLD, needsStop, stopsFor, walk } from "./tip.js";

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

const press = (fire, target, type = "touch") => {
  let stopped = false;
  const event = { target, pointerType: type, preventDefault() {}, stopImmediatePropagation() { stopped = true; } };
  fire("pointerdown", event);
  fire("pointerup", event);
  fire("mousedown", event);
  fire("click", event);
  return stopped;
};
const soon = (ms = 5) => new Promise((r) => setTimeout(r, ms));

test("focus on a section of the page gathers no tips; a control says what the marks inside it do", () => {
  const { doc, fire, tip, Element } = fakeDocument();
  installTips(doc);
  const main = new Element();
  main.inside = [new Element("one"), new Element("two")];
  fire("focusin", { target: main });
  assert.equal(tip().hidden, true);
  const button = new Element();
  button.control = true;
  button.inside = main.inside;
  fire("focusin", { target: button });
  assert.equal(tip().textContent, "one\ntwo");
});

test("in a deal's row the first tap shows a figure's tip and the second opens the deal; the row's own button opens it at once", async () => {
  const { doc, fire, tip, Element } = fakeDocument();
  installTips(doc);
  const row = new Element();
  row.row = true;
  const amount = new Element("Listed amount");
  amount.parent = row;
  assert.equal(press(fire, amount), true);
  await soon();
  assert.equal(tip().hidden, false);
  assert.equal(press(fire, amount), false);
  const id = new Element("Opens the deal");
  id.control = true;
  id.parent = row;
  assert.equal(press(fire, id), false);
  assert.equal(press(fire, amount, "mouse"), false);
});

test("a long press on a control shows its tip and does not press it", async () => {
  const { doc, fire, tip, Element } = fakeDocument();
  installTips(doc);
  const bar = new Element("Jul 2025: 40 created");
  bar.control = true;
  fire("pointerdown", { target: bar, pointerType: "touch" });
  await soon(HOLD + 30);
  assert.equal(tip().hidden, false);
  let stopped = false;
  fire("pointerup", {});
  fire("mousedown", { target: bar });
  fire("click", { target: bar, preventDefault() {}, stopImmediatePropagation() { stopped = true; } });
  assert.equal(stopped, true);
  assert.equal(tip().hidden, false);
});

test("a tip in a table or list the page can focus still gets a stop; one inside a control does not", () => {
  const { Element } = fakeDocument();
  const sheet = new Element(); // tabindex -1: a place the page jumps to, not a control
  const cell = new Element("Listed amount");
  cell.parent = sheet;
  assert.equal(needsStop(cell), true);
  sheet.control = true;
  assert.equal(needsStop(cell), false);
});

test("a tip hidden by scrolling is asked for again: the next tap shows it and does not open the deal", async () => {
  const { doc, fire, tip, Element } = fakeDocument();
  installTips(doc);
  const row = new Element();
  row.row = true;
  const date = new Element("Overdue");
  date.parent = row;
  assert.equal(press(fire, date), true);
  await soon();
  fire("scroll");
  assert.equal(tip().hidden, true);
  assert.equal(press(fire, date), true);
  await soon();
  assert.equal(tip().hidden, false);
});
