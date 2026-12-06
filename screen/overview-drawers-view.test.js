// The Month, Open-pipeline-week and Forecast drawers as markup: every mark is a button that leads somewhere, and the deals open the deal drawer.
import { test } from "node:test";
import assert from "node:assert/strict";
import { overviewDrawerHtml } from "./overview-view.js";
import { drawerFor } from "./overview-model.js";
import { docs, unescape } from "./drawer-sweep.js";

const doc = docs[0].doc;
const html = (id, d = doc) => overviewDrawerHtml(drawerFor(d, id));
const attrs = (h, re) => [...h.matchAll(re)].map((m) => unescape(m[1]));

// ---- the month drawer ----------------------------------------------------------------------------------

test("a forecast month's drawer: three figures, twelve month buttons, three segment buttons, five deals that open the deal drawer", () => {
  const h = html("month:2025-08");
  assert.equal([...h.matchAll(/<div class="box/g)].length, 3);
  assert.ok(h.includes("Each month against plan") && h.includes("August by segment") && h.includes("Deals most likely to book in August"));
  assert.deepEqual(attrs(h, /data-ov="(month:[^"]+)"/g), doc.monthly.Total.map((r) => `month:${r.month}`));
  assert.equal([...h.matchAll(/aria-current="true"/g)].length, 1);
  assert.match(h, /data-ov="month:2025-08"[^>]*aria-current="true"|aria-current="true"[^>]*data-ov="month:2025-08"/);
  assert.equal([...h.matchAll(/data-action="segmonth"/g)].length, 3);
  assert.match(h, /data-action="segmonth" data-row="Enterprise" data-period="202508"/);
  assert.equal([...h.matchAll(/data-deal-row="/g)].length, 5);
  assert.equal([...h.matchAll(/data-action="deal" data-deal-id="/g)].length, 5);
  assert.equal([...h.matchAll(/class="od-bar [^"]*fc/g)].length, 6, "the six forecast months are hatched");
  assert.equal([...h.matchAll(/class="od-bar [^"]*up/g)].length + [...h.matchAll(/class="od-bar [^"]*dn/g)].length, 12);
  assert.ok(h.endsWith("</details></aside>"));
});

test("a closed month's drawer lists the deals won in it, with the close date and bookings", () => {
  const h = html("month:2025-07");
  const won = doc.deals.closed_won.filter((d) => d.closed.startsWith("2025-07"));
  assert.ok(h.includes("Deals won in July") && h.includes("Close date") && h.includes("Bookings"));
  assert.equal([...h.matchAll(/data-deal-row="/g)].length, won.length);
  assert.equal([...h.matchAll(/class="od-bar [^"]*fc/g)].length, 6);
});

test("every month of every company draws without a stray value", () => {
  for (const { label, doc: d } of docs) {
    for (const r of d.monthly.Total) {
      const h = html(`month:${r.month}`, d);
      assert.ok(!/undefined|NaN|null/.test(h.replace(/aria-modal="false"/g, "")), `${label} ${r.month}`);
    }
  }
});
