// The Pipeline created card: opportunities created per week, stacked, with a four-week average and four figures. Pure.
import { test } from "node:test";
import assert from "node:assert/strict";
import { docs } from "./drawer-sweep.js";
import { pipelineBuild, createdWeeks, NO_LANE } from "./pipeline-build-model.js";

const sum = (xs) => xs.reduce((a, b) => a + b, 0);
const STACKS = ["sourcegroup", "segment", "source"];
const complete = (doc) => doc.history.weeks.filter((w) => w.days === 7);
const valueOf = (w, measure) => (measure === "count" ? w.admissions : w.admissions_cents);

for (const { label, doc } of docs) {
  const weeks = doc.history.weeks;

  test(`${label}: the latest 13 complete weeks, then the trailing partial week, muted and out of every average`, () => {
    const b = pipelineBuild(doc, {});
    const done = complete(doc).slice(-13);
    assert.deepEqual(b.columns.filter((c) => !c.partial).map((c) => c.start), done.map((w) => w.start));
    const last = weeks.at(-1);
    assert.equal(last.days < 7, true, "the demo documents end on a partial week");
    assert.equal(b.columns.length, 14);
    assert.deepEqual([b.columns.at(-1).start, b.columns.at(-1).partial, b.columns.at(-1).days, b.columns.at(-1).avg], [last.start, true, last.days, null]);
    assert.ok(b.columns.slice(0, -1).every((c) => !c.partial && c.days === 7));
    assert.match(b.columns.at(-1).tip, new RegExp(`Partial week, ${last.days} days`));
  });

  for (const stack of STACKS) {
    for (const measure of ["dollars", "count"]) {
      test(`${label}: ${stack} stack in ${measure}: every column's parts add up to the week`, () => {
        const b = pipelineBuild(doc, { stack, measure });
        for (const c of b.columns) {
          const raw = weeks.find((w) => w.start === c.start);
          assert.equal(sum(c.parts.map((p) => p.value)), valueOf(raw, measure), `${c.start} ${stack}`);
          assert.equal(c.total, valueOf(raw, measure));
          assert.equal(c.count, raw.admissions);
          assert.equal(c.cents, raw.admissions_cents);
          assert.equal(c.unpriced, raw.admissions_without_amount);
        }
        const keys = new Set(b.legend.map((l) => l.label));
        for (const c of b.columns) for (const p of c.parts) assert.ok(keys.has(p.label), p.label);
      });
    }
  }

  test(`${label}: every created deal is in the registry, and none is dropped from a column`, () => {
    const all = createdWeeks(doc);
    assert.equal(sum(all.map((w) => w.items.length)), sum(weeks.map((w) => w.admissions)));
    assert.equal(sum(all.flatMap((w) => w.items).map((i) => (i.lane === null ? 1 : 0))), 0, "unresolved ids");
  });

  test(`${label}: the legend runs largest first, with the neutral values last`, () => {
    for (const stack of STACKS) {
      const b = pipelineBuild(doc, { stack });
      const totals = new Map(b.legend.map((l) => [l.label, sum(b.columns.map((c) => c.parts.find((p) => p.label === l.label)?.value ?? 0))]));
      const real = b.legend.filter((l) => !l.neutral);
      assert.deepEqual([...real].map((l) => totals.get(l.label)), [...real].map((l) => totals.get(l.label)).sort((a, b) => b - a), stack);
      const tail = b.legend.slice(real.length);
      assert.ok(tail.every((l) => l.neutral), stack);
      assert.ok(b.legend.every((l) => /^var\(--[a-z0-9-]+\)$/.test(l.color)), "tokens only");
      assert.equal(new Set(b.legend.map((l) => l.color)).size, b.legend.length, "one color each");
    }
  });

  test(`${label}: a source of Unknown reads as No source recorded, in the neutral, last`, () => {
    const b = pipelineBuild(doc, { stack: "source" });
    assert.ok(!b.legend.some((l) => l.label === "Unknown"));
    assert.equal(b.legend.at(-1).label, "No source recorded");
    assert.ok(b.legend.filter((l) => !l.neutral).length <= 5);
    assert.deepEqual(pipelineBuild(doc, { stack: "sourcegroup" }).legend.at(-1).label, "No source recorded");
  });

  test(`${label}: the four-week average is the mean of the week and the three complete weeks before it`, () => {
    for (const measure of ["dollars", "count"]) {
      const b = pipelineBuild(doc, { measure });
      const done = complete(doc);
      for (const c of b.columns.filter((x) => !x.partial)) {
        const at = done.findIndex((w) => w.start === c.start);
        const four = done.slice(at - 3, at + 1);
        if (at < 3 || four.some((w) => w.days < 7)) assert.equal(c.avg, null);
        else assert.equal(c.avg.value, sum(four.map((w) => valueOf(w, measure))) / 4, c.start);
      }
    }
  });

  test(`${label}: the four figures recompute from the weeks`, () => {
    const done = complete(doc);
    const [last, prior] = [done.slice(-4), done.slice(-8, -4)];
    const cents = (ws) => sum(ws.map((w) => w.admissions_cents));
    const count = (ws) => sum(ws.map((w) => w.admissions));
    const b = pipelineBuild(doc, {});
    const [t1, t2, t3, t4] = b.tiles;
    assert.deepEqual(b.tiles.map((t) => t.label), ["Last 4 complete weeks", "Against prior 4 weeks", "Largest mover", "Concentration"]);
    assert.equal(t1.cents, cents(last));
    assert.equal(t1.note, `${count(last)} deals`);
    assert.equal(t2.cents, cents(last) - cents(prior));
    assert.equal(t2.tone, t2.cents < 0 ? "behind" : t2.cents > 0 ? "ahead" : "neutral");
    assert.equal(t2.note, `${count(last) - count(prior) < 0 ? "−" : "+"}${Math.abs(count(last) - count(prior))} deals`);
    const pct = Math.round(((cents(last) - cents(prior)) / cents(prior)) * 100);
    assert.equal(t2.delta, `${pct < 0 ? "−" : "+"}${Math.abs(pct)}%`);
    // the largest mover, by hand, over the stack the chart uses
    const reg = createdWeeks(doc);
    const by = (ws, key) => {
      const m = new Map();
      for (const w of reg.filter((r) => ws.some((x) => x.start === r.start))) for (const i of w.items) m.set(i.group, (m.get(i.group) ?? 0) + (i.cents ?? 0));
      return m;
    };
    const [a, p] = [by(last), by(prior)];
    const moves = [...new Set([...a.keys(), ...p.keys()])].map((k) => [k, (a.get(k) ?? 0) - (p.get(k) ?? 0)]).sort((x, y) => Math.abs(y[1]) - Math.abs(x[1]));
    assert.equal(t3.name, moves[0][0]);
    assert.equal(t3.delta, moves[0][0]);
    assert.equal(t3.tone, moves[0][1] < 0 ? "behind" : moves[0][1] > 0 ? "ahead" : "neutral");
    assert.equal(t3.cents, moves[0][1]);
    assert.equal(t3.next.length, 2);
    assert.deepEqual(t3.next.map((n) => n.name), moves.slice(1, 3).map((m) => m[0]));
    const deals = reg.filter((r) => last.some((x) => x.start === r.start)).flatMap((r) => r.items);
    const biggest = Math.max(...deals.map((d) => d.cents ?? 0));
    assert.equal(t4.cents, biggest);
    assert.equal(t4.total, cents(last));
    assert.equal(t4.value, `${Math.round((biggest / cents(last)) * 100)}%`);
    assert.match(t4.note, /^Largest deal \$[\d.,]+[KM]? of \$[\d.,]+[KM]?$/);
  });

  test(`${label}: in Deals the first two figures lead with counts and the mover is a count`, () => {
    const done = complete(doc);
    const [last, prior] = [done.slice(-4), done.slice(-8, -4)];
    const [t1, t2, t3, t4] = pipelineBuild(doc, { measure: "count" }).tiles;
    assert.equal(t1.value, `${sum(last.map((w) => w.admissions))} deals`);
    assert.match(t1.note, /^\$/);
    const d = sum(last.map((w) => w.admissions)) - sum(prior.map((w) => w.admissions));
    assert.equal(t2.value, `${d < 0 ? "−" : "+"}${Math.abs(d)} deals`);
    assert.equal(t2.tone, d < 0 ? "behind" : d > 0 ? "ahead" : "neutral");
    assert.match(t3.value, /^[+−]\d+ deals$/);
    assert.match(t4.value, /%$/);
  });
}

test("a deal whose lane is not in the registry is kept, under No lane recorded, in every stack", () => {
  const doc = structuredClone(docs[0].doc);
  const ids = doc.history.weeks.at(-2).deals.admissions.slice(0, 3).map((a) => a.id);
  for (const row of doc.deal_registry.deals) if (ids.includes(row[0])) row[1] = null;
  const gone = doc.deal_registry.deals.filter((r) => !ids.includes(r[0]));
  const dropped = { ...doc, deal_registry: { ...doc.deal_registry, deals: gone } };
  for (const d of [doc, dropped]) {
    for (const stack of STACKS) {
      const b = pipelineBuild(d, { stack, measure: "count" });
      const c = b.columns.find((x) => x.start === doc.history.weeks.at(-2).start);
      assert.equal(c.parts.find((p) => p.label === NO_LANE)?.value, 3, stack);
      assert.equal(sum(c.parts.map((p) => p.value)), c.count);
      assert.equal(b.legend.at(-1).label, NO_LANE);
    }
  }
});

test("fewer than four complete weeks: no average, and the comparison says so", () => {
  const doc = structuredClone(docs[0].doc);
  doc.history.weeks = doc.history.weeks.slice(0, 4);
  const b = pipelineBuild(doc, {});
  assert.ok(b.columns.every((c) => c.avg === null));
  assert.equal(b.tiles[1].value, "–");
  assert.equal(b.tiles[2].value, "–");
});

test("the card's words", () => {
  const b = pipelineBuild(docs[0].doc, {});
  assert.equal(b.title, "Pipeline created");
  assert.equal(b.sub, "Amount at creation, by week created");
  assert.equal(b.noPlan, "No weekly or dollar creation plan exists.");
  assert.equal(b.average, "Four-week average");
  assert.equal(b.method[0], `${docs[0].doc.history.series.admissions}.`);
  assert.equal(b.method[1], "Amounts are those on record at creation. Partial weeks are shown muted and left out of averages.");
});

test("a selected week is marked, an unknown one is no selection", () => {
  const b = pipelineBuild(docs[0].doc, {});
  const pick = b.columns[3];
  const sel = pipelineBuild(docs[0].doc, { week: pick.start.replaceAll("-", "") });
  assert.deepEqual(sel.columns.filter((c) => c.selected).map((c) => c.start), [pick.start]);
  assert.equal(sel.selected.start, pick.start);
  assert.equal(pipelineBuild(docs[0].doc, { week: "20000101" }).selected, null);
});

test("the tallest column leaves room for its total, and a column's parts stack within it", () => {
  const b = pipelineBuild(docs[0].doc, {});
  const tops = b.columns.map((c) => c.top);
  assert.ok(Math.max(...tops) <= 86.01 && Math.max(...tops) > 80);
  for (const c of b.columns) {
    const p = c.parts.filter((x) => x.height > 0);
    assert.ok(Math.abs(p.reduce((a, x) => a + x.height, 0) - c.top) < 0.1);
    p.forEach((x, i) => assert.ok(Math.abs(x.bottom - sum(p.slice(0, i).map((y) => y.height))) < 0.1));
  }
});

// short histories and near-zero changes (no shipped document has them)
const head = (n) => ({ ...docs[0].doc, history: { ...docs[0].doc.history, weeks: docs[0].doc.history.weeks.slice(0, n) } });

test("a short history keeps its leading partial week, muted, in the chart", () => {
  const doc = head(4);
  const first = doc.history.weeks[0];
  assert.equal(first.days < 7, true, "the demo history opens on a partial week");
  const b = pipelineBuild(doc, {});
  assert.deepEqual([b.columns[0].start, b.columns[0].partial, b.columns[0].avg], [first.start, true, null]);
  assert.equal(b.columns.length, 4);
});

test("fewer than four complete weeks: the first figure names how many it has", () => {
  const b = pipelineBuild(head(4), {});
  assert.equal(b.tiles.find((t) => t.id === "last4").label, "Last 3 complete weeks");
  assert.equal(pipelineBuild(head(2), {}).tiles.find((t) => t.id === "last4").label, "Last complete week");
});

test("a change that rounds to zero percent carries no sign", () => {
  const doc = structuredClone(head(10));
  const done = doc.history.weeks.filter((w) => w.days === 7).slice(-8);
  const b0 = pipelineBuild(doc, { measure: "count" });
  // one deal fewer in the last four than the prior four, on a large base
  const item = { ...done[0].deals.admissions[0] };
  const pad = (w, n) => { w.deals.admissions = Array.from({ length: n }, () => item); w.admissions = n; };
  done.forEach((w, i) => pad(w, i === 7 ? 249 : 250));
  const against = pipelineBuild(doc, { measure: "count" }).tiles.find((t) => t.id === "against");
  assert.equal(against.delta, "0%");
  assert.match(against.value, /1 deals?$/);
  assert.ok(b0);
});
