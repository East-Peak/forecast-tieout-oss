// Optional slots are reserved, not removed: a block that is sometimes empty keeps its place in the layout.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { drawerModel, drawerHtml, ui } from "./drawer.js";
import { assumptionsHtml } from "./views.js";
import { overviewHtml } from "./overview-view.js";

const doc = JSON.parse(readFileSync(new URL("./data/demand_limited_1.json", import.meta.url)));
const css = (n) => readFileSync(new URL(`./${n}.css`, import.meta.url), "utf8");
const scenarioIds = Object.keys(doc.scenario_by_item);

test("the scenario panel always renders its Reset button and its explanation row", () => {
  let panels = 0;
  for (const id of scenarioIds) {
    for (const active of [null, id]) {
      ui.active = active;
      const model = drawerModel(doc, doc.funnel, { kind: "item", id }, {});
      if (!model?.toggle) continue;
      const html = drawerHtml({ kind: "item", id }, model);
      panels++;
      assert.match(html, /<button type="button" class="btn reset( idle)?" data-action="reset">Reset<\/button>/, id);
      assert.match(html, /<span class="small addback">/, id);
      assert.equal(/class="btn reset idle"/.test(html), !active, `${id}: Reset is hidden exactly when no scenario is active`);
    }
  }
  ui.active = null;
  assert.ok(panels > 4, "scenario panels checked");
});

test("hidden slots use visibility, never display, so they keep their space", () => {
  const detail = css("detail");
  assert.match(detail, /\.btn\.idle \{ visibility: hidden; \}/);
  assert.match(detail, /\.toggle \.addback \{ min-height: var\(--lh-caption\); \}/);
});

test("every assumption row has the count line, with or without a count", () => {
  ui.segment = null;
  const html = assumptionsHtml(doc);
  const items = html.split(/<(?:button|div) type="button" class="item |<div class="item /).slice(1);
  assert.ok(items.length > 3);
  for (const it of items) {
    const lines = (it.match(/<span class="imeta">/g) ?? []).length;
    // an overall row also has the impact sublabel
    assert.equal(lines, /^cols[^>]*data-action="overall"/.test(it) ? 3 : 2, "lane line and count line");
  }
});

test("an assumption row keeps one left inset in every state", () => {
  const detail = css("detail");
  assert.match(detail, /\.item \{[^}]*padding: 8px 8px;/);
  assert.doesNotMatch(detail, /\.item\.live \{[^}]*padding/);
  assert.doesNotMatch(detail, /\.smalllist \.item/);
  assert.match(detail, /\.cols \{[^}]*align-items: baseline/);
});

test("the Overview tiles, the walks and their columns share rows through subgrids", () => {
  const ov = css("overview");
  assert.match(ov, /\.overview \.ov-tile \{[^}]*grid-row: span 3; grid-template-rows: subgrid/);
  assert.match(ov, /\.ov-col \{[^}]*grid-row: span 3; grid-template-rows: subgrid/);
  assert.match(ov, /\.ov-pair > \.ov-card \{[^}]*grid-row: span 4; grid-template-rows: subgrid/);
  const html = overviewHtml(doc);
  for (const m of html.matchAll(/<div class="ov-cols [^"]*" style="--n:(\d+)">/g)) assert.ok(Number(m[1]) >= 2);
  const pairs = html.split('<div class="ov-pair">')[1];
  assert.equal((pairs.match(/<div class="ov-notes">/g) ?? []).length, 2, "each walk has its notes row");
  for (const card of pairs.split("<section").slice(1)) {
    assert.match(card, /<h2>[^]*?<div class="ov-sub">[^]*?<div role="group"[^]*?<div class="ov-notes">/, "title, subtitle, chart, notes");
  }
});
