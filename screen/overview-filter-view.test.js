// The Overview page with its filter bar: the bar, the filtered headline and tiles, and the cards that cannot honor a filter.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { overviewHtml } from "./overview-view.js";
import { createdSummary } from "./pipeline-created-model.js";

const doc = JSON.parse(readFileSync(new URL("./data/demand_limited_1.json", import.meta.url)));
const CARDS = ["Bookings burn-up", "Forecast composition", "Forecast by vintage", "Pipeline created", "This quarter: May 1 to Jul 31", "Next quarter: Aug 1 to Oct 31"];
const sections = (html) => html.split(/(?=<section class="ov-card)/).slice(1);

test("with no filter the page is as it was, plus the bar, in a card and not on the dots", () => {
  const html = overviewHtml(doc);
  assert.ok(html.startsWith('<main class="page overview"><h1>New-business bookings: $12.20M forecast'));
  assert.equal([...html.matchAll(/class="pfilter"/g)].length, 1);
  const bar = sections(html).find((s) => s.includes('class="pfilter"'));
  assert.ok(bar.startsWith('<section class="ov-card ov-filter">'), "the bar sits in a card");
  assert.ok(!html.includes("ov-held") && !html.includes("ov-tile static"));
  for (const title of CARDS) assert.ok(html.includes(title), title);
});

test("a segment filter: its headline and tiles, the chip, and no company figure left under them", () => {
  const html = overviewHtml(doc, { filters: { segment: ["Enterprise"] } });
  assert.ok(html.startsWith('<main class="page overview"><h1>Enterprise: $2.37M forecast vs $5.48M plan, 57% behind</h1>'));
  assert.ok(html.includes("Enterprise&#39;s contribution to the company forecast · full year") || html.includes("Enterprise's contribution to the company forecast · full year"));
  assert.ok(html.includes(">Segment: Enterprise</button>") && html.includes('data-action="clearfilters"'));
  const tiles = html.slice(html.indexOf('<div class="ov-tiles">'), html.indexOf("</div></div>", html.indexOf('<div class="ov-tiles">')));
  for (const text of ["$1.12M", "47% of forecast", "−57% vs plan", "$5.48M", "Stated target", "Won deals to date"]) assert.ok(tiles.includes(text), text);
  assert.ok(!/data-action="ov"/.test(html), "no mark opens a company drawer under a filter");
  for (const company of ["$12.20M", "$13.57M", "$5.82M"]) assert.ok(!html.includes(company), company);
});

test("the cards that cannot honor the filter are named once, in one card, with a working Clear and no chart", () => {
  const html = overviewHtml(doc, { filters: { source_group: ["Marketing"] } });
  const held = sections(html).filter((s) => s.startsWith('<section class="ov-card ov-held-card">'));
  assert.equal(held.length, 1);
  const [card] = held;
  assert.ok(card.includes(">Company-wide only</h2>") && card.includes("Not shown under a filter"));
  const HELD = ["Bookings burn-up", "Forecast composition", "Forecast by vintage"];
  assert.deepEqual([...card.matchAll(/<li><button[^>]*>([^<]*)<\/button><\/li>/g)].map((m) => m[1]), HELD);
  const cards = sections(html).map((x) => x.match(/<h2[^>]*>([^<]*)<\/h2>/)?.[1]);
  for (const title of ["This quarter: May 1 to Jul 31", "Next quarter: Aug 1 to Oct 31"]) assert.ok(cards.includes(title), `${title} is back`);
  for (const title of HELD) assert.ok(!cards.includes(title), `${title} stays out`);
  assert.equal(card.match(/data-action="clearfilters"/g).length, 1);
  assert.ok(/<button type="button" class="tool" data-action="clearfilters" data-key="ovclear:held">Clear filter<\/button>/.test(card));
  assert.ok(!html.includes("<svg") || !card.includes("<svg"));
  assert.ok(!card.includes("ov-cols") && !card.includes("ov-spark"));
  assert.equal(html.match(/class="ov-tile static"/g).length, 5, "five figures, and no tile that only says it is missing");
  assert.ok(html.includes("Open, CRM close date Aug 1 to Oct 31"));
  assert.ok(html.includes("Marketing-sourced: $8.60M forecast vs $8.88M modeled plan, 3% behind") && html.includes("Modeled plan") && html.includes("No stated target by source"));
});

test("a filter menu is the Funnel's own, open on the Overview", () => {
  const html = overviewHtml(doc, { filters: {}, menu: "addfilter" });
  assert.ok(html.includes('role="menu" aria-label="Add filter"') && html.includes("<b>Source group</b>"));
});

test("a segment brings back the forecast's parts and vintages, as figures: no mark opens a company drawer", () => {
  const html = overviewHtml(doc, { filters: { segment: ["Enterprise"] } });
  const cards = sections(html).map((x) => x.match(/<h2[^>]*>([^<]*)<\/h2>/)?.[1]);
  for (const title of ["Forecast composition", "Forecast by vintage", "This quarter: May 1 to Jul 31"]) assert.ok(cards.includes(title), title);
  const held = sections(html).find((s) => s.startsWith('<section class="ov-card ov-held-card">'));
  assert.deepEqual([...held.matchAll(/<li><button[^>]*>([^<]*)<\/button><\/li>/g)].map((m) => m[1]), ["Bookings burn-up"]);
  assert.ok(!/data-action="ov"|data-ov=/.test(html));
  assert.ok(html.includes('class="ov-col static"') && html.includes('class="vt-col static"'));
  const walk = sections(html).find((s) => s.includes("Forecast composition</h2>"));
  assert.ok(walk.includes('data-action="assump" data-value="Enterprise"'), "the segment's gap step still goes to its assumptions");
  for (const company of ["$12.20M", "$13.57M", "$5.82M"]) assert.ok(!html.includes(company), company);
});

test("the company's page is unchanged: every column still opens its drawer", () => {
  const html = overviewHtml(doc);
  assert.ok(!html.includes("static"), "no static mark on the company's page");
  assert.ok(html.includes('class="vt-col"') && html.includes('data-action="ov"'));
});

test("the Pipeline created card is shown under a filter, for the selection, and is not among the held cards", () => {
  const html = overviewHtml(doc, { filters: { segment: ["Enterprise"] } });
  const card = sections(html).find((s) => s.includes("<h2>Pipeline created</h2>"));
  assert.ok(card, "the card is there");
  assert.ok(card.includes("Amount at creation, last 13 weeks · Enterprise"));
  assert.ok(/<a class="tool" href="#deals-[^"]*">Pipeline build<\/a>/.test(card), "a real link to the Build tab, with the filter");
  const created = createdSummary(doc, { segment: ["Enterprise"] });
  for (const t of created.tiles) assert.ok(card.includes(`<b>${t.value}</b>`) && card.includes(t.label), t.label);
  assert.ok(!html.includes("Pipeline build by week"));
});
