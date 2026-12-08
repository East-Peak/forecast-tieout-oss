// The Creation pace card: opportunities created per month against the plan's modeled creation counts. Pure.
import { test } from "node:test";
import assert from "node:assert/strict";
import { docs } from "./drawer-sweep.js";
import { creationPace } from "./creation-pace-model.js";

const sum = (xs) => xs.reduce((a, b) => a + b, 0);

for (const { label, doc } of docs) {
  const total = doc.funnel.rows.find((r) => r.level === "total").cells.opportunities_created.monthly;

  test(`${label}: a row per history month, created from the document and modeled from the all-company funnel row`, () => {
    const p = creationPace(doc);
    assert.deepEqual(p.rows.map((r) => r.month), doc.history.monthly.map((m) => m.month));
    for (const r of p.rows) {
      const m = doc.history.monthly.find((x) => x.month === r.month);
      const t = total.find((x) => x.month === r.month);
      assert.equal(r.created, m.admissions);
      assert.equal(r.created, t.actual, "the funnel's actual and the history agree");
      assert.equal(r.modeled, Math.round(t.plan));
      assert.equal(r.diff, r.created - r.modeled);
      assert.equal(r.tone, r.diff < 0 ? "behind" : r.diff > 0 ? "ahead" : "neutral");
    }
  });

  test(`${label}: one total line over the complete months`, () => {
    const p = creationPace(doc);
    const done = p.rows.filter((r) => !r.partial);
    const plan = sum(done.map((r) => total.find((x) => x.month === r.month).plan));
    assert.equal(p.total.created, sum(done.map((r) => r.created)));
    assert.equal(p.total.modeled, Math.round(plan));
    assert.equal(p.total.diff, p.total.created - Math.round(plan));
    assert.equal(p.total.label, "Complete months to date");
  });

  test(`${label}: the words`, () => {
    const p = creationPace(doc);
    assert.equal(p.title, "Creation pace");
    assert.equal(p.note, "Counts only. The plan models no creation dollars.");
    assert.equal(p.modeledLabel, "Modeled creation");
    assert.ok(!/\b(plan|target)\b/i.test(p.rows.map((r) => `${r.tip}${r.aria}${r.diffText}`).join("")));
  });
}

test("the current partial month is muted: modeled shown, no difference, and out of the total", () => {
  const doc = structuredClone(docs[0].doc);
  Object.assign(doc.history.monthly.at(-1), { days: 20, end: "2025-07-20" });
  const p = creationPace(doc);
  const last = p.rows.at(-1);
  assert.deepEqual([last.partial, last.diff, last.tone, last.diffText], [true, null, "neutral", ""]);
  assert.ok(last.modeled > 0);
  assert.equal(p.total.created, sum(p.rows.slice(0, -1).map((r) => r.created)));
  assert.match(last.tip, /Partial month, 20 days, no comparison/);
});

test("a document with no funnel has no card", () => {
  const doc = { ...docs[0].doc, funnel: undefined };
  assert.equal(creationPace(doc), null);
});

test("a month the plan does not model has no difference", () => {
  const doc = structuredClone(docs[0].doc);
  const row = doc.funnel.rows.find((r) => r.level === "total");
  row.cells.opportunities_created.monthly = row.cells.opportunities_created.monthly.filter((m) => m.month !== "2025-03");
  const r = creationPace(doc).rows.find((x) => x.month === "2025-03");
  assert.deepEqual([r.modeled, r.diff, r.diffText], [null, null, ""]);
});

test("each row says its modeled creation in words, and the total has none of the bars", () => {
  const p = creationPace(docs[0].doc);
  for (const r of p.rows) assert.equal(r.modeledText, `${r.modeled} modeled`);
  assert.equal(p.total.modeledText, `${p.total.modeled} modeled`);
  assert.ok(p.rows.every((r) => r.pct >= 0 && r.pct <= 100 && r.planPct <= 100));
});

// ---- each month's row lists the deals it counts -------------------------------------------------------------------

import { createdDeals } from "./created-deals-model.js";
import { universe } from "./filter-model.js";

for (const { label, doc } of docs) {
  test(`${label}: a row's key picks that month in the Created deals table, which lists exactly the deals the row counts`, () => {
    const u = universe(doc.funnel);
    for (const selection of [{}, { segment: [u.values.segment[0]] }, { source_group: ["Marketing"] }]) {
      const p = creationPace(doc, selection);
      if (p.none) continue;
      for (const r of p.rows) {
        assert.match(r.key, /^\d{6}$/);
        assert.equal(r.key, r.month.replace("-", ""));
        const d = createdDeals(doc, { grain: "month", month: r.key, selection });
        assert.equal(d.month, r.key, `${r.month} is a month the table can pick`);
        assert.equal(d.table.rows.length, r.created, `${r.month} ${JSON.stringify(selection)}`);
      }
    }
  });
}

// ---- picking a row clears the table's own filters, so the table is the row's count --------------------------------

import { pickPaceMonth } from "./creation-pace-model.js";
import { emptyFilters, filterRows, normalizeFilters } from "./deals-model.js";

test("picking a pace month drops the Created deals table's own filters (a kept Status filter would list fewer deals than the row counts), and picking it again clears the month", () => {
  const { doc } = docs[0];
  const r = creationPace(doc, {}).rows.at(-1);
  const before = { tab: "build", basis: "evaluation", grain: "week", week: "20250707", month: null, sort: { key: "amount", dir: "desc" }, filters: { ...emptyFilters(), status: ["open"] } };
  const next = pickPaceMonth(before, r.key);
  assert.deepEqual(next.filters, emptyFilters());
  assert.deepEqual([next.basis, next.grain, next.week, next.month, next.tab], ["created", "month", null, r.key, "build"]);
  assert.deepEqual(next.sort, before.sort, "the sort is the reader's and stays");
  const t = createdDeals(doc, { grain: "month", month: next.month, selection: {}, filters: next.filters });
  assert.equal(filterRows(t.table.rows, normalizeFilters(t.table, next.filters)).length, r.created);
  assert.equal(pickPaceMonth(next, r.key).month, null);
});
