// The Plan assumptions marks: the gap bridge as signed steps, and the scenario sensitivity as three dots.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { gapSteps, segmentDetail, variance, firmnessDots, firmnessTriple, firmness, itemDrawer } from "./model.js";
import { assumptionsHtml } from "./views.js";
import { ui, drawerHtml, drawerModel } from "./drawer.js";

const at = (f) => new URL(`./data/${f}`, import.meta.url);
const companies = JSON.parse(readFileSync(at("companies.json")));
const docs = companies.map((c) => ({ label: c.label, doc: JSON.parse(readFileSync(at(c.file))) }));
const segments = (doc) => Object.keys(doc.grid).filter((n) => n !== "Total");

test("gap steps: the last step ends at the segment gap to the cent, for every segment of every company", () => {
  let negative = 0;
  for (const { label, doc } of docs) {
    for (const name of segments(doc)) {
      const g = gapSteps(doc, name);
      const gap = variance(doc.grid[name].gap_cents);
      if (gap > 0) negative++; // a segment ahead of plan
      assert.equal(g.total.cents, gap, `${label} ${name} total`);
      assert.equal(g.total.from, 0);
      assert.equal(g.total.to, gap);
      if (g.steps.length) assert.equal(g.steps.at(-1).to, gap, `${label} ${name} last step`);
      let run = 0;
      for (const s of g.steps) {
        assert.equal(s.from, run, `${label} ${name} ${s.id} from`);
        assert.equal(s.to, s.from + s.cents);
        assert.notEqual(s.cents, 0);
        run = s.to;
      }
    }
  }
  assert.ok(negative > 0, "the data has at least one segment ahead of plan");
});

test("gap steps: existing order, names and colors; zero parts left out; positions inside 0..1 with zero on the axis", () => {
  const doc = docs[0].doc;
  const g = gapSteps(doc, "Enterprise");
  const d = segmentDetail(doc, "Enterprise");
  assert.deepEqual(g.steps.map((s) => s.id), d.parts.filter((p) => p.cents).map((p) => p.key));
  assert.deepEqual(g.steps.map((s) => s.label), d.parts.filter((p) => p.cents).map((p) => p.title));
  assert.deepEqual(g.steps.map((s) => s.color), d.parts.filter((p) => p.cents).map((p) => p.color));
  for (const s of [...g.steps, g.total]) {
    assert.ok(s.left >= 0 && s.left + s.width <= 1 + 1e-9, s.id ?? "total");
    assert.ok(s.width > 0);
  }
  assert.ok(g.zero >= 0 && g.zero <= 1);
  const zeroed = structuredClone(doc);
  zeroed.bridge.Enterprise.parts.plan_never_tied = 0;
  assert.ok(!gapSteps(zeroed, "Enterprise").steps.some((s) => s.id === "plan_never_tied"));
});

test("gap steps: every step has a note, short enough to stand under its label", () => {
  for (const { doc } of docs) {
    for (const name of segments(doc)) for (const s of gapSteps(doc, name).steps) assert.ok(s.note && s.note.length <= 90, `${name} ${s.id}: ${s.note}`);
  }
});

test("gap bridge page: one row per step and the net row, no sentences under the names", () => {
  const doc = docs[0].doc;
  ui.segment = "Enterprise";
  ui.active = null;
  const html = assumptionsHtml(doc);
  const g = gapSteps(doc, "Enterprise");
  assert.equal((html.match(/class="step[ "]/g) ?? []).length, g.steps.length + 1);
  assert.doesNotMatch(html, /class="part"/);
  assert.doesNotMatch(html, /class="n"/);
  assert.match(html, /Gap to plan/);
});

// ---- the walk's labels, order and notes -------------------------------------------------------------

const CALC_ORDER = ["plan_never_tied", "state_against_phasing", "evidence_refresh_of_unstated_inputs", "assumptions_not_holding"];
const TITLES = {
  plan_never_tied: "Modeled plan vs target",
  state_against_phasing: "Results & pipeline",
  evidence_refresh_of_unstated_inputs: "Estimates outside the plan",
  assumptions_not_holding: "Plan assumptions vs evidence",
};

test("walk rows: calculation order and the operator titles, in the detail card and in the gap steps", () => {
  for (const { doc } of docs) {
    for (const name of Object.keys(doc.grid)) {
      const d = segmentDetail(doc, name);
      assert.deepEqual(d.parts.map((p) => p.key), CALC_ORDER);
      assert.deepEqual(d.parts.map((p) => p.title), CALC_ORDER.map((k) => TITLES[k]));
      for (const s of gapSteps(doc, name).steps) assert.equal(s.label, TITLES[s.id]);
    }
  }
});

test("walk rows: the running totals follow the calculation order", () => {
  const doc = docs[0].doc;
  const d = segmentDetail(doc, "Enterprise");
  const g = gapSteps(doc, "Enterprise");
  const expected = CALC_ORDER.filter((k) => d.parts.find((p) => p.key === k).cents);
  assert.deepEqual(g.steps.map((s) => s.id), expected);
  let run = 0;
  for (const s of g.steps) {
    assert.equal(s.from, run);
    run += d.parts.find((p) => p.key === s.id).cents;
    assert.equal(s.to, run);
  }
});

test("walk rows: the target-versus-modeled-plan note, the refresh note, both within 60 characters on every company", () => {
  for (const { label, doc } of docs) {
    for (const name of Object.keys(doc.grid)) {
      const d = segmentDetail(doc, name);
      const note = (k) => d.parts.find((p) => p.key === k).note;
      assert.match(note("plan_never_tied"), /^Target \$[\d.,]+[MK]?; modeled plan \$[\d.,]+[MK]? at freeze\.$/, `${label} ${name}`);
      assert.equal(note("evidence_refresh_of_unstated_inputs"), "Inputs the plan left open, updated to today's evidence.");
      for (const k of ["plan_never_tied", "evidence_refresh_of_unstated_inputs"]) assert.ok(note(k).length <= 60, `${label} ${name} ${k}: ${note(k)}`);
    }
  }
});

test("walk rows: the rendered row labels escape the ampersand, and the refresh row no longer names a month", () => {
  const doc = docs[0].doc;
  ui.segment = "Enterprise";
  ui.active = null;
  const html = assumptionsHtml(doc);
  assert.match(html, /Results &amp; pipeline/);
  assert.doesNotMatch(html, /Results & pipeline/);
  assert.match(html, /Estimates outside the plan/);
  assert.doesNotMatch(html, /Refresh since/);
});

test("assumptions table: the impact column is the what-if impact, and says it is one input at a time", () => {
  const doc = docs[0].doc;
  ui.segment = "Enterprise";
  ui.active = null;
  const html = assumptionsHtml(doc);
  assert.match(html, /<span class="r" title="One input changed at a time\. Ranges do not add up to the walk\.">What-if impact<\/span>/);
  assert.doesNotMatch(html, /Annual impact/);
});

// ---- scenario sensitivity as three dots ------------------------------------------------------------

const dotsOf = (best, least, most) => firmnessDots(firmnessTriple({ best, borrow_least: least, borrow_most: most }).rows);
const byKey = (d) => Object.fromEntries(d.dots.map((x) => [x.key, x]));

test("dots: positions in 0..1, order of the values preserved, the as-modeled dot filled and the others hollow", () => {
  const d = dotsOf(447_000_00, 1_060_000_00, 541_000_00);
  const k = byKey(d);
  for (const x of d.dots) assert.ok(x.pos >= 0 && x.pos <= 1);
  assert.deepEqual(d.dots.map((x) => x.key), ["best", "borrow_least", "borrow_most"]);
  assert.ok(k.best.pos < k.borrow_most.pos && k.borrow_most.pos < k.borrow_least.pos);
  assert.deepEqual(d.dots.map((x) => x.filled), [true, false, false]);
  assert.equal(d.zero, null, "zero is far from the span, so it is not on the axis");
  assert.deepEqual(d.dots.map((x) => x.text), ["+$447K", "+$1.06M", "+$541K"]);
});

test("dots: as modeled can lie outside the other two; nothing joins the dots", () => {
  const d = dotsOf(900_000_00, 400_000_00, 500_000_00);
  const k = byKey(d);
  assert.ok(k.best.pos > k.borrow_least.pos && k.best.pos > k.borrow_most.pos);
  assert.equal(Math.max(...d.dots.map((x) => x.pos)), k.best.pos);
  assert.ok(!("from" in d) && !("to" in d) && !("range" in d));
});

test("dots: zero joins the axis only when it lies within a quarter of the span of the values", () => {
  const near = dotsOf(50_000_00, 400_000_00, 300_000_00); // span 350K, zero 50K away
  assert.ok(near.zero !== null && near.zero >= 0 && near.zero < byKey(near).best.pos);
  const far = dotsOf(400_000_00, 1_000_000_00, 700_000_00); // span 600K, zero 400K away
  assert.equal(far.zero, null);
  const inside = dotsOf(-100_000_00, 200_000_00, 50_000_00);
  assert.ok(inside.zero > 0 && inside.zero < 1);
});

test("dots: equal values and close labels go on separate lines so labels never overlap", () => {
  const d = dotsOf(500_000_00, 500_000_00, 900_000_00);
  const k = byKey(d);
  assert.equal(k.best.pos, k.borrow_least.pos);
  assert.notEqual(k.best.line, k.borrow_least.line);
  const spread = dotsOf(0, 1_000_000_00, 500_000_00);
  assert.ok(spread.lines >= 1);
  for (const a of spread.dots) for (const b of spread.dots) if (a !== b && a.line === b.line) assert.ok(a.labelRight <= b.labelLeft || b.labelRight <= a.labelLeft);
});

test("dots: every item's drawer carries dots for the values it shows", () => {
  const doc = docs[0].doc;
  let n = 0;
  for (const id of Object.keys(doc.sensitivity.items)) {
    const f = itemDrawer(doc, id).firmness;
    if (f?.kind !== "varied") continue;
    n++;
    assert.equal(f.dots.dots.length + f.dots.missing.length, 3);
    for (const x of f.dots.dots) assert.ok(x.pos >= 0 && x.pos <= 1);
  }
  assert.ok(n > 0);
});

test("sensitivity drawer: three dots with names and values, no connecting bar, the reading inside the closed disclosure", () => {
  const doc = docs[0].doc;
  for (const id of Object.keys(doc.sensitivity.items)) {
    const drawer = { kind: "item", id };
    const d = drawerModel(doc, null, drawer, {});
    if (d?.firmness?.kind !== "varied") continue;
    for (const how of [false, true]) {
      ui.how = how;
      const html = drawerHtml(drawer, d);
      assert.equal((html.match(/class="dot[ "]/g) ?? []).length, d.firmness.dots.dots.length, id);
      assert.doesNotMatch(html, /class="frow"/);
      assert.doesNotMatch(html, /How to read this/);
      assert.doesNotMatch(html, /dotbar|dotspan/);
      assert.match(html.replace(/<details[\s\S]*?<\/details>/, ""), /Scenario sensitivity/);
      assert.match(html.match(/<details class="method"[\s\S]*?<\/details>/)[0], /not confidence intervals/);
    }
  }
  ui.how = false;
});

test("sensitivity reading: 60 words or fewer for every input of every company", () => {
  for (const { doc } of docs) {
    for (const id of Object.keys(doc.sensitivity?.items ?? {})) {
      const f = itemDrawer(doc, id).firmness;
      if (f?.kind === "varied") assert.ok(f.how.split(/\s+/).length <= 60, `${id}: ${f.how}`);
    }
  }
});

test("walk rows: a step's bar takes the color of its sign, never a fixed per-row color, and rows carry no swatch", () => {
  for (const { label, doc } of docs) {
    ui.segment = "Total";
    ui.active = null;
    const html = assumptionsHtml(doc);
    const steps = gapSteps(doc, "Total").steps;
    const bars = [...html.matchAll(/<i class="sbar( [a-z]+)?" style="([^"]*)"/g)];
    assert.equal(bars.length, steps.length + 1, label); // the steps, then the net
    steps.forEach((s, i) => {
      assert.equal(bars[i][1]?.trim() ?? "", s.tone === "neutral" ? "" : s.tone, `${label} ${s.id}`);
      assert.ok(!bars[i][2].includes("background"), `${label} ${s.id} has no inline color`);
    });
    assert.ok(!/class="sl"[^>]*><i class="sw"/.test(html), `${label} rows carry no swatch`);
  }
});
