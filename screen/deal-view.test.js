// The deal drawer laid out, and the deal rows that open it.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dealDrawerHtml } from "./deal-view.js";
import { dealView } from "./deal-model.js";
import { ui, renderTable } from "./drawer.js";
import { cellDrawer, listedDealsTable, opportunitiesTable } from "./model.js";
import { INTERACTIVE, closesDrawer, opensDealRow } from "./dismiss.js";
import { emptyDeals } from "./deals-model.js";

const at = (f) => new URL(`./data/${f}`, import.meta.url);
const doc = JSON.parse(readFileSync(at("demand_limited_1.json")));
const passed = doc.deals.open.find((d) => d.close_date < doc.funnel.window.as_of);
const html = (id, from = null) => dealDrawerHtml(dealView(doc, id), from);

test("an open deal's drawer, top to bottom: head, figures, chart, fact, facts, method", () => {
  const h = html(passed.id);
  const at = (s) => h.indexOf(s);
  const order = ['class="drawer"', `<h2 id="dtitle" class="mono">${passed.id}</h2>`, 'class="rates"', "When the forecast expects it", 'dwarn', 'class="dfacts"', '<details class="method"'];
  order.reduce((prev, s) => {
    assert.ok(at(s) > prev, `${s} comes after the part before it`);
    return at(s);
  }, -1);
  assert.ok(h.trimEnd().endsWith("</details></aside>"), "the disclosure is last");
  assert.equal([...h.matchAll(/<details/g)].length, 1);
  assert.match(h, /<summary>How this is calculated<\/summary>/);
  assert.equal([...h.matchAll(/class="box/g)].length, 3);
  assert.match(h, /data-action="close"/);
});

test("the chart has a name, one bar a month with a title and a value, and one emphasized bar", () => {
  const h = html(passed.id);
  assert.match(h, /role="group" aria-label="Expected bookings by month, this fiscal year"/);
  const cols = [...h.matchAll(/<div class="mc-col"[^>]*role="img"[^>]*aria-label="([^"]+)"[^>]*title="([^"]+)"/g)];
  assert.equal(cols.length, 6);
  assert.match(cols[0][2], /^August 2025: \$/);
  assert.equal([...h.matchAll(/class="dbar top"/g)].length, 1);
  assert.equal([...h.matchAll(/<em>/g)].length, 6);
});

test("the head chips and a back link to the drawer it was opened from", () => {
  const h = html(passed.id, { title: "Forecast, Total" });
  assert.match(h, /<button type="button" class="link back" data-action="dealback" data-key="dealback">← Forecast, Total<\/button>/);
  assert.ok(h.indexOf("dealback") < h.indexOf('id="dtitle"'));
  assert.match(h, /<span class="chip fixed">Open<\/span>/);
  assert.ok(!html(passed.id).includes("dealback"));
});

test("a won deal has no chart and no method; the missing deal is one line", () => {
  const w = html(doc.deals.closed_won[0].id);
  assert.ok(!w.includes("When the forecast expects it") && !w.includes("<details"));
  const m = dealDrawerHtml(dealView(doc, "zzz"), null);
  assert.match(m, /This deal is not in this company’s data\./);
  assert.ok(!m.includes("<details"));
});

test("unknown and none values are muted", () => {
  const d = doc.deals.open.find((x) => x.sourcing_rep === "Unknown");
  assert.match(html(d.id), /<dd class="muted">Unknown<\/dd>/);
});

// ---- the rows that open a deal ----------------------------------------------------------------------

const tableHtml = (table) => {
  ui.page = { sort: null, filters: emptyDeals().filters };
  ui.table = {};
  return renderTable(table, "drawer");
};

test("every deal row is a row to open, with its id as a button and a way to find it again", () => {
  const closed = cellDrawer(doc, "Total", "closed", { segmentColumn: true }).table;
  const h = tableHtml(closed);
  const rows = [...h.matchAll(/<div class="deal" data-deal-row="([^"]+)"/g)];
  assert.ok(rows.length > 50);
  const id = rows[0][1];
  assert.match(h, new RegExp(`<button type="button" class="idlink" data-action="deal" data-deal-id="${id}" data-key="deal:${id}">${id}</button>`));
  assert.equal([...h.matchAll(/class="idlink"/g)].length, rows.length);
});

test("the header row and the tables that list people are not rows to open", () => {
  const h = tableHtml(cellDrawer(doc, "Total", "forecast", {}).table);
  assert.ok(!/<div class="deal h"[^>]*data-deal-row/.test(h));
});

test("a click on a deal row is not a click off the drawer; a drag that selects text in it is not a click on the row", () => {
  assert.ok(INTERACTIVE.includes("[data-deal-row]"));
  assert.equal(closesDrawer({ inDrawer: false, interactive: true, selecting: false }), false);
  assert.equal(opensDealRow({ selecting: false, onControl: false }), true);
  assert.equal(opensDealRow({ selecting: true, onControl: false }), false);
  assert.equal(opensDealRow({ selecting: false, onControl: true }), false);
});

test("the segment chip leads to the Funnel on its row; the source chip and the win chance to the lane's win rate; the rest stay plain", () => {
  const o = doc.deals.open[0];
  const v = dealView(doc, o.id);
  const h = dealDrawerHtml(v);
  const seg = v.chipLinks[2].target;
  assert.ok(h.includes(`<button type="button" class="chip fixed link" data-action="dealsegment" data-row="${seg.row}" data-key="dchip:segment">${o.segment}</button>`));
  const lane = v.winLane;
  const to = `data-action="openlane" data-row="${lane.row}" data-hierarchy="${lane.hierarchy}" data-stage="win_rate"`;
  assert.ok(h.includes(`${to} data-key="dchip:source">${v.chips[3]}</button>`));
  assert.ok(h.includes(`<button type="button" class="lanefig" ${to} data-key="dchip:win">`));
  assert.equal([...h.matchAll(/<span class="chip fixed">/g)].length, 3);
  const won = dealDrawerHtml(dealView(doc, doc.deals.closed_won[0].id));
  assert.ok(!won.includes("dchip:win"));
  const plain = dealDrawerHtml({ ...v, chipLinks: v.chips.map(() => null), boxes: v.boxes.map((b) => ({ ...b, lane: null })) });
  assert.ok(!plain.includes("dchip:"));
});
