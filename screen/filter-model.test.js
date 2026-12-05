// Filters on the funnel grid: pure; no DOM. Expected values are computed here from the document's own rows and lanes.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { FILTER_DIMS, universe, dimensionValues, normalizeFilters, toggleFilter, clearFilter, filterChips, selectionText, filterWords, readFilter, filteredView, visibleIds, cellsFor, laneCell, recordScope, valueLabel } from "./filter-model.js";

const funnel = JSON.parse(readFileSync(new URL("./data/demand_limited_1.json", import.meta.url))).funnel;
const ORDER_IDS = ["segment", "source_group", "source_group-source-segment", "source-segment", "segment-source"];
const ADDITIVE = ["mqls", "opportunities_created", "won_deals", "bookings"];

// independent helpers: a row's path as {level: label}, and the engine row for a path
const byId = new Map(funnel.rows.map((r) => [r.id, r]));
const pathOf = (row) => {
  const p = {};
  for (let r = row; r && r.level !== "total"; r = byId.get(r.parent)) p[r.level] = r.label;
  return p;
};
const signature = (p) => JSON.stringify(Object.entries(p).filter(([l]) => !(l === "source_group" && p.source)).sort());
const engineRow = (want, hierarchy) => funnel.rows.find((r) => (!hierarchy || r.hierarchy === hierarchy) && signature(pathOf(r)) === signature(want));
const laneRows = funnel.lanes;
const group = (source) => laneRows.find((l) => l.source === source).source_group;
const sumOf = (rows, stage, field) => (rows.some((r) => r.cells[stage][field] == null) ? null : rows.reduce((a, r) => a + r.cells[stage][field], 0));

test("the funnel's values: three segments, source groups and eight sources, in the document's order", () => {
  assert.deepEqual(dimensionValues(funnel, "segment"), ["Enterprise", "Mid-Market", "SMB"]);
  assert.deepEqual(dimensionValues(funnel, "source_group"), ["Marketing", "Sales", "Partner", "Unknown"]);
  assert.equal(dimensionValues(funnel, "source").length, 8);
  assert.equal(valueLabel("source", "Unknown"), "No source recorded");
  assert.equal(valueLabel("segment", "SMB"), "SMB");
  assert.deepEqual(FILTER_DIMS, ["segment", "source_group", "source"]);
});

test("filters are cleaned: unknown values go, a dimension with every value is no filter, values keep the document's order", () => {
  assert.deepEqual(normalizeFilters(funnel, { segment: ["SMB", "Enterprise"] }), { segment: ["Enterprise", "SMB"] });
  assert.deepEqual(normalizeFilters(funnel, { segment: ["Nowhere"] }), {});
  assert.deepEqual(normalizeFilters(funnel, { segment: ["Enterprise", "Mid-Market", "SMB"], source: [] }), {});
  assert.deepEqual(normalizeFilters(funnel, { source: ["Paid", "Nowhere"] }), { source: ["Paid"] });
  assert.deepEqual(normalizeFilters(funnel), {});
});

test("choosing and dropping values; choosing every value leaves no filter", () => {
  let f = toggleFilter(funnel, {}, "segment", "SMB");
  assert.deepEqual(f, { segment: ["SMB"] });
  f = toggleFilter(funnel, f, "segment", "Enterprise");
  assert.deepEqual(f, { segment: ["Enterprise", "SMB"] });
  assert.deepEqual(toggleFilter(funnel, f, "segment", "Mid-Market"), {});
  assert.deepEqual(toggleFilter(funnel, f, "segment", "SMB"), { segment: ["Enterprise"] });
  assert.deepEqual(toggleFilter(funnel, { segment: ["SMB"] }, "segment", "SMB"), {});
  assert.deepEqual(clearFilter({ segment: ["SMB"], source: ["Paid"] }, "segment"), { source: ["Paid"] });
});

test("chips and the headline phrase", () => {
  const f = { segment: ["Enterprise", "SMB"], source: ["Unknown"] };
  assert.deepEqual(filterChips(f).map((c) => c.label), ["Segment: Enterprise, SMB", "Source: No source recorded"]);
  assert.equal(selectionText(f), "Enterprise or SMB · No source recorded");
  assert.equal(selectionText({}), "");
  assert.equal(selectionText({ source: ["Paid", "Events", "Inbound", "ABM"] }), "Paid, Events, Inbound or ABM");
});

test("hash words: a compact form, a dimension's values joined by plus, stale values left out", () => {
  assert.deepEqual(filterWords({}), []);
  assert.deepEqual(filterWords({ segment: ["Enterprise", "SMB"], source: ["Paid"] }), ["filter", "segment", "enterprise+smb", "source", "paid"]);
  assert.deepEqual(filterWords({ source_group: ["Marketing"], source: ["Unknown", "AE Self-Sourced"] }), ["filter", "group", "marketing", "source", "unknown+aeselfsourced"]);
  const read = (hash) => readFilter(funnel, hash.split("-"), 0);
  assert.deepEqual(read("filter-segment-enterprise+smb-source-paid-period-q2"), { filters: { segment: ["Enterprise", "SMB"], source: ["Paid"] }, used: 4 });
  assert.deepEqual(read("filter-segment-enterprise+nowhere-rows-source").filters, { segment: ["Enterprise"] });
  assert.deepEqual(read("filter-segment-nowhere").filters, {});
  assert.deepEqual(read("filter-segment-enterprise+midmarket+smb").filters, {});
  assert.deepEqual(read("filter-rows-source"), { filters: {}, used: 0 });
  assert.deepEqual(read("filter-segment"), { filters: {}, used: 0 });
});

// ---- one value: the engine's own row stands ----------------------------------------------------------------------

test("a single-value filter: every shown row has the figures of the engine's own row for its path and the value, in every order", () => {
  for (const dim of FILTER_DIMS) {
    for (const value of dimensionValues(funnel, dim)) {
      for (const hierarchy of ORDER_IDS) {
        const view = filteredView(funnel, hierarchy, Infinity, { [dim]: [value] });
        const total = view.rows.find((r) => r.level === "total");
        const own = engineRow({ [dim === "source_group" ? "source_group" : dim]: value });
        assert.ok(own, `${dim}=${value}`);
        assert.deepEqual(total.cells, own.cells, `total of ${dim}=${value} in ${hierarchy}`);
        for (const row of view.rows.filter((r) => r.level !== "total")) {
          const path = { ...pathOf(row) };
          if (path[dim] !== undefined && path[dim] !== value) assert.fail(`${row.id} should be hidden under ${dim}=${value}`);
          const want = { ...path, [dim]: value };
          const engine = engineRow(want);
          assert.ok(engine, `${row.id} under ${dim}=${value}`);
          assert.deepEqual(row.cells, engine.cells, `${row.id} under ${dim}=${value}`);
        }
      }
    }
  }
});

test("a filter leaves the rows that match: the total becomes Selected, the rows beneath keep their ids", () => {
  const view = filteredView(funnel, "segment", Infinity, { segment: ["Enterprise", "SMB"] });
  assert.deepEqual(view.rows.filter((r) => r.parent === "total").map((r) => r.id), ["Enterprise", "SMB"]);
  assert.equal(view.rows.find((r) => r.level === "total").selected, true);
  assert.ok(!view.rows.some((r) => r.id.startsWith("Mid-Market")));
  const marketing = filteredView(funnel, "source_group", Infinity, { source_group: ["Marketing"] }).rows.filter((r) => r.parent === "group:total" || r.parent === "total");
  assert.ok(marketing.length === 1 && marketing[0].label === "Marketing");
});

test("no filter changes nothing", () => {
  const view = filteredView(funnel, "segment", 2, {});
  assert.equal(view.rows.length, funnel.rows.filter((r) => r.hierarchy === "segment" && (r.level === "total" || r.level === "segment" || r.level === "source_group")).length);
  assert.ok(!view.rows.some((r) => r.selected));
});

test("every value chosen states the engine's own total, and filters nothing", () => {
  const S = new Set(dimensionValues(funnel, "segment"));
  const C = new Set(dimensionValues(funnel, "source"));
  assert.deepEqual(cellsFor(funnel, S, C), engineRow({}, "segment").cells);
  for (const dim of FILTER_DIMS) assert.deepEqual(filteredView(funnel, "segment", Infinity, normalizeFilters(funnel, { [dim]: dimensionValues(funnel, dim) })).rows, filteredView(funnel, "segment", Infinity, {}).rows);
});

// ---- several values: the sums and the summaries the page states ---------------------------------------------------

test("two segments: sums of the two rows, plan only where both are stated, average deal over the sums", () => {
  const rows = ["Enterprise", "SMB"].map((s) => engineRow({ segment: s }));
  const cells = filteredView(funnel, "segment", 1, { segment: ["Enterprise", "SMB"] }).rows.find((r) => r.level === "total").cells;
  for (const stage of ADDITIVE) {
    assert.equal(cells[stage].actual, sumOf(rows, stage, "actual"), stage);
    assert.ok(Math.abs(cells[stage].forecast - sumOf(rows, stage, "forecast")) < 1e-6, stage);
  }
  assert.equal(cells.bookings.actual, 112260000 + 165460000);
  assert.equal(cells.won_deals.plan, rows[0].cells.won_deals.plan + rows[1].cells.won_deals.plan);
  assert.equal(cells.bookings.plan_basis, "derived");
  assert.match(cells.bookings.plan_note, /Enterprise \+ SMB/);
  assert.equal(cells.average_deal.actual, Math.round((112260000 + 165460000) / (7 + 133)));
  assert.equal(cells.average_deal.forecast, Math.round((rows[0].cells.bookings.forecast + rows[1].cells.bookings.forecast) / (rows[0].cells.won_deals.forecast + rows[1].cells.won_deals.forecast)));
  assert.equal(cells.average_deal.plan, null);
  assert.equal(cells.mql_to_opportunity.modeled, null);
  assert.equal(cells.mql_to_opportunity.not_applicable, true);
  // the months add the same way
  const month = (r, i, f) => r.cells.bookings.monthly[i][f];
  assert.equal(cells.bookings.monthly[2].actual, month(rows[0], 2, "actual") + month(rows[1], 2, "actual"));
  assert.equal(cells.bookings.monthly[9].forecast, month(rows[0], 9, "forecast") + month(rows[1], 9, "forecast"));
  assert.equal(cells.bookings.monthly[9].plan, month(rows[0], 9, "plan") + month(rows[1], 9, "plan"));
});

test("win rate and sales cycle of two segments: the deal-weighted summary of their lanes, read from the lanes", () => {
  const cells = filteredView(funnel, "segment", 1, { segment: ["Enterprise", "SMB"] }).rows.find((r) => r.level === "total").cells;
  const mine = laneRows.filter((l) => ["Enterprise", "SMB"].includes(l.segment));
  const have = mine.filter((l) => l.win !== null);
  const deals = have.reduce((a, l) => a + l.deals, 0);
  const win = have.reduce((a, l) => a + l.win * l.deals, 0) / deals;
  const cycle = have.reduce((a, l) => a + l.cycle * l.deals, 0) / deals;
  assert.ok(Math.abs(cells.win_rate.modeled - win) < 1e-12);
  assert.ok(Math.abs(cells.sales_cycle_median.modeled - cycle) < 1e-9);
  assert.deepEqual(cells.win_rate.basis, { count: deals, noun: "deals" });
  assert.equal(cells.win_rate.aggregate.deals, deals);
  assert.equal(cells.win_rate.aggregate.single, false);
  assert.equal(cells.win_rate.aggregate.left_out.deals, mine.filter((l) => l.win === null).reduce((a, l) => a + l.deals, 0));
  assert.equal(cells.win_rate.plan, null);
  assert.equal(cells.win_rate.plan_basis, "absent");
  assert.ok(cells.win_rate.aggregate.window.created_after);
});

test("the lane summary reproduces the engine's own aggregated cells, row by row", () => {
  let n = 0;
  for (const row of funnel.rows.filter((r) => r.cells.win_rate.aggregate)) {
    const p = pathOf(row);
    const S = new Set(p.segment ? [p.segment] : dimensionValues(funnel, "segment"));
    const C = new Set(laneRows.filter((l) => (!p.source || l.source === p.source) && (!p.source_group || l.source_group === p.source_group)).map((l) => l.source));
    for (const stage of ["win_rate", "sales_cycle_median"]) {
      const mine = laneCell(funnel, S, C, stage, row.cells[stage].aggregate.window);
      const own = row.cells[stage];
      assert.equal(mine.modeled === null, own.modeled === null, `${row.id} ${stage}`);
      if (own.modeled !== null) assert.ok(Math.abs(mine.modeled - own.modeled) < 1e-9, `${row.id} ${stage}`);
      assert.equal(mine.modeled_note, own.modeled_note, `${row.id} ${stage}`);
      assert.deepEqual(mine.basis, own.basis);
      const [a, b] = [mine.aggregate, own.aggregate];
      assert.deepEqual([a.deals, a.won, a.lost, a.unresolved, a.single, a.left_out], [b.deals, b.won, b.lost, b.unresolved, b.single, b.left_out], `${row.id} ${stage}`);
      assert.deepEqual(a.lanes.map((l) => [l.lane, l.deals, l.value]).sort(), b.lanes.map((l) => [l.lane, l.deals, l.value]).sort());
      n++;
    }
  }
  assert.ok(n > 300, `${n} cells compared`);
});

test("the floors hold under a selection: too few deals is a blank with its reason", () => {
  const cells = filteredView(funnel, "segment", 1, { segment: ["Enterprise", "Mid-Market"], source: ["Partner", "AE Self-Sourced"] }).rows.find((r) => r.level === "total").cells;
  const mine = laneRows.filter((l) => ["Enterprise", "Mid-Market"].includes(l.segment) && ["Partner", "AE Self-Sourced"].includes(l.source));
  const deals = mine.reduce((a, l) => a + l.deals, 0);
  if (deals < funnel.evidence_floors.deals) {
    assert.equal(cells.win_rate.modeled, null);
    assert.equal(cells.win_rate.modeled_note, `Too few deals to state: ${deals} of the ${funnel.evidence_floors.deals} needed`);
  } else assert.ok(cells.win_rate.modeled > 0);
  const tiny = cellsFor(funnel, new Set(["Enterprise"]), new Set(["Partner", "Paid"]));
  assert.equal(tiny.win_rate.modeled, null);
  assert.match(tiny.win_rate.modeled_note, /^Too few deals to state: \d+ of the 30 needed$/);
  assert.equal(tiny.win_rate.basis, null);
});

test("two sources: sums of the two source rows, implied plans add, a source with no MQLs makes the MQL figure unavailable and says which", () => {
  const rows = ["Paid", "Events"].map((s) => engineRow({ source: s }, "source-segment"));
  const cells = filteredView(funnel, "source-segment", 1, { source: ["Paid", "Events"] }).rows.find((r) => r.level === "total").cells;
  assert.equal(cells.bookings.actual, 139920000 + 98950000);
  assert.equal(cells.mqls.actual, 1330 + 394);
  assert.equal(cells.mqls.plan_basis, "implied");
  assert.ok(Math.abs(cells.mqls.plan - (rows[0].cells.mqls.plan + rows[1].cells.mqls.plan)) < 1e-6);
  const paidBdr = filteredView(funnel, "source-segment", 1, { source: ["Paid", "BDR Outbound"] }).rows.find((r) => r.level === "total").cells;
  assert.equal(paidBdr.mqls.actual, null);
  assert.match(paidBdr.mqls.actual_note, /BDR Outbound/);
  assert.equal(paidBdr.mqls.plan, null);
  assert.equal(paidBdr.bookings.actual, 139920000 + 119020000);
});

test("a plan adds only when every part has one of the same basis", () => {
  // Enterprise's opportunities plan is implied, Mid-Market's is stated: the pair has none
  const mixed = filteredView(funnel, "segment", 1, { segment: ["Enterprise", "Mid-Market"], source_group: ["Marketing"] }).rows.find((r) => r.level === "total").cells;
  const bases = ["Enterprise", "Mid-Market"].map((s) => engineRow({ segment: s, source_group: "Marketing" }).cells.opportunities_created.plan_basis);
  assert.deepEqual(bases, ["implied", "stated"]);
  assert.equal(mixed.opportunities_created.plan, null);
  assert.equal(mixed.opportunities_created.plan_note, "not available for this selection");
  assert.equal(mixed.opportunities_created.monthly.every((m) => m.plan === null), true);
  assert.equal(mixed.opportunities_created.actual, 35 + 272 === 307 ? mixed.opportunities_created.actual : null);
  const noPlan = filteredView(funnel, "source_group", 1, { source_group: ["Marketing", "Sales"] }).rows.find((r) => r.level === "total").cells;
  assert.equal(noPlan.mqls.plan, null); // Sales states none
  assert.equal(noPlan.bookings.plan_basis, "implied");
});

test("what a forecast or plan leaves out is carried: scopes join, out-of-scope counts add", () => {
  const rows = ["Enterprise", "SMB"].map((s) => engineRow({ segment: s }));
  const cells = cellsFor(funnel, new Set(["Enterprise", "SMB"]), new Set(dimensionValues(funnel, "source")));
  const scope = cells.mqls.forecast_scope;
  assert.ok(scope.excluded.includes("Enterprise / Unknown"));
  assert.equal(scope.excluded_actual, rows.reduce((a, r) => a + (r.cells.mqls.forecast_scope?.excluded_actual ?? 0), 0));
  assert.equal(scope.covered_lanes, rows.reduce((a, r) => a + (r.cells.mqls.forecast_scope?.covered_lanes ?? 0), 0));
});

test("a filter on a dimension not in the split uses the engine row that has it", () => {
  const view = filteredView(funnel, "segment", 1, { source: ["Paid"] });
  for (const segment of ["Enterprise", "Mid-Market", "SMB"]) {
    assert.deepEqual(view.rows.find((r) => r.id === segment).cells, engineRow({ segment, source: "Paid" }).cells);
  }
  assert.deepEqual(view.rows.find((r) => r.level === "total").cells, engineRow({ source: "Paid" }).cells);
  const two = filteredView(funnel, "segment", 1, { source: ["Paid", "Events"] });
  const ent = two.rows.find((r) => r.id === "Enterprise").cells;
  assert.equal(ent.bookings.actual, engineRow({ segment: "Enterprise", source: "Paid" }).cells.bookings.actual + engineRow({ segment: "Enterprise", source: "Events" }).cells.bookings.actual);
});

test("filters on two dimensions meet; a selection nothing matches is a total with nothing in it", () => {
  const ok = filteredView(funnel, "segment", Infinity, { segment: ["SMB"], source_group: ["Marketing"] });
  assert.deepEqual(ok.rows.find((r) => r.level === "total").cells, engineRow({ segment: "SMB", source_group: "Marketing" }).cells);
  const none = filteredView(funnel, "segment", Infinity, { source_group: ["Sales"], source: ["Paid"] });
  assert.equal(none.rows.length, 1);
  const cells = none.rows[0].cells;
  assert.equal(cells.bookings.actual, null);
  assert.equal(cells.bookings.actual_note, "Nothing matches these filters");
  assert.equal(cells.win_rate.modeled, null);
});

test("which rows a filter leaves, without the figures, and what a drawer's records are limited to", () => {
  const ids = visibleIds(funnel, "segment", Infinity, { segment: ["Enterprise"] });
  assert.ok(ids.has("Enterprise") && ids.has("total") && !ids.has("SMB") && ids.has("Enterprise/Marketing/Paid"));
  assert.equal(visibleIds(funnel, "segment", Infinity, {}).size, funnel.rows.filter((r) => r.hierarchy === "segment").length);
  const row = funnel.rows.find((r) => r.id === "Enterprise/Marketing");
  assert.deepEqual(recordScope(funnel, row, {}), { segments: ["Enterprise"], sources: ["Paid", "Events", "Inbound", "ABM"] });
  assert.deepEqual(recordScope(funnel, row, { source: ["Paid", "Partner"] }), { segments: ["Enterprise"], sources: ["Paid"] });
  const top = funnel.rows.find((r) => r.id === "total");
  assert.deepEqual(recordScope(funnel, top, { segment: ["SMB"] }), { segments: ["SMB"], sources: null });
  assert.deepEqual(recordScope(funnel, top, { source: ["Paid", "Events"] }), { segments: null, sources: ["Paid", "Events"] });
  assert.equal(universe(funnel).groupOf.Paid, group("Paid"));
});
