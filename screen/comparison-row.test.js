// The figures at the top of every drawer: each box holds the same four rows, so values never move.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { drawerModel, drawerHtml } from "./drawer.js";
import { hierarchyView, resolvePeriod } from "./period-model.js";

const doc = JSON.parse(readFileSync(new URL("./data/demand_limited_1.json", import.meta.url)));
const funnel = doc.funnel;
const ROWS = ["label", "nl", "big", "small note"];

const boxesOf = (html) => [...html.matchAll(/<div class="box[^"]*">(.*?)<\/div>/g)].map((m) => m[1]);
const rowsOf = (box) => [...box.matchAll(/<span class="([^"]*)"/g)].map((m) => m[1].replace(/ (scoped|na|wide)\b/g, "").replace(/ tone.*/, ""));

function assertFourRows(html, what) {
  const boxes = boxesOf(html);
  assert.ok(boxes.length >= 1, `${what}: has figures`);
  for (const b of boxes) assert.deepEqual(rowsOf(b), ROWS, `${what}: ${b.slice(0, 80)}`);
}

test("every item drawer's boxes carry label, basis, value and note, in that order", () => {
  const ids = [...Object.keys(doc.evidence_by_item), ...Object.keys(doc.scenario_by_item)];
  let n = 0;
  for (const id of new Set(ids)) {
    const model = drawerModel(doc, funnel, { kind: "item", id }, {});
    if (!model) continue;
    assertFourRows(drawerHtml({ kind: "item", id }, model), id);
    n++;
  }
  assert.ok(n > 10, "many item drawers checked");
});

test("a not-like-for-like basis fills the basis row of the Estimate box only; the others keep it empty", () => {
  let seen = false;
  for (const id of Object.keys(doc.evidence_by_item)) {
    const model = drawerModel(doc, funnel, { kind: "item", id }, {});
    if (!model?.notLikeForLike || !model.boxes || model.boxes.length !== 3) continue;
    const boxes = boxesOf(drawerHtml({ kind: "item", id }, model));
    if (boxes.length !== 3) continue;
    seen = true;
    assert.match(boxes[1], /<span class="nl"[^>]*>[^<]+<\/span>/);
    for (const i of [0, 2]) assert.match(boxes[i], /<span class="nl"><\/span>/);
  }
  assert.ok(seen, "the document has a not-like-for-like input");
});

test("every cell drawer's figures hold the same four rows", () => {
  const grid = hierarchyView(funnel, "segment");
  const period = resolvePeriod(funnel.window, "full");
  let checked = 0;
  for (const row of grid.rows.slice(0, 3)) {
    for (const stage of funnel.stages.slice(0, 8)) {
      for (const kind of ["series", "figures"]) {
        const drawer = { kind };
        const model = drawerModel(doc, grid, drawer, { row, stage, period });
        if (model?.boxes?.length) {
          assertFourRows(drawerHtml(drawer, model), `${row.id} ${stage.id} ${kind}`);
          checked++;
        }
      }
    }
  }
  assert.ok(checked > 5, "cell drawers checked");
});

test("the stylesheet fixes the first three rows and keeps values in neutral ink", () => {
  const css = readFileSync(new URL("./detail.css", import.meta.url), "utf8");
  assert.match(css, /\.rates > \.box \{[^}]*grid-template-rows: subgrid/);
  assert.match(css, /\.rates \.big, \.rates \.big\.na, \.rates \.big\.wide \{[^}]*min-height: var\(--lh-figure-large\); line-height: var\(--lh-figure-large\)/);
  assert.doesNotMatch(css, /\.rates \.(behind|ahead) \.big \{[^}]*color/);
});
