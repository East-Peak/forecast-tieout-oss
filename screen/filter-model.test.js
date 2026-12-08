// Filters on the funnel grid: pure; no DOM. Expected values are computed here from the document's own rows and lanes.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { FILTER_DIMS, universe, dimensionValues, normalizeFilters, toggleFilter, clearFilter, filterChips, selectionText, filterWords, readFilter, filteredView, visibleIds, shownRows, partsOf, cellsFor, laneCell, recordScope, valueLabel, selectionCells, planKind, NOTHING_MATCHES } from "./filter-model.js";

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
  // one group chosen: the total is the group, and the rows it splits into come straight beneath it
  const marketing = filteredView(funnel, "source_group", Infinity, { source_group: ["Marketing"] }).rows;
  assert.equal(marketing.find((r) => r.level === "total").label, "Marketing");
  assert.deepEqual(marketing.filter((r) => r.parent === marketing.find((x) => x.level === "total").id).map((r) => r.label), ["Enterprise", "Mid-Market", "SMB"]);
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
      assert.equal(mine.modeled_note === null, own.modeled_note === null, `${row.id} ${stage}`); // the wording is the document's own and changes with the engine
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
    assert.equal(cells.win_rate.modeled_note, `Too few deals for an estimate: ${deals} of the ${funnel.evidence_floors.deals} needed`);
  } else assert.ok(cells.win_rate.modeled > 0);
  const tiny = cellsFor(funnel, new Set(["Enterprise"]), new Set(["Partner", "Paid"]));
  assert.equal(tiny.win_rate.modeled, null);
  assert.match(tiny.win_rate.modeled_note, /^Too few deals for an estimate: \d+ of the 30 needed$/);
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
  // BDR Outbound has no MQLs by definition (the engine marks the cell not applicable): it adds nothing, it does not blank the sum
  assert.equal(paidBdr.mqls.actual, 1330);
  assert.ok(Math.abs(paidBdr.mqls.forecast - engineRow({ source: "Paid" }, "source-segment").cells.mqls.forecast) < 1e-9);
  const onlyNa = filteredView(funnel, "source-segment", 1, { source: ["BDR Outbound", "Partner"] }).rows.find((r) => r.level === "total").cells;
  assert.equal(onlyNa.mqls.actual, null);
  assert.equal(onlyNa.mqls.not_applicable, true);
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
  // the actual, from the leaf rows (segment by source) of the two segments and the four Marketing sources: 235
  const leaves = funnel.rows.filter((r) => r.hierarchy === "segment-source" && r.level === "source" && ["Enterprise", "Mid-Market"].includes(pathOf(r).segment) && ["Paid", "Events", "Inbound", "ABM"].includes(r.label));
  assert.equal(leaves.length, 8);
  assert.equal(leaves.reduce((a, r) => a + r.cells.opportunities_created.actual, 0), 235);
  assert.equal(mixed.opportunities_created.actual, 235);
  const noPlan = filteredView(funnel, "source_group", 1, { source_group: ["Marketing", "Sales"] }).rows.find((r) => r.level === "total").cells;
  assert.equal(noPlan.mqls.plan, engineRow({ source_group: "Marketing" }, "source_group").cells.mqls.plan); // Sales has no MQLs at all: it adds nothing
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
  assert.equal(cells.bookings.actual_note, "No matching rows");
  assert.equal(cells.win_rate.modeled, null);
});

test("which rows a filter leaves, without the figures, and what a drawer's records are limited to", () => {
  const ids = visibleIds(funnel, "segment", Infinity, { segment: ["Enterprise"] });
  assert.ok(!ids.has("Enterprise") && ids.has("total") && !ids.has("SMB") && ids.has("Enterprise/Marketing") && ids.has("Enterprise/Marketing/Paid")); // the segment is the total
  assert.equal(visibleIds(funnel, "segment", Infinity, {}).size, funnel.rows.filter((r) => r.hierarchy === "segment").length);
  const row = funnel.rows.find((r) => r.id === "Enterprise/Marketing");
  assert.deepEqual(recordScope(funnel, row, {}), { segments: ["Enterprise"], sources: ["Paid", "Events", "Inbound", "ABM"] });
  assert.deepEqual(recordScope(funnel, row, { source: ["Paid", "Partner"] }), { segments: ["Enterprise"], sources: ["Paid"] });
  const top = funnel.rows.find((r) => r.id === "total");
  assert.deepEqual(recordScope(funnel, top, { segment: ["SMB"] }), { segments: ["SMB"], sources: null });
  assert.deepEqual(recordScope(funnel, top, { source: ["Paid", "Events"] }), { segments: null, sources: ["Paid", "Events"] });
  assert.equal(universe(funnel).groupOf.Paid, group("Paid"));
});

// ---- the fix round: what a summed cell may and may not say -------------------------------------------------------

import { periodValues, resolvePeriod } from "./period-model.js";
import { cellFigures, cellTitle, funnelRows, splitName, totalLabel } from "./funnel-model.js";
import { seriesView } from "./series-model.js";

const W = funnel.window;
const stageOf = (id) => funnel.stages.find((s) => s.id === id);
const totalOf = (hierarchy, filters) => filteredView(funnel, hierarchy, Infinity, filters).rows.find((r) => r.level === "total");

test("a summed average deal has no plan at any period: not in a quarter, not in a month, not to date", () => {
  const total = totalOf("segment", { segment: ["Enterprise", "SMB"] });
  const stage = stageOf("average_deal");
  for (const id of ["full", "todate", "q1", "q2", "202502", "202504"]) {
    const period = resolvePeriod(W, id);
    assert.equal(periodValues(total.cells, stage, period).plan, null, id);
    const f = cellFigures(total.cells.average_deal, stage, period, "total", total.cells);
    assert.deepEqual([f.verdict, f.pct, f.bar], ["none", "", null], id);
  }
  // Q1 (Feb to Apr) is $24,620.59: bookings over won deals of the two segments, in cents
  const q1 = periodValues(total.cells, stage, resolvePeriod(W, "q1")).value;
  assert.ok(Math.abs(q1 - 2462059) < 1, q1);
});

test("a summed average deal has its months: bookings over won deals, null where either is missing, no plan", () => {
  const total = totalOf("segment", { segment: ["Enterprise", "SMB"] });
  const months = total.cells.average_deal.monthly;
  assert.equal(months.length, 12);
  assert.equal(months[0].month, "2025-02");
  assert.equal(months[0].actual, 3617917); // $868,300 over 24 won deals
  assert.ok(months.every((m) => m.plan === null));
  const b = total.cells.bookings.monthly;
  const w = total.cells.won_deals.monthly;
  months.forEach((m, i) => {
    assert.equal(m.actual, b[i].actual !== null && w[i].actual ? Math.round(b[i].actual / w[i].actual) : null, m.month);
    assert.equal(m.forecast, b[i].forecast !== null && w[i].forecast ? Math.round(b[i].forecast / w[i].forecast) : null, m.month);
  });
  const chart = seriesView(total.cells, stageOf("average_deal"), resolvePeriod(W, "full"));
  assert.equal(chart.months.length, 12);
});

test("lanes the run never forecasts add their actuals to the forecast and nothing more", () => {
  const paid = engineRow({ source: "Paid" }, "source-segment").cells.mqls;
  const total = totalOf("segment", { source: ["Paid", "Unknown"] });
  const mqls = total.cells.mqls;
  assert.equal(mqls.actual, 1330 + 114);
  assert.ok(Math.abs(mqls.forecast - 2807.579396) < 1e-6, mqls.forecast); // Paid's 2,693.579396 plus the 114 unknown-source MQLs to date
  assert.equal(mqls.forecast_scope.excluded_actual, 114);
  assert.deepEqual(mqls.forecast_scope.excluded, ["Enterprise / Unknown", "Mid-Market / Unknown", "SMB / Unknown"]);
  assert.equal(mqls.forecast_scope.covered_lanes, 3); // Paid's three lanes, whether or not its own cell carries a note
  const q3 = periodValues(total.cells, stageOf("mqls"), resolvePeriod(W, "q3"));
  assert.ok(Math.abs(q3.forecast - 685.472477) < 1e-6, q3.forecast);
  assert.ok(Math.abs(q3.forecast - periodValues(paid ? { mqls: paid } : {}, stageOf("mqls"), resolvePeriod(W, "q3")).forecast) < 1e-9);
  const marketing = totalOf("segment", { source_group: ["Marketing", "Unknown"] }).cells.mqls;
  assert.ok(Math.abs(marketing.forecast - 4650.556889) < 1e-6, marketing.forecast); // the engine's own total
  assert.equal(marketing.forecast, engineRow({}, "source-segment").cells.mqls.forecast);
});

test("a part the run does forecast but cannot complete still blanks the sum", () => {
  const broken = JSON.parse(JSON.stringify(funnel));
  for (const r of broken.rows) if (signature(pathOf(r)) === signature({ source: "Events" })) r.cells.mqls.forecast = null;
  const total = filteredView(broken, "source-segment", 1, { source: ["Paid", "Events"] }).rows.find((r) => r.level === "total");
  assert.equal(total.cells.mqls.forecast, null);
  assert.equal(total.cells.mqls.actual, 1330 + 394);
});

test("a plan to date and a plan for a month need only their own parts: a missing annual plan does not erase them", () => {
  const total = totalOf("segment", { segment: ["Mid-Market", "SMB"], source_group: ["Marketing"] });
  const opps = total.cells.opportunities_created;
  const parts = [engineRow({ segment: "Mid-Market", source_group: "Marketing" }), engineRow({ segment: "SMB", source_group: "Marketing" })];
  assert.deepEqual(parts.map((r) => r.cells.opportunities_created.plan_basis), ["stated", "stated"]);
  assert.equal(opps.plan, null); // an annual plan one of them does not state
  assert.equal(opps.plan_basis, "derived");
  const stage = stageOf("opportunities_created");
  const near = (a, b) => Math.abs(a - b) < 1e-3;
  assert.ok(near(periodValues(total.cells, stage, resolvePeriod(W, "todate")).plan, 345.3886));
  assert.ok(near(periodValues(total.cells, stage, resolvePeriod(W, "q1")).plan, 128.4514));
  assert.ok(near(periodValues(total.cells, stage, resolvePeriod(W, "202502")).plan, 48.2115));
  assert.ok(near(opps.plan_to_date, parts[0].cells.opportunities_created.plan_to_date + parts[1].cells.opportunities_created.plan_to_date));
});

// ---- a level that only repeats its parent is not shown --------------------------------------------------------------

test("under a source filter a segment opens to the first level that divides it, and not at all where nothing does", () => {
  const one = filteredView(funnel, "segment", Infinity, { source: ["Paid"] });
  assert.deepEqual(one.rows.map((r) => r.id), ["total", "Enterprise", "Mid-Market", "SMB"]);
  assert.deepEqual(funnelRows(one, ["Enterprise"]).map((r) => [r.id, r.expandable]), [["total", false], ["Enterprise", false], ["Mid-Market", false], ["SMB", false]]);
  const two = filteredView(funnel, "segment", Infinity, { source: ["Paid", "Events"] });
  const kids = two.rows.filter((r) => r.parent === "Enterprise");
  assert.deepEqual(kids.map((r) => r.id), ["Enterprise/Marketing/Paid", "Enterprise/Marketing/Events"]);
  assert.deepEqual(kids.map((r) => r.cells.bookings.actual), ["Paid", "Events"].map((s) => engineRow({ segment: "Enterprise", source: s }).cells.bookings.actual));
  assert.equal(splitName(two, two.rows.find((r) => r.id === "Enterprise")), "source");
  assert.deepEqual(funnelRows(two, ["Enterprise"]).map((r) => r.id), ["total", "Enterprise", "Enterprise/Marketing/Paid", "Enterprise/Marketing/Events", "Mid-Market", "SMB"]);
  assert.ok(!two.rows.some((r) => r.id === "Enterprise/Marketing"));
});

test("with one segment chosen the total is that segment and its groups come straight beneath", () => {
  const view = filteredView(funnel, "segment", Infinity, { segment: ["Enterprise"] });
  assert.equal(view.rows.some((r) => r.id === "Enterprise"), false);
  assert.deepEqual(view.rows.filter((r) => r.parent === "total").map((r) => r.label), ["Marketing", "Sales", "Partner", "Unknown"]);
  assert.deepEqual(view.rows.find((r) => r.level === "total").cells, engineRow({ segment: "Enterprise" }).cells);
});

test("the cheap look at the rows agrees with the rows, collapsing included", () => {
  for (const filters of [{ source: ["Paid"] }, { source: ["Paid", "Events"] }, { segment: ["Enterprise"] }, { segment: ["SMB"], source_group: ["Marketing", "Sales"] }]) {
    for (const h of ORDER_IDS) {
      const rows = filteredView(funnel, h, Infinity, filters).rows;
      assert.deepEqual([...visibleIds(funnel, h, Infinity, filters)].sort(), rows.map((r) => r.id).sort(), `${h} ${JSON.stringify(filters)}`);
      assert.deepEqual(shownRows(funnel, h, Infinity, filters).map((r) => [r.id, r.parent]), rows.map((r) => [r.id, r.parent]));
    }
  }
});

// ---- the name of a selection's total ----------------------------------------------------------------------------------

test("a total with one value chosen in one dimension carries its name, otherwise Selected; the tooltip and drawer say the same", () => {
  for (const [filters, name] of [[{ source: ["Paid"] }, "Paid"], [{ segment: ["Enterprise"] }, "Enterprise"], [{ source: ["Unknown"] }, "No source recorded"], [{ segment: ["Enterprise", "SMB"] }, "Selected"], [{ segment: ["SMB"], source: ["Paid"] }, "Selected"]]) {
    const view = filteredView(funnel, "segment", Infinity, filters);
    const total = view.rows.find((r) => r.level === "total");
    assert.equal(totalLabel(total), name, JSON.stringify(filters));
    assert.equal(cellTitle(view, total, stageOf("win_rate"), "full")[0], `${name}: Win rate`);
  }
  assert.equal(totalLabel(funnel.rows.find((r) => r.id === "total")), "All segments");
});

// ---- every selection, every order: the page's totals against the leaf rows -----------------------------------------------

import { seriesDrawer } from "./series-drawer.js";

const doc = JSON.parse(readFileSync(new URL("./data/demand_limited_1.json", import.meta.url)));
const subsets = (values, { most = values.length } = {}) => {
  const out = [];
  for (let mask = 1; mask < 2 ** values.length - 1; mask++) {
    const pick = values.filter((_, i) => mask & (1 << i));
    if (pick.length <= most) out.push(pick);
  }
  return out;
};

test("every selection of segments, source groups and sources, alone and crossed, in all five orders, totals what its leaf rows total", () => {
  const segments = dimensionValues(funnel, "segment");
  const groups = dimensionValues(funnel, "source_group");
  const sources = dimensionValues(funnel, "source");
  const groupOfSource = Object.fromEntries(laneRows.map((l) => [l.source, l.source_group]));
  const choices = {
    segment: subsets(segments),
    source_group: subsets(groups),
    source: subsets(sources, { most: 2 }), // single and paired sources
  };
  const selections = [];
  for (const dim of FILTER_DIMS) for (const v of choices[dim]) selections.push({ [dim]: v });
  for (const [a, b] of [["segment", "source_group"], ["segment", "source"], ["source_group", "source"]]) {
    for (const x of choices[a]) for (const y of choices[b]) selections.push({ [a]: x, [b]: y });
  }
  // the finest rows: segment by source, from the leaf order, found by the document's own ids and parents
  const leaves = funnel.rows.filter((r) => r.hierarchy === "segment-source" && r.level === "source").map((r) => ({ row: r, segment: pathOf(r).segment, source: r.label }));
  assert.equal(leaves.length, segments.length * sources.length);
  const pathSignature = (row) => {
    const p = pathOf(row);
    return { segments: p.segment ? [p.segment] : segments, sources: p.source ? [p.source] : p.source_group ? sources.filter((s) => groupOfSource[s] === p.source_group) : sources };
  };
  const stages = ["mqls", "opportunities_created", "won_deals", "bookings"];
  let populations = 0;
  let empty = 0;
  let drawers = 0;
  for (const [n, filters] of selections.entries()) {
    const S = filters.segment ?? segments;
    const C = sources.filter((s) => (!filters.source_group || filters.source_group.includes(groupOfSource[s])) && (!filters.source || filters.source.includes(s)));
    const mine = leaves.filter((l) => S.includes(l.segment) && C.includes(l.source));
    // the engine rows the page sums are disjoint and make exactly these leaves
    const u = universe(funnel);
    const parts = partsOf(u, new Set(S), new Set(C));
    const covered = parts.flatMap((r) => { const p = pathSignature(r); return p.segments.flatMap((g) => p.sources.map((s) => `${g}/${s}`)); });
    assert.equal(covered.length, new Set(covered).size, `parts overlap for ${JSON.stringify(filters)}`);
    assert.deepEqual([...new Set(covered)].sort(), mine.map((l) => `${l.segment}/${l.source}`).sort(), `parts miss or add leaves for ${JSON.stringify(filters)}`);
    if (!mine.length) empty++;
    for (const h of ORDER_IDS) {
      populations++;
      const total = filteredView(funnel, h, 1, filters).rows.find((r) => r.level === "total");
      for (const stage of stages) {
        const live = mine.filter((l) => !l.row.cells[stage].not_applicable);
        const cell = total.cells[stage];
        if (!live.length) { assert.equal(cell.actual, null, `${h} ${JSON.stringify(filters)} ${stage}`); continue; }
        const want = live.some((l) => l.row.cells[stage].actual === null) ? null : live.reduce((a, l) => a + l.row.cells[stage].actual, 0);
        assert.equal(cell.actual, want, `${h} ${JSON.stringify(filters)} ${stage}`);
      }
    }
    // the drawer's records are the cell's: one order, every fourth selection, to keep the run short
    if (n % 4 === 0 && mine.length) {
      const grid = filteredView(funnel, "segment", 1, filters);
      const total = grid.rows.find((r) => r.level === "total");
      const P = resolvePeriod(W, "todate");
      for (const [stage, kind] of [["opportunities_created", "opps"], ["won_deals", "won"], ["bookings", "won"]]) {
        const cell = total.cells[stage];
        if (cell.actual === null) continue;
        const m = seriesDrawer(doc, grid, total, stageOf(stage), P, { filters, records: kind });
        if (stage === "bookings") assert.equal(m.records.table.rows.reduce((a, r) => a + r.cents, 0), cell.actual, `bookings records ${JSON.stringify(filters)}`);
        else assert.equal(m.records.table.rows.length, cell.actual, `${stage} records ${JSON.stringify(filters)}`);
        if (stage === "opportunities_created") assert.equal(m.records.table.rows.reduce((a, r) => a + r.cents, 0), live_amount(mine, doc, filters), `opportunity amounts ${JSON.stringify(filters)}`);
        drawers++;
      }
    }
  }
  assert.ok(populations >= 4000, `${populations} populations`);
  console.log(`# ${selections.length} selections x 5 orders = ${populations} populations (${empty} selections match nothing), ${drawers} drawer comparisons`);
});

// the opportunity records' amounts for the selection, summed from the document's own records
function live_amount(mine, doc, filters) {
  const keys = new Set(mine.map((l) => `${l.segment}/${l.source}`));
  return doc.funnel.records.opportunities.filter((r) => keys.has(`${r.segment}/${r.source}`)).reduce((a, r) => a + amountOf(r), 0);
}
const amountOf = (r) => (typeof r.amount_cents === "number" ? r.amount_cents : 0);

test("selectionCells: the cells of the whole selection, the same ones the grid's Selected row shows", () => {
  for (const filters of [{ segment: ["Enterprise"] }, { source_group: ["Marketing"] }, { source: ["Paid", "Events"] }, { segment: ["SMB"], source_group: ["Sales"] }]) {
    const selected = filteredView(funnel, "segment", 1, filters).rows.find((r) => r.level === "total");
    assert.deepEqual(selectionCells(funnel, filters), selected.cells, JSON.stringify(filters));
  }
  assert.equal(selectionCells(funnel, {}), funnel.rows.find((r) => r.level === "total").cells, "no filter: the company row's own cells");
});

test("a selection no engine row makes (a segment with no lane in the source) is a selection nothing matches, not a crash", () => {
  const sparse = JSON.parse(readFileSync(new URL("./data/capacity_constrained_9.json", import.meta.url))).funnel;
  const filters = { segment: ["Enterprise"], source: ["Inbound"] };
  assert.equal(selectionCells(sparse, filters).bookings.actual_note, NOTHING_MATCHES);
  assert.equal(selectionCells(sparse, filters).bookings.actual, null);
  const view = filteredView(sparse, "segment", 1, { source: ["Inbound"] });
  assert.equal(view.rows.find((r) => r.id === "Enterprise").cells.bookings.actual_note, NOTHING_MATCHES, "the grid's Enterprise row under a source it has no lane in");
  assert.equal(view.rows.find((r) => r.level === "total").cells.bookings.actual, 50360000, "the total is the Inbound deals");
});

test("a plan's kind: none without a figure, stated by segment only, modeled at any source grain", () => {
  assert.equal(planKind({}, { plan: null, plan_basis: "stated" }), "none");
  assert.equal(planKind({}, { plan: 5, plan_basis: "absent" }), "none");
  assert.equal(planKind({ segment: ["SMB"] }, { plan: 5, plan_basis: "stated" }), "stated");
  assert.equal(planKind({}, { plan: 5, plan_basis: "derived" }), "stated");
  assert.equal(planKind({}, { plan: 5, plan_basis: "implied" }), "modeled");
  assert.equal(planKind({ source_group: ["Sales"] }, { plan: 5, plan_basis: "stated" }), "modeled");
});
