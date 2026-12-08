// Drawers show figures first: method prose sits in one closed disclosure at the bottom, and hover tips are one line.
import { test } from "node:test";
import assert from "node:assert/strict";
import { overviewHtml } from "./overview-view.js";
import { drawerFor, tiles, forecastWalk, burnUp, weekly, walks } from "./overview-model.js";
import { ui } from "./drawer.js";
import { docs, unescape, visibleBlocks, overviewDrawers, funnelDrawers, itemDrawers } from "./drawer-sweep.js";
import { dealLookup, dealView } from "./deal-model.js";
import { dealDrawerHtml } from "./deal-view.js";
import { dealsHtml } from "./views.js";
import { emptyDeals } from "./deals-model.js";

const MAX_PROSE = 160;
const MAX_TIP = 100; // a vintage column’s tip names its four parts, the longest at 98

test("no drawer shows a block of prose over the limit outside its disclosure", () => {
  const long = new Map();
  let seen = 0;
  for (const { label, doc } of docs) {
    for (const gen of [overviewDrawers(doc), funnelDrawers(doc), itemDrawers(doc)]) {
      for (const d of gen) {
        seen++;
        for (const b of visibleBlocks(d.html)) if (b.length > MAX_PROSE && !long.has(b)) long.set(b, `${label} ${d.id}: ${b.length} ${b.slice(0, 90)}`);
      }
    }
  }
  assert.ok(seen > 200, `${seen} drawers swept`);
  assert.deepEqual([...long.values()], []);
});

test("every hover tip on the Overview is one line", () => {
  const bad = [];
  for (const { label, doc } of docs) {
    for (const m of overviewHtml(doc).matchAll(/data-tip="([^"]*)"/g)) {
      const tip = unescape(m[1]);
      if (tip.includes("\n") || tip.length > MAX_TIP || /Click for/.test(tip)) bad.push(`${label}: ${tip.replace(/\n/g, " / ").slice(0, 120)}`);
    }
  }
  assert.deepEqual([...new Set(bad)], []);
});

const FUNNEL = docs.map(({ doc }) => [...funnelDrawers(doc), ...itemDrawers(doc)]);

test("every funnel drawer keeps its method in one closed disclosure, last, and none has a Calculation toggle", () => {
  let withMethod = 0;
  for (const list of FUNNEL) {
    for (const d of list.filter((x) => x.id.endsWith("how=false"))) {
      assert.ok(!/data-action="how"|Calculation/.test(d.html), d.id);
      const n = [...d.html.matchAll(/<details class="method"/g)].length;
      assert.ok(n <= 1, d.id);
      if (!n) continue;
      withMethod++;
      assert.ok(!/<details class="method"[^>]*open/.test(d.html), `${d.id} is closed`);
      assert.match(d.html, /<summary>Method<\/summary>/);
      assert.ok(d.html.trimEnd().endsWith("</details></aside>"), `${d.id}: the disclosure is last`);
    }
  }
  assert.ok(withMethod > 50, `${withMethod} drawers have a method`);
});

test("the open state of the disclosure is remembered, so a re-render does not close it", () => {
  const [d] = FUNNEL[0].filter((x) => x.id.endsWith("how=true") && x.html.includes("<details class=\"method\""));
  assert.match(d.html, /<details class="method" open>/);
});

test("what a tip dropped is still in its drawer's disclosure", () => {
  for (const { label, doc } of docs) {
    const ask = (id) => drawerFor(doc, id).method.join(" ");
    for (const t of tiles(doc)) for (const sentence of t.more) assert.ok(ask(`tile:${t.id}`).includes(sentence), `${label} tile ${t.id}: ${sentence}`);
    for (const c of forecastWalk(doc).columns) for (const sentence of c.more ?? []) assert.ok(ask(`wf:${c.id}`).includes(sentence.replace(/\.$/, "")), `${label} ${c.id}`);
    assert.ok(ask(`month:${burnUp(doc).months[0].month}`).includes("Plan is the plan's bookings for the month."), label);
    const week = weekly(doc).weeks[1];
    assert.match(ask(week.id), /ons? and lost follow each deal's latest recorded outcome/i, label);
    const walk = walks(doc)[0];
    for (const c of walk.columns.filter((x) => x.kind === "step" && x.id !== "unexplained")) assert.match(ask(c.drawerId), /Each deal's whole change goes to one cause|opening deals that closed/i, `${label} ${c.id}`);
  }
});

test("a tip that is a single sentence of fact stays: name, count and amount, one line", () => {
  const doc = docs[0].doc;
  assert.equal(walks(doc)[0].columns.find((c) => c.id === "won").tip, "Won: 60 deals, −$1.95M");
  const [booked] = tiles(doc);
  assert.equal(booked.tip, `${booked.label}: ${booked.value}, ${booked.note}`);
});

// ---- the deal drawer ----------------------------------------------------------------------------------

/** A few deals of each kind, and each odd case the documents have: no amount, a passed close date, a reopen share, no recorded amount. */
function sampleDeals(doc) {
  const { open, closed_won: won } = doc.deals;
  const known = new Set([...open, ...won].map((d) => d.id));
  const pick = (list, n) => list.filter((_, i) => i % Math.ceil(list.length / n) === 0);
  return [
    ...pick(open, 25),
    ...open.filter((d) => d.close_date < doc.funnel.window.as_of).slice(0, 3),
    ...open.filter((d) => d.expected_cents_after_reopen_fiscal_year > 0).slice(0, 3),
    ...open.filter((d) => d.expected_uses_lane_average_size).slice(0, 3),
    ...pick(won, 15),
    ...won.filter((d) => typeof d.recorded_amount_cents !== "number" || d.recorded_amount_cents !== d.amount_cents).slice(0, 4),
    ...pick(doc.history.deal_index.filter((d) => !known.has(d.id)), 15),
    ...doc.history.deal_index.filter((d) => d.status === "deleted"),
    ...doc.funnel.records.opportunities.filter((r) => !known.has(r.id)).slice(0, 5),
  ];
}

test("a deal drawer shows no block of prose over the limit outside its disclosure, closed and open", () => {
  const long = new Map();
  const kinds = new Set();
  let seen = 0;
  for (const { label, doc } of docs) {
    for (const d of sampleDeals(doc)) {
      for (const how of [false, true]) {
        ui.how = how;
        const view = dealView(doc, d.id);
        kinds.add(view.kind);
        const html = dealDrawerHtml(view, { title: "Forecast, All segments" });
        seen++;
        for (const b of visibleBlocks(html)) if (b.length > MAX_PROSE && !long.has(b)) long.set(b, `${label} ${d.id}: ${b.length} ${b.slice(0, 90)}`);
      }
    }
  }
  ui.how = false;
  assert.deepEqual([...kinds].sort(), ["open", "other", "won"]);
  assert.ok(seen > 300, `${seen} deal drawers swept`);
  assert.deepEqual([...long.values()], []);
});

test("every deal in every deal table of every drawer and of the Deals page opens a deal drawer", () => {
  let ids = 0;
  const saved = ui.table;
  for (const { label, doc } of docs) {
    const find = dealLookup(doc);
    const pages = ["closed", "open"].map((tab) => {
      ui.page = { ...emptyDeals(), tab };
      ui.table = { all: true };
      return dealsHtml(doc);
    });
    ui.table = { all: true };
    const htmls = [...pages, ...overviewDrawers(doc), ...funnelDrawers(doc)].map((x) => (typeof x === "string" ? x : x.html));
    ui.table = saved;
    for (const html of htmls) {
      for (const m of html.matchAll(/data-deal-id="([^"]+)"/g)) {
        ids++;
        const id = unescape(m[1]);
        assert.ok(find(id), `${label}: ${id} is in a deal table but not in the lookup`);
        assert.ok(!dealView(doc, id).missing, id);
      }
    }
  }
  assert.ok(ids > 10000, `${ids} deal rows checked`);
});
