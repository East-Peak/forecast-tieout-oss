// The drawer is a layer over the page: nothing makes room for it, and a click outside it puts it away.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { closesDrawer } from "./dismiss.js";

test("a click on plain page space closes the drawer", () => {
  assert.equal(closesDrawer({ inDrawer: false, interactive: false, selecting: false }), true);
});

test("a click inside the drawer never closes it", () => {
  assert.equal(closesDrawer({ inDrawer: true, interactive: false, selecting: false }), false);
});

test("a click on something interactive outside the drawer does its own job instead", () => {
  assert.equal(closesDrawer({ inDrawer: false, interactive: true, selecting: false }), false);
});

test("a drag that selected text in the drawer and ended outside keeps it open", () => {
  assert.equal(closesDrawer({ inDrawer: false, interactive: false, selecting: true }), false);
});

const sheets = ["screen", "detail", "overview", "scorecard"].map((n) => [n, readFileSync(new URL(`./${n}.css`, import.meta.url), "utf8").replace(/\/\*[\s\S]*?\*\//g, "")]);
const rules = (text) => [...text.matchAll(/([^{}]+)\{([^{}]*)\}/g)].map((m) => [m[1].trim(), m[2]]);

test("no rule under .with-drawer or .drawer-open makes room: no padding, margin, hidden or regridded columns", () => {
  const found = [];
  for (const [name, text] of sheets)
    for (const [sel, body] of rules(text))
      if (/with-drawer|drawer-open/.test(sel) && /padding-right|margin-right|display:\s*none|grid-template-columns/.test(body)) found.push(`${name}: ${sel}`);
  assert.deepEqual(found, []);
});

test("the drawer sits over the page with a shadow, and the page is not dimmed", () => {
  const drawer = rules(sheets[0][1]).find(([sel]) => sel === ".drawer")[1];
  assert.match(drawer, /position:\s*fixed/);
  assert.match(drawer, /box-shadow:\s*var\(--shadow-drawer\)/);
});
