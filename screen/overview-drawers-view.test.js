// The Month, Open-pipeline-week and Forecast drawers as markup: every mark is a button that leads somewhere, and the deals open the deal drawer.
import { test } from "node:test";
import assert from "node:assert/strict";
import { overviewDrawerHtml } from "./overview-view.js";
import { drawerFor } from "./overview-model.js";
import { docs, unescape } from "./drawer-sweep.js";
import { forecastView } from "./overview-drawers-model.js";

const doc = docs[0].doc;
const html = (id, d = doc) => overviewDrawerHtml(drawerFor(d, id));
const attrs = (h, re) => [...h.matchAll(re)].map((m) => unescape(m[1]));

// ---- the month drawer ----------------------------------------------------------------------------------

test("a forecast month's drawer: three figures, twelve month buttons, three segment buttons, five deals that open the deal drawer", () => {
  const h = html("month:2025-08");
  assert.equal([...h.matchAll(/<div class="box/g)].length, 3);
  assert.ok(h.includes("Monthly vs plan") && h.includes("August by segment") && h.includes("Top expected deals, August"));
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
  assert.ok(h.includes("Pipeline movement") && h.includes("Deals created"));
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

// ---- the forecast drawer -------------------------------------------------------------------------------

test("the forecast drawer: three figures, a four-part bar of buttons, a row per segment, a dot per open deal, the open-deal table", () => {
  const h = html("tile:forecast");
  assert.equal([...h.matchAll(/<div class="box/g)].length, 3);
  for (const t of ["Composition", "By segment", "Open deals: days past due vs expected value", ">Open deals<"]) assert.ok(h.includes(t), t);
  assert.deepEqual(attrs(h, /class="od-part[^"]*"[^>]*data-ov="(wf:[^"]+)"/g), ["wf:booked", "wf:open", "wf:new", "wf:reopen"]);
  assert.equal([...h.matchAll(/<button type="button" class="od-part [^"]*fc/g)].length, 2, "the two parts not yet booked are hatched");
  assert.deepEqual(attrs(h, /data-action="assump" data-value="([^"]+)"/g), ["Enterprise", "Mid-Market", "SMB"]);
  assert.equal([...h.matchAll(/class="od-dot /g)].length, doc.deals.open.length);
  assert.equal([...h.matchAll(/class="od-dot [^>]*data-action="deal" data-deal-id="/g)].length, doc.deals.open.length);
  assert.match(h, /aria-label="006SY\d+: [A-Za-z]+, close date [A-Z][a-z]{2} \d{1,2}, \d{4}, \$[\d,]+ expected"/);
  assert.match(h, /\d+ past close date, \$\d+\.\d\dM expected/);
  assert.ok(h.includes('data-key="fh:closed"') || h.includes("Close date"), "the table has its Close date column");
  assert.ok(h.includes('title="Past its close date"'));
  assert.ok(h.endsWith("</details></aside>"));
});

test("every company's forecast drawer draws without a stray value, with a part at zero too", () => {
  for (const { label, doc: d } of docs) {
    const h = html("tile:forecast", d);
    assert.ok(!/undefined|NaN|null/.test(h.replace(/aria-modal="false"/g, "")), label);
  }
  const zero = structuredClone(doc);
  zero.forecast_composition.Total.from_lost_deals_reopening_cents = 0;
  const h = html("tile:forecast", zero);
  assert.equal([...h.matchAll(/<button type="button" class="od-part /g)].length, 3, "a part with no dollars has no button");
  assert.ok(!/NaN/.test(h));
});

test("each segment row of the forecast drawer names a tab the Plan assumptions page has", async () => {
  const { assumptionsHtml } = await import("./views.js");
  const { ui } = await import("./drawer.js");
  for (const { label, doc: d } of docs) {
    for (const s of forecastView(d).segments) {
      ui.segment = s.name;
      assert.ok(assumptionsHtml(d).includes(`data-key="segment:${s.name}" aria-pressed="true"`), `${label} ${s.name}`);
    }
  }
  ui.segment = null;
});

// ---- the part and gap drawers --------------------------------------------------------------------------

import { buildView } from "./model.js";
import { fmtMillions as fmtM, fmtSignedMillions as fmtS } from "./model.js";

const tabsOf = (d) => buildView(d, {}).rows.map((r) => r.name);
const stripped = (h) => h.replace(/aria-modal="false"/g, "");

test("the Future pipeline and Lost deals reopening drawers share one layout: tiles, By segment, Inputs, Method", () => {
  for (const { label, doc: d } of docs) {
    for (const [id, title] of [["wf:new", "Future pipeline"], ["wf:reopen", "Lost deals reopening"]]) {
      const h = html(id, d);
      assert.ok(h.includes(`>${title}</h2>`), `${label} ${id}`);
      assert.equal([...h.matchAll(/<div class="box/g)].length, 2, "amount with its share, months ahead");
      assert.ok(h.includes("Months ahead") && h.includes("of the ") && h.includes(" forecast"));
      assert.ok(h.includes(">By segment<") && h.includes(">Inputs<"));
      assert.ok(!h.includes(">By month<"), "the document has no figure by month");
      assert.ok(h.indexOf(">By segment<") < h.indexOf(">Inputs<") && h.indexOf(">Inputs<") < h.indexOf("<details"));
      assert.ok(h.endsWith("</details></aside>"));
      assert.ok(!/undefined|NaN|null/.test(stripped(h)), `${label} ${id}`);
    }
  }
});

test("each segment row of a part's drawer shows its amount and share of its own forecast, and opens that segment's Plan assumptions tab", () => {
  for (const { label, doc: d } of docs) {
    const h = html("wf:new", d);
    const rows = [...h.matchAll(/<button type="button" class="od-row"[^>]*data-action="assump" data-value="([^"]+)"[^>]*>([\s\S]*?)<\/button>/g)];
    assert.deepEqual(rows.map((r) => unescape(r[1])), Object.keys(d.grid).filter((n) => n !== "Total"), label);
    for (const r of rows) {
      assert.ok(tabsOf(d).includes(unescape(r[1])), "a real tab");
      assert.match(r[2], /of its forecast<\/span>/);
      assert.match(r[2], /class="od-fill fc orange"/);
    }
    assert.ok(html("wf:reopen", d).includes('class="od-fill fc violet"'));
  }
});

test("every chip of a part's drawer is a working route: the Funnel's cells or Plan assumptions", () => {
  const h = html("wf:new");
  const chips = [...h.matchAll(/<button type="button" class="chip link"([^>]*)>([^<]*)<\/button>/g)].map((m) => ({ attrs: m[1], label: m[2] }));
  assert.deepEqual(chips.map((c) => c.label), ["Opportunities created", "Win rate", "Plan assumptions"]);
  assert.match(chips[0].attrs, /data-action="funnelcell" data-row="total" data-stage="opportunities_created"/);
  assert.match(chips[1].attrs, /data-action="funnelcell" data-row="total" data-stage="win_rate"/);
  assert.match(chips[2].attrs, /data-action="assump" data-value="Total"/);
  assert.ok(tabsOf(doc).includes("Total"));
  for (const c of chips) assert.match(c.attrs, /data-key="[^"]+"/);
  for (const m of chips.slice(0, 2)) {
    const [, row, stage] = m.attrs.match(/data-row="([^"]+)" data-stage="([^"]+)"/);
    assert.ok(doc.funnel.rows.some((r) => r.id === row && r.cells[stage]), `${row}/${stage}`);
  }
  assert.deepEqual([...html("wf:reopen").matchAll(/class="chip link"[^>]*>([^<]*)</g)].map((m) => m[1]), ["Win rate", "Plan assumptions"]);
});

test("Gap to plan: Forecast, Plan, signed Gap; a row per segment with its forecast bar, plan tick and signed gap, each going to its Plan assumptions tab", () => {
  for (const { label, doc: d } of docs) {
    for (const id of ["wf:plan", "wf:gap"]) {
      const h = html(id, d);
      assert.ok(h.includes(">Gap to plan</h2>"));
      const g = d.grid.Total;
      const gap = g.forecast_cents - g.target_cents;
      assert.equal([...h.matchAll(/<div class="box/g)].length, 3);
      for (const t of [fmtM(g.forecast_cents), fmtM(g.target_cents), fmtS(gap)]) assert.ok(h.includes(t), `${label} ${t}`);
      assert.match(h, /\d+% (below|above) plan/);
      assert.ok(h.includes(">By segment<"));
      const rows = [...h.matchAll(/<button type="button" class="od-row"[^>]*data-action="assump" data-value="([^"]+)"[^>]*>([\s\S]*?)<\/button>/g)];
      assert.deepEqual(rows.map((r) => unescape(r[1])), Object.keys(d.grid).filter((n) => n !== "Total"));
      for (const r of rows) {
        const g2 = d.grid[unescape(r[1])];
        assert.ok(r[2].includes(fmtS(g2.forecast_cents - g2.target_cents)), "the signed gap");
        assert.ok(r[2].includes(fmtM(g2.forecast_cents)));
        assert.match(r[2], /class="od-tick"/);
        assert.ok(tabsOf(d).includes(unescape(r[1])));
      }
      assert.ok(h.endsWith("</details></aside>"));
      assert.ok(!/undefined|NaN|null/.test(stripped(h)));
    }
  }
});

test("the Forecast column opens the Forecast drawer", () => {
  const h = html("wf:forecast");
  assert.ok(h.includes('class="drawer od wide"') && h.includes("Open deals: days past due vs expected value"));
});
