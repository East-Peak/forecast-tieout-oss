// The Plan assumptions marks: the gap bridge as signed steps, and the scenario sensitivity as three dots.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { gapSteps, segmentDetail } from "./model.js";
import { assumptionsHtml } from "./views.js";
import { ui } from "./drawer.js";

const at = (f) => new URL(`./data/${f}`, import.meta.url);
const companies = JSON.parse(readFileSync(at("companies.json")));
const docs = companies.map((c) => ({ label: c.label, doc: JSON.parse(readFileSync(at(c.file))) }));
const segments = (doc) => Object.keys(doc.grid).filter((n) => n !== "Total");

test("gap steps: the last step ends at the segment gap to the cent, for every segment of every company", () => {
  let negative = 0;
  for (const { label, doc } of docs) {
    for (const name of segments(doc)) {
      const g = gapSteps(doc, name);
      const gap = doc.grid[name].gap_cents;
      if (gap < 0) negative++;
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

test("gap steps: a title on the row label only when the sentence is 60 characters or fewer", () => {
  for (const { doc } of docs) {
    for (const name of segments(doc)) for (const s of gapSteps(doc, name).steps) if (s.note !== null) assert.ok(s.note.length <= 60);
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
