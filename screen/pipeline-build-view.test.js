// The Build tab as markup: the Pipeline created card (figures, controls, legend, a button per week) and the Created deals card.
import { test } from "node:test";
import assert from "node:assert/strict";
import { docs, unescape } from "./drawer-sweep.js";
import { ui } from "./drawer.js";
import { dealsHtml } from "./views.js";
import { pipelineBuildHtml } from "./pipeline-build-view.js";
import { pipelineBuild } from "./pipeline-build-model.js";
import { createdDeals } from "./created-deals-model.js";
import { emptyDeals, switchTab } from "./deals-model.js";

const page = (doc, over = {}) => {
  ui.page = { ...emptyDeals(), ...over };
  ui.table = {};
  return pipelineBuildHtml(doc);
};
const cards = (html) => [...html.matchAll(/<section class="ov-card[^"]*">[\s\S]*?<\/section>/g)].map((m) => m[0]);

for (const { label, doc } of docs) {
  test(`${label}: two cards, the chart's first, in the Overview's card markup`, () => {
    const [chart, deals] = cards(page(doc));
    assert.match(chart, /<h2>Pipeline created<\/h2><span class="ov-sub">Amount at creation, by week created<\/span>/);
    assert.match(deals, /<h2>Created deals<\/h2><span class="ov-sub">Last 13 weeks and a partial week · every outcome<\/span>/);
  });

  test(`${label}: a column per week is a button with a tip and a label, the partial one muted`, () => {
    const html = page(doc);
    const b = pipelineBuild(doc, {});
    const cols = [...html.matchAll(/<button type="button" class="vt-col[^"]*"[^>]*>/g)].map((m) => m[0]);
    assert.equal(cols.length, b.columns.length);
    cols.forEach((tag, i) => {
      assert.match(tag, /data-action="buildweek"/);
      assert.ok(unescape(tag).includes(`data-value="${b.columns[i].week}"`));
      assert.ok(unescape(tag).includes(`data-tip="${b.columns[i].tip}"`));
      assert.match(tag, /aria-label="[^"]+"/);
      assert.match(tag, /aria-pressed="false"/);
    });
    assert.equal(cols.filter((t) => t.includes("vt-col muted")).length, 1);
    assert.ok(cols.at(-1).includes("vt-col muted"));
    for (const c of b.columns) assert.ok(html.includes(`<span class="vt-total">${c.text}</span>`));
  });

  test(`${label}: only tokens for color, nothing is a button but what acts, and the stat tiles are plain`, () => {
    const html = page(doc);
    assert.ok(!/#[0-9a-f]{3,8}\b/i.test(html.replace(/&#39;|&#\d+;/g, "")), "no hex colors");
    assert.ok(!/rgba?\(/.test(html));
    const tiles = [...html.matchAll(/<div class="ov-tile">([\s\S]*?)<\/div>/g)].map((m) => m[1]);
    assert.equal(tiles.length, 8, "four figures on each card");
    assert.ok(tiles.every((t) => t.includes('class="ov-tlabel"') && t.includes('class="ov-tvalue"') && t.includes('class="ov-tnote"')));
    assert.deepEqual([...html.matchAll(/class="ov-tlabel">([^<]+)</g)].map((m) => m[1]), ["Last 4 complete weeks", "Against prior 4 weeks", "Largest mover", "Concentration", "Created", "Largest deal", "Top three", "Status today"]);
  });

  test(`${label}: the legend names every stack value and the average, and the partial week`, () => {
    const html = page(doc);
    const b = pipelineBuild(doc, {});
    const key = html.match(/<span class="ov-key pb-key">[\s\S]*?<\/span><\/span>/)[0].replace(/<[^>]+>/g, "|");
    for (const l of b.legend) assert.ok(key.includes(l.label), l.label);
    assert.ok(key.includes("Four-week average") && key.includes("Partial week"));
    assert.equal([...html.matchAll(/<span class="vt-total"/g)].length, b.columns.length);
    assert.equal([...html.matchAll(/<i class="vt-plan"/g)].length, b.columns.filter((c) => c.avg).length);
  });

  test(`${label}: the segmented controls are the page's own, pressed by the state`, () => {
    const html = page(doc, { measure: "count", stack: "segment" });
    const group = (name) => html.match(new RegExp(`<div class="period mc-mode" role="group" aria-label="${name}">([\\s\\S]*?)</div>`))[1];
    const pressed = (g) => [...g.matchAll(/<button[^>]*aria-pressed="(true|false)"[^>]*>([^<]+)<\/button>/g)].map((m) => [m[2], m[1]]);
    assert.deepEqual(pressed(group("Measure")), [["Dollars", "false"], ["Deals", "true"]]);
    assert.deepEqual(pressed(group("Stack")), [["Source group", "false"], ["Segment", "true"], ["Source", "false"]]);
    assert.match(group("Stack"), /data-action="buildstack" data-value="sourcegroup"/);
    assert.match(group("Measure"), /data-action="buildmeasure" data-value="count"/);
  });

  test(`${label}: no plan line, and the method sits at the foot in the Overview's disclosure`, () => {
    const [chart] = cards(page(doc));
    assert.ok(chart.includes('<div class="ov-sub">No weekly or dollar creation plan exists.</div>'));
    const method = chart.match(/<details class="method"[^>]*><summary>Method<\/summary>([\s\S]*?)<\/details>/)[1];
    assert.ok(unescape(method).includes(doc.history.series.admissions));
    assert.ok(method.includes("Amounts are those on record at creation. Partial weeks are shown muted and left out of averages."));
    assert.ok(chart.indexOf("No weekly or dollar creation plan exists.") < chart.indexOf("<details"));
  });

  test(`${label}: a selected week presses its column, narrows the deals, and can be cleared`, () => {
    const b = pipelineBuild(doc, {});
    const pick = b.columns[2];
    const html = page(doc, { week: pick.week });
    assert.equal([...html.matchAll(/class="vt-col[^"]*"[^>]*aria-pressed="true"/g)].length, 1);
    assert.ok(html.includes(`data-value="${pick.week}" data-key="buildweek:${pick.week}" aria-pressed="true"`));
    const [, deals] = cards(html);
    assert.ok(deals.includes(`Week of ${pick.label} · every outcome`));
    assert.match(deals, /<button type="button" class="tool dashed" data-action="buildweek" data-value="" data-key="buildweek:clear">Clear week<\/button>/);
    assert.equal([...deals.matchAll(/data-deal-row="/g)].length, Math.min(pick.count, 100));
    assert.ok(!cards(page(doc))[1].includes("Clear week"));
  });

  test(`${label}: the deals table has the Open tab's filter bar and sortable headers, and caps its rows`, () => {
    const [, deals] = cards(page(doc));
    assert.match(deals, /<div class="fbar">/);
    for (const f of ["Segment", "Source", "Status", "Amount"]) assert.ok(deals.includes(`data-field="${f.toLowerCase() === "amount" ? "band" : f.toLowerCase()}"`), f);
    const heads = [...deals.matchAll(/<button type="button" class="th[^"]*" data-action="sort"[^>]*>([^<]+)<\/button>/g)].map((m) => m[1].replace(/ [↑↓]$/, ""));
    assert.deepEqual(heads, ["Opportunity", "Created", "Segment", "Source", "Amount at creation", "Amount today", "Status today"]);
    const total = createdDeals(doc, {}).table.rows.length;
    assert.equal([...deals.matchAll(/data-deal-row="/g)].length, 100);
    assert.ok(deals.includes(`Show all ${total}`));
    assert.match(deals, /data-action="deal" data-deal-id="/);
  });

  test(`${label}: Closed won and Closed lost are toned, and No source recorded is named`, () => {
    ui.table = { all: true };
    ui.page = emptyDeals();
    const deals = cards(pipelineBuildHtml(doc))[1];
    assert.match(deals, /<div class="small ahead">Closed won<\/div>/);
    assert.match(deals, /<div class="small behind">Closed lost<\/div>/);
    assert.ok(deals.includes("No source recorded"));
    assert.ok(!deals.includes(">Unknown<"));
  });

  test(`${label}: the Pipeline page opens on Build, with its tabs where they were, Build first`, () => {
    ui.page = emptyDeals();
    ui.table = {};
    const html = dealsHtml(doc);
    assert.match(html, /<h1>Pipeline<\/h1>\s*<div class="path"><div class="period" role="group" aria-label="Deals"><button[^>]*data-value="build"[^>]*aria-pressed="true">Build<\/button><button[^>]*data-value="open"[^>]*aria-pressed="false">Open<\/button><button[^>]*data-value="closed"[^>]*aria-pressed="false">Closed won<\/button><\/div><\/div>/);
    assert.ok(html.includes("Pipeline created") && !html.includes('class="panel sheet"'));
    ui.page = switchTab(emptyDeals(), "open");
    const open = dealsHtml(doc);
    assert.ok(open.includes('class="panel sheet"') && !open.includes("Pipeline created"));
    assert.match(open, /data-value="open"[^>]*aria-pressed="true"/);
  });
}

test("a figure's value is plain ink; the percent or the mover's name carries the gain or shortfall tone", () => {
  const { doc } = docs[0];
  const html = page(doc);
  const b = pipelineBuild(doc, {});
  assert.ok(!/<b class=/.test(html.match(/<div class="ov-tiles">[\s\S]*?<\/section>/)[0]));
  assert.ok(html.includes(`<span class="ov-delta ${b.tiles[1].tone}">${b.tiles[1].delta}</span>`));
  assert.ok(html.includes(`<span class="ov-delta ${b.tiles[2].tone}">${b.tiles[2].delta}</span>`));
});
