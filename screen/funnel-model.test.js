// The funnel grid's view model: cell figures, rows, drill, hash state. Pure; no DOM.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { itemDrawer, cellDrawer } from "./model.js";
import { emptyDeals, emptyFilters } from "./deals-model.js";
import { ORDERS } from "./orders.js";
import { resolvePeriod, hierarchyView } from "./period-model.js";
import { filteredView, selectionText } from "./filter-model.js";
import {
  cellFigures,
  visibleStages,
  funnelRows,
  toggleLane,
  splitNext,
  drillChips,
  slug,
  encodeHash,
  decodeHash,
  drawerFor,
  rowScope,
  headline,
  totalLabel,
  cellTitle,
  figuresDrawer,
  displayLabel,
  forecastUses,
  legendLabels,
  gridLevel,
  scopeText,
  columnScope,
  hintFor,
  planSumNote,
  show,
} from "./funnel-model.js";

const fixture = JSON.parse(readFileSync(new URL("./funnel-test.fixture.json", import.meta.url)));
const stage = (id) => fixture.stages.find((s) => s.id === id);
const cell = (over = {}) => ({ actual: null, forecast: null, plan: null, plan_to_date: null, plan_basis: "absent", plan_note: null, actual_note: null, modeled: null, modeled_note: null, not_applicable: false, basis: null, evidence_id: null, ...over });

// ---- one cell ---------------------------------------------------------------------------------

test("a volume against its full-year plan: the forecast sets the verdict, the bar runs actual then forecast", () => {
  const f = cellFigures(cell({ actual: 40, forecast: 120, plan: 100, plan_to_date: 50, plan_basis: "stated" }), stage("won_deals"), "full");
  assert.equal(f.text, "40");
  assert.equal(f.pct, "+20%");
  assert.equal(f.verdict, "ahead");
  assert.deepEqual(f.bar, { solid: 40, hatch: 100 });
  assert.equal(f.left, "Forecast 120");
  assert.equal(f.right, "plan 100");
});

test("to date, the actual is held against the plan to date and nothing is hatched", () => {
  const f = cellFigures(cell({ actual: 40, forecast: 120, plan: 100, plan_to_date: 50, plan_basis: "stated" }), stage("won_deals"), "todate");
  assert.equal(f.pct, "−20%");
  assert.equal(f.verdict, "behind");
  assert.deepEqual(f.bar, { solid: 80, hatch: 0 });
  assert.equal(f.right, "plan 50");
});

test("behind by exactly 5% is behind; just inside is ahead", () => {
  const at = (forecast) => cellFigures(cell({ forecast, actual: 1, plan: 100, plan_basis: "stated" }), stage("won_deals"), "full");
  assert.equal(at(95).verdict, "behind");
  assert.equal(at(95.1).verdict, "ahead");
  assert.equal(at(95.1).pct, "−5%");
});

test("a rate is the CRM value against the stated plan, with the deals behind it", () => {
  const f = cellFigures(cell({ modeled: 0.14, plan: 0.28, plan_to_date: 0.28, plan_basis: "stated", basis: { count: 56, noun: "deals" } }), stage("win_rate"), "full");
  assert.equal(f.text, "14%");
  assert.equal(f.pct, "−50%");
  assert.equal(f.verdict, "behind");
  assert.deepEqual(f.bar, { solid: 50, hatch: 0 });
  assert.equal(f.left, "56 deals");
  assert.equal(f.right, "plan 28%");
});

test("fewer days is better: the percent keeps its sign, the verdict follows the direction", () => {
  const f = cellFigures(cell({ modeled: 207, plan: 250, plan_to_date: 250, plan_basis: "stated", basis: { count: 8, noun: "won deals" } }), stage("sales_cycle_median"), "full");
  assert.equal(f.text, "207 d");
  assert.equal(f.pct, "−17%");
  assert.equal(f.verdict, "ahead");
  assert.equal(f.left, "8 won deals");
  const slow = cellFigures(cell({ modeled: 300, plan: 250, plan_basis: "stated" }), stage("sales_cycle_median"), "full");
  assert.equal(slow.pct, "+20%");
  assert.equal(slow.verdict, "behind");
  assert.equal(slow.bar.solid, 100);
});

test("money reads in thousands and millions", () => {
  const f = cellFigures(cell({ actual: 112_260_000, forecast: 236_585_984, plan: 547_555_400, plan_basis: "stated" }), stage("bookings"), "full");
  assert.equal(f.text, "$1.12M");
  assert.equal(f.left, "Forecast $2.4M"); // sub-lines carry one decimal of millions so they fit one line
  assert.equal(f.right, "plan $5.5M");
  assert.equal(f.pct, "−57%");
});

test("counts: whole numbers stay whole, a fraction keeps one decimal only below 10", () => {
  assert.equal(cellFigures(cell({ actual: 2345, forecast: 4650.6 }), stage("mqls"), "full").text, "2,345");
  assert.equal(cellFigures(cell({ actual: 7, forecast: 13.2 }), stage("won_deals"), "full").left, "Forecast 13");
  assert.equal(cellFigures(cell({ actual: 2, forecast: 4.62 }), stage("won_deals"), "full").left, "Forecast 4.6");
  assert.equal(cellFigures(cell({ actual: 2, forecast: 94.9 }), stage("mqls"), "full").left, "Forecast 95");
  assert.equal(cellFigures(cell({ actual: 7, forecast: 4650.6 }), stage("mqls"), "full").left, "Forecast 4,651");
});

test("no plan: the figure and forecast show, no verdict, no bar, and the reason sits where the plan would", () => {
  const f = cellFigures(cell({ actual: 51, forecast: 95, plan_note: "The plan states MQLs by marketing program only" }), stage("mqls"), "full");
  assert.equal(f.verdict, "none");
  assert.equal(f.pct, "");
  assert.equal(f.bar, null);
  assert.equal(f.left, "Forecast 95");
  assert.equal(f.right, "no plan");
  assert.equal(f.why, "The plan states MQLs by marketing program only");
});

test("a plan for the window only is not a plan for the year", () => {
  const f = cellFigures(cell({ actual: 2345, forecast: 4651, plan: null, plan_to_date: 1980, plan_basis: "derived" }), stage("mqls"), "full");
  assert.equal(f.verdict, "none");
  const td = cellFigures(cell({ actual: 2345, forecast: 4651, plan: null, plan_to_date: 1980, plan_basis: "derived" }), stage("mqls"), "todate");
  assert.equal(td.pct, "+18%");
});

test("a cell with no actual shows a dash", () => {
  const f = cellFigures(cell({ plan_note: "Only marketing sources have an MQL stage" }), stage("mqls"), "full");
  assert.equal(f.text, "–");
  assert.equal(f.verdict, "none");
  assert.equal(f.left, "");
  assert.equal(f.right, "");
  assert.equal(f.why, "Only marketing sources have an MQL stage");
});

test("a rate blank at the total or a segment says which grain has it (MQL to opportunity; win rate and cycle give a reason or nothing)", () => {
  const blank = cell({ plan_note: "reason" });
  assert.equal(cellFigures(blank, stage("win_rate"), "full", "segment").left, "");
  assert.equal(cellFigures(blank, stage("sales_cycle_median"), "full", "total").left, "");
  assert.equal(cellFigures(blank, stage("mql_to_opportunity"), "full", "total").left, "by source");
  assert.equal(cellFigures(blank, stage("win_rate"), "full", "source_group").left, "");
  assert.equal(cellFigures(blank, stage("mqls"), "full", "segment").left, "");
  assert.equal(cellFigures(blank, stage("win_rate"), "full", "segment").right, "");
});

test("a rate's figure is the engine's modeled value; its actual is null by design", () => {
  const f = cellFigures(cell({ actual: null, actual_note: "not shown to date", modeled: 0.133, plan: 0.28, plan_basis: "stated", basis: { count: 56, noun: "deals" } }), stage("win_rate"), "full");
  assert.equal(f.text, "13.3%");
  assert.equal(f.verdict, "behind");
  const none = cellFigures(cell({ actual_note: "not shown to date", modeled_note: "no value at this level" }), stage("win_rate"), "full", "segment");
  assert.equal(none.text, "–");
  assert.equal(none.left, "");
  assert.equal(none.why, "no value at this level");
});

test("a stage that does not apply is a dash with its note, and no grain hint", () => {
  const f = cellFigures(cell({ not_applicable: true, actual_note: "not applicable: the metric is not defined for this member" }), stage("mqls"), "full", "source");
  assert.deepEqual([f.text, f.left, f.right, f.why], ["–", "", "", "not applicable: the metric is not defined for this member"]);
});

test("opportunities carry a lower bound when the document says so", () => {
  const f = cellFigures(cell({ actual: 35, forecast: 75, plan: 55, plan_basis: "implied", actual_note: "at least: some leads never reached an extract" }), stage("opportunities_created"), "full");
  assert.equal(f.text, "≥35");
  assert.equal(f.why, "at least: some leads never reached an extract");
  assert.equal(cellFigures(cell({ actual: 35, forecast: 75, plan: 55, plan_basis: "implied" }), stage("opportunities_created"), "full").text, "35");
});

test("an average deal's estimate, where the forecast uses one, is a line of its own", () => {
  const row = fixture.rows.find((r) => r.id === "Enterprise/Marketing");
  assert.equal(forecastUses(row.cells.average_deal, stage("average_deal")), "The forecast uses $235K, estimated from 16 won deals");
  assert.equal(forecastUses(fixture.rows.find((r) => r.id === "Enterprise").cells.average_deal, stage("average_deal")), null);
  assert.equal(forecastUses(row.cells.win_rate, stage("win_rate")), null);
  const lines = cellTitle(fixture, row, stage("average_deal"), "full");
  assert.equal(lines[1], "Actual to date $193K (bookings over deals won)");
  assert.equal(lines.at(-1), "The forecast uses $235K, estimated from 16 won deals");
});

test("a zero plan gives no ratio", () => {
  assert.equal(cellFigures(cell({ actual: 3, forecast: 3, plan: 0, plan_basis: "stated" }), stage("won_deals"), "full").verdict, "none");
});

// ---- the columns --------------------------------------------------------------------------------

test("six columns by default, all eight on request, always in the funnel's order", () => {
  assert.deepEqual(visibleStages(fixture, false).map((s) => s.id), ["mqls", "opportunities_created", "win_rate", "won_deals", "average_deal", "bookings"]);
  assert.equal(visibleStages(fixture, true).length, 8);
  assert.deepEqual(visibleStages(fixture, true).map((s) => s.id), fixture.stages.map((s) => s.id));
});

// ---- the values behind a cell, for hover ------------------------------------------------------------

test("hovering a cell lists every value behind it", () => {
  const row = fixture.rows.find((r) => r.id === "Enterprise/Marketing");
  assert.deepEqual(cellTitle(fixture, row, stage("win_rate"), "full"), ["Enterprise, Marketing: Win rate", "Estimate 13.3% (56 deals)", "Modeled plan 28%"]);
  const won = fixture.rows.find((r) => r.id === "Enterprise");
  assert.deepEqual(cellTitle(fixture, won, stage("won_deals"), "full"), ["Enterprise: Won deals", "Actual to date 7", "Annual forecast 13", "Annual plan 9.4"]);
  assert.deepEqual(cellTitle(fixture, won, stage("won_deals"), "todate").slice(-1), ["Plan to date 3.7"]);
});

test("a plan the plan's own inputs imply says so; an actual with a note carries it", () => {
  const ent = fixture.rows.find((r) => r.id === "Enterprise");
  assert.deepEqual(cellTitle(fixture, ent, stage("mqls"), "full"), ["Enterprise: MQLs", "Actual to date 51", "Annual forecast 95", "Modeled annual plan 107 (calculated from the plan's inputs)"]);
  assert.equal(cellTitle(fixture, ent, stage("average_deal"), "full")[1], "Actual to date $160K (bookings over deals won)");
});

test("a missing plan says why, a missing actual says why nothing was measured", () => {
  const total = fixture.rows.find((r) => r.id === "total");
  assert.equal(cellTitle(fixture, total, stage("mqls"), "full").at(-1), "No plan: sum of the stated mqls lines of 9 lanes that name no segment or source (no stated total line)");
  const none = fixture.rows.find((r) => r.id === "Enterprise/Sales");
  assert.equal(cellTitle(fixture, none, stage("mqls"), "full")[1], "Unavailable: not applicable: the metric is not defined for this member");
  assert.equal(cellTitle(fixture, total, stage("win_rate"), "full")[1], "Unavailable: the engine states no evidence value for win_rate at this level");
});

test("the source nobody recorded reads as such", () => {
  const unknown = fixture.rows.find((r) => r.id === "Enterprise/Unknown");
  const source = fixture.rows.find((r) => r.id === "Enterprise/Unknown/Unknown");
  assert.equal(displayLabel(unknown), "No source recorded");
  assert.equal(displayLabel(source), "No source recorded");
  assert.equal(displayLabel(fixture.rows.find((r) => r.id === "Enterprise/Marketing")), "Marketing");
  assert.equal(drillChips(fixture, ["Enterprise", "Enterprise/Unknown"]).at(-1).label, "Enterprise, No source recorded by source");
  assert.equal(cellTitle(fixture, unknown, stage("mqls"), "full")[0], "Enterprise, No source recorded: MQLs");
  assert.equal(figuresDrawer(fixture, source, stage("mqls"), "full").crumb, "Enterprise › No source recorded › No source recorded");
});

// ---- the drawer for a cell with nothing further behind it ---------------------------------------------

test("a plain cell's drawer: its path, its figures, what the plan's own inputs imply, and one line", () => {
  const row = fixture.rows.find((r) => r.id === "Enterprise/Marketing");
  const d = figuresDrawer(fixture, row, stage("bookings"), "full");
  assert.equal(d.crumb, "Enterprise › Marketing");
  assert.equal(d.title, "Bookings");
  assert.deepEqual(d.boxes, [
    { label: "Actual to date", text: "$773K" },
    { label: "Annual forecast", text: "$1.46M" },
    { label: "Modeled plan", text: "$1.86M" },
  ]);
  assert.deepEqual(d.notes, []);
  assert.equal(d.line, undefined);
});

test("the drawer follows the period, the total reads as all segments, and the notes explain the figures", () => {
  const total = fixture.rows.find((r) => r.id === "total");
  const d = figuresDrawer(fixture, total, stage("mqls"), "todate");
  assert.equal(d.crumb, "All segments");
  assert.deepEqual(d.boxes.map((b) => b.label), ["Actual to date", "Annual forecast", "Plan to date"]);
  assert.equal(d.boxes[2].text, "1,980");
  assert.deepEqual(d.notes, []);
  assert.deepEqual(d.method, ["Sum of the stated mqls lines of 9 lanes that name no segment or source (no stated total line)"]);
  const avg = figuresDrawer(fixture, total, stage("average_deal"), "full");
  assert.deepEqual(avg.notes, []);
  assert.deepEqual(avg.method, ["Bookings over deals won", "Plan bookings / plan won deals of this row"]);
  const blank = figuresDrawer(fixture, total, stage("win_rate"), "full");
  assert.deepEqual(blank.boxes, [{ label: "Annual plan", text: "Not stated", absent: true }]);
  assert.deepEqual(blank.notes, ["The engine states no evidence value for win_rate at this level"], "with no figure, the reason stays beside it");
  assert.deepEqual(blank.method, ["The plan states win_rate only at segment x source.group"]);
  const rate = figuresDrawer(fixture, fixture.rows.find((r) => r.id === "Enterprise/Marketing"), stage("win_rate"), "full");
  assert.deepEqual(rate.boxes.map((b) => b.label), ["Estimate", "Modeled plan"], "a source group's plan is the model's");
});

// ---- the rows and the drill ---------------------------------------------------------------------

const ids = (rows) => rows.map((r) => r.id);

test("at rest: the total and the three segments", () => {
  assert.deepEqual(ids(funnelRows(fixture, [])), ["total", "Enterprise", "Mid-Market", "SMB"]);
});

test("an expanded lane shows its children in place, indented a level deeper", () => {
  const rows = funnelRows(fixture, ["Enterprise"]);
  assert.deepEqual(ids(rows).slice(0, 7), ["total", "Enterprise", "Enterprise/Marketing", "Enterprise/Sales", "Enterprise/Partner", "Enterprise/Unknown", "Mid-Market"]);
  const [total, ent, marketing] = rows;
  assert.deepEqual([total.indent, ent.indent, marketing.indent], [0, 0, 1]);
  assert.equal(ent.open, true);
  assert.equal(ent.expandable, true);
  assert.equal(total.expandable, false);
});

test("an expandable lane says what a click does; one that cannot expand says nothing", () => {
  const rows = funnelRows(fixture, ["Enterprise"]);
  const tip = (id) => rows.find((r) => r.id === id).tip;
  assert.equal(tip("Enterprise"), "Hide the source groups of Enterprise");
  assert.equal(tip("Mid-Market"), "Split Mid-Market by source group");
  assert.equal(tip("Enterprise/Marketing"), "Split Enterprise › Marketing by source");
  assert.equal(tip("total"), null);
  const all = funnelRows(fixture, ["Enterprise", "Enterprise/Marketing"]);
  assert.equal(all.find((r) => r.id === "Enterprise/Marketing").tip, "Hide the sources of Enterprise › Marketing");
  assert.equal(all.find((r) => r.id === "Enterprise/Marketing/ABM").tip, null);
});

test("every lane that has children expands, a source does not", () => {
  const all = fixture.rows.filter((r) => r.level !== "total").map((r) => r.id);
  const rows = funnelRows(fixture, all);
  assert.equal(rows.length, fixture.rows.length);
  const source = rows.find((r) => r.level === "source");
  assert.equal(source.expandable, false);
  assert.equal(source.indent, 2);
  for (const r of fixture.rows.filter((r) => r.level === "segment" || r.level === "source_group")) {
    assert.equal(rows.find((x) => x.id === r.id).expandable, true, r.id);
  }
});

test("an expanded lane under a closed parent is not drawn", () => {
  assert.deepEqual(ids(funnelRows(fixture, ["Enterprise/Marketing"])), ["total", "Enterprise", "Mid-Market", "SMB"]);
});

test("toggling a lane opens it; toggling again closes it and everything under it", () => {
  const opened = toggleLane(fixture, toggleLane(fixture, [], "Enterprise"), "Enterprise/Marketing");
  assert.deepEqual(opened, ["Enterprise", "Enterprise/Marketing"]);
  assert.deepEqual(toggleLane(fixture, opened, "Enterprise"), []);
  assert.deepEqual(toggleLane(fixture, ["SMB", "Enterprise"], "SMB"), ["Enterprise"]);
});

test("toggling a lane that cannot open changes nothing", () => {
  assert.deepEqual(toggleLane(fixture, [], "total"), []);
  assert.deepEqual(toggleLane(fixture, [], "Enterprise/Marketing/ABM"), []);
  assert.deepEqual(toggleLane(fixture, [], "nope"), []);
});

test("split by opens every lane at the shallowest level still closed", () => {
  const one = splitNext(fixture, []);
  assert.deepEqual(one, ["Enterprise", "Mid-Market", "SMB"]);
  const two = splitNext(fixture, one);
  assert.deepEqual(two.filter((id) => id.split("/").length === 2).sort(), fixture.rows.filter((r) => r.level === "source_group").map((r) => r.id).sort());
  assert.deepEqual(splitNext(fixture, ["Enterprise"]), ["Enterprise", "Mid-Market", "SMB"]);
});

test("the path: the segment chip alone at rest, with the highlighter on it", () => {
  assert.deepEqual(drillChips(fixture, []), [{ id: null, label: "Segment", last: true }]);
});

test("the path lists each open lane, the last chip is the one underlined, each lane's chip removes that lane", () => {
  const chips = drillChips(fixture, ["Enterprise", "Enterprise/Marketing"]);
  assert.deepEqual(chips, [
    { id: null, label: "Segment", last: false },
    { id: "Enterprise", label: "Enterprise by source group", last: false },
    { id: "Enterprise/Marketing", label: "Enterprise, Marketing by source", last: true },
  ]);
});

test("the path skips lanes that are open but hidden under a closed parent", () => {
  assert.deepEqual(drillChips(fixture, ["Enterprise/Marketing"]).map((c) => c.label), ["Segment"]);
});

// ---- state in the URL hash ----------------------------------------------------------------------

const rest = { lanes: [], cell: null, period: "full", all: false, view: "funnel", deals: emptyDeals(), chart: "monthly", hierarchy: "segment", dims: ["segment", "source_group", "source"], order: [], filters: {} };

test("a lane's slug is letters and digits only", () => {
  assert.equal(slug("Mid-Market"), "midmarket");
  assert.equal(slug("Enterprise/Marketing"), "enterprisemarketing");
  assert.equal(slug("win_rate"), "winrate");
  const slugs = fixture.rows.map((r) => slug(r.id));
  assert.equal(new Set(slugs).size, slugs.length);
});

test("the grid at rest has an empty hash", () => {
  assert.equal(encodeHash(rest, fixture), "");
  assert.deepEqual(decodeHash("", fixture), rest);
  assert.deepEqual(decodeHash("#", fixture), rest);
});

test("lanes and the open cell are a plain name", () => {
  const state = { ...rest, lanes: ["Enterprise", "Enterprise/Marketing"], cell: { row: "Enterprise/Marketing", stage: "win_rate" } };
  const hash = encodeHash(state, fixture);
  assert.equal(hash, "lanes-enterprise-enterprisemarketing-cell-enterprisemarketing-winrate");
  assert.deepEqual(decodeHash(`#${hash}`, fixture), state);
});

test("period, columns and view round-trip", () => {
  const state = { ...rest, lanes: ["SMB"], cell: { row: "total", stage: "bookings" }, period: "todate", all: true, view: "funnel" };
  const hash = encodeHash(state, fixture);
  assert.match(hash, /^[a-z0-9-]+$/);
  assert.deepEqual(decodeHash(hash, fixture), state);
  for (const view of ["deals", "assumptions", "checks"]) {
    assert.deepEqual(decodeHash(encodeHash({ ...rest, view }, fixture), fixture), { ...rest, view });
  }
  assert.equal(encodeHash({ ...rest, view: "deals" }, fixture), "deals");
});

test("whatever is in the hash, decoding gives a usable state", () => {
  for (const junk of ["lanes-nope-smb", "cell-smb", "cell-smb-nope", "cell-nope-bookings", "%3Cscript%3E", "lanes", "a-b-c", "../x", "lanes-enterprisemarketing"]) {
    const s = decodeHash(junk, fixture);
    assert.ok(Array.isArray(s.lanes) && ["full", "todate"].includes(s.period), junk);
    assert.ok(s.cell === null || (fixture.rows.some((r) => r.id === s.cell.row) && fixture.stages.some((x) => x.id === s.cell.stage)), junk);
  }
  assert.deepEqual(decodeHash("lanes-nope-smb", fixture).lanes, ["SMB"]);
  assert.equal(decodeHash("cell-smb", fixture).cell, null);
});

test("an open cell opens its lane's ancestors so it can be seen", () => {
  const s = decodeHash("cell-enterprisemarketingabm-bookings", fixture);
  assert.deepEqual(s.cell, { row: "Enterprise/Marketing/ABM", stage: "bookings" });
  assert.deepEqual(s.lanes, ["Enterprise", "Enterprise/Marketing"]);
});

// ---- which drawer a cell opens ------------------------------------------------------------------

const known = { evidence: new Set(["win_rate|segment=Enterprise;source.group=Marketing"]), grid: new Set(["Total", "Enterprise", "Mid-Market", "SMB"]) };
const rowOf = (id) => fixture.rows.find((r) => r.id === id);

test("a cell that is a plan assumption opens its evidence", () => {
  assert.deepEqual(drawerFor(rowOf("Enterprise/Marketing"), "win_rate", known), { kind: "item", id: "win_rate|segment=Enterprise;source.group=Marketing" });
});

test("every volume and money cell opens the series drawer; a rate opens its evidence or its figures", () => {
  for (const id of ["mqls", "opportunities_created", "won_deals", "average_deal", "bookings"]) {
    assert.deepEqual(drawerFor(rowOf("Enterprise"), id, known), { kind: "series" }, id);
    assert.deepEqual(drawerFor(rowOf("Enterprise/Marketing/ABM"), id, known), { kind: "series" }, id);
  }
  assert.deepEqual(drawerFor(rowOf("Enterprise/Marketing"), "win_rate", known), { kind: "item", id: "win_rate|segment=Enterprise;source.group=Marketing" });
  assert.deepEqual(drawerFor(rowOf("Mid-Market/Marketing"), "win_rate", { ...known, evidence: new Set() }), { kind: "figures" });
});

test("a row says which segment and sources its records belong to", () => {
  assert.deepEqual(rowScope(fixture, rowOf("Enterprise")), { segment: "Enterprise", crumb: "Enterprise", sources: null });
  assert.deepEqual(rowScope(fixture, rowOf("total")), { segment: "Total", crumb: "", sources: null });
  const group = rowScope(fixture, rowOf("Enterprise/Marketing"));
  assert.equal(group.crumb, "Enterprise › Marketing");
  assert.deepEqual(group.sources, fixture.rows.filter((r) => r.parent === "Enterprise/Marketing").map((r) => r.label));
  assert.deepEqual(rowScope(fixture, rowOf("Enterprise/Marketing/ABM")), { segment: "Enterprise", crumb: "Enterprise › Marketing › ABM", sources: ["ABM"] });
});

// ---- the one sentence -----------------------------------------------------------------------------

test("the sentence gives the forecast, the plan and how far behind or ahead", () => {
  assert.equal(
    headline(fixture, "full"),
    "Bookings: $12.20M forecast vs $13.57M plan, 10% behind",
  );
});

test("to date it reads the actuals against the plan to date", () => {
  assert.equal(
    headline(fixture, "todate"),
    "Bookings to date: $5.82M actual vs $5.25M plan, 11% ahead",
  );
});

test("with no plan the sentence says only what is booked, and that no plan is stated", () => {
  const bare = structuredClone(fixture);
  for (const r of bare.rows) r.cells.bookings.plan = r.cells.bookings.plan_to_date = null;
  assert.equal(headline(bare, "full"), "Bookings: $12.20M forecast, no annual plan");
});

// ---- the fixture itself ---------------------------------------------------------------------------

test("the fixture is shaped as the spec says, and its segments add up to the total", () => {
  assert.deepEqual(fixture.stages.map((s) => s.id), ["mqls", "mql_to_opportunity", "opportunities_created", "win_rate", "sales_cycle_median", "won_deals", "average_deal", "bookings"]);
  const byId = new Map(fixture.rows.map((r) => [r.id, r]));
  for (const r of fixture.rows) {
    assert.ok(r.parent === null || byId.has(r.parent), r.id);
    assert.deepEqual(Object.keys(r.cells), fixture.stages.map((s) => s.id), r.id);
  }
  // the segments make the total; Enterprise's source groups make Enterprise. (The spike's source groups under
  // Mid-Market and SMB fall a little short of their segments: some deals carry no source group.)
  for (const [parent, stageId, field] of [["total", "bookings", "actual"], ["total", "bookings", "forecast"], ["total", "won_deals", "actual"], ["Enterprise", "bookings", "actual"], ["Enterprise", "won_deals", "actual"]]) {
    const kids = fixture.rows.filter((r) => r.parent === parent);
    const sum = kids.reduce((a, k) => a + k.cells[stageId][field], 0);
    assert.ok(Math.abs(sum - byId.get(parent).cells[stageId][field]) <= 1, `${parent} ${stageId} ${field}`);
  }
});

// ---- the real document's funnel -------------------------------------------------------------------

const doc = JSON.parse(readFileSync(new URL("./data/demand_limited_1.json", import.meta.url)));
const real = doc.funnel;

test("the real funnel: every lane has a parent, a unique slug and a cell for every stage", () => {
  const byId = new Map(real.rows.map((r) => [r.id, r]));
  assert.equal(new Set(real.rows.map((r) => slug(r.id))).size, real.rows.length);
  for (const r of real.rows) {
    assert.ok(r.parent === null || byId.has(r.parent), r.id);
    assert.deepEqual(Object.keys(r.cells), real.stages.map((s) => s.id), r.id);
  }
});

test("the real funnel: every lane opens, and every state round-trips through the hash", () => {
  for (const hierarchy of ["segment", "source_group", "source_group-source-segment", "source-segment", "segment-source"]) {
    const dims = ORDERS[hierarchy];
    const view = hierarchyView(real, hierarchy, dims.length);
    const all = view.rows.filter((r) => r.level !== "total").map((r) => r.id);
    const order = view.rows.map((r) => r.id);
    const open = splitNext(view, splitNext(view, [])).sort((a, b) => order.indexOf(a) - order.indexOf(b));
    const leaf = view.rows.find((r) => r.level !== "total" && r.parent !== view.rows[0].id).id;
    const state = { ...rest, hierarchy, dims, lanes: open, cell: { row: leaf, stage: "win_rate" } };
    assert.deepEqual(decodeHash(encodeHash(state, real), real), state);
    assert.equal(funnelRows(view, all).length, view.rows.length);
    for (const r of view.rows.filter((x) => x.level !== "total" && view.rows.some((c) => c.parent === x.id))) {
      assert.ok(funnelRows(view, [r.parent === view.rows[0].id ? r.id : r.parent, r.id]).some((x) => x.id === r.id && x.expandable), r.id);
    }
  }
});

test("the real funnel: every cell opens a drawer the document can fill", () => {
  const known = { evidence: new Set([...Object.keys(doc.evidence_by_item), ...Object.keys(doc.scenario_by_item)]), grid: new Set(Object.keys(doc.grid)) };
  for (const row of real.rows) {
    for (const s of real.stages) {
      const d = drawerFor(row, s.id, known);
      if (d.kind === "item") assert.ok(itemDrawer(doc, d.id), `${row.id} ${s.id}`);
      for (const period of ["full", "todate"]) {
        assert.ok(cellFigures(row.cells[s.id], s, period, row.level).text, `${row.id} ${s.id}`);
        assert.ok(figuresDrawer(real, row, s, period).boxes.length, `${row.id} ${s.id}`);
        assert.ok(cellTitle(real, row, s, period).length >= 2, `${row.id} ${s.id}`);
      }
    }
  }
});

test("the real funnel: the sentence reads from the document", () => {
  const text = headline(real, "full");
  assert.match(text, /^Bookings: \$12\.20M forecast vs \$13\.57M plan, 10% behind$/);
  assert.match(headline(real, "todate"), /^Bookings to date: \$5\.82M actual vs \$5\.25M plan, 11% ahead$/);
});

// ---- the deals page and the chart choice in the hash --------------------------------------------

const dealsState = (over) => ({ ...emptyDeals(), ...over });
const filt = (over) => ({ ...emptyFilters(), ...over });

test("deals filters, tab and sort sit in the hash beside the rest, and round-trip", () => {
  const state = {
    ...rest,
    view: "deals",
    lanes: ["Enterprise"],
    deals: dealsState({ tab: "open", filters: filt({ stage: ["proposal"], band: ["10to50k"], q: "0062" }), sort: { key: "age", dir: "asc" } }),
  };
  const hash = encodeHash(state, fixture);
  assert.equal(hash, "deals-lanes-enterprise-stage-proposal-amount-10to50k-find-0062-sort-age-asc");
  assert.match(hash, /^[a-z0-9-]+$/);
  assert.deepEqual(decodeHash(`#${hash}`, fixture), state);
});

test("an older segment table word is the page filter's word now", () => {
  const state = decodeHash("deals-segment-enterprise", real);
  assert.deepEqual(state.filters, { segment: ["Enterprise"] });
  assert.deepEqual(state.deals.filters.segment, []);
  assert.equal(encodeHash(state, real), "deals-open-filter-segment-enterprise");
});

test("the Deals page ignores the funnel's open lanes: they are drill state, kept for the way back, never a filter", () => {
  const s = decodeHash("deals-lanes-enterprise", fixture);
  assert.equal(s.view, "deals");
  assert.deepEqual(s.lanes, ["Enterprise"]);
  assert.deepEqual(s.deals, emptyDeals());
  assert.equal(encodeHash(s, fixture), "deals-lanes-enterprise");
});

test("the chart choice is one word and only when it is not the default", () => {
  const state = { ...rest, cell: { row: "Enterprise", stage: "bookings" }, chart: "cumulative", lanes: ["Enterprise"] };
  const hash = encodeHash(state, fixture);
  assert.equal(hash, "lanes-enterprise-cell-enterprise-bookings-cumulative");
  assert.deepEqual(decodeHash(hash, fixture), state);
  assert.equal(decodeHash("", fixture).chart, "monthly");
});

test("every hash that worked before still reads the same", () => {
  const s = decodeHash("deals-lanes-enterprise-enterprisemarketing-cell-enterprisemarketing-winrate-todate-columns", fixture);
  assert.equal(s.view, "deals");
  assert.deepEqual(s.lanes, ["Enterprise", "Enterprise/Marketing"]);
  assert.deepEqual(s.cell, { row: "Enterprise/Marketing", stage: "win_rate" });
  assert.equal(s.period, "todate");
  assert.equal(s.all, true);
  assert.deepEqual(s.deals, emptyDeals());
});

test("deals words in a hash that has no deals view are still read, and junk stays harmless", () => {
  for (const junk of ["sort-closed", "open-sort-zzz-up", "segment", "find", "deals-source", "lanes-source-paid", "cumulative-cumulative"]) {
    const s = decodeHash(junk, fixture);
    assert.ok(["monthly", "cumulative"].includes(s.chart) && ["closed", "open", "build"].includes(s.deals.tab), junk);
  }
});

// ---- the period ------------------------------------------------------------------------------------

const segView = hierarchyView(real);
const P = (id) => resolvePeriod(real.window, id);
const realRow = (id) => segView.rows.find((r) => r.id === id);
const realStage = (id) => real.stages.find((s) => s.id === id);
const money = (n) => (n >= 1e8 ? `$${(n / 1e8).toFixed(2)}M` : `$${Math.round(n / 1e5) / 10}M`);

test("a closed quarter: the figure is its actual against its plan, all solid", () => {
  const row = realRow("Enterprise");
  const f = cellFigures(row.cells.won_deals, realStage("won_deals"), P("q2"), row.level, row.cells);
  const m = row.cells.won_deals.monthly;
  const actual = m[3].actual + m[4].actual + m[5].actual;
  const plan = m[3].plan + m[4].plan + m[5].plan;
  assert.equal(f.text, String(actual));
  assert.equal(f.bar.hatch, 0);
  assert.equal(f.bar.solid, Math.round(Math.min(100, (actual / plan) * 100) * 10) / 10);
  assert.equal(f.fy, false);
});

test("a quarter ahead: the figure is the forecast, the bar is hatched only", () => {
  const row = realRow("Mid-Market");
  const f = cellFigures(row.cells.bookings, realStage("bookings"), P("q3"), row.level, row.cells);
  const m = row.cells.bookings.monthly;
  const forecast = m[6].forecast + m[7].forecast + m[8].forecast;
  assert.equal(f.text, money(forecast));
  assert.equal(f.bar.solid, 0);
  assert.ok(f.bar.hatch > 0);
  assert.equal(f.left, "Forecast");
});

test("a rate in a sub-year period keeps the year's figure, marked as a full-year figure", () => {
  const row = realRow("Enterprise/Marketing");
  const q = cellFigures(row.cells.win_rate, realStage("win_rate"), P("q2"), row.level, row.cells);
  const y = cellFigures(row.cells.win_rate, realStage("win_rate"), "full", row.level, row.cells);
  assert.equal(q.text, y.text);
  assert.equal(q.fy, true);
  assert.equal(y.fy, false);
});

test("a period with no plan says so where the plan would be", () => {
  const row = realRow("Enterprise/Unknown");
  const f = cellFigures(row.cells.mqls, realStage("mqls"), P("q2"), row.level, row.cells);
  assert.notEqual(f.text, "–");
  assert.equal(f.right, "no plan");
  assert.equal(f.verdict, "none");
});

test("the sentence names the period it covers", () => {
  const q2 = headline(segView, P("q2"));
  assert.match(q2, /^Bookings in Q2: \$[\d.]+M actual vs \$[\d.]+M plan, \d+% (behind|ahead)$/);
  assert.match(headline(segView, P("q3")), /^Bookings in Q3: \$[\d.]+M forecast vs \$[\d.]+M plan, /);
  assert.match(headline(segView, P("202506")), /^Bookings in Jun 2025: /);
  assert.equal(headline(segView, P("full")), headline(segView, "full"));
  assert.equal(headline(segView, P("todate")), headline(segView, "todate"));
});

test("the hover lines and the drawer's boxes name the period", () => {
  const row = realRow("Enterprise");
  const lines = cellTitle(segView, row, realStage("won_deals"), P("q2"));
  assert.ok(lines.some((l) => /^Actual Q2 /.test(l)), lines.join("|"));
  assert.ok(lines.some((l) => /^Plan Q2 /.test(l)), lines.join("|"));
  const d = figuresDrawer(segView, row, realStage("won_deals"), P("q3"));
  assert.deepEqual(d.boxes.map((b) => b.label), ["Forecast", "Plan"]);
});

test("the hash carries the period and the row order", () => {
  const s = (hash) => decodeHash(hash, real);
  assert.equal(s("period-q2").period, "q2");
  assert.equal(s("period-202506").period, "202506");
  assert.equal(s("todate").period, "todate");
  assert.equal(s("period-nope").period, "full");
  assert.equal(encodeHash({ ...rest, period: "q2" }, real), "period-q2");
  assert.equal(encodeHash({ ...rest, period: "todate" }, real), "todate");
  assert.equal(s("rows-sourcegroup").hierarchy, "source_group");
  assert.equal(encodeHash({ ...rest, hierarchy: "source_group", dims: ORDERS.source_group }, real), "rows-sourcegroup");
  const state = { ...rest, hierarchy: "source_group", dims: ORDERS.source_group, lanes: ["group:Marketing"], period: "q3", cell: { row: "group:Marketing/Enterprise", stage: "bookings" } };
  const back = decodeHash(encodeHash(state, real), real);
  assert.equal(back.hierarchy, "source_group");
  assert.deepEqual(back.cell, state.cell);
  assert.deepEqual(back.lanes, ["group:Marketing"]);
  assert.equal(back.period, "q3");
});

test("in the source group order, lanes open from the group rows", () => {
  const view = hierarchyView(real, "source_group");
  const rows = funnelRows(view, ["group:Marketing"]).map((r) => r.id);
  assert.deepEqual(rows.slice(0, 3), ["group:total", "group:Marketing", "group:Marketing/Enterprise"]);
  assert.ok(!rows.includes("Enterprise"));
  assert.equal(funnelRows(view, []).length, 5);
});


test("the top rows of the source group order state win rate and cycle, and MQL to opportunity still says by source", () => {
  const grp = hierarchyView(real, "source_group");
  const top = grp.rows.find((r) => r.id === "group:Marketing");
  assert.equal(gridLevel(top), "group_top");
  assert.equal(gridLevel(realRow("Enterprise/Marketing")), "source_group");
  const f = (id) => cellFigures(top.cells[id], realStage(id), "full", gridLevel(top), top.cells);
  assert.match(f("win_rate").left, /^modeled, [\d,]+ deals$/);
  assert.match(f("sales_cycle_median").left, /^modeled, [\d,]+ deals$/);
  assert.equal(f("mql_to_opportunity").left, "by source");
});

test("rows are indented by how deep they sit, whichever order the grid is in", () => {
  const grp = hierarchyView(real, "source_group");
  const rows = funnelRows(grp, ["group:Marketing", "group:Marketing/Enterprise"]);
  const indent = (id) => rows.find((r) => r.id === id).indent;
  assert.deepEqual([indent("group:total"), indent("group:Marketing"), indent("group:Marketing/Enterprise"), indent("group:Marketing/Enterprise/Paid")], [0, 0, 1, 2]);
});

// ---- scope marks and the missing forecast --------------------------------------------------------------

const scoped = { excluded: ["Enterprise / Unknown", "Mid-Market / Unknown"], excluded_actual: 114, covered_lanes: 12, note: "The run does not forecast MQLs for Enterprise / Unknown, Mid-Market / Unknown; jargon the page must not show." };
const planScoped = { excluded: ["Enterprise / Unknown"], note: "The plan does not plan MQLs for Enterprise / Unknown." };

test("the scope text is built from the fields, in the page's words, never from the data's own note", () => {
  assert.equal(scopeText("forecast", scoped, stage("mqls")), "Excludes future MQLs with no source recorded. Their 114 to date are counted.");
  assert.equal(scopeText("plan", planScoped, stage("mqls")), "The plan has no MQLs with no source recorded.");
  assert.equal(scopeText("forecast", { ...scoped, covered_lanes: 0, excluded_actual: 3 }, stage("mqls")), "Not forecast: MQLs with no source recorded. Their 3 to date are counted.");
  assert.equal(scopeText("forecast", { excluded: ["SMB / Unknown"] }, stage("won_deals")), "Excludes future won deals with no source recorded.");
  assert.equal(scopeText("forecast", { excluded: ["Mid-Market / Events", "SMB / Paid"], excluded_actual: 7 }, stage("mqls")), "Excludes future MQLs for Mid-Market, Events and SMB, Paid. Their 7 to date are counted.");
  assert.equal(scopeText("plan", { excluded: ["Mid-Market / Events"] }, stage("bookings")), "The plan has no bookings for Mid-Market, Events.");
  assert.ok(!/run does not|jargon|Unknown/.test(scopeText("forecast", scoped, stage("mqls"))));
});

test("a forecast or plan with a scope carries its built text, for the tooltip", () => {
  const c = cell({ actual: 40, forecast: 120, plan: 100, plan_to_date: 50, plan_basis: "stated", forecast_scope: scoped, plan_scope: planScoped });
  const f = cellFigures(c, stage("mqls"), "full");
  assert.equal(f.forecastNote, "Excludes future MQLs with no source recorded. Their 114 to date are counted.");
  assert.equal(f.planNote, "The plan has no MQLs with no source recorded.");
  assert.equal(f.forecastSig, "Unknown");
  assert.equal(f.planSig, "Unknown");
  const none = cellFigures(cell({ actual: 40, forecast: 120, plan: 100, plan_basis: "stated" }), stage("won_deals"), "full");
  assert.equal(none.forecastNote, null);
  assert.equal(none.planNote, null);
  assert.equal(none.forecastSig, null);
});

test("a null scope is no mark", () => {
  const f = cellFigures(cell({ actual: 40, forecast: 120, plan: 100, plan_basis: "stated", forecast_scope: null, plan_scope: null }), stage("won_deals"), "full");
  assert.equal(f.forecastNote, null);
});

test("a scope is marked only where the figure it is about is shown", () => {
  const c = cell({ actual: 40, forecast: 120, plan: null, plan_basis: "absent", forecast_scope: scoped, plan_scope: planScoped });
  assert.equal(cellFigures(c, stage("mqls"), "full").planNote, null, "no plan, nothing to mark");
});

test("a leaf with no forecast says so, with the built text as its tooltip, as no plan is said", () => {
  const c = cell({ actual: 40, forecast: null, plan: 100, plan_basis: "stated", monthly_note: "the run has no forecast for 2025-08", forecast_scope: { excluded: ["SMB / Unknown"], excluded_actual: 73, covered_lanes: 0 } });
  const f = cellFigures(c, stage("mqls"), "full");
  assert.equal(f.left, "no forecast");
  assert.equal(f.noForecastNote, "Not forecast: MQLs with no source recorded. Their 73 to date are counted.");
  assert.equal(cellFigures(c, stage("mqls"), "todate").left, "no forecast");
  const bare = cellFigures(cell({ actual: 40, forecast: null, plan: 100, plan_basis: "stated", monthly_note: "the run has no forecast for 2025-08" }), stage("won_deals"), "full");
  assert.equal(bare.left, "no forecast");
  assert.equal(bare.noForecastNote, null, "the data's own note is jargon: no tooltip rather than that");
});

test("no forecast is not said for a closed quarter, where none is expected, nor for a rate", () => {
  const row = realRow("Enterprise");
  const q2 = cellFigures(row.cells.won_deals, realStage("won_deals"), P("q2"), row.level, row.cells);
  assert.equal(q2.left, "");
  const rate = cellFigures(cell({ modeled: 0.2, plan: 0.3, plan_basis: "stated" }), stage("win_rate"), "full");
  assert.notEqual(rate.left, "no forecast");
});

test("the drawer's boxes carry the built scope text, and one short line says it", () => {
  const row = { cells: { mqls: cell({ actual: 40, forecast: 120, plan: 100, plan_to_date: 50, plan_basis: "stated", forecast_scope: scoped }) }, level: "segment", id: "X", label: "X", parent: "total" };
  const grid = { rows: [{ id: "total", label: "Total", level: "total", parent: null, cells: {} }, row] };
  const d = figuresDrawer(grid, row, stage("mqls"), "full");
  assert.equal(d.boxes.find((b) => b.label === "Annual forecast").note, "Excludes future MQLs with no source recorded. Their 114 to date are counted.");
  assert.deepEqual(d.scopeNotes, ["No source: 114 to date"]);
  assert.ok(d.method.includes("Excludes future MQLs with no source recorded. Their 114 to date are counted"), "the sentence waits in the disclosure");
});

test("a column with the same exclusion in every row gets one mark in its header; a row that differs keeps its own", () => {
  const withScope = (forecast_scope, plan_scope = null) => ({ cells: { mqls: cell({ actual: 5, forecast: 9, plan: 8, plan_basis: "stated", forecast_scope, plan_scope }) } });
  const same = (n) => ({ excluded: [`Seg${n} / Unknown`], excluded_actual: n });
  const rows = [withScope(same(1), planScoped), withScope(same(2), planScoped), withScope({ excluded: ["Seg3 / Events"] }), withScope(null)];
  const col = columnScope(rows, stage("mqls"));
  assert.equal(col.forecast.sig, "Unknown");
  assert.equal(col.forecast.text, "Excludes future MQLs with no source recorded. Their counts to date are included.");
  assert.equal(col.plan.text, "The plan has no MQLs with no source recorded.");
  assert.equal(columnScope([withScope(null)], stage("mqls")).forecast, null);
  assert.equal(columnScope([], stage("mqls")).plan, null);
});

test("the legend names the period once, and leaves out what the period has none of", () => {
  assert.deepEqual(legendLabels(P("todate")), { period: null, actual: "Actual to date", forecast: "Forecast", plan: "Plan to date" });
  assert.deepEqual(legendLabels(P("full")), { period: null, actual: "Actual to date", forecast: "Annual forecast", plan: "Annual plan" });
  assert.deepEqual(legendLabels(P("q2")), { period: "Q2", actual: "Actual", forecast: null, plan: "Plan" });
  assert.deepEqual(legendLabels(P("202503")), { period: "Mar 2025", actual: "Actual", forecast: null, plan: "Plan" });
  assert.deepEqual(legendLabels(P("q3")), { period: "Q3", actual: null, forecast: "Forecast", plan: "Plan" });
  assert.deepEqual(legendLabels({ ...P("q2"), months: P("q2").months, closed: ["2025-05", "2025-06"], ahead: ["2025-07"], hasAhead: true }), { period: "Q2", actual: "Actual", forecast: "Forecast", plan: "Plan" });
  assert.deepEqual(legendLabels("full"), legendLabels(P("full")));
});

test("the total row is named for the row order: all segments, or all source groups", () => {
  const total = fixture.rows.find((r) => r.id === "total");
  assert.equal(totalLabel(total), "All segments");
  const byGroup = { ...total, id: "group:total", hierarchy: "source_group" };
  assert.equal(totalLabel(byGroup), "All source groups");
  assert.equal(figuresDrawer(fixture, byGroup, stage("mqls"), "full").crumb, "All source groups");
});

// ---- any order of the chips ----------------------------------------------------------------------------

const view = (hierarchy, depth = 3) => hierarchyView(real, hierarchy, depth);

test("the total row is named for the dimension on top", () => {
  const total = (h) => ({ ...fixture.rows[0], hierarchy: h });
  assert.equal(totalLabel(total("segment")), "All segments");
  assert.equal(totalLabel(total("segment-source")), "All segments");
  assert.equal(totalLabel(total("source_group")), "All source groups");
  assert.equal(totalLabel(total("source_group-source-segment")), "All source groups");
  assert.equal(totalLabel(total("source-segment")), "All sources");
});

test("rows that span segments state the modeled rate and cycle with their deals, and a thin leaf says why it is blank", () => {
  const bySource = view("source-segment");
  const top = bySource.rows.find((r) => r.id === "source-segment:Paid");
  assert.equal(gridLevel(top), "source_top");
  const f = (id) => cellFigures(top.cells[id], realStage(id), "full", gridLevel(top), top.cells);
  assert.deepEqual([f("win_rate").text, f("win_rate").left, f("win_rate").right], ["24.3%", "modeled, 943 deals", ""]);
  assert.deepEqual([f("sales_cycle_median").left, f("sales_cycle_median").right, f("sales_cycle_median").verdict], ["modeled, 943 deals", "", "none"]);
  assert.notEqual(f("mql_to_opportunity").text, "–");
  const under = bySource.rows.find((r) => r.id === "source-segment:Paid/Enterprise");
  assert.equal(gridLevel(under), "leaf");
  const thin = cellFigures(under.cells.win_rate, realStage("win_rate"), "full", gridLevel(under), under.cells);
  assert.deepEqual([thin.text, thin.left], ["–", under.cells.win_rate.modeled_note]);
  assert.equal(gridLevel(view("source_group-source-segment").rows.find((r) => r.id === "source_group-source-segment:Marketing")), "group_top");
  assert.equal(gridLevel(view("segment-source").rows.find((r) => r.id === "segment-source:Enterprise")), "segment");
});

test("a source's lane scope is that source, whichever level it sits at; a segment under it adds the segment", () => {
  const bySource = view("source-segment");
  const get = (id) => bySource.rows.find((r) => r.id === id);
  assert.deepEqual(rowScope(bySource, get("source-segment:Paid")), { segment: "Total", crumb: "Paid", sources: ["Paid"] });
  assert.deepEqual(rowScope(bySource, get("source-segment:Paid/Enterprise")), { segment: "Enterprise", crumb: "Paid › Enterprise", sources: ["Paid"] });
  const three = view("source_group-source-segment");
  const t = (id) => three.rows.find((r) => r.id === id);
  assert.equal(rowScope(three, t("source_group-source-segment:Marketing")).sources.includes("Paid"), true);
  assert.deepEqual(rowScope(three, t("source_group-source-segment:Marketing/Paid/SMB")), { segment: "SMB", crumb: "Marketing › Paid › SMB", sources: ["Paid"] });
  assert.deepEqual(rowScope(view("segment-source"), view("segment-source").rows.find((r) => r.id === "segment-source:Enterprise/Paid")), { segment: "Enterprise", crumb: "Enterprise › Paid", sources: ["Paid"] });
});

test("the hash writes the chosen order compactly, reads the old word, and writes nothing for the default", () => {
  const state = (hierarchy, dims, more = {}) => ({ ...rest, hierarchy, dims, ...more });
  assert.equal(encodeHash(state("segment", ORDERS.segment), real), "");
  assert.equal(encodeHash(state("source-segment", ["source", "segment"]), real), "rows-source-segment");
  assert.equal(encodeHash(state("segment-source", ["segment", "source"]), real), "rows-segment-source");
  assert.equal(encodeHash(state("source_group-source-segment", ["source_group", "source", "segment"]), real), "rows-group-source-segment");
  assert.equal(encodeHash(state("source_group", ["source_group"]), real), "rows-group");
  assert.equal(encodeHash(state("segment", ["segment"]), real), "rows-segment");
  assert.equal(encodeHash(state("source_group", ORDERS.source_group), real), "rows-sourcegroup");
  const s = decodeHash("rows-source-segment", real);
  assert.deepEqual([s.hierarchy, s.dims], ["source-segment", ["source", "segment"]]);
  const old = decodeHash("rows-sourcegroup-lanes-groupmarketing", real);
  assert.deepEqual([old.hierarchy, old.dims, old.lanes], ["source_group", ORDERS.source_group, ["group:Marketing"]]);
  assert.deepEqual(decodeHash("", real).dims, ORDERS.segment);
  assert.deepEqual(decodeHash("rows-source-group", real).dims, ["source"]);
});

test("lanes of a source first order are written without the order's prefix, and read back", () => {
  const st = { ...rest, hierarchy: "source-segment", dims: ["source", "segment"], lanes: ["source-segment:Paid", "source-segment:Events"], cell: { row: "source-segment:Paid/Enterprise", stage: "bookings" } };
  const hash = encodeHash(st, real);
  assert.equal(hash, "lanes-paid-events-cell-paidenterprise-bookings-rows-source-segment");
  assert.deepEqual(decodeHash(hash, real).lanes, ["source-segment:Paid", "source-segment:Events"]);
  assert.deepEqual(decodeHash(hash, real).cell, { row: "source-segment:Paid/Enterprise", stage: "bookings" });
});

test("a link on a deeper row than the chips show is cut back to the chips", () => {
  const s = decodeHash("rows-segment-source-lanes-enterprise-cell-enterprisepaid-bookings", real);
  assert.deepEqual(s.dims, ["segment", "source"]);
  assert.deepEqual(s.cell, { row: "segment-source:Enterprise/Paid", stage: "bookings" });
  const one = decodeHash("rows-source-lanes-paid", real);
  assert.deepEqual(one.lanes, []);
});

test("the rows part of the hash comes last, so a deals filter after it cannot be taken for a dimension", () => {
  const st = { ...rest, view: "deals", hierarchy: "source-segment", dims: ["source", "segment"], deals: { ...emptyDeals(), filters: { ...emptyDeals().filters, segment: ["smb"] } } };
  const hash = encodeHash(st, real);
  assert.ok(hash.endsWith("rows-source-segment"), hash);
  const back = decodeHash(hash, real);
  assert.deepEqual(back.dims, ["source", "segment"]);
  assert.deepEqual(back.filters.segment, ["SMB"]); // on Build, a segment table word is the page filter now
});

test("splitting the next level opens the shallowest closed lanes, in any order", () => {
  const v = view("source-segment");
  const one = splitNext(v, []);
  assert.equal(one.length, 8);
  assert.equal(splitNext(v, one).length, 8);
});

test("every lane of every order has a unique slug within its order", () => {
  for (const h of Object.keys(ORDERS)) {
    const v = view(h);
    const slugs = v.rows.filter((r) => r.level !== "total").map((r) => slug(r.id.replace(`${h}:`, "")));
    assert.equal(new Set(slugs).size, slugs.length, h);
  }
});

// ---- what an estimate stands on ------------------------------------------------------------------------

const SCOPE = {
  comparable: false,
  comparable_reason: "the plan states opportunities per MQL; the model's figure is a same-month flow ratio, so it is not a cohort",
  window: { offers_per_mql_months: ["2024-06", "2025-05"], offers_per_admission_months: ["2024-08", "2025-07"] },
  excluded: [{ lane: "Enterprise / Paid", reason: "no MQLs in the window: this lane's demand is not MQL-driven" }],
};
const rate = (over = {}) => cell({ modeled: 0.2158, basis: { count: 2483, noun: "MQLs" }, plan: 0.17, plan_to_date: 0.17, plan_basis: "stated", evidence_scope: SCOPE, ...over });

test("an estimate that does not compare with the plan shows no verdict, no bar and no percent, and says it is modeled", () => {
  const f = cellFigures(rate(), stage("mql_to_opportunity"), "full", "source_top");
  assert.deepEqual([f.verdict, f.bar, f.pct], ["none", null, ""]);
  assert.equal(f.left, "modeled, 2,483 MQLs");
  assert.equal(f.right, "plan 17%");
  assert.match(f.why, /same-month flow ratio/);
  assert.ok(f.text.startsWith("21.6") || f.text.startsWith("22"), f.text);
});

test("an estimate that can be set against the plan keeps its verdict and bar", () => {
  const f = cellFigures(rate({ evidence_scope: { ...SCOPE, comparable: null } }), stage("mql_to_opportunity"), "full", "source_top");
  assert.notEqual(f.verdict, "none");
  assert.ok(f.bar && f.pct);
  assert.equal(f.left, "2,483 MQLs");
  assert.equal(cellFigures(rate({ evidence_scope: null }), stage("mql_to_opportunity"), "full", "source_top").verdict, "ahead");
});

test("the hover and the drawer say, in plain words, what the estimate leaves out, the window and why it is not compared", () => {
  const row = { ...fixture.rows[1], cells: { ...fixture.rows[1].cells, mql_to_opportunity: rate() } };
  const lines = cellTitle(fixture, row, stage("mql_to_opportunity"), "full");
  assert.ok(lines.includes("Not compared with the plan: the plan states opportunities per MQL; the model's figure is a same-month flow ratio, so it is not a cohort"), lines.join("|"));
  assert.ok(lines.includes("Leaves out Enterprise, Paid (no MQLs in the window: this lane's demand is not MQL-driven)."), lines.join("|"));
  assert.ok(lines.includes("Estimated from MQLs and offers 2024-06 to 2025-05, and admissions 2024-08 to 2025-07."), lines.join("|"));
  assert.ok(!lines.some((l) => /evidence|engine|mql_to_opportunity|lane/.test(l.replace("this lane's demand", ""))), lines.join("|"));
  const d = figuresDrawer(fixture, row, stage("mql_to_opportunity"), "full");
  assert.ok(d.notes.includes("Leaves out Enterprise, Paid (no MQLs in the window: this lane's demand is not MQL-driven)"));
  assert.ok(d.notes.some((n) => n.startsWith("Not compared with the plan:")));
});

test("a window of deals reads as a window of deals", () => {
  const row = { ...fixture.rows[1], cells: { ...fixture.rows[1].cells, win_rate: rate({ evidence_scope: { comparable: null, comparable_reason: null, window: { created_after: "2023-07-31", created_through: "2025-07-21" }, excluded: [] } }) } };
  assert.ok(cellTitle(fixture, row, stage("win_rate"), "full").includes("Estimated from deals created 2023-07-31 to 2025-07-21."));
});

// ---- where an estimate is stated, from the order the grid is in ------------------------------------------

const rowIn = (view, id) => view.rows.find((r) => r.id === id);

test("the hint to find a rate is built from the rows this order can reach, and says so where none reaches it", () => {
  const dims = (h) => ORDERS[h];
  const hint = (h, id, st, d = dims(h)) => hintFor(rowIn(view(h), id), st, d);
  for (const [h, id] of [["segment", "total"], ["segment", "Enterprise"], ["source_group", "group:Marketing"], ["segment-source", "segment-source:Enterprise"], ["source-segment", "source-segment:Paid"], ["source_group-source-segment", "source_group-source-segment:total"]]) {
    assert.equal(hint(h, id, "win_rate"), "", `${id} win rate`);
    assert.equal(hint(h, id, "sales_cycle_median"), "", `${id} cycle`);
  }
  assert.equal(hint("segment", "Enterprise", "mql_to_opportunity"), "stated by source");
  assert.equal(hint("source-segment", "source-segment:Paid", "mql_to_opportunity"), "");
  assert.equal(hint("source-segment", "source-segment:total", "mql_to_opportunity"), "by source");
  assert.equal(hint("source_group-source-segment", "source_group-source-segment:Marketing", "mql_to_opportunity"), "by source");
  assert.equal(hint("source-segment", "source-segment:Paid/Enterprise", "mql_to_opportunity"), "");
});

test("the hint follows the chips in use: a grain no shown row reaches is only said to be stated", () => {
  assert.equal(hintFor(rowIn(view("segment", 1), "Enterprise"), "mql_to_opportunity", ["segment"]), "stated by source");
  assert.equal(hintFor(rowIn(view("source-segment", 2), "source-segment:total"), "mql_to_opportunity", ["source", "segment"]), "by source");
});

// ---- a parent whose plan is not the sum of the plans beneath it ----------------------------------------

test("a stated target above implied plans says so, in words for the order the grid is in", () => {
  const seg = view("segment-source", 2);
  assert.equal(planSumNote(seg, rowIn(seg, "segment-source:Enterprise"), "bookings"), "Stated segment target. It is not the sum of the plans beneath, which are implied by the plan's inputs.");
  const src = view("source-segment", 2);
  assert.equal(planSumNote(src, rowIn(src, "source-segment:total"), "won_deals"), "Sum of the stated lines. It is not the sum of the plans beneath, which are implied by the plan's inputs.");
  assert.equal(planSumNote(src, rowIn(src, "source-segment:Paid"), "bookings"), null);
  assert.equal(planSumNote(src, rowIn(src, "source-segment:total"), "win_rate"), null);
  const old = view("segment");
  assert.equal(planSumNote(old, rowIn(old, "Enterprise"), "bookings"), "Stated segment target. It is not the sum of the plans beneath, which are implied by the plan's inputs.");
  assert.equal(planSumNote(old, rowIn(old, "Enterprise/Marketing"), "bookings"), null);
  assert.equal(planSumNote(view("segment", 1), rowIn(view("segment", 1), "Enterprise"), "bookings"), null);
});

test("the rows carry that note for the stage, and the hover and the drawer repeat it", () => {
  const seg = view("segment-source", 2);
  const rows = funnelRows(seg, []);
  const e = rows.find((r) => r.id === "segment-source:Enterprise");
  assert.match(e.planNotes.bookings, /^Stated segment target/);
  assert.equal(e.planNotes.mqls ?? null, null);
  assert.ok(cellTitle(seg, e, realStage("bookings"), "full").some((l) => l.startsWith("Stated segment target.")));
  const drawer = figuresDrawer(seg, e, realStage("bookings"), "full");
  assert.ok(drawer.notes.includes("Stated target"), "a short label beside the figures");
  assert.ok(drawer.method.some((l) => l.startsWith("Stated segment target. It is not the sum of the plans beneath")), "the sentence in the disclosure");
});


// ---- win rate and sales cycle at every row ------------------------------------------------------------

const agg = (over = {}) => ({ deals: 296, won: 62, lost: 214, unresolved: 20, single: false, window: { created_after: "2023-07-31", created_through: "2025-07-21", recency_months: 24 }, floor: { deals: 30, won: null }, left_out: null, lanes: [{ lane: "Mid-Market / Paid", deals: 296, value: 0.245 }], ...over });
const lanesCell = (over = {}) => cell({ modeled: 0.245, basis: { count: 296, noun: "deals" }, plan_note: "no plan at this level of detail", aggregate: agg(), ...over });

test("a rate built from lanes shows the value, its deals and no plan at this grain, with no percent, verdict or bar", () => {
  const f = cellFigures(lanesCell(), stage("win_rate"), "full", "source");
  assert.deepEqual([f.text, f.left, f.right, f.pct, f.verdict, f.bar], ["24.5%", "modeled, 296 deals", "", "", "none", null]);
});

test("a blank built from lanes says why in the cell and shows no hint to look elsewhere", () => {
  const blank = lanesCell({ modeled: null, basis: null, modeled_note: "Too few deals for an estimate: 14 of the 30 needed", aggregate: agg({ deals: 14 }) });
  const f = cellFigures(blank, stage("win_rate"), "full", "source", null, "by segment");
  assert.deepEqual([f.text, f.left, f.right, f.why], ["–", "Too few deals for an estimate: 14 of the 30 needed", "", "Too few deals for an estimate: 14 of the 30 needed"]);
});

test("the tooltip gives the counts, says what the figure is in plain words and never calls an average a median", () => {
  const row = { ...fixture.rows[1], cells: { ...fixture.rows[1].cells, sales_cycle_median: lanesCell({ modeled: 76, aggregate: agg() }) } };
  const lines = cellTitle(fixture, row, stage("sales_cycle_median"), "full");
  assert.ok(lines.includes("296 deals: 62 won, 214 lost, 20 unresolved"));
  assert.ok(lines.includes("Average of the modeled median cycles of the sources in this row, weighted by deals"));
  assert.ok(lines.includes("No plan at this level of detail"));
  const one = { ...row, cells: { ...row.cells, sales_cycle_median: lanesCell({ modeled: 76, aggregate: agg({ single: true }) }) } };
  assert.ok(cellTitle(fixture, one, stage("sales_cycle_median"), "full").includes("Modeled median cycle of this source"));
});

test("a row that includes deals with no source says how many are left out", () => {
  const row = { ...fixture.rows[1], cells: { ...fixture.rows[1].cells, win_rate: lanesCell({ aggregate: agg({ left_out: { deals: 14, lanes: ["Alpha / Unknown"] } }) }) } };
  assert.ok(cellTitle(fixture, row, stage("win_rate"), "full").includes("14 deals with no source are left out"));
  assert.ok(figuresDrawer(fixture, row, stage("win_rate"), "full").notes.includes("14 deals with no source are left out"));
});

test("the drawer says how the figure is made and lists the sources with their deals and values", () => {
  const row = { ...fixture.rows[1], cells: { ...fixture.rows[1].cells, win_rate: lanesCell({ aggregate: agg({ lanes: [{ lane: "Mid-Market / Paid", deals: 200, value: 0.2 }, { lane: "Mid-Market / ABM", deals: 96, value: 0.3 }, { lane: "Mid-Market / Partner", deals: 0, value: 0.25 }] }) }) } };  // a source with no deals borrows its segment and is not listed
  const d = figuresDrawer(fixture, row, stage("win_rate"), "full");
  assert.ok(d.method.some((n) => n.startsWith("Built from deals created after 2023-07-31 and through 2025-07-21, with deals still open counted as undecided")));
  assert.ok(d.method.includes("Estimates for sources with few deals also use segment and company history"));
  assert.deepEqual(d.lanes, { title: "Sources in this row", head: ["Source", "Deals", "Win rate"], rows: [["Mid-Market / Paid", "200", "20%"], ["Mid-Market / ABM", "96", "30%"]] });
  assert.deepEqual(d.boxes.at(-1), { label: "Annual plan", text: "No plan at this level of detail", absent: true });
  assert.equal(figuresDrawer(fixture, fixture.rows[1], stage("win_rate"), "full").lanes, null);
});

test("MQL to opportunity keeps its hint and the rows' other cells are untouched", () => {
  const f = cellFigures(cell({ modeled_note: "the engine states MQL to opportunity only per source" }), stage("mql_to_opportunity"), "full", "segment", null, "stated by source");
  assert.equal(f.left, "stated by source");
});

test("the real funnel: every win rate and cycle cell is a figure with its deals, the plan's own cell as before, or a blank with its reason", () => {
  const floors = real.evidence_floors;
  assert.deepEqual(floors, { deals: 30, won_deals_for_cycle: 5 });
  const n = (x) => x.toLocaleString("en-US");
  let filled = 0;
  let blank = 0;
  for (const r of real.rows) {
    for (const id of ["win_rate", "sales_cycle_median"]) {
      const c = r.cells[id];
      const f = cellFigures(c, realStage(id), "full", gridLevel(r), r.cells, hintFor(r, id, ORDERS[r.hierarchy]));
      if (c.aggregate) {
        assert.equal(c.plan, null, `${r.id} ${id}`);
        if (c.modeled === null) {
          blank++;
          assert.equal(f.text, "–");
          assert.ok(f.left && f.left === c.modeled_note, `${r.id} ${id} blank without its reason`);
          assert.ok(c.aggregate.deals < floors.deals || c.aggregate.left_out?.deals > 0 || (id === "sales_cycle_median" && c.aggregate.won < floors.won_deals_for_cycle), `${r.id} ${id} blank above the floor`);
        } else {
          filled++;
          assert.equal(f.left, `modeled, ${n(c.aggregate.deals)} deals`);
          assert.deepEqual([f.right, f.pct, f.verdict, f.bar], ["", "", "none", null]);
          assert.ok(c.aggregate.deals >= floors.deals && c.basis.count === c.aggregate.deals, `${r.id} ${id} filled below the floor`);
        }
      } else {
        assert.ok(!f.left.startsWith("modeled, ") || c.evidence_scope?.comparable === false, `${r.id} ${id}`);
      }
    }
  }
  assert.ok(filled > 150 && blank > 20);
});

test("the real funnel: the page can add the exported lanes up to the figure a row states, in every order", () => {
  const lanes = real.lanes;
  assert.equal(lanes.length, 24);
  const byId = new Map(real.rows.map((r) => [r.id, r]));
  const path = (r) => { const out = {}; for (let x = r; x; x = byId.get(x.parent)) out[x.level] = x.label; return out; };
  for (const r of real.rows) {
    const c = r.cells.win_rate;
    if (!c.aggregate || c.modeled === null) continue;
    const dims = path(r);
    const mine = lanes.filter((l) => l.win !== null && (!dims.segment || l.segment === dims.segment) && (!dims.source || l.source === dims.source) && (!dims.source_group || dims.source || l.source_group === dims.source_group));
    const deals = mine.reduce((t, l) => t + l.deals, 0);
    assert.equal(deals, c.aggregate.deals, r.id);
    assert.ok(Math.abs(mine.reduce((t, l) => t + l.win * l.deals, 0) / deals - c.modeled) < 1e-9, r.id);
  }
});

// ---- a modeled figure is a historical estimate, whatever the period ------------------------------------------

test("an estimate built from lanes carries no full-year badge in any period, and says it does not change with the period", () => {
  const c = lanesCell();
  for (const id of ["full", "todate", "q2", "may"]) {
    const period = ["full", "todate"].includes(id) ? id : P(id);
    const f = cellFigures(c, stage("win_rate"), period, "source");
    assert.equal(f.fy, false, id);
    const row = { ...fixture.rows[1], cells: { ...fixture.rows[1].cells, win_rate: c } };
    const lines = cellTitle(fixture, row, stage("win_rate"), period);
    assert.ok(lines.includes("Historical model estimate that does not change with the period"), id);
    assert.ok(!lines.some((l) => l.startsWith("A full-year figure")), id);
    assert.ok(lines.includes("Deals created after 2023-07-31 and through 2025-07-21"), id);
    const d = figuresDrawer(fixture, row, stage("win_rate"), period);
    assert.ok(d.notes.includes("Historical model estimate that does not change with the period"), id);
    assert.ok(d.method.some((n) => n.startsWith("Built from deals created after 2023-07-31 and through 2025-07-21")), id);
    assert.ok(!d.notes.concat(d.method).some((n) => /24 months to/.test(n)), id);
  }
});

test("a plan-stated rate keeps its full-year treatment in a month view", () => {
  const stated = cell({ modeled: 0.133, plan: 0.28, plan_basis: "stated", basis: { count: 56, noun: "deals" }, evidence_id: "win_rate|x" });
  const f = cellFigures(stated, stage("win_rate"), P("q2"), "source_group");
  assert.equal(f.fy, true);
  const row = { ...fixture.rows[1], cells: { ...fixture.rows[1].cells, win_rate: stated } };
  const lines = cellTitle(fixture, row, stage("win_rate"), P("q2"));
  assert.ok(lines.includes("A full-year figure with no monthly values"));
  assert.ok(!lines.includes("Historical model estimate that does not change with the period"));
});

// ---- filters in the hash, the sentence and the total's name -------------------------------------------------------

const enc = (state) => encodeHash({ lanes: [], cell: null, period: "full", all: false, view: "funnel", ...state }, real);

test("filters are written after the other words and before the row split; none writes nothing", () => {
  assert.equal(enc({}), "");
  assert.equal(enc({ filters: {} }), "");
  assert.equal(enc({ filters: { segment: ["Enterprise", "SMB"] } }), "filter-segment-enterprise+smb");
  assert.equal(enc({ filters: { segment: ["SMB"], source: ["Paid"] }, period: "q2", all: true }), "period-q2-columns-filter-segment-smb-source-paid");
  assert.equal(enc({ filters: { source: ["Paid"] }, hierarchy: "source-segment", dims: ["source", "segment"] }), "filter-source-paid-rows-source-segment");
  assert.equal(enc({ filters: { segment: ["Enterprise", "Mid-Market", "SMB"] } }), "");
});

test("filters read back, with the period, the open lanes, the open cell and the row split", () => {
  const hash = enc({ filters: { segment: ["Enterprise", "SMB"], source_group: ["Marketing"] }, period: "q2", lanes: ["segment-source:SMB"], cell: { row: "segment-source:SMB", stage: "bookings" }, dims: ["segment", "source"], hierarchy: "segment-source" });
  const s = decodeHash(hash, real);
  assert.deepEqual(s.filters, { segment: ["Enterprise", "SMB"], source_group: ["Marketing"] });
  assert.equal(s.period, "q2");
  assert.deepEqual(s.dims, ["segment", "source"]);
  assert.deepEqual(s.lanes, ["segment-source:SMB"]);
  assert.deepEqual(s.cell, { row: "segment-source:SMB", stage: "bookings" });
  assert.equal(enc({ ...s, view: "funnel" }), hash);
  assert.deepEqual(decodeHash("", real).filters, {});
});

test("old links still read as they did, and filter words beside deals words are kept apart", () => {
  for (const old of ["lanes-enterprise-cell-enterprise-bookings-todate", "rows-sourcegroup", "period-q2-columns-rows-source-segment"]) {
    assert.deepEqual(decodeHash(old, real).filters, {}, old);
  }
  const both = decodeHash("deals-segment-enterprise-filter-source-paid", real);
  assert.deepEqual(both.filters, { segment: ["Enterprise"], source: ["Paid"] });
  assert.equal(both.deals.filters.segment.join(), "");
});

test("stale or unknown values in a link are ignored and drop out of the address", () => {
  const s = decodeHash("filter-segment-enterprise+nowhere-source-nothing-period-q2", real);
  assert.deepEqual(s.filters, { segment: ["Enterprise"] });
  assert.equal(enc(s), "period-q2-filter-segment-enterprise");
  assert.deepEqual(decodeHash("filter-segment-enterprise+midmarket+smb", real).filters, {});
});

test("a lane, a cell or a sibling order whose row the filter leaves out is dropped; the ones that remain stay", () => {
  const s = decodeHash("lanes-enterprise-smb-order-smb-enterprise-cell-smb-bookings-filter-segment-enterprise", real);
  assert.deepEqual(s.lanes, []); // Enterprise is the total there, not a row
  assert.equal(s.cell, null);
  assert.deepEqual(s.order, []);
  const kept = decodeHash("lanes-enterprise-smb-order-smb-enterprise-filter-segment-enterprise+smb", real);
  assert.deepEqual(kept.lanes, ["Enterprise", "SMB"]);
  assert.deepEqual(kept.order, ["SMB", "Enterprise"]);
});

test("the total row of a selection is called Selected", () => {
  const view = filteredView(real, "segment", 1, { segment: ["Enterprise", "SMB"] });
  assert.equal(totalLabel(view.rows.find((r) => r.level === "total")), "Selected");
  assert.equal(totalLabel(real.rows.find((r) => r.level === "total")), "All segments");
});

test("the sentence says which selection it describes", () => {
  const f = { segment: ["Enterprise", "SMB"] };
  const view = filteredView(real, "segment", 1, f);
  const total = view.rows.find((r) => r.level === "total").cells.bookings;
  const held = total.forecast;
  const share = Math.abs(Math.round((held / total.plan - 1) * 100));
  const want = `Bookings for Enterprise or SMB: ${show(held, "cents")} forecast vs ${show(total.plan, "cents")} plan, ${share}% ${held < total.plan ? "behind" : "ahead"}`;
  assert.equal(headline(view, "full", selectionText(f)), want);
  assert.equal(headline(view, "full", ""), headline(view, "full", null));
  assert.ok(headline(view, resolvePeriod(real.window, "q2"), selectionText(f)).startsWith("Bookings for Enterprise or SMB in Q2:"));
});

test("the sentence says so when the selection has no plan", () => {
  const f = { segment: ["Enterprise", "Mid-Market"], source_group: ["Marketing", "Sales"] };
  const made = filteredView(real, "source_group", 1, f);
  const planless = (c) => ({ ...c, plan: null, plan_to_date: null, plan_basis: "absent", monthly: c.monthly.map((m) => ({ ...m, plan: null })) });
  const view = { ...made, rows: made.rows.map((r) => (r.level === "total" ? { ...r, cells: { ...r.cells, bookings: planless(r.cells.bookings) } } : r)) };
  assert.match(headline(view, "full", selectionText(f)), /^Bookings for Enterprise or Mid-Market · Marketing or Sales: \$[\d.]+M forecast, no annual plan for this selection$/);
  assert.match(headline(view, "todate", "x"), /^Bookings to date for x: \$[\d.]+M actual, no plan to date for this selection$/);
  const none = filteredView(real, "segment", 1, { source_group: ["Sales"], source: ["Paid"] });
  assert.equal(headline(none, "full", "Sales · Paid"), "No matching rows");
});

test("the sentence calls a plan stated only where it is: modeled at any source grain, as the Overview says", () => {
  const say = (f) => headline(filteredView(real, "segment", 1, f), "full", selectionText(f), f);
  assert.equal(headline(real, "full", null, {}), "Bookings: $12.20M forecast vs $13.57M plan, 10% behind");
  assert.equal(say({ segment: ["Enterprise"] }), "Bookings for Enterprise: $2.37M forecast vs $5.48M plan, 57% behind");
  assert.equal(say({ source_group: ["Marketing"] }), "Bookings for Marketing: $8.60M forecast vs $8.88M modeled plan, 3% behind");
  assert.equal(say({ source: ["Inbound"] }), "Bookings for Inbound: $1.66M forecast vs $1.49M modeled plan, 11% ahead");
  assert.equal(say({ segment: ["Enterprise"], source_group: ["Marketing"] }), "Bookings for Enterprise · Marketing: $1.46M forecast vs $1.86M modeled plan, 21% behind");
});

// ---- a plan by source is the model's: the hover and the drawer say so ----------------------------------

const planLine = (lines) => lines.find((l) => /plan/i.test(l) && !/^No plan/.test(l));
const stated = fixture.rows.find((r) => r.id === "Enterprise");
const bySource = { source_group: ["Marketing"] };

test("a stated plan reads Annual plan until the page filter names a source; then it is the modeled plan, in each period", () => {
  const won = stage("won_deals");
  assert.equal(planLine(cellTitle(fixture, stated, won, "full")), "Annual plan 9.4");
  assert.equal(planLine(cellTitle(fixture, stated, won, "full", bySource)), "Modeled annual plan 9.4");
  assert.equal(planLine(cellTitle(fixture, stated, won, "todate", { source: ["Paid"] })), "Modeled plan to date 3.7");
  assert.equal(planLine(cellTitle(fixture, stated, won, "todate", { segment: ["Enterprise"] })), "Plan to date 3.7", "a segment filter keeps the stated plan");
  assert.match(planLine(cellTitle(real, realRow("Enterprise"), realStage("won_deals"), P("q2"), bySource)), /^Modeled plan Q2 /);
  assert.match(planLine(cellTitle(real, realRow("Enterprise"), realStage("won_deals"), P("q2"))), /^Plan Q2 /);
});

test("a source-group or source row is at source grain with no filter, a segment under a source too; a segment row is not", () => {
  const bookings = stage("bookings");
  const derived = (row) => ({ ...row, cells: { ...row.cells, bookings: { ...row.cells.bookings, plan_basis: "derived" } } });
  const group = derived(fixture.rows.find((r) => r.id === "Enterprise/Marketing"));
  const source = derived(fixture.rows.find((r) => r.id === "Enterprise/Marketing/Events"));
  const under = derived({ ...stated, hierarchy: "source-segment", parent: "group:Marketing" });
  assert.match(planLine(cellTitle(fixture, group, bookings, "full")), /^Modeled annual plan /);
  assert.match(planLine(cellTitle(fixture, source, bookings, "full")), /^Modeled annual plan /);
  assert.match(planLine(cellTitle(fixture, under, bookings, "full")), /^Modeled annual plan /);
  assert.match(planLine(cellTitle(fixture, derived(stated), bookings, "full")), /^Annual plan /);
  assert.equal(figuresDrawer(fixture, group, bookings, "full").boxes.at(-1).label, "Modeled plan");
});

test("the drawer's plan label follows the same rule as the hover", () => {
  const label = (row, period, filters) => figuresDrawer(fixture, row, stage("won_deals"), period, { filters }).boxes.at(-1).label;
  assert.equal(label(stated, "full"), "Annual plan");
  assert.equal(label(stated, "full", bySource), "Modeled plan");
  assert.equal(label(stated, "todate", bySource), "Modeled plan YTD");
  assert.equal(label(stated, "todate"), "Plan to date");
  assert.equal(figuresDrawer(fixture, fixture.rows.find((r) => r.id === "Enterprise/Marketing"), stage("bookings"), "full").boxes.at(-1).label, "Modeled plan", "an implied plan stays modeled");
});

test("a plan the engine models from the plan's inputs is marked modeled in the grid; a stated target and a sum of them are not", () => {
  const seen = { implied: 0, stated: 0, derived: 0 };
  for (const { file } of JSON.parse(readFileSync(new URL("./data/companies.json", import.meta.url)))) {
    const d = JSON.parse(readFileSync(new URL(`./data/${file}`, import.meta.url)));
    for (const row of d.funnel.rows) {
      for (const st of d.funnel.stages) {
        const cell = row.cells[st.id];
        const f = cellFigures(cell, st, "full", row.level, row.cells);
        if (!f.bar) continue;
        seen[cell.plan_basis]++;
        assert.equal(f.right.startsWith("modeled plan "), cell.plan_basis === "implied", `${row.id} ${st.id} ${f.right}`);
      }
    }
  }
  assert.ok(Object.values(seen).every((n) => n > 50), JSON.stringify(seen));
});

test("a plan of zero is a plan: the cell states it, modeled or not, with no ratio against it", () => {
  let seen = 0;
  for (const { file } of JSON.parse(readFileSync(new URL("./data/companies.json", import.meta.url)))) {
    const d = JSON.parse(readFileSync(new URL(`./data/${file}`, import.meta.url)));
    for (const row of d.funnel.rows) for (const st of d.funnel.stages) {
      const cell = row.cells[st.id];
      if (cell.plan !== 0) continue;
      const f = cellFigures(cell, st, "full", row.level, row.cells);
      if (f.text === "–") continue;
      seen++;
      assert.match(f.right, cell.plan_basis === "implied" ? /^modeled plan \$?0/ : /^plan \$?0/, `${row.id} ${st.id} ${f.right}`);
      assert.equal(f.bar, null);
    }
  }
  assert.ok(seen > 0);
});
