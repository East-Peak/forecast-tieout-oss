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

// ---- the open-pipeline week drawer ---------------------------------------------------------------------

test("an open-pipeline week's drawer: three figures, two charts of every week, three movement buttons, the deals created", () => {
  const weeks = doc.history.open_balance.weeks;
  const date = "2025-04-27";
  const h = html(`open:${date}`);
  const made = doc.history.weeks.find((w) => w.end === date);
  assert.equal([...h.matchAll(/<div class="box/g)].length, 3);
  assert.ok(h.includes("What moved that week") && h.includes("Created that week"));
  assert.deepEqual(attrs(h, /data-ov="(open:[^"]+)"/g), [...weeks, ...weeks].map((w) => `open:${w.date}`), "every week, in both charts");
  assert.equal([...h.matchAll(/data-ov="week:2025-04-27"/g)].length, 3);
  assert.equal([...h.matchAll(/data-deal-row="/g)].length, made.admissions);
  assert.equal([...h.matchAll(/class="ov-band[^"]*peak/g)].length, 2, "the selected week is marked in each chart");
  assert.ok(!h.includes("Independent count") || h.indexOf("Independent count") > h.indexOf("<details"), "the independent count is in the disclosure");
  assert.ok(!h.includes("Deals not listed for past week ends") || h.indexOf("Deals not listed") > h.indexOf("<details"));
  assert.ok(h.endsWith("</details></aside>"));
});

test("every week of every company draws without a stray value", () => {
  for (const { label, doc: d } of docs) {
    for (const w of d.history.open_balance.weeks) {
      const h = html(`open:${w.date}`, d);
      assert.ok(!/undefined|NaN|null/.test(h.replace(/aria-modal="false"/g, "")), `${label} ${w.date}`);
    }
  }
});
