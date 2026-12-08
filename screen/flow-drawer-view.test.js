// The drawer behind a figure of the Opportunity flow, as markup. Every figure comes from flow-model.js.
import { test } from "node:test";
import assert from "node:assert/strict";
import { docs, unescape } from "./drawer-sweep.js";
import { flowDrawer } from "./flow-model.js";
import { flowDrawerHtml, FLOW_CAP } from "./flow-drawer-view.js";

const open = (doc, id, extra = {}) => flowDrawer(doc, { id, basis: "created", period: "full", filters: {}, ...extra });

for (const { label, doc } of docs) {
  test(`${label}: the drawer is a dialog with a terse title, the population, the count and dollars, and one row per deal opening the deal`, () => {
    for (const id of ["tile:created", "tile:won", "stage:Proposal:lost", "source:BDR Outbound", "won"]) {
      const m = open(doc, id);
      const html = unescape(flowDrawerHtml(m));
      assert.match(html, /^<aside class="drawer od" role="dialog" aria-modal="false" aria-labelledby="dtitle">/);
      assert.ok(html.includes(`<h2 id="dtitle">${m.title}</h2>`), id);
      assert.ok(html.includes(m.sub), id);
      assert.ok(html.includes(`<span class="big">${m.countText}</span>`) && html.includes(m.centsText), id);
      const rows = html.match(/<div class="deal" data-deal-row="[^"]+"/g) ?? [];
      assert.equal(rows.length, Math.min(m.count, FLOW_CAP), id);
      assert.equal((html.match(/data-action="deal" data-deal-id="/g) ?? []).length, rows.length);
      assert.deepEqual([...html.matchAll(/data-deal-row="([^"]+)"/g)].map((x) => x[1]), m.dealIds.slice(0, FLOW_CAP));
    }
  });

  test(`${label}: a long list shows its first rows and a Show all button; Show all lists every deal`, () => {
    const m = open(doc, "tile:created");
    assert.ok(m.count > FLOW_CAP);
    const html = flowDrawerHtml(m);
    assert.ok(html.includes(`<button type="button" class="link more" data-action="showall" data-key="showall">Show all ${m.countText}</button>`));
    assert.equal(flowDrawerHtml(m, { all: true }).match(/data-deal-row=/g).length, m.count);
    assert.ok(!flowDrawerHtml(m, { all: true }).includes("Show all"));
  });

  test(`${label}: the drawer leads onward, and carries the Open in Pipeline link only where the model has one`, () => {
    const withLink = open(doc, "stage:Discovery:open");
    assert.ok(withLink.href);
    assert.ok(flowDrawerHtml(withLink).includes(`<a class="link" href="#${withLink.href}">Open in Pipeline</a>`));
    assert.ok(!flowDrawerHtml(open(doc, "stage:Discovery:lost")).includes("Open in Pipeline"));
    for (const id of ["tile:created", "source:Marketing", "stage:Discovery:lost"]) {
      const actions = new Set([...flowDrawerHtml(open(doc, id)).matchAll(/data-action="([^"]+)"/g)].map((x) => x[1]));
      assert.ok(actions.has("deal") && [...actions].every((a) => ["close", "deal", "showall"].includes(a)), id); // a deal opens as everywhere; no dead end
    }
  });
}

test("a drawer with no deals says so instead of drawing an empty table", () => {
  const { doc } = docs[0];
  const m = { ...open(doc, "won"), count: 0, countText: "0", rows: [], dealIds: [] };
  const html = flowDrawerHtml(m);
  assert.ok(html.includes("No deals."));
  assert.ok(!html.includes('class="dtable'));
});
