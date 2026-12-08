// The Forecast by vintage drawer as markup: the drawer chrome the Overview's drawers share, two tables, a way to the neighbors.
import { test } from "node:test";
import assert from "node:assert/strict";
import { docs, unescape } from "./drawer-sweep.js";
import { overviewDrawerHtml } from "./overview-view.js";
import { drawerFor } from "./overview-model.js";
import { vintageSeries } from "./vintage-model.js";
import { vintageView } from "./vintage-drawer-model.js";
import { esc } from "./drawer.js";
import { fmtDate } from "./model.js";

const open = (doc, i) => overviewDrawerHtml(drawerFor(doc, vintageSeries(doc).columns[i].id));
const titles = (h) => [...h.matchAll(/<h3>([^<]*)<\/h3>/g)].map((m) => unescape(m[1]));

for (const { label, doc } of docs) {
  test(`${label}: every vintage's drawer has the shared chrome, a composition table and its place in the series`, () => {
    for (const [i, c] of vintageSeries(doc).columns.entries()) {
      const h = open(doc, i);
      assert.match(h, /^<aside class="drawer od" role="dialog" aria-modal="false" aria-labelledby="dtitle">/);
      assert.ok(h.includes(`<h2 id="dtitle">${c.label}</h2>`), c.label);
      assert.ok(h.includes('data-action="close"'));
      assert.equal([...h.matchAll(/<div class="box/g)].length, 2);
      assert.deepEqual(titles(h), i === 0 ? ["Composition", "Adjacent vintages"] : ["Composition", `Revision since ${fmtDate(doc.forecast_vintages.vintages[i - 1].as_of)}`, "Adjacent vintages"]);
      assert.ok(h.endsWith("</details></aside>"));
      assert.match(h, /<details class="method"><summary>Method<\/summary>[\s\S]*parts are composition, not a cause/);
    }
  });
}

const { doc } = docs[0];

test("the composition table: a header, four part rows with their chart colors, a Total row, a cell per segment", () => {
  const h = open(doc, 2);
  const sec = h.match(/<section class="od-sec"><div class="od-h"><h3>Composition<\/h3>[\s\S]*?<\/section>/)[0];
  const v = vintageView(doc, doc.forecast_vintages.vintages[2].as_of).composition;
  assert.equal([...sec.matchAll(/<div class="deal h"/g)].length, 1);
  assert.equal([...sec.matchAll(/<div class="deal"/g)].length, 5);
  for (const r of v.rows) assert.ok(sec.includes(`<i class="od-sw" style="--c:${r.color}"></i>${r.label}`), r.label);
  for (const k of v.columns) assert.ok(sec.includes(`<div class="r">${k.label}</div>`), k.label);
  for (const cell of [...v.rows, v.total].flatMap((r) => r.cells)) assert.ok(sec.includes(`>${cell.text}</div>`), cell.text);
  assert.ok(sec.includes(`<div class="r amt">${v.total.cells[0].text}</div>`), "the total row is bold");
});

test("the revision table signs and tones its cells: a loss is behind, a gain ahead, nothing else colored", () => {
  const h = open(doc, 3);
  const sec = h.match(/<h3>Revision since Mar 31<\/h3>[\s\S]*?<\/section>/)[0];
  const r = vintageView(doc, doc.forecast_vintages.vintages[3].as_of).revision;
  for (const cell of [...r.rows, r.total].flatMap((x) => x.cells)) {
    const tone = cell.tone === "neutral" ? "" : ` ${cell.tone}`;
    assert.ok(sec.includes(`<div class="r${tone}">${esc(cell.text)}</div>`) || sec.includes(`<div class="r amt${tone}">${esc(cell.text)}</div>`), `${cell.text} ${cell.tone}`);
  }
  assert.ok([...sec.matchAll(/class="r(?: amt)? behind"/g)].length + [...sec.matchAll(/class="r(?: amt)? ahead"/g)].length > 0);
});

test("neighbors are buttons into the Overview's drawer action, the same as any column; no deal is linked", () => {
  const h = open(doc, 2);
  assert.deepEqual([...h.matchAll(/data-action="ov" data-ov="([^"]+)"/g)].map((m) => unescape(m[1])), ["vintage:2025-02-28", "vintage:2025-04-30"]);
  assert.ok(!/data-action="deal"|data-deal/.test(h));
  assert.ok(!h.includes("aria-current"));
});

test("the chip to the earlier vintage is marked so its arrow points back", () => {
  const h = open(doc, 2);
  assert.match(h, /class="chip link prev"[^>]*data-ov="vintage:2025-02-28"/);
  assert.match(h, /class="chip link"[^>]*data-ov="vintage:2025-04-30"/);
});

test("an incomplete vintage states it in one plain line and draws no revision table", () => {
  const d = structuredClone(doc);
  d.forecast_vintages.vintages[3].complete = false;
  d.forecast_vintages.vintages[3].lanes_without_future = ["a", "b"];
  const h = overviewDrawerHtml(drawerFor(d, "vintage:2025-04-30"));
  assert.ok(h.includes('<p class="ov-note">2 lanes have no future-production estimate at this date.</p>'));
  assert.deepEqual(titles(h), ["Composition", "Adjacent vintages"]);
});
