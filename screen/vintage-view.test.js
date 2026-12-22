// The Forecast by vintage card as markup: every column hovers its four parts and is a button that opens its drawer.
import { test } from "node:test";
import assert from "node:assert/strict";
import { docs, unescape } from "./drawer-sweep.js";
import { overviewHtml } from "./overview-view.js";
import { vintageHtml } from "./vintage-view.js";
import { vintageSeries } from "./vintage-model.js";

const card = (html) => html.match(/<section class="ov-card vt-card"[^>]*>[\s\S]*?<\/section>/)?.[0] ?? "";

for (const { label, doc } of docs) {
  const page = overviewHtml(doc);
  const html = card(page);
  const v = vintageSeries(doc);

  test(`${label}: the card sits after Forecast composition, in a card with its title, subtitle and legend`, () => {
    assert.ok(html, "card found");
    assert.ok(page.indexOf("Forecast composition") < page.indexOf("Forecast by vintage") && page.indexOf("Forecast by vintage") < page.indexOf("Pipeline created"));
    assert.match(html, /<h2 tabindex="-1">Forecast by vintage<\/h2><span class="ov-sub">Full year, each month end re-run with today's model<\/span>/);
    for (const name of ["Booked", "Open deals", "Lost deals reopening", "Future pipeline"]) assert.ok(html.includes(`</i>${name}</span>`), name);
    assert.ok(html.includes(v.plan.text));
  });

  test(`${label}: a column per vintage with its total above, its as-of label under it and a hover tip of the four parts`, () => {
    const cols = [...html.matchAll(/<button type="button" class="vt-col(?: muted)?"[^>]*>/g)].map((m) => m[0]);
    assert.equal(cols.length, v.columns.length);
    for (const [i, tag] of cols.entries()) {
      assert.match(tag, /data-tip="[^"]{20,}"/);
      assert.ok(unescape(tag).includes(v.columns[i].tip), v.columns[i].label);
      assert.match(tag, /aria-label="[^"]+"/);
    }
    for (const c of v.columns) assert.ok(html.includes(`<span class="vt-total">${c.text}</span>`) && html.includes(`<span class="vt-asof">${c.label}</span>`), c.label);
    assert.equal([...html.matchAll(/<i class="vt-part"/g)].length, v.columns.length * 4);
    assert.equal([...html.matchAll(/class="vt-plan"/g)].length, v.columns.length, "the plan line crosses every column");
  });

  test(`${label}: a column is a button that opens its vintage's drawer, and brings focus back on close`, () => {
    const cols = [...html.matchAll(/<button type="button" class="vt-col(?: muted)?"[^>]*>/g)].map((m) => unescape(m[0]));
    assert.equal(cols.length, v.columns.length);
    for (const [i, tag] of cols.entries()) {
      assert.ok(tag.includes(`data-action="ov" data-ov="${v.columns[i].id}" data-key="ov:${v.columns[i].id}"`), v.columns[i].label);
      assert.ok(!/role="img"/.test(tag));
    }
    assert.ok(!/<a\b|tabindex="0"/.test(html));
  });

  test(`${label}: the Revision row, signed and toned; the footer quiet; the basis behind Method`, () => {
    assert.match(html, /<span class="vt-rlabel">Revision<\/span>/);
    for (const c of v.columns) {
      if (c.revision) assert.ok(html.includes(`<span class="vt-rev ${c.revision.tone}">${c.revision.text}</span>`), c.label);
    }
    assert.ok(html.includes(`<div class="ov-sub">${v.footer}</div>`));
    assert.match(html, /<details class="method"><summary>Method<\/summary>/);
    assert.ok(!/<details[^>]*open/.test(html));
    assert.ok(html.indexOf("<details") > html.indexOf(v.footer), "Method last");
  });
}

test("an incomplete vintage is muted, says so where its revision would be, and the footer counts it", () => {
  const d = structuredClone(docs[0].doc);
  d.forecast_vintages.vintages[3].complete = false;
  const html = card(overviewHtml(d));
  assert.equal([...html.matchAll(/vt-col muted/g)].length, 1);
  assert.equal([...html.matchAll(/<span class="vt-rev none">Not compared<\/span>/g)].length, 2, "the muted one and the one after it");
  assert.match(html, /1 vintage not compared/);
});

test("a document with no vintages draws no card", () => {
  const d = structuredClone(docs[0].doc);
  delete d.forecast_vintages;
  assert.equal(vintageHtml(d), "");
  assert.ok(!overviewHtml(d).includes("Forecast by vintage"));
});
