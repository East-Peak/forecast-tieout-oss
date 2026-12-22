// The Plan assumptions page: the what-if's before and after, names for every control, and the bridge rows that lead somewhere.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { assumptionsHtml } from "./views.js";
import { ui } from "./drawer.js";

const doc = JSON.parse(readFileSync(new URL("./data/demand_limited_1.json", import.meta.url)));
const FOCUS = "win_rate|segment=Enterprise;source.group=Marketing";
const render = (segment, state = {}) => {
  Object.assign(ui, { segment, overall: null, active: null, small: false, ...state });
  const html = assumptionsHtml(doc);
  Object.assign(ui, { segment: null, overall: null, active: null, small: false });
  return html;
};
const text = (html) => html.replace(/<[^>]*>/g, " ").replace(/\s+/g, " ");

test("Enterprise at the planned win rate reads was and now, and the walk gains a row for the same figure", () => {
  const html = render("Enterprise", { active: FOCUS });
  assert.match(html, /<h3>Enterprise: was \$3\.11M, now \$2\.66M below plan<\/h3>/);
  assert.match(html, /<span>Gap with scenario<\/span>[\s\S]*?−\$2\.66M/);
});

test("Overall reads was and now; a tab the scenario does not move reads as it always did", () => {
  assert.match(render("Total", { active: FOCUS }), /<h3>Overall: was \$1\.37M, now \$0\.93M below plan<\/h3>/);
  for (const seg of ["Mid-Market", "SMB"]) {
    const html = render(seg, { active: FOCUS });
    assert.doesNotMatch(text(html), /\bwas\b|\bnow\b/, seg);
    assert.doesNotMatch(html, /Gap with scenario/, seg);
  }
  assert.doesNotMatch(render("Enterprise"), /Gap with scenario|was \$/);
});

test("every overall row says what it does, and a pressed one says it shows all lanes", () => {
  const html = render("Total");
  const rows = [...html.matchAll(/<button type="button" class="item cols[^"]*" data-action="overall"[^>]*>/g)].map((m) => m[0]);
  assert.equal(rows.length, 4);
  for (const r of rows) assert.match(r, /aria-label="Show the lanes behind [^"]+"/);
  assert.match(render("Total", { overall: "win_rate" }), /aria-label="Show all lanes instead of Win rate: plan [^"]+"/);
});

test("no button on the page lacks a name", () => {
  for (const seg of ["Total", "Enterprise"]) {
    const html = render(seg, { small: true });
    for (const b of html.matchAll(/<button\b([^>]*)>([\s\S]*?)<\/button>/g)) assert.ok(/aria-label="[^"]+"/.test(b[1]) || text(b[2]).trim(), b[0].slice(0, 80));
  }
});

test("the bridge row for assumptions leads to the assumptions table; the rows with no exact destination stay plain", () => {
  const html = render("Enterprise");
  assert.match(html, /<button type="button" class="step jump"[^>]*data-action="jump" data-target="assumption-items"[^>]*aria-label="Show the assumptions behind Plan assumptions vs evidence: [^"]+"/);
  assert.match(html, /<[a-z0-9]+ [^>]*id="assumption-items"[^>]*tabindex="-1"/);
  for (const name of ["Modeled plan vs target", "Results &amp; pipeline", "Estimates outside the plan", "Gap to plan"]) assert.doesNotMatch(html, new RegExp(`data-action="jump"[^>]*>[^]{0,200}?${name}`), name);
});

test("an overall row's click lands on the By lane group, which takes focus", () => {
  const html = render("Total");
  assert.match(html, /<div class="group" id="by-lane" tabindex="-1">By lane<\/div>/);
});

test("the smaller-items row looks like a disclosure: a chevron, and the state it is in", () => {
  const html = render("Total");
  assert.match(html, /<button type="button" class="smaller" data-action="small" aria-expanded="false"><span><i class="chev" aria-hidden="true"><\/i>/);
});

test("every by-lane row is a whole-row button that opens its drawer, on every tab", () => {
  for (const seg of ["Total", "Enterprise", "Mid-Market", "SMB"]) {
    const html = render(seg, { small: true });
    const rows = [...html.matchAll(/<(button|div) type?[^>]*class="item cols[^"]*"[^>]*data-item-id="[^"]+"/g)];
    const divs = [...html.matchAll(/<div class="item cols[^"]*"/g)];
    assert.equal(divs.length, 0, `${seg}: a lane row that is not a button`);
    assert.ok(rows.length > 10, seg);
  }
});
