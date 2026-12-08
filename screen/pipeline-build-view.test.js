// The Build tab as markup: the Pipeline created card (figures, controls, legend, a button per week) and the Created deals card.
import { test } from "node:test";
import assert from "node:assert/strict";
import { docs, unescape } from "./drawer-sweep.js";
import { ui } from "./drawer.js";
import { dealsHtml } from "./views.js";
import { pipelineBuildHtml } from "./pipeline-build-view.js";
import { pipelineBuild } from "./pipeline-build-model.js";
import { creationPace } from "./creation-pace-model.js";
import { createdDeals } from "./created-deals-model.js";
import { emptyDeals, switchTab } from "./deals-model.js";

const page = (doc, over = {}) => {
  ui.page = { ...emptyDeals(), ...over };
  ui.table = {};
  return pipelineBuildHtml(doc);
};
const cards = (html) => [...html.matchAll(/<section (?:id="[^"]*" )?class="ov-card[^"]*">[\s\S]*?<\/section>/g)].map((m) => m[0]).filter((c) => !c.startsWith('<section class="ov-card ov-filter">')); // the page filter is its own card, tested with its filter
const [CHART, PACE, DEALS] = [0, 1, 2]; // the Build tab's three cards, top to bottom

for (const { label, doc } of docs) {
  test(`${label}: two cards, the chart's first, in the Overview's card markup`, () => {
    const [chart, , deals] = cards(page(doc));
    assert.match(chart, /<h2>Pipeline created<\/h2><span class="ov-sub">Amount at creation, by week created<\/span>/);
    assert.match(deals, /<h2 tabindex="-1">Created deals<\/h2><span class="ov-sub">Last 13 weeks and a partial week · every outcome<\/span>/);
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

  test(`${label}: only tokens for color, nothing is a button but what acts, and a stat tile is a button only where it goes somewhere`, () => {
    const html = page(doc);
    assert.ok(!/#[0-9a-f]{3,8}\b/i.test(html.replace(/&#39;|&#\d+;/g, "")), "no hex colors");
    assert.ok(!/rgba?\(/.test(html));
    const tiles = [...html.matchAll(/<(?:div|button)[^>]* class="ov-tile"[^>]*>([\s\S]*?)<\/(?:div|button)>/g)].map((m) => m[1]);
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
    const deals = cards(html)[DEALS];
    assert.ok(deals.includes(`Week of ${pick.label} · every outcome`));
    assert.match(deals, /<button type="button" class="tool dashed" data-action="buildweek" data-value="" data-key="buildweek:clear">Clear week<\/button>/);
    assert.equal([...deals.matchAll(/data-deal-row="/g)].length, Math.min(pick.count, 100));
    assert.ok(!cards(page(doc))[DEALS].includes("Clear week"));
  });

  test(`${label}: the deals table has the Open tab's filter bar and sortable headers, and caps its rows`, () => {
    const deals = cards(page(doc))[DEALS];
    assert.match(deals, /<div class="fbar">/);
    for (const f of ["Status", "Amount"]) assert.ok(deals.includes(`data-field="${f.toLowerCase() === "amount" ? "band" : f.toLowerCase()}"`), f);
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
    const deals = cards(pipelineBuildHtml(doc))[DEALS];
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

for (const { label, doc } of docs) {
  test(`${label}: the Grain toggle sits beside Measure and Stack, Week pressed unless the state says Month`, () => {
    const group = (html) => html.match(/<div class="period mc-mode" role="group" aria-label="Grain">([\s\S]*?)<\/div>/)[1];
    assert.match(group(page(doc)), /^<button type="button" data-action="buildgrain" data-value="week" data-key="buildgrain:week" aria-pressed="true">Week<\/button><button type="button" data-action="buildgrain" data-value="month" data-key="buildgrain:month" aria-pressed="false">Month<\/button>$/);
    assert.match(group(page(doc, { grain: "month" })), /data-value="week"[^>]*aria-pressed="false">Week<[\s\S]*data-value="month"[^>]*aria-pressed="true">Month</);
    assert.ok(page(doc).indexOf('aria-label="Stack"') < page(doc).indexOf('aria-label="Grain"'));
  });

  test(`${label}: Month grain: a button per month, the three-month key, a partial key only when there is a partial month`, () => {
    const html = page(doc, { grain: "month" });
    const b = pipelineBuild(doc, { grain: "month" });
    const cols = [...html.matchAll(/<button type="button" class="vt-col[^"]*"[^>]*>/g)].map((m) => m[0]);
    assert.equal(cols.length, b.columns.length);
    assert.ok(cols.every((c) => c.includes('data-action="buildmonth"')));
    const [chart] = cards(html);
    assert.ok(chart.includes("Three-month average") && !chart.includes("Four-week average") && !chart.includes("ov-sw cut"));
    assert.ok(chart.includes("Last 3 complete months") && chart.includes("Against prior 3 months"));
    assert.ok(chart.includes('<span class="vt-asof">Feb 2025</span>'));
  });

  test(`${label}: a selected month presses its column, narrows the deals, and can be cleared`, () => {
    const pick = pipelineBuild(doc, { grain: "month" }).columns[2];
    const html = page(doc, { grain: "month", month: pick.key });
    assert.equal([...html.matchAll(/class="vt-col[^"]*"[^>]*aria-pressed="true"/g)].length, 1);
    assert.ok(html.includes(`data-value="${pick.key}" data-key="buildmonth:${pick.key}" aria-pressed="true"`));
    const deals = cards(html)[DEALS];
    assert.ok(deals.includes("April 2025 · every outcome"));
    assert.match(deals, /<button type="button" class="tool dashed" data-action="buildmonth" data-value="" data-key="buildmonth:clear">Clear month<\/button>/);
    assert.equal([...deals.matchAll(/data-deal-row="/g)].length, Math.min(pick.count, 100));
  });
}

test("a partial month is keyed in the legend and its column is muted", () => {
  const doc = structuredClone(docs[0].doc);
  Object.assign(doc.history.monthly.at(-1), { days: 20, end: "2025-07-20" });
  const chart = cards(page(doc, { grain: "month" }))[0];
  assert.ok(chart.includes("<i class=\"ov-sw cut\"></i>Partial month"));
  assert.equal([...chart.matchAll(/class="vt-col muted"/g)].length, 1);
});

for (const { label, doc } of docs) {
  test(`${label}: the Creation pace card sits under the chart: a row per month, modeled creation by that name, counts only`, () => {
    const html = page(doc);
    const [, pace] = cards(html);
    const p = creationPace(doc);
    assert.match(pace, /<h2>Creation pace<\/h2><span class="ov-sub">Opportunities created by month against modeled creation<\/span>/);
    assert.equal([...pace.matchAll(/<(?:div|button)[^>]* class="od-row cp/g)].length, p.rows.length + 1);
    assert.ok(pace.includes("Modeled creation") && !/\b(Plan|Target)\b/.test(pace.replace(/<[^>]+>/g, " ")));
    assert.ok(pace.includes('<div class="ov-sub">Counts only. The plan models no creation dollars.</div>'));
    const first = p.rows[0];
    assert.ok(pace.includes(`<b class="od-val">${first.created}</b><span class="od-diff ${first.tone === "neutral" ? "" : first.tone}">${first.diffText} · ${first.modeledText}</span>`));
    assert.ok(pace.includes(p.total.label));
    assert.ok(html.indexOf("<h2>Pipeline created</h2>") < html.indexOf("<h2>Creation pace</h2>") && html.indexOf("<h2>Creation pace</h2>") < html.indexOf("Created deals</h2>"));
  });

  test(`${label}: the Creation pace card is the same in both grains`, () => {
    assert.equal(cards(page(doc))[PACE], cards(page(doc, { grain: "month" }))[PACE]);
  });
}

test("a partial month's pace row is muted, hatched and has no difference; a document with no Funnel has no card", () => {
  const doc = structuredClone(docs[0].doc);
  Object.assign(doc.history.monthly.at(-1), { days: 20, end: "2025-07-20" });
  const pace = cards(page(doc))[PACE];
  assert.equal([...pace.matchAll(/class="od-row cp muted"/g)].length, 1);
  assert.match(pace, /<i class="od-fill fc"/);
  assert.ok(!cards(page({ ...docs[0].doc, funnel: undefined })).some((c) => c.includes("Creation pace")));
});

for (const { label, doc } of docs) {
  test(`${label}: the Basis toggle is Created | Reached Evaluation, Created pressed at rest`, () => {
    const group = (html) => html.match(/<div class="period mc-mode" role="group" aria-label="Basis">([\s\S]*?)<\/div>/)[1];
    assert.match(group(page(doc)), /^<button type="button" data-action="buildbasis" data-value="created" data-key="buildbasis:created" aria-pressed="true">Created<\/button><button type="button" data-action="buildbasis" data-value="evaluation" data-key="buildbasis:evaluation" aria-pressed="false">Reached Evaluation<\/button>$/);
    assert.match(group(page(doc, { basis: "evaluation" })), /data-value="evaluation"[^>]*aria-pressed="true"/);
  });

  test(`${label}: Reached Evaluation: the chart and the deals card say so, and no plan is mentioned`, () => {
    const html = page(doc, { basis: "evaluation" });
    const [chart, , deals] = cards(html);
    assert.match(chart, /<h2>Pipeline reaching Evaluation<\/h2><span class="ov-sub">Amount at Evaluation, by week reached Evaluation<\/span>/);
    assert.ok(chart.includes("No plan models Evaluation."));
    assert.match(deals, /<h2 tabindex="-1">Deals reaching Evaluation<\/h2>/);
    assert.ok(deals.includes("Amount at Evaluation"));
    const b = pipelineBuild(doc, { basis: "evaluation" });
    assert.equal([...chart.matchAll(/<button type="button" class="vt-col/g)].length, b.columns.length);
    const pick = b.columns[3];
    const sel = cards(page(doc, { basis: "evaluation", week: pick.week }))[2];
    assert.equal([...sel.matchAll(/data-deal-row="/g)].length, Math.min(pick.count, 100));
  });
}

for (const { label, doc } of docs) {
  test(`${label}: the tables a click narrows are cards the page can pull to: an id, and a heading that takes focus`, () => {
    const [, , deals] = cards(page(doc));
    assert.match(deals, /^<section id="created-deals" class="ov-card pb-card">/);
    assert.match(deals, /<h2 tabindex="-1">Created deals<\/h2>/);
    assert.equal(page(doc).split('id="created-deals"').length, 2);
    for (const tab of ["open", "closed"]) {
      Object.assign(ui, { page: switchTab(emptyDeals(), tab), filters: {}, menu: null, fsearch: "", table: {} });
      assert.match(dealsHtml(doc), /<div id="deals-table" class="panel sheet" tabindex="-1">/);
    }
  });
}

for (const { label, doc } of docs) {
  test(`${label}: a month's pace row is a button that picks the month: Month grain, Created basis, the month selected`, () => {
    const p = creationPace(doc);
    const pace = cards(page(doc))[PACE];
    const rows = [...pace.matchAll(/<button type="button" class="od-row cp[^"]*"[^>]*>/g)].map((m) => m[0]);
    assert.equal(rows.length, p.rows.length);
    rows.forEach((tag, i) => {
      assert.match(tag, /data-action="pacemonth"/);
      assert.ok(tag.includes(`data-value="${p.rows[i].key}"`));
      assert.ok(tag.includes(`data-key="pacemonth:${p.rows[i].key}"`));
      assert.match(tag, /aria-pressed="false"/);
      assert.ok(unescape(tag).includes(`aria-label="${p.rows[i].aria}"`));
    });
    assert.ok(!/<button[^>]*class="od-row cp total/.test(pace), "the total row names no month");
  });

  test(`${label}: the picked month's row is pressed, and only on the Created basis`, () => {
    const key = creationPace(doc).rows[2].key;
    const pressed = (over) => [...cards(page(doc, over))[PACE].matchAll(/data-key="pacemonth:(\d+)" aria-pressed="true"/g)].map((m) => m[1]);
    assert.deepEqual(pressed({ grain: "month", month: key }), [key]);
    assert.deepEqual(pressed({ grain: "month", month: key, basis: "evaluation" }), []);
    assert.deepEqual(pressed({ grain: "week" }), []);
  });
}

for (const { label, doc } of docs) {
  test(`${label}: a figure with a destination is a button that goes there; one without stays plain text`, () => {
    const html = page(doc);
    const [chart, , deals] = cards(html);
    const tiles = (card) => [...card.matchAll(/<(?:button|div) [^>]*class="ov-tile"[^>]*>/g)].map((m) => m[0]);
    const b = pipelineBuild(doc, {});
    const concentration = b.tiles.find((t) => t.id === "concentration");
    const bt = tiles(chart);
    assert.equal(bt.length, 4);
    const tag = bt[3];
    if (concentration.act) {
      assert.match(tag, /^<button type="button"/);
      assert.ok(tag.includes(`data-action="deal" data-deal-id="${concentration.act.id}"`));
      assert.match(tag, /aria-label="Concentration: [^"]+"/);
    }
    assert.ok(bt.slice(0, 3).every((t) => t.startsWith("<div")), "the other three are plain, the mover's reason is in the report");
    const d = createdDeals(doc, {});
    const dt = tiles(deals);
    assert.equal(dt.length, 4);
    assert.ok(dt[0].startsWith("<div"));
    assert.ok(dt[1].includes(`data-action="deal" data-deal-id="${d.figures[1].act.id}"`));
    assert.ok(dt[2].includes('data-action="topdeals"'));
    assert.ok(dt[3].includes('data-action="opendeals"'));
    assert.ok(dt.slice(1).every((t) => t.startsWith('<button type="button"') && /aria-label="[^"]+"/.test(t)));
  });
}

test("a figure with no destination is the Overview's plain tile, byte for byte", async () => {
  const { tile } = await import("./pipeline-build-view.js");
  assert.ok(tile({ label: "A", value: "1", note: "n" }).startsWith('<div class="ov-tile">'));
});
