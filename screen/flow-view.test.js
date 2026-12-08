// The Opportunity flow card as markup: figures, the Deals | Dollars switch, one picture, the takeaway and the method.
import { test } from "node:test";
import assert from "node:assert/strict";
import { docs, unescape } from "./drawer-sweep.js";
import { flowHtml } from "./flow-view.js";
import { opportunityFlow } from "./flow-model.js";

for (const { label, doc } of docs) {
  for (const measure of ["count", "dollars"]) {
    test(`${label}: ${measure}: one card, one labelled picture, only tokens for color`, () => {
      const html = flowHtml(doc, { measure, filters: {} });
      const sub = `Opportunities created Feb 1 to Jul 31, 2025, by where they are today${measure === "dollars" ? " \u00b7 amounts at creation" : ""}`;
      assert.ok(html.startsWith(`<div class="pb fl"><section class="ov-card pb-card fl-card"><div class="ov-head"><h2>Opportunity flow</h2><span class="ov-sub">${sub}</span>`));
      assert.equal(html.match(/<svg/g).length, 1);
      assert.match(html, /<svg[^>]*role="img" aria-label="Opportunity flow of [^"]+"/);
      assert.ok(!/#[0-9a-f]{3,8}\b/i.test(html.replace(/&#39;|&#\d+;/g, "")), "no hex colors");
      assert.ok(!/rgba?\(/.test(html));
      assert.ok(!/style="[^"]*(font|color|fill)/.test(html));
    });

    test(`${label}: ${measure}: four plain figures, the measure switch and the method`, () => {
      const html = flowHtml(doc, { measure, filters: {} });
      assert.deepEqual([...html.matchAll(/class="ov-tlabel">([^<]+)</g)].map((m) => m[1]), ["Created", "Closed won", "Closed lost", "Still open"]);
      assert.equal(html.match(/<div class="ov-tile">/g).length, 4);
      const buttons = [...html.matchAll(/<button type="button" data-action="flowmeasure" data-value="(\w+)"[^>]*aria-pressed="(\w+)">(\w+)<\/button>/g)].map((m) => m.slice(1));
      assert.deepEqual(buttons, [["count", String(measure === "count"), "Deals"], ["dollars", String(measure === "dollars"), "Dollars"]]);
      assert.match(html, /<details class="method"[^>]*><summary>Method<\/summary>/);
      assert.ok(unescape(html).includes("the period's count"));
    });

    test(`${label}: ${measure}: a segment per part, a ribbon per flow, every one with its tip; labels are the model's`, () => {
      const f = opportunityFlow(doc, { measure });
      const html = flowHtml(doc, { measure, filters: {} });
      const svg = unescape(html.match(/<svg[\s\S]*<\/svg>/)[0]);
      for (const part of [...f.nodes.filter((n) => n.kind !== "stub"), ...f.ribbons]) assert.ok(svg.includes(`data-tip="${part.tip}"`), part.id);
      assert.equal(svg.match(/<text /g).length, f.labels.length);
      assert.equal(svg.match(/<path /g).length, f.ribbons.length);
      for (const l of f.labels) assert.ok(svg.includes(`>${l.text.replace(/&/g, "&amp;")}</text>`), l.text);
    });
  }

  test(`${label}: open segments and closed won are links to their deals; lost and moved are not`, () => {
    const f = opportunityFlow(doc);
    const html = flowHtml(doc, { measure: "count", filters: {} });
    const links = [...html.matchAll(/<a class="fl-link" href="#([^"]+)"/g)].map((m) => m[1]);
    assert.deepEqual(links, [...f.nodes.filter((n) => n.href).map((n) => n.href)]);
    assert.ok(links.includes("deals-won") && links.includes("deals-stage-discovery"));
    assert.ok(!/<button[^>]*fl-/.test(html));
  });
}

test("the takeaway and the wins note sit under the picture", () => {
  const html = flowHtml(docs[0].doc, { measure: "count", filters: {} });
  assert.ok(html.includes("<b>Largest loss: Discovery.</b> 199 of 804 lost before Evaluation (25%)."));
  assert.ok(html.includes("The 153 wins are this cohort only. Won deals this year (212) also count deals created earlier."));
});

test("a selection with no opportunities says so, and keeps the switch", () => {
  const html = flowHtml(docs[0].doc, { measure: "count", filters: { source: ["Paid"], source_group: ["Sales"] } });
  assert.ok(!html.includes("<svg"));
  assert.ok(html.includes("No opportunities created for this selection"));
  assert.ok(html.includes('data-action="flowmeasure"'));
});

test("an open segment's link reads its whole tip aloud, including the deals the Pipeline lists from before the window", () => {
  const { doc } = docs[2];
  const f = opportunityFlow(doc);
  const html = unescape(flowHtml(doc, { measure: "count", filters: {} }));
  const open = f.nodes.filter((n) => n.part === "open" && n.tip.includes("Pipeline also lists"));
  assert.ok(open.length > 0);
  for (const n of open) assert.ok(html.includes(`aria-label="${n.tip.replaceAll("\n", ". ")}"`), n.id);
});

for (const { label, doc } of docs) {
  test(`${label}: the closed basis: a Basis switch left of Measure, its own heads and tiles, no hatch, no open legend`, () => {
    for (const measure of ["count", "dollars"]) {
      const html = flowHtml(doc, { measure, basis: "closed", filters: {} });
      const buttons = [...html.matchAll(/<button type="button" data-action="flowbasis" data-value="(\w+)"[^>]*aria-pressed="(\w+)">([^<]+)<\/button>/g)].map((m) => m.slice(1));
      assert.deepEqual(buttons, [["created", "false", "Created in period"], ["closed", "true", "Closed in period"]]);
      assert.ok(html.indexOf('data-action="flowbasis"') < html.indexOf('data-action="flowmeasure"'));
      assert.deepEqual([...html.matchAll(/class="ov-tlabel">([^<]+)</g)].map((m) => m[1]), ["Closed", "Closed won", "Closed lost", "Closed-deal win rate"]);
      assert.ok(!html.includes("fl-hatch") && !html.includes("Still open") && !html.includes("fl-open"));
      assert.ok(unescape(html).includes("Closed deals"));
      assert.ok(unescape(html).includes("Deals closed Feb 1 to Jul 31, 2025, by the stage they left from"));
      assert.ok(!unescape(html).includes("the period's count"));
    }
    const cohort = flowHtml(doc, { measure: "count", filters: {} });
    assert.ok(cohort.includes('data-action="flowbasis" data-value="created" aria-pressed="true"') || /data-value="created"[^>]*aria-pressed="true"/.test(cohort));
  });
}
