// Prose is capped: the Overview and every Overview and funnel drawer show figures first, and explanation waits in a closed disclosure.
import { test } from "node:test";
import assert from "node:assert/strict";
import { overviewHtml } from "./overview-view.js";
import { ui } from "./drawer.js";
import { readFileSync } from "node:fs";
import { pageHtml } from "./scorecard-view.js";
import { buildScorecard } from "./scorecard-model.js";
import { assumptionsHtml, checksHtml } from "./views.js";
import { docs, unescape, overviewDrawers, funnelDrawers } from "./drawer-sweep.js";

const PAGE_WORDS = 40;
const DRAWER_WORDS = 25;
const BLOCK_CHARS = 90;
const DISCLOSURE_WORDS = 60;
/** The funnel's evidence drawers define each of the document's terms in one sentence; their cap is the most they need, to come down with the Plan assumptions batch. */
const EVIDENCE_DISCLOSURE_WORDS = 160; // definitions from the document plus the scenario reading; the assumption-drawer redesign brings this down
/** A word is a token with letters and no digit: figures, dates and amounts are not prose. */
const DATE = /\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]* \d{1,2}(?:, \d{4})?/g;
const words = (t) => t.replace(DATE, "").split(/\s+/).filter((w) => /[A-Za-z]/.test(w) && !/\d/.test(w)).length;
const strip = (html) => html.replace(/<div class="dhead">[\s\S]*?<\/button><\/div>/, "").replace(/<(table|svg|h[1-3])\b[\s\S]*?<\/\1>/g, "").replace(/<details[\s\S]*?<\/details>/g, "");
const texts = (html) => html.split(/<[^>]*>/).map((t) => unescape(t).trim()).filter(Boolean);
/** The runs of six or more words a reader sees outside tables, charts and closed disclosures. */
const prose = (html) => texts(strip(html)).filter((t) => words(t) >= 6);
/** The prose a closed disclosure holds: its text runs of six or more words (a list of short labels is not prose). */
const disclosures = (html) => [...html.matchAll(/<details[^>]*>([\s\S]*?)<\/details>/g)].map((m) => texts(m[1]).filter((t) => words(t) >= 6));

/** The Overview page without its headline and the sentence under it. */
const pageBody = (html) => html.replace(/<h1>[\s\S]*?<\/h1>/, "").replace(/<p class="ov-why">[\s\S]*?<\/p>/, "");
const digitless = (s) => s.replace(/\d[\d,.]*/g, "#");

test("the Overview page keeps its prose under 40 words, no block over 90 characters", () => {
  for (const { label, doc } of docs) {
    const blocks = prose(pageBody(overviewHtml(doc)));
    assert.deepEqual(blocks.filter((b) => b.length > BLOCK_CHARS), [], label);
    assert.ok(blocks.reduce((n, b) => n + words(b), 0) <= PAGE_WORDS, `${label}: ${blocks.join(" | ")}`);
  }
});

test("every Overview and funnel drawer keeps its prose under 25 words, no block over 90 characters", () => {
  const bad = new Map();
  let seen = 0;
  for (const { label, doc } of docs) {
    for (const d of [...overviewDrawers(doc), ...[...funnelDrawers(doc)].filter((x) => x.id.endsWith("how=false"))]) {
      seen++;
      const blocks = prose(d.html);
      const n = blocks.reduce((a, b) => a + words(b), 0);
      if (n > DRAWER_WORDS || blocks.some((b) => b.length > BLOCK_CHARS)) bad.set(digitless(blocks.join(" ")), `${label} ${d.id}: ${n} words: ${blocks.join(" | ")}`);
    }
  }
  assert.ok(seen > 200, `${seen} drawers swept`);
  assert.deepEqual([...bad.values()].slice(0, 12), []);
});

test("no prose sentence repeats across funnel drawer kinds", () => {
  const kindsOf = new Map();
  for (const { doc } of docs) {
    for (const d of funnelDrawers(doc)) {
      if (!d.id.endsWith("how=false")) continue;
      for (const b of prose(d.html)) for (const s of b.split(/(?<=[.!?])\s+/).filter((x) => words(x) >= 6)) (kindsOf.get(digitless(s)) ?? kindsOf.set(digitless(s), new Set()).get(digitless(s))).add(d.kind);
    }
  }
  assert.deepEqual([...kindsOf].filter(([, k]) => k.size > 1).map(([s, k]) => `${[...k]}: ${s}`), []);
});

test("a closed disclosure holds at most 60 words", () => {
  const long = new Map();
  for (const { label, doc } of docs) {
    ui.how = false;
    for (const d of [...overviewDrawers(doc), ...[...funnelDrawers(doc)].filter((x) => x.id.endsWith("how=false"))]) {
      for (const runs of disclosures(d.html)) {
        const n = runs.reduce((a, t) => a + words(t), 0);
        if (n > (d.kind === "item" ? EVIDENCE_DISCLOSURE_WORDS : DISCLOSURE_WORDS)) long.set(digitless(runs.join(" ")), `${label} ${d.id}: ${n} words: ${runs[0].slice(0, 60)}`);
      }
    }
  }
  assert.deepEqual([...long.values()], []);
});

// ---- Forecast accuracy, Plan assumptions and Checks ------------------------------------------------------------

const PAGE_PROSE_WORDS = 30;
const ACCURACY_WORDS = 40;
const LIMITS_WORDS = 240; // the published limits stay as written (they ship with the held-out scorecard); the disclosure holds them closed
const scorecard = JSON.parse(readFileSync(new URL("./data/scorecard.json", import.meta.url)));
const accuracyHtml = () => pageHtml(buildScorecard(scorecard));
const assumptions = (doc, unused) => {
  ui.unused = unused;
  const html = assumptionsHtml(doc);
  ui.unused = false;
  return html;
};
const sentencesOf = (blocks) => blocks.flatMap((b) => b.split(/(?<=[.!?])\s+/)).filter((s) => words(s) >= 6);
const withinBudget = (html, max, label) => {
  const blocks = prose(html);
  assert.deepEqual(blocks.filter((b) => b.length > BLOCK_CHARS), [], label);
  assert.ok(blocks.reduce((n, b) => n + words(b), 0) <= max, `${label}: ${blocks.join(" | ")}`);
};

test("Forecast accuracy shows at most 40 words of prose, no block over 90 characters", () => {
  withinBudget(accuracyHtml(), ACCURACY_WORDS, "accuracy");
});

test("Forecast accuracy keeps its test limits in one closed disclosure of at most 240 words", () => {
  const html = accuracyHtml();
  const opened = [...html.matchAll(/<details[^>]*>([\s\S]*?)<\/details>/g)];
  assert.equal(opened.length, 1);
  assert.ok(!/<details[^>]*\sopen/.test(html), "closed");
  assert.match(opened[0][1], /<summary[^>]*>\s*Test limits\s*<\/summary>/);
  const n = texts(opened[0][1].replace(/<summary[\s\S]*?<\/summary>/, "")).reduce((a, t) => a + words(t), 0);
  assert.ok(n <= LIMITS_WORDS, `${n} words`);
  const inside = texts(opened[0][1]).join(" ");
  for (const fact of [/synthetic/i, /never imports the forecast model/, /held back/, /scored once/, /runs high/i, /range cannot be relied on/i, /single forecast/, /opposite directions/, /7% more leads/, /reopened/]) assert.match(inside, fact);
});

test("the Forecast accuracy legend marks a miss with its thresholds and no sentence", () => {
  const legend = accuracyHtml().match(/<div class="legend">[\s\S]*?<\/div>/)[0];
  const labels = texts(legend);
  for (const l of ["miss: average past 3.0%", "miss: inside under 65% or over 95%", "miss: range excludes outcome"]) assert.ok(labels.includes(l), l);
  assert.ok(labels.every((t) => words(t) < 6), labels.join(" | "));
});

test("Plan assumptions, collapsed, keeps its prose under 30 words, no block over 90 characters", () => {
  for (const { label, doc } of docs) withinBudget(assumptions(doc, false), PAGE_PROSE_WORDS, label);
});

test("Plan assumptions, expanded, shows the unused inputs as a table with no sentences", () => {
  for (const { label, doc } of docs) {
    const html = assumptions(doc, true);
    withinBudget(html, PAGE_PROSE_WORDS, label);
    const table = html.match(/<table class="unused"[\s\S]*?<\/table>/)?.[0];
    assert.ok(table, `${label}: unused table`);
    const head = [...table.matchAll(/<th[^>]*>([^<]*)<\/th>/g)].map((m) => m[1]);
    assert.deepEqual(head, ["Input", "Segment", "Lane", "Unused at", "Reason"]);
    assert.match(html, /<div class="unused-card"><table class="unused"/, `${label}: the table sits on a card, not on the page ground`);
    const reasons = new Set([...table.matchAll(/<td class="why">([^<]*)<\/td>/g)].map((m) => m[1]));
    assert.ok(reasons.size > 0 && [...reasons].every((r) => r.split(" ").length <= 4), [...reasons].join(" | "));
  }
});

test("the Plan assumptions bridge rows are labels alone", () => {
  for (const { label, doc } of docs) assert.ok(!assumptions(doc, false).includes("Updated estimates"), label);
});

test("the Checks page keeps its prose under 30 words, no block over 90 characters", () => {
  // a check's name is a row label, like a table cell; the prose is what stands outside the rows
  for (const { label, doc } of docs) withinBudget(checksHtml(doc).replace(/<span class="cl">[\s\S]*?<\/span>/g, ""), PAGE_PROSE_WORDS, label);
});

test("no sentence repeats across Forecast accuracy, Plan assumptions and Checks", () => {
  for (const { label, doc } of docs) {
    const seen = new Map();
    for (const [page, html] of [["accuracy", accuracyHtml()], ["assumptions", assumptions(doc, true)], ["checks", checksHtml(doc)]]) {
      for (const s of sentencesOf(prose(html))) (seen.get(digitless(s)) ?? seen.set(digitless(s), new Set()).get(digitless(s))).add(page);
    }
    assert.deepEqual([...seen].filter(([, p]) => p.size > 1).map(([s, p]) => `${[...p]}: ${s}`), [], label);
  }
});

test("Forecast accuracy draws its aims as marks: a lean band and average on each strip, a meter under each range figure", () => {
  const html = accuracyHtml();
  const cells = (html.match(/<div class="scell">/g) ?? []).length;
  assert.ok(cells > 0);
  assert.equal((html.match(/<i class="aim"/g) ?? []).length, cells);
  assert.equal((html.match(/<i class="avg( off)?"/g) ?? []).length, cells);
  assert.equal((html.match(/<span class="meter"/g) ?? []).length, cells);
});

/** The markup of the first `<div class="...">` opened by `open`, to its matching close. */
const divOf = (html, open) => {
  const start = html.indexOf(open);
  if (start < 0) return "";
  let depth = 0;
  for (const m of html.slice(start).matchAll(/<div\b|<\/div>/g)) {
    depth += m[0] === "</div>" ? -1 : 1;
    if (depth === 0) return html.slice(start, start + m.index + 6);
  }
  return "";
};

test("Plan assumptions: the unused-inputs link sits inside the card, never on the dotted page ground", () => {
  for (const { label, doc } of docs) {
    for (const open of [false, true]) {
      const html = assumptions(doc, open);
      const card = divOf(html, '<div class="expand">');
      assert.ok(card.includes('data-action="unused"'), `${label}: the link is in the expand card`);
      assert.ok(!html.includes('<div class="foot">'), `${label}: nothing is left on the page ground below the card`);
      assert.match(card, /<div class="cfoot">[\s\S]*data-action="unused"/, `${label}: a quiet footer row`);
    }
  }
});
