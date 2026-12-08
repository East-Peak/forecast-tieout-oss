// The Overview page as markup: every mark can be inspected, and every mark opens something.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { overviewHtml, overviewDrawerHtml } from "./overview-view.js";
import { drawerFor } from "./overview-model.js";
import { buildView } from "./model.js";

const doc = JSON.parse(readFileSync(new URL("./data/demand_limited_1.json", import.meta.url)));
const html = overviewHtml(doc);
const marks = [...html.matchAll(/<button type="button" class="[^"]*"[^>]*data-ov="([^"]+)"[^>]*>/g)].map((m) => ({ tag: m[0], id: m[1] }));

test("the page has every section, and no figure is missing or malformed", () => {
  for (const heading of ["Bookings burn-up", "Forecast composition", "Pipeline build by week", "Open pipeline by week end", "This quarter: May 1 to Jul 31", "Next quarter: Aug 1 to Oct 31"]) assert.ok(html.includes(heading), heading);
  assert.ok(html.startsWith('<main class="page overview"><h1>New-business bookings: $12.20M forecast'));
  assert.ok(!/undefined|NaN|null/.test(html.replace(/aria-modal="false"/g, "")), "no stray values");
  assert.match(html, /role="img" aria-label="Cumulative bookings: booked \$5\.82M at Jul 31/);
});

test("every mark has a tip and a name, and every mark opens a drawer with something in it", () => {
  // 4 tiles, 12 months, 6 + 7 + 5 walk columns (the composition's three segment steps open Plan assumptions instead), 27 weeks once, 27 open-pipeline points, 7 forecast vintages
  assert.equal(marks.length, 4 + 12 + 6 + 7 + 5 + 27 + 27 + 7);
  for (const m of marks) {
    assert.match(m.tag, /data-tip="[^"]{10,}"/, m.id);
    assert.match(m.tag, /aria-label="[^"]+"/, m.id);
    const d = drawerFor(doc, m.id);
    assert.ok(d && d.title && (d.boxes.length || d.table), `${m.id} opens a drawer`);
  }
});

test("a drawer lays out its figures, its words, the precedence list and its deals", () => {
  const walk = overviewDrawerHtml(drawerFor(doc, "walk:0:close_date_out"));
  assert.ok(walk.includes("Close date moved out of the quarter") && walk.includes('class="ov-here"') && walk.includes("<li>Won</li>") && !walk.includes("close_date") && !walk.includes("add up to the figure") && !walk.includes("not in this document yet"));
  const booked = overviewDrawerHtml(drawerFor(doc, "wf:booked"));
  assert.ok(booked.includes("Booked: closed-won deals") && booked.includes('class="dtable'));
});

test("a drawer with deal lists lays each list under its title, an empty one saying None", () => {
  const d = drawerFor(doc, "week:2025-02-09");
  d.lists = [{ title: "Won: 1 deal, $0.01M", line: "1 with no amount, counted as deals and left out of dollars.", table: { rows: [] } }];
  const html = overviewDrawerHtml(d);
  assert.ok(html.includes("Won: 1 deal, $0.01M") && html.includes("1 with no amount") && html.includes("None."));
});

test("a drawer's method is one closed disclosure after the tables; a list that does not tie is a visible warning", () => {
  const walk = overviewDrawerHtml(drawerFor(doc, "walk:0:close_date_out"));
  assert.equal([...walk.matchAll(/<details/g)].length, 1);
  assert.match(walk, /<details class="method"><summary>Method<\/summary>/);
  assert.ok(!/<details[^>]*open/.test(walk), "closed");
  assert.ok(walk.indexOf("<details") > walk.lastIndexOf('class="dtable'), "after the table");
  assert.ok(walk.endsWith("</details></aside>"), "last");
  const inside = walk.slice(walk.indexOf("<details"));
  assert.ok(inside.includes("Order of precedence") && inside.includes("whole change goes to one cause"));
  assert.ok(!walk.slice(0, walk.indexOf("<details")).includes("Order of precedence"));
  const off = structuredClone(doc);
  off.history.bridges[0].bridge.causes.find((c) => c.cause === "won").cents += 1000000;
  const warned = overviewDrawerHtml(drawerFor(off, "walk:0:won"));
  assert.match(warned, /<p class="ov-note warn">The listed deals add up to /);
  assert.ok(!warned.slice(warned.indexOf("<details")).includes("The listed deals add up to"));
  const none = overviewDrawerHtml(drawerFor(doc, "wf:nonsense") ?? { title: "t", subtitle: "", boxes: [], notes: [], warnings: [], method: [], lists: [], table: null, list: null });
  assert.ok(!none.includes("<details"), "no prose, no disclosure");
});

test("each burn-up month and each open-pipeline week is a full-height band, so hovering anywhere over it shows the crosshair", () => {
  const bands = [...html.matchAll(/<button type="button" class="ov-band[^"]*" style="([^"]*)"[^>]*data-ov="(month|open):/g)];
  assert.equal(bands.length, 12 + 27);
  for (const b of bands) assert.match(b[1], /^left:-?[\d.]+%;width:[\d.]+%;--y:[\d.]+%$/);
  const widths = bands.slice(0, 12).map((b) => Number(b[1].match(/width:([\d.]+)%/)[1]));
  assert.ok(widths.every((w) => Math.abs(w - widths[0]) < 0.02) && widths[0] > 5, "months tile the plot");
  assert.match(html, /class="ov-plot" style="aspect-ratio:[^"]*;--t:[\d.]+%;--b:[\d.]+%"/);
  assert.ok(!html.includes('class="ov-pt'), "no small point targets remain");
});

test("the link to Forecast accuracy carries the address it is given", () => {
  assert.ok(html.includes('href="scorecard.html"'));
  assert.ok(overviewHtml(doc, { accuracyHref: "scorecard.html?co=b" }).includes('href="scorecard.html?co=b"'));
});

test("each segment's gap step in the Forecast composition opens that segment's tab on Plan assumptions", () => {
  const steps = [...html.matchAll(/<button type="button" class="ov-col"[^>]*data-action="assump"[^>]*>/g)].map((m) => m[0]);
  assert.deepEqual(steps.map((s) => s.match(/data-value="([^"]+)"/)[1]), ["Enterprise", "Mid-Market", "SMB"]);
  const tabs = buildView(doc, {}).rows.map((r) => r.name);
  for (const s of steps) {
    assert.ok(tabs.includes(s.match(/data-value="([^"]+)"/)[1]), "a real tab");
    assert.match(s, /data-tip="[^"]{10,}"/);
    assert.match(s, /aria-label="(Enterprise|Mid-Market|SMB) [^"]*(Below|Above) plan"/);
    assert.ok(!s.includes("data-ov="));
  }
  assert.ok(html.includes("−$3.11M") && html.includes("+$1.28M") && html.includes("+$0.45M"));
});
