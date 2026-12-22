// The Plan assumptions table with overall rows above the lane rows.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { assumptionsHtml } from "./views.js";
import { ui } from "./drawer.js";
import { overallDoc } from "./overall-fixture.js";

const doc = overallDoc();
const render = (d, { segment = "Enterprise", overall = null } = {}) => {
  ui.segment = segment;
  ui.overall = overall;
  ui.active = null;
  ui.small = true;
  const html = assumptionsHtml(d);
  ui.segment = null;
  ui.overall = null;
  ui.small = false;
  return html;
};
const overallRowsOf = (html) => [...html.matchAll(/<button type="button" class="item cols[^"]*" data-action="overall"[^>]*>[\s\S]*?<\/button>/g)].map((m) => m[0]);
const laneRowsOf = (html) => [...html.matchAll(/<(?:button type="button"|div) class="item cols[^"]*"[^>]*data-item-id="([^"]+)"/g)].map((m) => m[1]);
const text = (html) => html.replace(/<[^>]*>/g, " ").replace(/\s+/g, " ");

test("the first tab reads Overall, and its headline follows", () => {
  const html = render(doc, { segment: "Total" });
  const tabs = [...html.matchAll(/data-action="segment" data-value="([^"]+)" data-key="[^"]+" aria-pressed="(?:true|false)">([^<]+)<\/button>/g)];
  assert.equal(tabs[0][1], "Total");
  assert.equal(tabs[0][2], "Overall");
  assert.match(html, /<h3>Overall: \$[\d.]+M (below|above) plan<\/h3>/);
  assert.doesNotMatch(html, /All segments/);
});

test("every tab starts with the overall rows, in order, set apart by quiet group labels", () => {
  for (const segment of Object.keys(doc.bridge)) {
    const html = render(doc, { segment });
    const rows = overallRowsOf(html);
    assert.deepEqual(rows.map((r) => r.match(/data-value="([^"]+)"/)[1]), ["win_rate", "average_deal", "mql_to_opportunity"], segment);
    const labels = [...html.matchAll(/<div class="group"[^>]*>([^<]*)<\/div>/g)].map((m) => m[1]);
    assert.deepEqual(labels, ["Overall", "By lane"], segment);
    const at = (s) => html.indexOf(s);
    assert.ok(at(">Overall</div>") < at(rows[0]) && at(rows[2]) < at(">By lane</div>") && at(">By lane</div>") < at("data-item-id="), segment);
  }
});

test("an overall row has the lane row's columns: name, sublabel, plan, evidence, mark, annual impact", () => {
  const [win, deal, mql] = overallRowsOf(render(doc));
  assert.match(win, /<span class="nm" title="Modeled: [^"]*">Win rate<\/span>/);
  assert.match(win, /<span class="imeta">at plan mix<\/span>/);
  assert.match(win, /<span class="r plan"[^>]*>30%<\/span>/);
  assert.match(win, /<b>25%<\/b>/);
  assert.match(win, /<span class="ibarcell"><span class="ibar">/);
  assert.match(win, /sum of lanes/);
  assert.match(deal, /<span class="imeta">full-year forecast<\/span>/);
  assert.match(deal, /<span class="imeta">\$40K to date<\/span>/);
  assert.ok(win.match(/class="rangetext[^"]*"/));
  assert.match(win, /−\$676K to −\$632K/);
  assert.doesNotMatch(win, /class="pill"/);
  assert.match(mql, /<span class="pill">Different basis<\/span>[\s\S]*<span class="ibasis">Cohort rate vs monthly flow<\/span>/);
});

test("a null evidence is the quiet empty cell, a null sum too", () => {
  const d = overallDoc(() => ({ win_rate: { evidence_value: null, removal_sum_cents: null } }));
  const [win] = overallRowsOf(render(d));
  assert.equal((win.match(/class="na"/g) ?? []).length, 2);
  assert.match(win, /not available/);
  assert.doesNotMatch(win, /class="ibar"/);
});

test("a partial coverage sublabel names the lanes", () => {
  const d = overallDoc(() => ({ win_rate: { coverage: { members: 2, of: 3 } } }));
  assert.match(overallRowsOf(render(d))[0], /at plan mix · 2 of 3 lanes/);
});

test("overall rows are buttons that say whether they are pressed; none is pressed by default", () => {
  const rows = overallRowsOf(render(doc));
  for (const r of rows) assert.match(r, /aria-pressed="false"/);
  assert.ok(rows.every((r) => /data-key="overall:[a-z_]+"/.test(r)));
});

test("a pressed row filters the lanes to its items, wears the selected style, and the lane label names it", () => {
  const html = render(doc, { overall: "win_rate" });
  const rows = overallRowsOf(html);
  assert.match(rows[0], /class="item cols sel"/);
  assert.match(rows[0], /aria-pressed="true"/);
  assert.match(rows[1], /aria-pressed="false"/);
  assert.match(html, /<div class="group"[^>]*>By lane · Win rate<\/div>/);
  assert.deepEqual(laneRowsOf(html).sort(), [...doc.bridge.Enterprise.assumptions.overall[0].items].sort());
  const all = render(doc);
  assert.ok(laneRowsOf(all).length > laneRowsOf(html).length);
});

test("an omitted metric leaves nothing behind: no row, no reason", () => {
  const html = render(doc);
  assert.doesNotMatch(text(html), /no curves/);
  assert.equal(overallRowsOf(html).length, 3);
});

test("without overall the table is as it was: no group labels, no overall rows, lanes unfiltered", () => {
  const bare = structuredClone(doc);
  for (const b of Object.values(bare.bridge)) delete b.assumptions.overall;
  for (const segment of Object.keys(bare.bridge)) {
    const html = render(bare, { segment, overall: "win_rate" });
    assert.doesNotMatch(html, /class="group"|By lane|data-action="overall"/);
    assert.equal(laneRowsOf(html).length, laneRowsOf(render(doc, { segment })).length);
  }
  for (const b of Object.values(bare.bridge)) b.assumptions.overall = [];
  assert.doesNotMatch(render(bare), /class="group"|data-action="overall"/);
});

test("the screen handles the click: toggles the filter, and a tab change clears it", () => {
  const src = readFileSync(new URL("./screen.js", import.meta.url), "utf8");
  const body = src.slice(src.indexOf("  overall(el) {"), src.indexOf("  small() {"));
  assert.match(body, /ui\.overall = toggleOverall\(ui\.overall, el\.dataset\.value\)/);
  assert.match(body, /\$app\.querySelector\(`\[data-key="overall:/);
  const seg = src.slice(src.indexOf("  segment(el) {"), src.indexOf("  overall(el) {"));
  assert.match(seg, /ui\.overall = null/);
});

test("the selected row shares the live row's style, the group label uses tokens", () => {
  const css = readFileSync(new URL("./detail.css", import.meta.url), "utf8");
  assert.match(css, /\.item\.live, \.item\.sel \{/);
  assert.match(css, /\.items \.group \{[^}]*var\(--text-caption\)[^}]*var\(--ink-3\)/);
});

test("sign rule: a positive impact is never red and a negative one never green, whatever the mark's direction", () => {
  const d = overallDoc(() => ({ win_rate: { removal_sum_cents: 5_000_000, add_back_sum_cents: 9_000_000 } })); // evidence below plan, impact negative of the gap = shown as -; flip below
  for (const segment of Object.keys(d.bridge)) {
    for (const r of overallRowsOf(render(d, { segment }))) {
      const m = r.match(/<span class="rangetext([^"]*)"[^>]*>([^<]*)</);
      if (!m) continue;
      if (/^\+/.test(m[2])) assert.doesNotMatch(m[1], /bad/, m[2]);
      if (/^−/.test(m[2])) assert.doesNotMatch(m[1], /good/, m[2]);
    }
  }
});

test("the overall rows add no prose: group labels and sublabels are terse labels", () => {
  const html = render(doc);
  const labels = [...html.matchAll(/<div class="group"[^>]*>([^<]*)<\/div>/g)].map((m) => m[1]);
  const subs = overallRowsOf(html).flatMap((r) => [...r.matchAll(/<span class="imeta">([^<]*)<\/span>/g)].map((m) => m[1]));
  for (const t of [...labels, ...subs]) assert.ok(t.split(/\s+/).filter((w) => /^[A-Za-z]+$/.test(w)).length < 6, t);
});

test("a row with a method note carries it on the name's hover", () => {
  const d = overallDoc((name) => ({ win_rate: { method_note: "Lane rates at one mix." } }));
  const [first] = overallRowsOf(render(d));
  assert.match(first, /<span class="nm" title="Lane rates at one mix\.">Win rate<\/span>/);
  assert.ok(overallRowsOf(render(doc))[0].includes('title="Modeled: won share of resolved opportunities'));
});

const WIN_TIP = "Modeled: won share of resolved opportunities, from sales acceptance, adjusted for deals still open.";
const CYCLE_TIP = "Time from sales acceptance to a win.";
const laneRowOf = (html, metric) => [...html.matchAll(/<(?:button type="button"|div) class="item cols[^"]*"[^>]*data-item-id="[^"]*"[\s\S]*?<\/(?:button|div)>/g)].map((m) => m[0]).find((r) => r.includes(`>${metric}</span>`));

test("a win rate row with no method note says what the rate is on its name's hover", () => {
  const html = render(doc);
  assert.ok(overallRowsOf(html)[0].includes(`<span class="nm" title="${WIN_TIP}">Win rate</span>`));
  assert.match(laneRowOf(html, "Win rate"), new RegExp(`<span class="nm[^"]*" title="${WIN_TIP}">Win rate</span>`));
});

test("a sales cycle lane row says what the cycle runs from, and a win rate method note stays the only hover on its name", () => {
  assert.match(laneRowOf(render(doc), "Sales cycle"), new RegExp(`<span class="nm[^"]*" title="${CYCLE_TIP}">Sales cycle</span>`));
  const noted = overallDoc(() => ({ win_rate: { method_note: "Lane rates at one mix." } }));
  const [first] = overallRowsOf(render(noted));
  assert.ok(first.includes(`title="Lane rates at one mix."`) && !first.includes(WIN_TIP));
});
