// The deal drawer's recorded history: what each recorded image changed, the events, the step chart of the amount.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { historyView } from "./deal-history-model.js";
import { registryDeal } from "./registry-model.js";
import { fmtDollars, fmtDate } from "./model.js";

const at = (f) => new URL(`./data/${f}`, import.meta.url);
const docs = JSON.parse(readFileSync(at("companies.json"))).map((c) => ({ label: c.label, doc: JSON.parse(readFileSync(at(c.file))) }));
const all = function* () {
  for (const { label, doc } of docs) for (const row of doc.deal_registry.deals) yield { label, deal: registryDeal(doc, row[0]) };
};

test("every deal of every company: one row per image, in time order, ending on the deal's own stage and amount", () => {
  let n = 0;
  for (const { label, deal } of all()) {
    const h = historyView(deal);
    assert.equal(h.rows.length, deal.images.length, `${label} ${deal.id}`);
    for (let i = 1; i < h.rows.length; i++) assert.ok(h.rows[i].at >= h.rows[i - 1].at, `${label} ${deal.id} order`);
    assert.equal(h.rows.at(-1).stage, deal.stage, `${label} ${deal.id} stage`);
    assert.equal(h.rows.at(-1).amountCents, deal.amount_cents, `${label} ${deal.id} amount`);
    n += 1;
  }
  assert.ok(n > 10000);
});

test("the count line counts the recorded changes, singular for one", () => {
  const { doc } = docs[0];
  const many = registryDeal(doc, doc.deal_registry.deals.find((r) => r[11].length === 6)[0]);
  assert.equal(historyView(many).countText, "5 changes since created");
  const one = registryDeal(doc, doc.deal_registry.deals.find((r) => r[11].length === 1)[0]);
  assert.equal(historyView(one).countText, "No changes since created");
});

test("the first row is Created; later rows say what changed as from and to", () => {
  const deal = {
    id: "X", stage: "Closed Won", amount_cents: 230000,
    images: [
      ["2023-07-28T10:00:00", "r1", "Discovery", 242800, "2023-12-23"],
      ["2023-12-14T10:00:00", "r2", "Negotiation", 242800, "2023-12-29"],
      ["2024-01-18T10:00:00", "r3", "Closed Won", 230000, "2024-01-18"],
      ["2024-03-25T10:00:00", "r4", "Closed Won", 216200, "2024-01-18"],
    ],
    events: [["close_won", "2024-01-18", "2024-01-18T10:00:00", -1, []]],
  };
  const h = historyView(deal);
  assert.deepEqual(h.rows[0].changes, []);
  assert.equal(h.rows[0].created, true);
  assert.equal(h.rows[0].date, "Jul 28, 2023");
  assert.deepEqual(h.rows[1].changes, [
    { field: "Stage", from: "Discovery", to: "Negotiation" },
    { field: "Close date", from: "Dec 23, 2023", to: "Dec 29, 2023" },
  ]);
  assert.deepEqual(h.rows[2].changes.map((c) => c.field), ["Stage", "Amount", "Close date"]);
  assert.deepEqual(h.rows[2].changes[1], { field: "Amount", from: fmtDollars(242800), to: fmtDollars(230000) });
  assert.deepEqual(h.rows[3].changes, [{ field: "Amount", from: fmtDollars(230000), to: fmtDollars(216200) }]);
  assert.equal(h.rows[3].created, false);
});

test("an image that repeats the one before it is an other change, not an empty row", () => {
  const same = ["2023-07-29T10:00:00", "r2", "Discovery", 100, "2023-12-23"];
  const h = historyView({ id: "X", stage: "Discovery", amount_cents: 100, images: [["2023-07-28T10:00:00", "r1", "Discovery", 100, "2023-12-23"], same], events: [] });
  assert.deepEqual(h.rows[1].changes, [{ field: "Other", from: null, to: null }]);
});

test("the events strip names each event, its business date and when it was recorded", () => {
  const deal = {
    id: "X", stage: "Closed Won", amount_cents: 1,
    images: [["2023-07-28T10:00:00", "r1", "Discovery", 1, "2023-12-23"], ["2024-01-20T10:00:00", "r2", "Closed Won", 1, "2024-01-18"]],
    events: [["close_won", "2024-01-18", "2024-01-20T10:00:00", -1, []], ["reopen", "2024-02-01", "2024-02-02T09:00:00", 1, []]],
  };
  const h = historyView(deal);
  assert.deepEqual(h.events.map((e) => e.text), [`Closed won ${fmtDate("2024-01-18", true)} · recorded ${fmtDate("2024-01-20", true)}`, `Reopened ${fmtDate("2024-02-01", true)} · recorded ${fmtDate("2024-02-02", true)}`]);
});

test("every event kind in the registry has a label", () => {
  for (const { label, doc } of docs) {
    for (const row of doc.deal_registry.deals) for (const e of row[12]) assert.ok(!/_/.test(historyView(registryDeal(doc, row[0])).events.find((x) => x.kind === e[0]).label), `${label} ${e[0]}`);
  }
});

test("changes recorded after the closing are counted, and only for a deal that ends closed", () => {
  const closed = {
    id: "X", stage: "Closed Won", amount_cents: 2,
    images: [["2024-01-01T10:00:00", "r1", "Discovery", 1, "2024-02-01"], ["2024-01-18T10:00:00", "r2", "Closed Won", 1, "2024-01-18"], ["2024-03-25T10:00:00", "r3", "Closed Won", 2, "2024-01-18"]],
    events: [["close_won", "2024-01-18", "2024-01-18T10:00:00", -1, []]],
  };
  const h = historyView(closed);
  assert.equal(h.afterClose.text, "1 change recorded after close");
  assert.deepEqual(h.rows.map((r) => r.afterClose), [false, false, true]);
  const reopened = { ...closed, stage: "Evaluation", events: [...closed.events, ["reopen", "2024-02-01", "2024-02-01T10:00:00", 1, []]] };
  assert.equal(historyView(reopened).afterClose, null);
  assert.equal(historyView({ ...closed, events: [], images: closed.images }).afterClose, null);
});

test("a deal with one image has the count and the Created row, and no chart", () => {
  const { doc } = docs[0];
  const one = registryDeal(doc, doc.deal_registry.deals.find((r) => r[11].length === 1)[0]);
  const h = historyView(one);
  assert.equal(h.rows.length, 1);
  assert.equal(h.chart, null);
});

test("the chart steps the recorded amount over recorded time, marking stage changes apart from other changes", () => {
  const deal = {
    id: "X", stage: "Closed Won", amount_cents: 200,
    images: [
      ["2024-01-01T00:00:00", "r1", "Discovery", 100, "2024-03-01"],
      ["2024-01-11T00:00:00", "r2", "Evaluation", 100, "2024-03-01"],
      ["2024-01-21T00:00:00", "r3", "Evaluation", 200, "2024-03-01"],
      ["2024-01-31T00:00:00", "r4", "Closed Won", 200, "2024-01-31"],
    ],
    events: [],
  };
  const c = historyView(deal).chart;
  assert.deepEqual(c.marks.map((m) => m.kind), ["stage", "stage", "other", "stage"]);
  assert.deepEqual(c.marks.map((m) => Math.round(m.x * 3) / 3), [0, 1 / 3, 2 / 3, 1]);
  assert.equal(c.marks[0].x, 0);
  assert.equal(c.marks.at(-1).x, 1);
  assert.deepEqual([c.marks[0].y, c.marks[3].y], [0, 1]);
  // the path holds the amount until the next recorded change, then steps
  assert.deepEqual(c.path.map((p) => [Math.round(p.x * 3) / 3, p.y]), [[0, 0], [1 / 3, 0], [2 / 3, 0], [2 / 3, 1], [1, 1]]);
  assert.equal(c.start, "Jan 1, 2024");
  assert.equal(c.end, "Jan 31, 2024");
  assert.deepEqual(c.key.map((k) => k.text), ["amount as recorded", "stage change", "other change"]);
  assert.ok(c.marks.every((m) => m.title.includes(":")));
});

test("a deal whose amount never changes gets a level line, not a division by zero", () => {
  const c = historyView({
    id: "X", stage: "B", amount_cents: 5,
    images: [["2024-01-01T00:00:00", "r1", "A", 5, "2024-03-01"], ["2024-01-05T00:00:00", "r2", "B", 5, "2024-03-01"]],
    events: [],
  }).chart;
  assert.ok(c.path.every((p) => Number.isFinite(p.x) && Number.isFinite(p.y)));
  assert.ok(c.marks.every((m) => Number.isFinite(m.y)));
});

test("images recorded in the same moment still place at finite positions", () => {
  const c = historyView({
    id: "X", stage: "B", amount_cents: 6,
    images: [["2024-01-01T00:00:00", "r1", "A", 5, "2024-03-01"], ["2024-01-01T00:00:00", "r2", "B", 6, "2024-03-01"]],
    events: [],
  }).chart;
  assert.ok(c.marks.every((m) => Number.isFinite(m.x) && Number.isFinite(m.y)));
});

test("an event names its recorded date only when it differs from the business date", () => {
  const { doc } = docs[0];
  const texts = doc.deal_registry.deals.flatMap((r) => historyView(registryDeal(doc, r[0])).events.map((e, i) => [e.text, r[12][i]]));
  assert.ok(texts.some(([t]) => t.includes("· recorded")) && texts.some(([t]) => !t.includes("· recorded")));
  for (const [t, [, business, recorded]] of texts) assert.equal(t.includes("· recorded"), business !== recorded.slice(0, 10), t);
});
