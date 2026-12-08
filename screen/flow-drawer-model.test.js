// The drawer behind a figure of the Opportunity flow: the deals the figure counts. Pure.
import { test } from "node:test";
import assert from "node:assert/strict";
import { docs } from "./drawer-sweep.js";
import { opportunityFlow, flowDrawer } from "./flow-model.js";
import { dimensionValues, normalizeFilters } from "./filter-model.js";
import { cellDrawer } from "./model.js";
import { slug } from "./deals-model.js";

const sum = (xs) => xs.reduce((a, b) => a + b, 0);
const CASES = (doc) => {
  const segment = dimensionValues(doc.funnel, "segment")[0];
  return ["created", "closed"].flatMap((basis) => [["full", {}], ["q2", {}], ["full", { segment: [segment] }], ["202506", { source_group: ["Marketing"] }]].map(([period, filters]) => ({ basis, period, filters })));
};
/** Everything a reader can click on the card, each with the figures drawn on it. */
const drillable = (f) => [...f.nodes.filter((n) => n.drill), ...f.tiles.map((t) => ({ ...t, id: `tile:${t.id}`, drill: true }))];

for (const { label, doc } of docs) {
  test(`${label}: every clickable figure's drawer lists exactly the deals the figure counts, once each, largest first`, () => {
    for (const c of CASES(doc)) {
      const f = opportunityFlow(doc, c);
      const items = drillable(f);
      assert.ok(items.length >= 6 || f.empty, `${c.basis} ${c.period}: ${items.length} items`);
      assert.equal(new Set(items.map((i) => i.id)).size, items.length, "ids are unique");
      for (const item of items) {
        const where = `${c.basis} ${c.period} ${JSON.stringify(c.filters)} ${item.id}`;
        const d = flowDrawer(doc, { id: item.id, ...c });
        assert.ok(d, where);
        assert.equal(d.count, item.count, `count ${where}`);
        assert.equal(d.cents, item.cents, `cents ${where}`);
        assert.equal(d.dealIds.length, d.count, where);
        assert.equal(new Set(d.dealIds).size, d.count, `unique deals ${where}`);
        assert.equal(d.rows.length, d.count);
        assert.equal(sum(d.rows.map((r) => r.cents)), d.cents);
        assert.deepEqual(d.rows.map((r) => r.id), d.dealIds);
        assert.ok(d.rows.every((r, i) => !i || d.rows[i - 1].cents >= r.cents), `largest first ${where}`);
      }
    }
  });

  test(`${label}: the dollars picture's segments are the same drawers`, () => {
    for (const c of CASES(doc)) {
      for (const n of opportunityFlow(doc, { ...c, measure: "dollars" }).nodes.filter((x) => x.drill)) {
        assert.equal(flowDrawer(doc, { id: n.id, ...c }).cents, n.cents, n.id);
      }
    }
  });

  test(`${label}: the address word finds the drawer again, and an unknown word or a period not begun finds none`, () => {
    const c = { basis: "created", period: "full", filters: {} };
    for (const item of drillable(opportunityFlow(doc, c))) assert.equal(flowDrawer(doc, { id: slug(item.id), ...c }).id, item.id);
    assert.equal(flowDrawer(doc, { id: "nothing", ...c }), null);
    assert.equal(flowDrawer(doc, { id: "tile:created", ...c, period: "q4" }), null);
    assert.equal(flowDrawer(doc, { id: "tile:open", ...c, basis: "closed" }), null, "the closed basis has no open deals to list");
  });

  test(`${label}: the Win rate tile lists the closed deals, won and lost both`, () => {
    const c = { basis: "closed", period: "full", filters: {} };
    const f = opportunityFlow(doc, c);
    const d = flowDrawer(doc, { id: "tile:winrate", ...c });
    assert.equal(d.count, f.created.count);
    assert.deepEqual([...new Set(d.rows.map((r) => r.status))].sort(), ["Lost", "Won"]);
  });
}

test("titles, sub lines and columns say the population in words", () => {
  const { doc } = docs[0];
  const t = (id, c = {}) => flowDrawer(doc, { id, basis: "created", period: "q2", filters: {}, ...c });
  assert.equal(t("stage:Proposal:lost").title, "Lost in Proposal");
  assert.equal(t("stage:Evaluation:open").title, "Open in Evaluation");
  assert.equal(t("stage:Discovery:moved").title, "Moved on from Discovery");
  assert.equal(t("source:BDR Outbound").title, "BDR Outbound");
  assert.equal(t("won").title, "Closed won");
  assert.equal(t("tile:open").title, "Still open");
  assert.equal(t("won").sub, "Opportunities created May 1 to Jul 31, 2025");
  assert.equal(t("won", { basis: "closed", filters: { segment: ["SMB"] } }).sub, "Deals closed May 1 to Jul 31, 2025 · SMB");
  assert.deepEqual(t("won").columns.map((c) => c.label), ["Opportunity", "Source", "Status", "Created", "Amount"]);
  assert.equal(t("won", { basis: "closed" }).columns[3].label, "Closed");
  assert.equal(t("source:Marketing").title, "Marketing");
});

test("Hasty Hare's whole-year figures: 804 created, 153 won; closed 802, 212, 590", () => {
  const { doc } = docs[0];
  const n = (id, basis) => flowDrawer(doc, { id, basis, period: "full", filters: {} }).count;
  assert.deepEqual([n("tile:created", "created"), n("won", "created"), n("tile:closed", "closed"), n("won", "closed"), n("tile:lost", "closed")], [804, 153, 802, 212, 590]);
});

test("a Pipeline link stays only where the Pipeline page lists the same deals: closed won in the closed basis, an open stage, the whole year", () => {
  const { doc } = docs[2];
  const d = (id, c = {}) => flowDrawer(doc, { id, basis: "created", period: "full", filters: {}, ...c }).href;
  assert.match(d("won", { basis: "closed" }), /^deals-/);
  assert.match(d("stage:Discovery:open"), /^deals-stage-discovery/);
  assert.equal(d("won"), null, "the cohort's wins are not the year's");
  assert.equal(d("stage:Discovery:lost"), null);
  assert.equal(d("stage:Discovery:open", { period: "q2" }), null);
  assert.equal(d("won", { basis: "closed", period: "q2" }), null);
  assert.equal(d("tile:open"), null);
});

// ---- the Pipeline link opens exactly the drawer's deals ----------------------------------------------------------

const ids = (rows) => [...rows.map((r) => r.id)].sort();
const SELECTIONS = (doc) => [{}, ...["segment", "source_group"].flatMap((dim) => dimensionValues(doc.funnel, dim).map((v) => ({ [dim]: [v] })))];

for (const { label, doc } of docs) {
  test(`${label}: wherever an open stage's drawer has a Pipeline link, the Pipeline Open table lists the same deals`, () => {
    for (const filters of SELECTIONS(doc)) {
      const table = cellDrawer(doc, "Total", "forecast", { filters: normalizeFilters(doc.funnel, filters) }).table;
      for (const stage of ["Discovery", "Evaluation", "Proposal", "Negotiation"]) {
        const d = flowDrawer(doc, { id: `stage:${stage}:open`, basis: "created", period: "full", filters });
        if (!d || !d.href) continue;
        assert.deepEqual(ids(table.rows.filter((r) => r.tags.stage === stage)), [...d.dealIds].sort(), `${stage} ${JSON.stringify(filters)}`);
      }
    }
  });

  test(`${label}: wherever closed won has a Pipeline link, the Pipeline Closed table lists the same deals`, () => {
    for (const filters of SELECTIONS(doc)) {
      const table = cellDrawer(doc, "Total", "closed", { filters: normalizeFilters(doc.funnel, filters) }).table;
      for (const id of ["won", "tile:won"]) {
        const d = flowDrawer(doc, { id, basis: "closed", period: "full", filters });
        if (!d?.href) continue;
        assert.deepEqual(ids(table.rows), [...d.dealIds].sort(), `${id} ${JSON.stringify(filters)}`);
      }
    }
  });
}

test("Six Chairs' Open in Negotiation drawer has no Pipeline link: the Pipeline lists a deal created before the year", () => {
  const { doc } = docs[1];
  const d = flowDrawer(doc, { id: "stage:Negotiation:open", basis: "created", period: "full", filters: {} });
  assert.equal(d.count, 15);
  assert.equal(d.href, null);
});

test("closed won loses its Pipeline link when a win falls after the last completed month", () => {
  const { doc } = docs[0];
  const link = (d) => flowDrawer(d, { id: "won", basis: "closed", period: "full", filters: {} }).href;
  assert.ok(link(doc));
  const mid = JSON.parse(JSON.stringify(doc));
  mid.funnel.window.as_of = "2025-06-14";
  mid.history.window.as_of = "2025-06-14";
  for (const rows of Object.values(mid.monthly)) for (const m of rows) if (m.month > "2025-05") m.closed = false;
  const d = flowDrawer(mid, { id: "won", basis: "closed", period: "full", filters: {} });
  assert.ok(d.count > 0 && d.rows.some((r) => r.date.startsWith("Jun")));
  assert.equal(d.href, null);
});
