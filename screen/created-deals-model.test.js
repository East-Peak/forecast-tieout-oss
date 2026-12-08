// The Created deals card: every deal created in the chosen week (or the whole shown range), whatever became of it. Pure.
import { test } from "node:test";
import assert from "node:assert/strict";
import { docs } from "./drawer-sweep.js";
import { pipelineBuild, createdWeeks } from "./pipeline-build-model.js";
import { createdDeals } from "./created-deals-model.js";
import { arrangeTable } from "./model.js";
import { emptyFilters } from "./deals-model.js";

const sum = (xs) => xs.reduce((a, b) => a + b, 0);
const rowsOf = (c) => arrangeTable(c.table, { filters: emptyFilters() }).rows;

for (const { label, doc } of docs) {
  const build = pipelineBuild(doc, {});

  test(`${label}: a selected week's rows are that column, in deals and in dollars`, () => {
    for (const col of build.columns) {
      const c = createdDeals(doc, { week: col.week });
      assert.equal(c.table.rows.length, col.count, col.start);
      assert.equal(sum(c.table.rows.map((r) => r.cents ?? 0)), col.cents, col.start);
      assert.equal(c.heading, `Week of ${col.label}${col.partial ? ` (${col.days} days)` : ""} · every outcome`);
    }
  });

  test(`${label}: with no week, the rows are the whole shown range`, () => {
    const c = createdDeals(doc, {});
    assert.equal(c.table.rows.length, sum(build.columns.map((x) => x.count)));
    assert.equal(sum(c.table.rows.map((r) => r.cents ?? 0)), sum(build.columns.map((x) => x.cents)));
    assert.equal(c.heading, "Last 13 weeks and a partial week · every outcome");
  });

  test(`${label}: every outcome is listed, each as the registry has it`, () => {
    const c = createdDeals(doc, {});
    const seen = new Set(c.table.rows.map((r) => r.tags.status));
    for (const s of ["Open", "Closed won", "Closed lost"]) assert.ok(seen.has(s), s);
    for (const r of c.table.rows) {
      if (r.tags.status === "Open") assert.match(r.cells.status.text, /^Open · (Discovery|Evaluation|Proposal|Negotiation)$/);
      else assert.ok(["Closed won", "Closed lost", "Deleted"].includes(r.cells.status.text));
      assert.equal(r.cells.status.tone, { "Closed won": "ahead", "Closed lost": "behind" }[r.tags.status] ?? "");
    }
  });

  test(`${label}: amount at creation is the week's, amount today the registry's; the table opens a deal by its id and sorts by creation amount`, () => {
    const c = createdDeals(doc, {});
    assert.deepEqual(c.table.columns.map((x) => x.key), ["id", "created", "segment", "source", "amount", "today", "status"]);
    assert.deepEqual(c.table.columns.map((x) => x.label), ["Opportunity", "Created", "Segment", "Source", "Amount at creation", "Amount today", "Status today"]);
    assert.equal(c.table.columns[0].deal, true);
    assert.deepEqual(c.table.columns.filter((x) => x.align).map((x) => x.key), ["amount", "today"]);
    assert.deepEqual(c.table.defaultSort, { key: "amount", dir: "desc" });
    const created = new Map(createdWeeks(doc).flatMap((w) => w.items).map((i) => [i.id, i.cents]));
    const today = new Map(doc.deal_registry.deals.map((r) => [r[0], r[doc.deal_registry.columns.indexOf("amount_cents")]]));
    for (const r of c.table.rows) {
      assert.equal(r.cents, created.get(r.id));
      assert.equal(r.sort.today, today.get(r.id));
    }
    const sorted = rowsOf(c).map((r) => r.cents ?? -1);
    assert.deepEqual(sorted, [...sorted].sort((a, b) => b - a));
  });

  test(`${label}: the table filters are Status and Amount (segment and source are the page filter), and No source recorded is named as such`, () => {
    const c = createdDeals(doc, {});
    assert.deepEqual(c.table.fields.map((f) => f.label), ["Status", "Amount"]);
    assert.ok(c.table.rows.some((r) => r.cells.source.text === "No source recorded"));
    assert.ok(!c.table.rows.some((r) => r.cells.source.text === "Unknown"));
    assert.deepEqual(c.table.fields.find((f) => f.id === "status").values.map((v) => v.label).slice(0, 3), ["Open", "Closed won", "Closed lost"]);
  });

  test(`${label}: the figures follow the filtered rows`, () => {
    const all = createdDeals(doc, {});
    const [created, largest, top3, status] = all.figures;
    assert.deepEqual(all.figures.map((f) => f.label), ["Created", "Largest deal", "Top three", "Status today"]);
    const cents = all.table.rows.map((r) => r.cents ?? 0).sort((a, b) => b - a);
    assert.equal(created.value, `${all.table.rows.length} deals`);
    assert.equal(largest.cents, cents[0]);
    assert.equal(top3.cents, sum(cents.slice(0, 3)));
    assert.match(largest.note, /^\d+% of dollars created$/);
    const count = (s) => all.table.rows.filter((r) => r.tags.status === s).length;
    assert.equal(status.value, `${count("Open")} open`);
    assert.equal(status.note.startsWith(`${count("Closed won")} won · ${count("Closed lost")} lost`), true);

    const filtered = createdDeals(doc, { filters: { ...emptyFilters(), status: ["closedwon"] } });
    assert.equal(filtered.figures[0].value, `${count("Closed won")} deals`);
    assert.equal(filtered.figures[3].value, "0 open");
    assert.equal(filtered.figures[3].note, `${count("Closed won")} won · 0 lost`);
  });
}

test("a deal whose lane is gone is kept under No lane recorded, and a deal with no amount today shows none", () => {
  const doc = structuredClone(docs[0].doc);
  const week = doc.history.weeks.at(-2);
  const id = week.deals.admissions[0].id;
  const row = doc.deal_registry.deals.find((r) => r[0] === id);
  row[1] = null;
  row[doc.deal_registry.columns.indexOf("amount_cents")] = null;
  const c = createdDeals(doc, { week: week.start.replaceAll("-", "") });
  assert.equal(c.table.rows.length, week.admissions);
  const r = c.table.rows.find((x) => x.id === id);
  assert.deepEqual([r.cells.segment.text, r.cells.source.text], ["No lane recorded", "No lane recorded"]);
  assert.equal(r.cells.today.kind, "na");
});

test("an unknown week is the whole range", () => {
  const doc = docs[0].doc;
  assert.equal(createdDeals(doc, { week: "20000101" }).table.rows.length, createdDeals(doc, {}).table.rows.length);
});

for (const { label, doc } of docs) {
  test(`${label}: in Month grain a selected month's rows are that column, and with none the rows are the shown months`, () => {
    const build = pipelineBuild(doc, { grain: "month" });
    for (const col of build.columns) {
      const c = createdDeals(doc, { grain: "month", month: col.key });
      assert.equal(c.table.rows.length, col.count, col.start);
      assert.equal(sum(c.table.rows.map((r) => r.cents ?? 0)), col.cents, col.start);
      assert.equal(c.heading, `${col.tip.split(" · ")[0]}${col.partial ? ` (${col.days} days)` : ""} · every outcome`);
      assert.equal(c.month, col.key);
    }
    const all = createdDeals(doc, { grain: "month" });
    assert.equal(all.table.rows.length, sum(build.columns.map((x) => x.count)));
    assert.equal(all.heading, `Last ${build.columns.length} months · every outcome`);
    assert.equal(createdDeals(doc, { grain: "month", week: build.columns[0].week }).month, null);
  });
}

for (const { label, doc } of docs) {
  test(`${label}: on the Evaluation basis the rows are the deals that reached Evaluation, at their amount then, beside the amount today`, () => {
    for (const grain of ["week", "month"]) {
      const build = pipelineBuild(doc, { basis: "evaluation", grain });
      for (const col of build.columns) {
        const c = createdDeals(doc, { basis: "evaluation", grain, [grain]: col.key });
        assert.equal(c.table.rows.length, col.count, col.start);
        assert.equal(sum(c.table.rows.map((r) => r.cents ?? 0)), col.cents, col.start);
      }
    }
    const c = createdDeals(doc, { basis: "evaluation" });
    assert.equal(c.title, "Deals reaching Evaluation");
    assert.deepEqual(c.table.columns.map((x) => x.label), ["Opportunity", "Created", "Segment", "Source", "Amount at Evaluation", "Amount today", "Status today"]);
    assert.equal(c.figures[0].label, "Reached Evaluation");
    assert.match(c.figures[0].note, /at Evaluation$/);
    assert.equal(createdDeals(doc, {}).title, "Created deals");
    assert.equal(createdDeals(doc, {}).figures[0].label, "Created");
  });
}

// ---- the figures open what they count -----------------------------------------------------------------------------

for (const { label, doc } of docs) {
  const cases = () => {
    const week = pipelineBuild(doc, {}).columns[3].week;
    return [{}, { week }, { filters: { ...emptyFilters(), status: ["closedwon"] } }, { basis: "evaluation" }];
  };

  test(`${label}: Largest deal opens the deal that is the largest of the rows the filters leave`, () => {
    for (const over of cases()) {
      const c = createdDeals(doc, over);
      const left = arrangeTable(c.table, { filters: over.filters ?? emptyFilters() }).rows;
      const tile = c.figures.find((f) => f.label === "Largest deal");
      if (!left.length || tile.cents === 0) { assert.equal(tile.act, undefined); continue; }
      assert.deepEqual(tile.act.action, "deal");
      const row = left.find((r) => r.id === tile.act.id);
      assert.ok(row, "the deal is one of the listed rows");
      assert.equal(row.cents, tile.cents);
      assert.equal(Math.max(...left.map((r) => r.cents ?? 0)), tile.cents);
    }
  });

  test(`${label}: Top three is the sum of the first three rows when the table is sorted by amount, high to low`, () => {
    for (const over of cases()) {
      const c = createdDeals(doc, over);
      const sorted = arrangeTable(c.table, { sortKey: "amount", dir: "desc", filters: over.filters ?? emptyFilters() }).rows;
      const tile = c.figures.find((f) => f.label === "Top three");
      assert.equal(sum(sorted.slice(0, 3).map((r) => r.cents ?? 0)), tile.cents);
      assert.equal(tile.act?.action, tile.cents > 0 ? "topdeals" : undefined);
    }
  });

  test(`${label}: Status today, narrowed to Open, lists exactly the open count it shows`, () => {
    for (const over of cases()) {
      const c = createdDeals(doc, over);
      const tile = c.figures.find((f) => f.label === "Status today");
      const open = arrangeTable(c.table, { filters: { ...(over.filters ?? emptyFilters()), status: ["open"] } });
      if (tile.act) assert.equal(open.matching, tile.opens, "where it opens the Open filter, the table lists the open count");
      assert.equal(tile.value, `${tile.opens} open`);
      assert.equal(tile.act?.action, tile.opens > 0 ? "opendeals" : undefined);
    }
  });
}
