// The deal drawer's "Recorded history" section, and every registry deal opening a drawer.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dealDrawerHtml } from "./deal-view.js";
import { dealView, dealLookup } from "./deal-model.js";
import { visibleBlocks } from "./drawer-sweep.js";

const at = (f) => new URL(`./data/${f}`, import.meta.url);
const docs = JSON.parse(readFileSync(at("companies.json"))).map((c) => ({ label: c.label, doc: JSON.parse(readFileSync(at(c.file))) }));
const { doc } = docs[0];
const rows = doc.deal_registry.deals;
const html = (id) => dealDrawerHtml(dealView(doc, id), null);
const withImages = (n) => rows.find((r) => r[11].length === n && r[2] === "lost" && r[12].length)[0];

test("every deal of the registry opens a drawer with its recorded history: open, won, lost and deleted", () => {
  const seen = new Set();
  for (const { label, doc: d } of docs) {
    const find = dealLookup(d);
    for (const r of d.deal_registry.deals) {
      const v = dealView(d, r[0]);
      assert.ok(!v.missing, `${label} ${r[0]} resolves`);
      assert.equal(v.history.rows.length, r[11].length, `${label} ${r[0]}`);
      assert.equal(find(r[0].toLowerCase()).id, r[0]);
      seen.add(r[2]);
    }
  }
  assert.deepEqual([...seen].sort(), ["deleted", "lost", "open", "won"]);
});

test("a deal outside the registry has no history section", () => {
  assert.equal(dealView(doc, "zzz").history, undefined);
  const h = dealDrawerHtml({ ...dealView(doc, rows[0][0]), history: null }, null);
  assert.ok(!h.includes("Recorded history"));
});

test("the section follows the record and comes before the Method disclosure", () => {
  const h = html(withImages(4));
  const order = ['class="dfacts"', "Recorded history", "since created", "Events", "Changes", '<details class="method"'];
  order.reduce((prev, s) => {
    assert.ok(h.indexOf(s) > prev, `${s} comes after the part before it`);
    return h.indexOf(s);
  }, -1);
});

test("the chart is named and carries three legend keys; the Changes list has a row per image", () => {
  const id = withImages(4);
  const h = html(id);
  assert.match(h, /<svg class="hchart"[^>]*role="img" aria-label="Amount as recorded, 4 changes"/);
  for (const key of ["amount as recorded", "stage change", "other change"]) assert.ok(h.includes(`>${key}<`), key);
  assert.equal([...h.matchAll(/class="hrow"/g)].length, 4);
  assert.match(h, /<span class="hdate">[^<]+<\/span><span class="hwhat"><b>Created · sales accepted<\/b>/);
  assert.match(h, /Stage <i>[^<]*<\/i> → <b>/);
});

test("a deal with one image shows the count and the Created row, and no chart", () => {
  const id = rows.find((r) => r[11].length === 1)[0];
  const h = html(id);
  assert.match(h, /No changes since created</);
  assert.equal([...h.matchAll(/class="hrow"/g)].length, 1);
  assert.ok(!h.includes('class="hchart"'));
});

test("the events strip lists each event; a change recorded after close is a quiet chip", () => {
  const late = rows.find((r) => {
    const close = r[12].findLast((e) => e[0].startsWith("close"));
    return close && r[11].some((i) => i[0] > close[2]) && r[12].at(-1) === close && close[1] !== close[2].slice(0, 10);
  });
  const h = html(late[0]);
  assert.match(h, /class="hevent"[^>]*>[^<]*Closed (won|lost) [A-Z][a-z]{2} \d+, \d{4} · recorded /);
  assert.match(h, /class="dflag"><i><\/i>\d+ changes? recorded after close</);
});

test("the Method line is the document's own, and nothing is a sentence outside it", () => {
  const h = html(withImages(4));
  assert.ok(h.includes("each row is dated by when it was recorded"));
  assert.ok(!visibleBlocks(h).some((t) => t.includes("each row is dated")), "the basis is inside the closed disclosure");
});

// ---- every deal id a drawer or page lists is a link that opens a drawer ----

import { funnelDrawers, overviewDrawers, itemDrawers } from "./drawer-sweep.js";
import { dealsHtml } from "./views.js";
import { ui } from "./drawer.js";

const TEXT_IDS = /<(\w+)([^>]*)>([^<]*)</g;
const ID = /\b006[0-9A-Za-z]{12}\b/g;

test("every deal id in a funnel, Overview or assumption drawer or the Deals page is a button that opens a deal with its history", () => {
  let linked = 0;
  for (const { label, doc: d } of docs) {
    const registry = new Set(d.deal_registry.deals.map((r) => r[0]));
    const pages = [];
    for (const tab of ["open", "closed"]) {
      ui.page = { tab, sort: undefined, filters: {} };
      pages.push({ id: `deals ${tab}`, html: dealsHtml(d) });
    }
    for (const { id, html } of [...pages, ...funnelDrawers(d), ...overviewDrawers(d), ...itemDrawers(d)]) {
      for (const [, tag, attrs, text] of html.matchAll(TEXT_IDS)) {
        for (const found of text.match(ID) ?? []) {
          if (!registry.has(found)) continue;
          assert.ok(tag === "button" && /data-action="deal"/.test(attrs), `${label} ${id}: ${found} is listed but is not a link`);
          linked += 1;
        }
      }
      for (const m of html.matchAll(/data-deal-id="([^"]+)"/g)) {
        const v = dealView(d, m[1]);
        assert.ok(!v.missing, `${label} ${id}: ${m[1]} opens`);
        if (registry.has(m[1])) assert.ok(v.history, `${label} ${m[1]} has a history`);
      }
    }
  }
  assert.ok(linked > 500, `${linked} listed ids were checked`);
});
