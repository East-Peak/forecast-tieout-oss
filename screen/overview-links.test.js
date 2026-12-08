// The Overview's quiet controls: held-card chips that clear the filters and land on their card, and the burn-up's end labels.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { overviewHtml } from "./overview-view.js";
import { burnUp, tiles, drawerFor } from "./overview-model.js";
import { cardId, heldTitles } from "./overview-filter-model.js";
import { docs } from "./drawer-sweep.js";

const doc = JSON.parse(readFileSync(new URL("./data/demand_limited_1.json", import.meta.url)));
const TITLES = ["Bookings burn-up", "Forecast composition", "Forecast by vintage"];

test("each card a filter holds back has an id and a heading that can take focus, on the unfiltered page", () => {
  const html = overviewHtml(doc);
  for (const title of TITLES) assert.match(html, new RegExp(`<section class="ov-card[^"]*" id="${cardId(title)}"><div class="ov-head"><h2 tabindex="-1">${title}</h2>`), title);
  assert.equal(cardId("Forecast by vintage"), "ov-card-forecast-by-vintage");
});

test("the held chips are buttons that clear the filters and show their card", () => {
  const html = overviewHtml(doc, { filters: { source_group: ["Marketing"] } });
  const held = html.slice(html.indexOf('<ul class="ov-held">'), html.indexOf("</ul>", html.indexOf('<ul class="ov-held">')));
  const chips = [...held.matchAll(/<li><button type="button" class="ov-held-link" data-action="clearto" data-target="([^"]+)" data-key="([^"]+)" aria-label="([^"]+)">([^<]+)<\/button><\/li>/g)];
  assert.deepEqual(chips.map((m) => m[4]), TITLES);
  for (const [, target, key, label, text] of chips) {
    assert.equal(target, cardId(text));
    assert.equal(label, `Clear filters and show ${text}`);
    assert.ok(key.startsWith("ovheld:"));
  }
  assert.deepEqual(heldTitles(doc, { source_group: ["Marketing"] }), TITLES);
});

test("the burn-up's plan label goes to Plan assumptions and its forecast label opens the forecast drawer, whose title carries the same figure", () => {
  for (const { label, doc: d } of docs) {
    const c = burnUp(d);
    const plan = c.endLabels.find((l) => l.key === "plan");
    const fc = c.endLabels.find((l) => l.key === "forecast");
    assert.equal(plan.href, "#assumptions", label);
    assert.equal(fc.ov, "tile:forecast", label);
    assert.ok(drawerFor(d, fc.ov).title.startsWith(`Forecast ${fc.text}`), `${label}: ${drawerFor(d, fc.ov).title}`);
    assert.equal(tiles(d).find((t) => t.id === "forecast").value, fc.text, label);
    assert.ok(drawerFor(d, fc.ov).title.includes(plan.text.replace("Plan ", "")), `${label}: the drawer's plan is the label's plan`);
    const html = overviewHtml(d);
    assert.match(html, /<a class="ov-endlink plan"[^>]* href="#assumptions"[^>]*aria-label="Plan [^"]+, open Plan assumptions"/, label);
    assert.match(html, /<button type="button" class="ov-endlink forecast"[^>]* data-action="ov" data-ov="tile:forecast" data-key="ov:tile:forecast:end"[^>]*aria-label="Forecast [^"]+, open the forecast"/, label);
  }
});
