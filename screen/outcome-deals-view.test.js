// The outcome counts as controls, and the deals of the selected one below them, in the win-rate drawers.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { ui, drawerModel, drawerHtml } from "./drawer.js";
import { drawerFor } from "./funnel-model.js";
import { resolvePeriod, hierarchyView } from "./period-model.js";
import { visibleBlocks } from "./drawer-sweep.js";

const at = (f) => new URL(`./data/${f}`, import.meta.url);
const companies = JSON.parse(readFileSync(at("companies.json"))).map((c) => ({ label: c.label, doc: JSON.parse(readFileSync(at(c.file))) }));
const { doc } = companies[0];
const funnel = doc.funnel;
const grid = hierarchyView(funnel, "segment");
const stage = funnel.stages.find((s) => s.id === "win_rate");
const period = resolvePeriod(funnel.window, "full");
const known = { evidence: new Set(Object.keys(doc.evidence_by_item)), grid: new Set() };
const lane = grid.rows.find((r) => r.id === "SMB/Marketing/Paid");
const total = grid.rows.find((r) => r.level === "total");
const funnelHtml = (row, selected = null, all = false) => {
  Object.assign(ui, { outcome: selected, outcomeAll: all, how: false });
  const d = drawerFor(row, "win_rate", known, grid);
  return drawerHtml(d, drawerModel(doc, grid, d, { row, stage, period, filters: {} }));
};
const itemHtml = (id, selected = null, all = false) => {
  Object.assign(ui, { outcome: selected, outcomeAll: all, how: false });
  const d = { kind: "item", id };
  return drawerHtml(d, drawerModel(doc, null, d, {}));
};
const ITEM = "win_rate|segment=SMB;source.group=Marketing";
/** The outcome deals' own section: from its heading to the next section. */
const tableOf = (h, title) => {
  const from = h.indexOf(`<h3>${title}</h3>`);
  const next = h.indexOf('<div class="lvsec">', from + 1);
  return h.slice(from, next < 0 ? undefined : next);
};
const WINDOW = /Created [A-Z][a-z]{2} \d+, \d{4} to [A-Z][a-z]{2} \d+, \d{4}/g;

test("a lane's outcome counts are three buttons, none selected, with no deals table until one is chosen", () => {
  const h = funnelHtml(lane);
  const buttons = [...h.matchAll(/<button type="button" data-action="outcome" data-value="(\w+)" data-key="outcome:\1" aria-pressed="(\w+)">/g)];
  assert.deepEqual(buttons.map((b) => b[1]), ["won", "lost", "unresolved"]);
  assert.ok(buttons.every((b) => b[2] === "false"));
  assert.ok(!h.includes('class="dtable fit"') || !/Opportunity<\/div><div>Created/.test(h));
  for (const text of ["Won <b>143</b>", "Lost <b>479</b>", "Unresolved <b>25</b>"]) assert.ok(h.includes(text), text);
});

test("choosing an outcome marks it, and its deals are listed below the counts, linked to the deal drawer", () => {
  const h = funnelHtml(lane, "lost");
  assert.match(h, /data-value="lost" data-key="outcome:lost" aria-pressed="true"/);
  assert.match(h, /data-value="won" data-key="outcome:won" aria-pressed="false"/);
  assert.ok(h.indexOf('data-value="lost"') < h.indexOf("Lost deals"), "the table is below the counts");
  assert.match(h, /<h3>Lost deals<\/h3><span class="small">10 of 479, largest first<\/span>/);
  const ids = [...tableOf(h, "Lost deals").matchAll(/class="idlink" data-action="deal" data-deal-id="([^"]+)"/g)].map((m) => m[1]);
  assert.equal(ids.length, 10);
  assert.ok(ids.every((id) => id.startsWith("006")));
  for (const head of ["Opportunity", "Created", "Lost", "Cycle", "Amount"]) assert.ok(h.includes(`>${head}</div>`), head);
});

test("the table shows its cap, and every deal after Show all", () => {
  const h = funnelHtml(lane, "lost");
  assert.match(h, /<button type="button" class="link more" data-action="showoutcome" data-key="showoutcome">Show all 479<\/button>/);
  const all = funnelHtml(lane, "lost", true);
  assert.equal([...tableOf(all, "Lost deals").matchAll(/data-action="deal" data-deal-id/g)].length, 479);
  assert.ok(!all.includes("showoutcome"));
});

test("the cohort window is in the section header, once, in label form", () => {
  for (const h of [funnelHtml(lane), funnelHtml(lane, "won"), funnelHtml(total, "won"), itemHtml(ITEM), itemHtml(ITEM, "won")]) {
    assert.equal(visibleBlocks(h).filter((t) => WINDOW.test(t) || (WINDOW.lastIndex = 0)).length, 1);
    WINDOW.lastIndex = 0;
    assert.match(h, /<div class="lvhead"><h3>Deal outcomes<\/h3><span class="small">Created Aug 1, 2023 to Jul 21, 2025<\/span>/);
  }
});

test("an aggregate row's counts open the union of its lanes' deals", () => {
  const h = funnelHtml(total, "won");
  const n = Number(/Won <b>([\d,]+)<\/b>/.exec(h)[1].replace(/,/g, ""));
  assert.match(h, new RegExp(`10 of ${n}, largest first`));
});

test("the plan assumption's win-rate evidence drawer has the same controls over its model lanes", () => {
  const h = itemHtml(ITEM, "unresolved");
  assert.match(h, /data-value="unresolved" data-key="outcome:unresolved" aria-pressed="true"/);
  assert.match(h, /<h3>Unresolved deals<\/h3>/);
  assert.ok(h.includes(">Open at</div>") && h.includes(">Age</div>"));
  assert.ok(!/deals created [A-Z][a-z]{2} \d+, \d{4} to/.test(visibleBlocks(h).join("|")), "the old window sentence is gone");
});

test("a drawer that is not a win rate has no outcome controls", () => {
  const cycle = Object.keys(doc.evidence_by_item).find((k) => k.startsWith("sales_cycle_median"));
  assert.ok(!itemHtml(cycle).includes('data-action="outcome"'));
});

test("the click table has the two actions, and every drawer-opening action clears the choice", async () => {
  const src = readFileSync(new URL("./screen.js", import.meta.url), "utf8");
  const start = src.indexOf("const actions = {");
  const table = src.slice(start, src.indexOf("\n};", start));
  assert.match(table, /^  outcome\(el\) \{/m);
  assert.match(table, /^  showoutcome\(\) \{/m);
  for (const name of ["cell", "openlane", "item"]) {
    const at = table.indexOf(`  ${name}(el) {`);
    assert.ok(table.slice(at, table.indexOf("\n  },", at)).includes("Object.assign(ui, freshDrawer()"), name);
  }
  const { freshDrawer } = await import("./drawer.js");
  assert.equal(freshDrawer().outcome, null);
});

test("the evidence drawer lists its deals once: the outcome section follows By source and no second deals table is drawn", () => {
  const h = itemHtml(ITEM, "won");
  assert.ok(h.indexOf("By source") > 0 && h.indexOf("By source") < h.indexOf("Deal outcomes"));
  assert.equal([...h.matchAll(/>Opportunity</g)].length, 1);
});
