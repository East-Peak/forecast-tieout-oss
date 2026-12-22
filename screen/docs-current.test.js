// The README and the walkthrough quote the demo: its check counts, page names and gap parts are the document's and the screen's own.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { checksView, gapSteps } from "./model.js";
import { sidebarHtml } from "./shell.js";

const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");
const doc = JSON.parse(read("./data/demand_limited_1.json"));
const readme = read("../README.md");
const walkthrough = read("../docs/walkthrough.md");

test("the check counts in the docs are the demo company's", () => {
  const c = checksView(doc);
  const n = c.total.toLocaleString("en-US");
  assert.ok(readme.includes(`(${n} in the demo company, with ${c.notCompared} more listed as not compared)`));
  assert.ok(walkthrough.includes(`${c.passing.toLocaleString("en-US")} of ${n} checks pass, and ${c.notCompared} are listed as not compared`));
});

test("the README names every page of the sidebar, in its order", () => {
  const pages = [...sidebarHtml({ current: "", href: () => "#" }).matchAll(/<\/svg>([A-Z][a-z]+(?: [a-z]+)?)/g)].map((m) => m[1]);
  assert.equal(pages.length, 6);
  assert.ok(readme.replace(/\s+/g, " ").includes(`${pages.slice(0, -1).join(", ")} and ${pages.at(-1)}`), pages.join());
});

test("the walkthrough's Enterprise parts are the page's names and figures", () => {
  for (const s of gapSteps(doc, "Enterprise").steps) assert.ok(walkthrough.includes(`| ${s.label} | ${s.text.replace("−", "-")} |`), `${s.label} ${s.text}`);
});
