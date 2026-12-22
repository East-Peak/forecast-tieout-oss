// The Opportunity flow card as markup: figures, the Deals | Dollars switch, one picture, the takeaway and the method.
import { test } from "node:test";
import assert from "node:assert/strict";
import { docs, unescape } from "./drawer-sweep.js";
import { flowHtml } from "./flow-view.js";
import { dimensionValues, normalizeFilters } from "./filter-model.js";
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
      assert.equal(html.match(/<button type="button" class="ov-tile"/g).length, 4);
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

  test(`${label}: every tile, node, ribbon and deal label is a control that opens its deals' drawer; the stub is not`, () => {
    for (const basis of ["created", "closed"]) {
      const f = opportunityFlow(doc, { basis });
      const html = unescape(flowHtml(doc, { measure: "count", basis, filters: {} }));
      const svg = html.match(/<svg[\s\S]*<\/svg>/)[0];
      const drills = f.nodes.filter((n) => n.drill);
      assert.ok(drills.length > 8);
      for (const n of drills) {
        const g = svg.match(new RegExp(`<g class="fl-link" role="button" tabindex="0" data-action="flowdrill" data-drill="${n.id.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}" data-key="flow:[^"]*" aria-label="[^"]+"><rect`));
        assert.ok(g, `${basis} ${n.id}`);
      }
      // ribbons and labels that stand for deals open the same drawers: a real role, an aria-label, Enter and Space through the shared handler
      const extra = [...f.ribbons, ...f.labels.filter((l) => l.drill)];
      assert.equal(svg.match(/data-action="flowdrill"/g).length, drills.length + extra.length);
      for (const r of f.ribbons) assert.ok(svg.includes(`<g class="fl-link" role="button" tabindex="-1" data-action="flowdrill" data-drill="${r.drill}" data-key="flow:ribbon:${r.id}" aria-label="${r.tip.replaceAll("\n", ". ")}"><path class="fl-rb`), r.id);
      for (const l of f.labels.filter((l) => l.drill)) assert.ok(new RegExp(`<g class="fl-link" role="button" tabindex="(?:0|-1)" data-action="flowdrill" data-drill="${l.drill}" data-key="flow:label:\\d+" aria-label="[^"]+"><text[^>]*>${l.text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&").replace(/&/g, "&amp;")}</text></g>`).test(svg), l.text);
      assert.ok(svg.includes("</text>") && !/<text[^>]*data-action/.test(svg), "the action sits on the group");
      assert.ok(!svg.includes("<a "), "no links in the picture");
      assert.ok(!/<g[^>]*fl-link[^>]*stub/.test(svg));
      for (const t of f.tiles) assert.ok(html.includes(`<button type="button" class="ov-tile" data-action="flowdrill" data-drill="tile:${t.id}" data-key="flow:tile:${t.id}"`), t.id);
      assert.ok(!/<button[^>]*fl-/.test(html));
    }
  });
}

test("the takeaway and the wins note sit under the picture", () => {
  const html = flowHtml(docs[0].doc, { measure: "count", filters: {} });
  assert.ok(html.includes('<b>Largest loss: Discovery.</b> <button type="button" class="link figlink" data-action="flowdrill" data-drill="stage:Discovery:lost" data-key="flow:take" aria-label="Lost in Discovery: 199">199</button> of 804 lost before Evaluation (25%).'));
  assert.ok(html.includes("The 153 wins are this cohort only. Won deals this year (212) also count deals created earlier."));
});

test("a selection with no opportunities says so, and keeps the switch", () => {
  const html = flowHtml(docs[0].doc, { measure: "count", filters: { source: ["Paid"], source_group: ["Sales"] } });
  assert.ok(!html.includes("<svg"));
  assert.ok(html.includes("No opportunities created for this selection"));
  assert.ok(html.includes('data-action="flowmeasure"'));
});

test("an open segment reads its whole tip aloud, including the deals the Pipeline lists from before the window", () => {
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

test("the card follows the page period: its subtitle names the range, and a period not begun says so", () => {
  const { doc } = docs[0];
  assert.ok(unescape(flowHtml(doc, { period: "q2", filters: {} })).includes("Opportunities created May 1 to Jul 31, 2025, by where they are today"));
  const ahead = flowHtml(doc, { period: "q4", filters: {} });
  assert.ok(!ahead.includes("<svg"));
  assert.ok(ahead.includes("No deals yet in Q4."));
  assert.ok(ahead.includes('data-action="flowmeasure"'));
  assert.ok(flowHtml(doc, { period: "202511", basis: "closed", filters: {} }).includes("No deals yet in Nov 2025."));
});

for (const { label, doc } of docs) {
  test(`${label}: every figure of the flow that opens a drawer has one keyboard stop, a tile's button included, and says its stage`, () => {
    for (const basis of ["created", "closed"]) {
      const html = flowHtml(doc, { basis });
      const drills = (re) => [...html.matchAll(re)].map((m) => m[1]);
      const tiles = drills(/<button type="button" class="ov-tile"[^>]*data-drill="([^"]+)"/g);
      const stops = drills(/tabindex="0" data-action="flowdrill" data-drill="([^"]+)"/g);
      const all = drills(/<g class="fl-link"[^>]*data-drill="([^"]+)"/g);
      assert.deepEqual([...new Set([...tiles, ...stops])].sort(), [...new Set([...tiles, ...all])].sort(), basis);
      assert.equal(new Set(stops).size, stops.length, basis);
      assert.deepEqual(stops.filter((d) => tiles.includes(d) && !/<rect/.test(html.split(`tabindex="0" data-action="flowdrill" data-drill="${d}"`)[1].slice(0, 400))), [], "no second stop for a tile's figure");
      for (const [, stage, name] of html.matchAll(/tabindex="0" data-action="flowdrill" data-drill="stage:([^:"]+):reached"[^>]*aria-label="([^"]+)"/g)) assert.ok(name.startsWith(`Reached ${stage}: `), name);
    }
  });
}

test("one deal is a deal and one opportunity an opportunity, under every single source and segment", () => {
  for (const { label, doc } of docs) {
    const filters = [["segment", ...dimensionValues(doc.funnel, "segment")], ["source", ...dimensionValues(doc.funnel, "source")]].flatMap(([dim, ...values]) => values.map((v) => ({ [dim]: [v] })));
    for (const f of filters) for (const basis of ["created", "closed"]) for (const period of ["full", "202502", "202505"]) {
      const html = flowHtml(doc, { basis, period, filters: normalizeFilters(doc.funnel, f) });
      assert.doesNotMatch(html, /(?<![\d.,])1 (?:closed |deleted )?(?:deals|opportunities|wins)\b/, `${label} ${JSON.stringify(f)} ${basis} ${period}`);
    }
  }
});
