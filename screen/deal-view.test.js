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
  const order = ['class="drawer"', `<h2 id="dtitle" class="mono">${passed.id}</h2>`, 'class="rates"', "Expected close timing", 'dwarn', 'class="dfacts"', '<details class="method"'];
  order.reduce((prev, s) => {
    assert.ok(at(s) > prev, `${s} comes after the part before it`);
    return at(s);
  }, -1);
  assert.ok(h.trimEnd().endsWith("</details></aside>"), "the disclosure is last");
  assert.equal([...h.matchAll(/<details/g)].length, 1);
  assert.match(h, /<summary>Method<\/summary>/);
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

test("a won deal has no forecast chart and its method is the registry's one line; the missing deal is one line", () => {
  const w = html(doc.deals.closed_won[0].id);
  assert.ok(!w.includes("Expected close timing"));
  assert.equal([...w.matchAll(/<details/g)].length, 1);
  assert.match(w, /each row is dated by when it was recorded/);
  const m = dealDrawerHtml(dealView(doc, "zzz"), null);
  assert.match(m, /Deal not found/);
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

// ---- the span, lane context, booked vs recorded and record sections
const WON = "006SY0000003441";
const OPEN = "006SY0000003671";
const sectionOf = (h, title) => {
  const i = h.indexOf(`<h3>${title}</h3>`);
  assert.ok(i >= 0, `${title} is there`);
  return h.slice(i, h.indexOf("</section>", i));
};
const textOf = (h) => h.replace(/<[^>]*>/g, " ").replace(/\s+/g, " ");

test("a won deal's drawer, top to bottom: figures, span, lane context, booked vs recorded, record, facts", () => {
  const h = html(WON);
  const order = ['class="rates two"', "<h3>Deal span</h3>", "<h3>Lane context</h3>", "<h3>Booked vs recorded</h3>", "<h3>Record</h3>", 'class="dfacts"'];
  order.reduce((prev, s) => {
    assert.ok(h.indexOf(s) > prev, `${s} comes after the part before it`);
    return h.indexOf(s);
  }, -1);
  assert.doesNotMatch(h, /Expected close timing/);
});

test("an open deal's drawer puts the span and lane context above the expected close timing and the record above the facts", () => {
  const h = html(passed.id);
  const order = ['class="rates"', "<h3>Deal span</h3>", "<h3>Lane context</h3>", "Expected close timing", "dwarn", "<h3>Record</h3>", 'class="dfacts"', '<details class="method"'];
  order.reduce((prev, s) => {
    assert.ok(h.indexOf(s) > prev, `${s} comes after the part before it`);
    return h.indexOf(s);
  }, -1);
  assert.doesNotMatch(h, /Booked vs recorded/);
});

test("a won deal's span: created and won with their dates, the days under the middle", () => {
  const s = sectionOf(html(WON), "Deal span");
  const t = textOf(s);
  assert.match(t, /Created\s+Apr 14, 2025/);
  assert.match(t, /Won\s+Jul 29, 2025/);
  assert.match(t, /106 days/);
  assert.doesNotMatch(s, /sp-behind/);
});

test("an open deal's span: created, as-of, the CRM close tick when inside, and the behind stretch when it has passed", () => {
  const p = dealView(doc, passed.id).span;
  const h = html(passed.id);
  const s = sectionOf(h, "Deal span");
  assert.match(textOf(s), /Created /);
  assert.match(textOf(s), /As of Jul 31, 2025/);
  assert.match(s, /class="sp-tick"/);
  assert.equal([...s.matchAll(/class="sp-behind"/g)].length, 1);
  assert.match(s, new RegExp(`class="sp-behind" style="--from:${p.behind.from};--to:${p.behind.to}"`));
  const future = sectionOf(html(OPEN), "Deal span");
  assert.doesNotMatch(future, /sp-tick|sp-behind|CRM close/);
});

test("lane context: a caption, two strips, a median, the ends, and one dot per peer", () => {
  const s = sectionOf(html(WON), "Lane context");
  assert.match(textOf(s), /11 Mid-Market Inbound deals won this year/);
  assert.equal([...s.matchAll(/class="lstrip"/g)].length, 2);
  assert.match(textOf(s), /Sales cycle/);
  assert.match(textOf(s), /Bookings/);
  assert.match(textOf(s), /lane median 74 d/);
  assert.match(textOf(s), /lane median \$40K/);
  assert.match(textOf(s), /44 d\s+lane median 74 d\s+178 d/);
  assert.equal([...s.matchAll(/class="ldot self"/g)].length, 2);
  assert.equal([...s.matchAll(/class="ldot"/g)].length, 20);
  const open = sectionOf(html(OPEN), "Lane context");
  assert.match(textOf(open), /Age vs won cycles/);
  assert.match(textOf(open), /Amount/);
  assert.match(textOf(open), /22 Mid-Market Paid deals won this year/);
});

test("every peer dot is a button that opens that deal through the deal action", () => {
  const s = sectionOf(html(WON), "Lane context");
  const lc = dealView(doc, WON).laneContext;
  const dots = [...s.matchAll(/<button type="button" class="ldot" data-action="deal" data-deal-id="([^"]+)" data-key="peer:([a-z]+):([^"]+)" title="([^"]+)"[^>]*>/g)];
  assert.equal(dots.length, 20);
  for (const strip of lc.strips) {
    for (const d of strip.dots) {
      const m = dots.find((x) => x[2] === strip.key && x[3] === d.id);
      assert.ok(m, `${strip.key} ${d.id}`);
      assert.equal(m[1], d.id);
      assert.equal(m[4], d.title);
    }
  }
  assert.equal(new Set(dots.map((m) => m[0].match(/data-key="[^"]+"/)[0])).size, 20, "keys are unique");
  assert.doesNotMatch(s, /<button[^>]*self/);
});

test("dots take their place from the model: horizontal position, and a row for stacked ones; the track grows to fit", () => {
  const s = sectionOf(html(WON), "Lane context");
  const cycle = dealView(doc, WON).laneContext.strips[0];
  const stacked = cycle.dots.filter((d) => d.row > 0)[0];
  assert.match(s, new RegExp(`data-key="peer:cycle:${stacked.id}"[^>]*style="--x:${stacked.x};--row:${stacked.row}"`));
  assert.match(s, /class="ltrack" style="--rows:2"/);
  assert.match(s, /class="ltrack" style="--rows:1"/);
});

test("booked vs recorded: one bar, the smaller amount solid and the difference hatched, with a caption each side", () => {
  const s = sectionOf(html(WON), "Booked vs recorded");
  const r = dealView(doc, WON).reconcile;
  assert.match(s, new RegExp(`class="rsolid" style="width:${r.solidPct.toFixed(2)}%"`));
  assert.match(s, /class="rdiff"/);
  assert.match(textOf(s), /Booked\s+\$35,700\s+\$1,500\s+below recorded\s+\$37,200/);
  assert.doesNotMatch(html(OPEN), /Booked vs recorded/);
});

test("the record: a plain pill with a ring per flag, above the facts; nothing at all when none apply", () => {
  const s = sectionOf(html(WON), "Record");
  assert.equal([...s.matchAll(/<span class="dflag"><i><\/i>([^<]+)<\/span>/g)].map((m) => m[1]).join("|"), "No sourcing rep|Booked differs from recorded");
  assert.doesNotMatch(s.slice(0, s.indexOf('class="dfacts"')), /<button/);
  const none = dealView(doc, WON);
  const quiet = dealDrawerHtml({ ...none, flags: [] });
  assert.doesNotMatch(quiet, /<h3>Record<\/h3>|dflag/);
  assert.match(quiet, /class="dfacts"/);
});

test("a deal with no lane context shows no lane section", () => {
  const v = dealView(doc, WON);
  const h = dealDrawerHtml({ ...v, laneContext: null });
  assert.doesNotMatch(h, /Lane context/);
});
