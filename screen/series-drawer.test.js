// The drawer behind every volume and money cell: figures, the chart, then the records where the document has them.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { seriesDrawer, openingTable } from "./series-drawer.js";
import { arrangeTable, opportunitiesTable } from "./model.js";
import { drawerFor } from "./funnel-model.js";
import { resolvePeriod, hierarchyView } from "./period-model.js";
import { emptyFilters } from "./deals-model.js";

const doc = JSON.parse(readFileSync(new URL("./data/demand_limited_1.json", import.meta.url)));
const funnel = doc.funnel;
const W = funnel.window;
const P = (id) => resolvePeriod(W, id);
const stage = (id) => funnel.stages.find((s) => s.id === id);
const VOLUME = ["mqls", "opportunities_created", "won_deals", "average_deal", "bookings"];
const known = { evidence: new Set([...Object.keys(doc.evidence_by_item), ...Object.keys(doc.scenario_by_item)]), grid: new Set(Object.keys(doc.grid)) };

test("every volume and money cell of every row opens a series drawer, in both row orders", () => {
  for (const h of ["segment", "source_group"]) {
    const grid = hierarchyView(funnel, h);
    for (const row of grid.rows) {
      for (const id of VOLUME) {
        const d = drawerFor(row, id, known, grid);
        assert.equal(d.kind, "series", `${row.id} ${id}`);
        const m = seriesDrawer(doc, grid, row, stage(id), P("full"), {});
        assert.equal(m.chart.months.length, 12, `${row.id} ${id}`);
        assert.ok(m.boxes.length >= 1, `${row.id} ${id}`);
      }
    }
  }
});

test("a rate cell with evidence still opens its evidence, one without opens its figures", () => {
  const grid = hierarchyView(funnel);
  const row = grid.rows.find((r) => r.id === "Enterprise/Marketing");
  assert.equal(drawerFor(row, "win_rate", known, grid).kind, "item");
  assert.equal(drawerFor(grid.rows[0], "win_rate", known, grid).kind, "figures");
});

test("the opportunity records listed for every row equal the cell's actual, in both orders", () => {
  for (const h of ["segment", "source_group"]) {
    const grid = hierarchyView(funnel, h);
    for (const row of grid.rows) {
      const m = seriesDrawer(doc, grid, row, stage("opportunities_created"), P("todate"), {});
      assert.equal(m.records.table.rows.length, row.cells.opportunities_created.actual, `${h} ${row.id}`);
    }
  }
});

test("the won deals listed for every row equal the cell's actual, in both orders", () => {
  for (const h of ["segment", "source_group"]) {
    const grid = hierarchyView(funnel, h);
    for (const row of grid.rows) {
      const m = seriesDrawer(doc, grid, row, stage("won_deals"), P("todate"), {});
      assert.equal(m.records.table.rows.length, row.cells.won_deals.actual, `${h} ${row.id}`);
    }
  }
});

test("bookings offers its won deals and its open deals; the segment keeps its forecast composition", () => {
  const grid = hierarchyView(funnel);
  const seg = seriesDrawer(doc, grid, grid.rows.find((r) => r.id === "Enterprise"), stage("bookings"), P("full"), {});
  assert.deepEqual(seg.records.options.map((o) => o.id), ["won", "open"]);
  assert.equal(seg.records.current, "won");
  assert.ok(seg.composition);
  const open = seriesDrawer(doc, grid, grid.rows.find((r) => r.id === "Enterprise"), stage("bookings"), P("full"), { records: "open" });
  assert.equal(open.records.current, "open");
  assert.ok(open.records.table.rows.length > 0);
  const src = seriesDrawer(doc, grid, grid.rows.find((r) => r.id === "Enterprise/Marketing"), stage("bookings"), P("full"), {});
  assert.equal(src.composition, null);
});

test("MQLs and the average deal have no record list", () => {
  const grid = hierarchyView(funnel);
  const row = grid.rows.find((r) => r.id === "Enterprise");
  assert.equal(seriesDrawer(doc, grid, row, stage("mqls"), P("full"), {}).records, null);
  assert.equal(seriesDrawer(doc, grid, row, stage("average_deal"), P("full"), {}).records, null);
});

test("the average deal chart is monthly only; the others can run", () => {
  const grid = hierarchyView(funnel);
  const row = grid.rows.find((r) => r.id === "Mid-Market");
  assert.equal(seriesDrawer(doc, grid, row, stage("average_deal"), P("full"), {}).chart.cumulative, null);
  assert.ok(seriesDrawer(doc, grid, row, stage("bookings"), P("full"), {}).chart.cumulative);
});

test("the drawer names the period and shows the figures for it", () => {
  const grid = hierarchyView(funnel);
  const row = grid.rows.find((r) => r.id === "Enterprise");
  const m = seriesDrawer(doc, grid, row, stage("won_deals"), P("q2"), {});
  assert.equal(m.period.id, "q2");
  assert.deepEqual(m.boxes.map((b) => b.label), ["Actual", "Plan"]);
});

test("a sub-year period opens the opportunity list on that period's created months, as a removable filter", () => {
  assert.deepEqual(openingTable("opportunities_created", P("full")), {});
  assert.deepEqual(openingTable("opportunities_created", P("todate")), {});
    const open = openingTable("opportunities_created", P("q2"));
  assert.deepEqual(open.filters.month, ["202505", "202506", "202507"]);
  const grid = hierarchyView(funnel);
  const row = grid.rows.find((r) => r.id === "Enterprise");
  const m = seriesDrawer(doc, grid, row, stage("opportunities_created"), P("q2"), {});
  const a = arrangeTable(m.records.table, { filters: open.filters });
  const created = funnel.records.opportunities.filter((r) => r.segment === "Enterprise" && ["2025-05", "2025-06", "2025-07"].includes((r.counted ?? r.created).slice(0, 7))).length;
  assert.equal(a.matching, created);
  assert.deepEqual(a.bar.chips.map((c) => c.label), ["Created month: 3 selected"]);
});

test("a quarter with no records filters to none, not to everything", () => {
  const open = openingTable("opportunities_created", P("q3"));
  const grid = hierarchyView(funnel);
  const m = seriesDrawer(doc, grid, grid.rows[0], stage("opportunities_created"), P("q3"), {});
  assert.equal(arrangeTable(m.records.table, { filters: open.filters }).matching, 0);
});

test("the opportunity list has the filters Source, Status, Created month and Amount, and a segment filter on the total", () => {
  const grid = hierarchyView(funnel);
  const total = seriesDrawer(doc, grid, grid.rows[0], stage("opportunities_created"), P("full"), {});
  assert.deepEqual(total.records.table.fields.map((f) => f.label), ["Segment", "Source", "Status", "Created month", "Amount"]);
  const ent = seriesDrawer(doc, grid, grid.rows.find((r) => r.id === "Enterprise"), stage("opportunities_created"), P("full"), {});
  assert.deepEqual(ent.records.table.fields.map((f) => f.label), ["Source", "Status", "Created month", "Amount"]);
});

test("the evidence behind an average deal is offered as a link where the cell has it", () => {
  const grid = hierarchyView(funnel);
  const row = grid.rows.find((r) => r.id === "Enterprise/Marketing");
  const m = seriesDrawer(doc, grid, row, stage("average_deal"), P("full"), {}, known);
  assert.equal(m.evidenceId, row.cells.average_deal.evidence_id);
});

test("the open deals listed behind a source group are exactly its sources' open deals", () => {
  const grid = hierarchyView(funnel);
  const row = grid.rows.find((r) => r.id === "Mid-Market/Marketing");
  const m = seriesDrawer(doc, grid, row, stage("bookings"), P("full"), { records: "open" });
  const sources = grid.rows.filter((r) => r.parent === row.id).map((r) => r.label);
  const want = doc.deals.open.filter((x) => x.segment === "Mid-Market" && sources.includes(x.source_lane.split("=").pop())).length;
  assert.ok(want > 0);
  assert.equal(m.records.table.rows.length, want);
});

test("opportunities are bucketed by the date they are counted on; the table still shows when they were created", () => {
  const rec = (id, created, counted) => ({ id, segment: "SMB", source: "Paid", source_group: "Marketing", created, ...(counted ? { counted } : {}), status: "open", stage: "Discovery", closed: null, amount_cents: 100000 });
  const records = [rec("a", "2025-05-31", "2025-06-01"), rec("b", "2025-06-10"), rec("c", "2025-07-02", "2025-07-02")];
  const t = opportunitiesTable(records, { segment: "SMB", sources: null }, ["2025-05", "2025-06", "2025-07"]);
  const june = arrangeTable(t, { filters: { ...emptyFilters(), month: ["202506"] } });
  assert.deepEqual(june.rows.map((r) => r.id).sort(), ["a", "b"]);
  const may = arrangeTable(t, { filters: { ...emptyFilters(), month: ["202505"] } });
  assert.equal(may.matching, 0);
  const a = t.rows.find((r) => r.id === "a");
  assert.equal(a.cells.created.text, "May 31, 2025");
  assert.equal(a.cells.created.detail, "Counted in Jun 2025");
  assert.equal(a.cells.created.mark, true);
  assert.equal(t.rows.find((r) => r.id === "b").cells.created.mark, undefined);
  assert.equal(t.rows.find((r) => r.id === "c").cells.created.mark, undefined, "counted the day it was created: no mark");
});

test("won deals open on the period's close months too, so the list agrees with the figure", () => {
  const grid = hierarchyView(funnel);
  const row = grid.rows.find((r) => r.id === "Enterprise");
  for (const [id, kind] of [["q2", "won_deals"], ["q2", "bookings"]]) {
    const open = openingTable(kind, P(id));
    assert.deepEqual(open.filters.month, ["202505", "202506", "202507"], `${id} ${kind}`);
    const m = seriesDrawer(doc, grid, row, stage(kind), P(id), {});
    const listed = arrangeTable(m.records.table, { filters: open.filters }).matching;
    const closedInQ2 = doc.deals.closed_won.filter((d) => d.segment === "Enterprise" && ["2025-05", "2025-06", "2025-07"].includes(d.closed.slice(0, 7))).length;
    assert.equal(listed, closedInQ2, `${id} ${kind}`);
  }
  assert.deepEqual(openingTable("won_deals", P("full")), {});
  const q3 = seriesDrawer(doc, grid, row, stage("won_deals"), P("q3"), {});
  assert.equal(arrangeTable(q3.records.table, { filters: openingTable("won_deals", P("q3")).filters }).matching, 0, "a period ahead lists none, not all");
});

test("the total row's drawer names the row order it sits in", () => {
  for (const [h, name] of [["segment", "All segments"], ["source_group", "All source groups"]]) {
    const grid = hierarchyView(funnel, h);
    const m = seriesDrawer(doc, grid, grid.rows[0], stage("bookings"), P("full"), {});
    assert.equal(m.subtitle, name);
  }
});

// ---- the page's filters limit the drawer's records ---------------------------------------------------------------

import { filteredView, isFiltered, filterChips } from "./filter-model.js";

const SELECTIONS = [
  { segment: ["Enterprise", "SMB"] },
  { source: ["Paid", "Events"] },
  { segment: ["Mid-Market"], source_group: ["Marketing", "Sales"] },
  { source: ["Partner"] },
  { segment: ["SMB"], source: ["Paid", "Inbound", "ABM"] },
];

test("under a filter, the opportunity and won-deal records of every row still add up to the row's own actual", () => {
  for (const [at, filters] of SELECTIONS.entries()) {
    for (const h of ["segment", "source-segment", "segment-source"]) {
      const grid = filteredView(funnel, h, Infinity, filters);
      for (const row of grid.rows) {
        for (const [id, count] of [["opportunities_created", "opps"], ["won_deals", "won"]]) {
          const cell = row.cells[id];
          if (cell.actual === null) continue;
          const m = seriesDrawer(doc, grid, row, stage(id), P("todate"), { filters });
          assert.equal(m.records.table.rows.length, cell.actual, `${at} ${h} ${row.id} ${count}`);
        }
      }
    }
  }
});

test("the drawer names the page filters as fixed chips and calls the total Selected", () => {
  const filters = { segment: ["Enterprise", "SMB"], source: ["Paid"] };
  const grid = filteredView(funnel, "segment", 1, filters);
  const total = grid.rows.find((r) => r.level === "total");
  const m = seriesDrawer(doc, grid, total, stage("bookings"), P("full"), { filters });
  assert.deepEqual(m.pageFilters, ["Segment: Enterprise, SMB", "Source: Paid"]);
  assert.equal(m.subtitle, "Selected");
  assert.deepEqual(seriesDrawer(doc, grid, total, stage("bookings"), P("full"), {}).pageFilters, []);
  assert.equal(m.composition, null);
});

test("the bookings drawer's won and open deals are the selection's", () => {
  const filters = { segment: ["Enterprise", "SMB"] };
  const grid = filteredView(funnel, "segment", 1, filters);
  const total = grid.rows.find((r) => r.level === "total");
  const won = seriesDrawer(doc, grid, total, stage("bookings"), P("todate"), { filters, records: "won" }).records.table.rows;
  const last = doc.monthly.Total.filter((m) => m.closed).at(-1).month;
  const want = doc.deals.closed_won.filter((d) => filters.segment.includes(d.segment) && d.closed.slice(0, 7) <= last);
  assert.equal(won.length, want.length);
  assert.ok(want.length > 0);
  assert.deepEqual(new Set(won.map((r) => r.id)), new Set(want.map((d) => d.id)));
  const open = seriesDrawer(doc, grid, total, stage("bookings"), P("todate"), { filters, records: "open" }).records.table.rows;
  assert.equal(open.length, doc.deals.open.filter((d) => filters.segment.includes(d.segment)).length);
});
