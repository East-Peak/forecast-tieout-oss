// The click table in screen.js is one object literal: a name used twice silently replaces the first handler.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const src = readFileSync(new URL("./screen.js", import.meta.url), "utf8");
const start = src.indexOf("const actions = {");
const table = src.slice(start, src.indexOf("\n};", start));
const names = [...table.matchAll(/^  ([a-zA-Z]+)(?::|\()/gm)].map((m) => m[1]);

test("no click action is defined twice", () => {
  assert.ok(names.length > 20, "the action table was found");
  const twice = names.filter((n, i) => names.indexOf(n) !== i);
  assert.deepEqual(twice, []);
});

test("a row label still expands its lane: the lane action toggles, the grid's cells use their own", () => {
  assert.match(table, /^  lane: \(el\) => go\(\{ lanes: toggleLane\(/m);
});
