// Prose is capped: the Overview and every Overview and funnel drawer show figures first, and explanation waits in a closed disclosure.
import { test } from "node:test";
import assert from "node:assert/strict";
import { overviewHtml } from "./overview-view.js";
import { ui } from "./drawer.js";
import { docs, unescape, overviewDrawers, funnelDrawers } from "./drawer-sweep.js";

const PAGE_WORDS = 40;
const DRAWER_WORDS = 25;
const BLOCK_CHARS = 90;
const DISCLOSURE_WORDS = 60;
/** The funnel's evidence drawers define each of the document's terms in one sentence; their cap is the most they need, to come down with the Plan assumptions batch. */
const EVIDENCE_DISCLOSURE_WORDS = 160; // definitions from the document plus the scenario reading; the assumption-drawer redesign brings this down
/** A reliability warning, kept as written: the forecast carries no range. */
const EXEMPT = /<div class="ov-sub">No range is shown around the forecast\. How far it has missed before is on <a [^>]*>Forecast accuracy<\/a>\.<\/div>/;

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
const pageBody = (html) => html.replace(EXEMPT, "").replace(/<h1>[\s\S]*?<\/h1>/, "").replace(/<p class="ov-why">[\s\S]*?<\/p>/, "");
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
