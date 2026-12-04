// The funnel grid's view model: cell figures, rows, drill, hash state. Pure; no DOM.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { itemDrawer, cellDrawer } from "./model.js";
import { emptyDeals, emptyFilters } from "./deals-model.js";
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
  headline,
  cellTitle,
  figuresDrawer,
  displayLabel,
  forecastUses,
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
  assert.equal(f.left, "fcst 120");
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
  assert.equal(f.left, "fcst $2.4M"); // sub-lines carry one decimal of millions so they fit one line
  assert.equal(f.right, "plan $5.5M");
  assert.equal(f.pct, "−57%");
});

test("counts: whole numbers stay whole, a fraction keeps one decimal only below 10", () => {
  assert.equal(cellFigures(cell({ actual: 2345, forecast: 4650.6 }), stage("mqls"), "full").text, "2,345");
  assert.equal(cellFigures(cell({ actual: 7, forecast: 13.2 }), stage("won_deals"), "full").left, "fcst 13");
  assert.equal(cellFigures(cell({ actual: 2, forecast: 4.62 }), stage("won_deals"), "full").left, "fcst 4.6");
  assert.equal(cellFigures(cell({ actual: 2, forecast: 94.9 }), stage("mqls"), "full").left, "fcst 95");
  assert.equal(cellFigures(cell({ actual: 7, forecast: 4650.6 }), stage("mqls"), "full").left, "fcst 4,651");
});

test("no plan: the figure and forecast show, no verdict, no bar, and the reason sits where the plan would", () => {
  const f = cellFigures(cell({ actual: 51, forecast: 95, plan_note: "The plan states MQLs by marketing program only" }), stage("mqls"), "full");
  assert.equal(f.verdict, "none");
  assert.equal(f.pct, "");
  assert.equal(f.bar, null);
  assert.equal(f.left, "fcst 95");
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

test("a rate blank at the total or a segment says which grain has it", () => {
  const blank = cell({ plan_note: "reason" });
  assert.equal(cellFigures(blank, stage("win_rate"), "full", "segment").left, "by source group");
  assert.equal(cellFigures(blank, stage("sales_cycle_median"), "full", "total").left, "by source group");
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
  assert.equal(none.left, "by source group");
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
  assert.deepEqual(cellTitle(fixture, row, stage("win_rate"), "full"), ["Enterprise, Marketing: Win rate", "Running at, as modeled 13.3% (56 deals)", "Plan 28%"]);
  const won = fixture.rows.find((r) => r.id === "Enterprise");
  assert.deepEqual(cellTitle(fixture, won, stage("won_deals"), "full"), ["Enterprise: Won deals", "Actual to date 7", "Forecast for the year 13", "Plan for the year 9.4"]);
  assert.deepEqual(cellTitle(fixture, won, stage("won_deals"), "todate").slice(-1), ["Plan to date 3.7"]);
});

test("a plan the plan's own inputs imply says so; an actual with a note carries it", () => {
  const ent = fixture.rows.find((r) => r.id === "Enterprise");
  assert.deepEqual(cellTitle(fixture, ent, stage("mqls"), "full"), ["Enterprise: MQLs", "Actual to date 51", "Forecast for the year 95", "Plan for the year 107 (what the plan's own inputs imply)"]);
  assert.equal(cellTitle(fixture, ent, stage("average_deal"), "full")[1], "Actual to date $160K (bookings over deals won)");
});

test("a missing plan says why, a missing actual says why nothing was measured", () => {
  const total = fixture.rows.find((r) => r.id === "total");
  assert.equal(cellTitle(fixture, total, stage("mqls"), "full").at(-1), "No plan: sum of the stated mqls lines of 9 lanes that name no segment or source (no stated total line)");
  const none = fixture.rows.find((r) => r.id === "Enterprise/Sales");
  assert.equal(cellTitle(fixture, none, stage("mqls"), "full")[1], "Not measured: not applicable: the metric is not defined for this member");
  assert.equal(cellTitle(fixture, total, stage("win_rate"), "full")[1], "Not measured: the engine states no evidence value for win_rate at this level");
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
    { label: "Forecast for the year", text: "$1.46M" },
    { label: "What the plan's own inputs imply", text: "$1.86M" },
  ]);
  assert.deepEqual(d.notes, []);
  assert.equal(d.line, "No records for this figure yet.");
});

test("the drawer follows the period, the total reads as all segments, and the notes explain the figures", () => {
  const total = fixture.rows.find((r) => r.id === "total");
  const d = figuresDrawer(fixture, total, stage("mqls"), "todate");
  assert.equal(d.crumb, "All segments");
  assert.deepEqual(d.boxes.map((b) => b.label), ["Actual to date", "Forecast for the year", "Plan to date"]);
  assert.equal(d.boxes[2].text, "1,980");
  assert.deepEqual(d.notes, ["sum of the stated mqls lines of 9 lanes that name no segment or source (no stated total line)"]);
  const avg = figuresDrawer(fixture, total, stage("average_deal"), "full");
  assert.deepEqual(avg.notes, ["bookings over deals won", "plan bookings / plan won deals of this row"]);
  const blank = figuresDrawer(fixture, total, stage("win_rate"), "full");
  assert.deepEqual(blank.boxes, [{ label: "Plan for the year", text: "Not stated" }]);
  assert.deepEqual(blank.notes, ["the engine states no evidence value for win_rate at this level", "the plan states win_rate only at segment x source.group"]);
  const rate = figuresDrawer(fixture, fixture.rows.find((r) => r.id === "Enterprise/Marketing"), stage("win_rate"), "full");
  assert.deepEqual(rate.boxes.map((b) => b.label), ["Running at, as modeled", "Plan for the year"]);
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

const rest = { lanes: [], cell: null, period: "full", all: false, view: "funnel", deals: emptyDeals(), chart: "monthly" };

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

test("deals won open the closed deals; bookings open the month chart and the open deals", () => {
  assert.deepEqual(drawerFor(rowOf("Enterprise"), "won_deals", known), { kind: "cell", segment: "Enterprise", cell: "closed" });
  assert.deepEqual(drawerFor(rowOf("total"), "won_deals", known), { kind: "cell", segment: "Total", cell: "closed" });
  assert.deepEqual(drawerFor(rowOf("SMB"), "bookings", known), { kind: "cell", segment: "SMB", cell: "forecast" });
});

test("a cell with nothing further behind it opens its own figures", () => {
  assert.deepEqual(drawerFor(rowOf("Enterprise"), "mqls", known), { kind: "figures" });
  assert.deepEqual(drawerFor(rowOf("Enterprise/Marketing"), "mqls", known, fixture), { kind: "figures" });
  assert.deepEqual(drawerFor(rowOf("Mid-Market/Marketing"), "win_rate", { ...known, evidence: new Set() }), { kind: "figures" });
});

test("a source group or source opens the deals behind it, filtered to its sources", () => {
  const group = drawerFor(rowOf("Enterprise/Marketing"), "won_deals", known, fixture);
  assert.equal(group.kind, "cell");
  assert.equal(group.cell, "closed");
  assert.equal(group.segment, "Enterprise");
  assert.equal(group.crumb, "Enterprise › Marketing");
  assert.deepEqual(group.sources, fixture.rows.filter((r) => r.parent === "Enterprise/Marketing").map((r) => r.label));
  const one = drawerFor(rowOf("Enterprise/Marketing/ABM"), "bookings", known, fixture);
  assert.deepEqual(one, { kind: "cell", segment: "Enterprise", cell: "forecast", sources: ["ABM"], crumb: "Enterprise › Marketing › ABM" });
});

// ---- the one sentence -----------------------------------------------------------------------------

test("the sentence names the segments that are behind and the ones that are ahead", () => {
  assert.equal(
    headline(fixture, "full"),
    "Bookings are forecast at $12.20M against a plan of $13.57M, 10% behind; Enterprise is behind, Mid-Market and SMB are ahead.",
  );
});

test("to date it reads the actuals against the plan to date", () => {
  assert.equal(
    headline(fixture, "todate"),
    "Bookings to date are $5.82M against a plan of $5.25M, 11% ahead; Enterprise is behind, Mid-Market and SMB are ahead.",
  );
});

test("when every segment is on or above plan the sentence says so; with no plan it says only what is booked", () => {
  const ahead = structuredClone(fixture);
  for (const r of ahead.rows) if (r.level === "segment" || r.level === "total") r.cells.bookings.forecast = r.cells.bookings.plan * 1.1;
  assert.match(headline(ahead, "full"), /every segment is at or above plan/);
  const bare = structuredClone(fixture);
  for (const r of bare.rows) r.cells.bookings.plan = r.cells.bookings.plan_to_date = null;
  assert.equal(headline(bare, "full"), "Bookings are forecast at $12.20M for the year; the plan states no figure to hold them against.");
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
  const all = real.rows.filter((r) => r.level !== "total").map((r) => r.id);
  const order = real.rows.map((r) => r.id);
  const open = splitNext(real, splitNext(real, [])).sort((a, b) => order.indexOf(a) - order.indexOf(b));
  const state = { ...rest, lanes: open, cell: { row: "Enterprise/Marketing", stage: "win_rate" } };
  assert.deepEqual(decodeHash(encodeHash(state, real), real), state);
  assert.equal(funnelRows(real, all).length, real.rows.length);
  for (const r of real.rows.filter((x) => x.level === "segment" || x.level === "source_group")) {
    assert.ok(funnelRows(real, [r.parent === "total" ? r.id : r.parent, r.id]).some((x) => x.id === r.id && x.expandable), r.id);
  }
});

test("the real funnel: every cell opens a drawer the document can fill", () => {
  const known = { evidence: new Set([...Object.keys(doc.evidence_by_item), ...Object.keys(doc.scenario_by_item)]), grid: new Set(Object.keys(doc.grid)) };
  for (const row of real.rows) {
    for (const s of real.stages) {
      const d = drawerFor(row, s.id, known, real);
      if (d.kind === "item") assert.ok(itemDrawer(doc, d.id), `${row.id} ${s.id}`);
      if (d.kind === "cell") assert.ok(cellDrawer(doc, d.segment, d.cell, { sources: d.sources, crumb: d.crumb }), `${row.id} ${s.id}`);
      for (const period of ["full", "todate"]) {
        assert.ok(cellFigures(row.cells[s.id], s, period, row.level).text, `${row.id} ${s.id}`);
        assert.ok(figuresDrawer(real, row, s, period).boxes.length, `${row.id} ${s.id}`);
        assert.ok(cellTitle(real, row, s, period).length >= 2, `${row.id} ${s.id}`);
      }
    }
  }
});

test("the real funnel: the won deals listed behind a row are as many as the row's cell says", () => {
  const known = { evidence: new Set(), grid: new Set(Object.keys(doc.grid)) };
  for (const row of real.rows) {
    const d = drawerFor(row, "won_deals", known, real);
    assert.equal(d.kind, "cell", row.id);
    const table = cellDrawer(doc, d.segment, d.cell, { sources: d.sources, crumb: d.crumb }).table;
    assert.equal(table.rows.length, row.cells.won_deals.actual, row.id);
  }
});

test("the real funnel: the open deals listed behind a source group are exactly its sources' open deals", () => {
  const known = { evidence: new Set(), grid: new Set(Object.keys(doc.grid)) };
  const group = real.rows.find((r) => r.id === "Mid-Market/Marketing");
  const d = drawerFor(group, "bookings", known, real);
  const want = doc.deals.open.filter((x) => x.segment === "Mid-Market" && d.sources.includes(x.source_lane.split("=").pop())).length;
  assert.ok(want > 0);
  assert.equal(cellDrawer(doc, d.segment, d.cell, { sources: d.sources, crumb: d.crumb }).table.rows.length, want);
});

test("the real funnel: the sentence reads from the document", () => {
  const text = headline(real, "full");
  assert.match(text, /^Bookings are forecast at \$12\.20M against a plan of \$13\.57M, 10% behind; Enterprise is behind, Mid-Market and SMB are ahead\.$/);
  assert.match(headline(real, "todate"), /^Bookings to date are \$5\.82M against a plan of \$5\.25M, 11% ahead; /);
});

// ---- the deals page and the chart choice in the hash --------------------------------------------

const dealsState = (over) => ({ ...emptyDeals(), ...over });
const filt = (over) => ({ ...emptyFilters(), ...over });

test("deals filters, tab and sort sit in the hash beside the rest, and round-trip", () => {
  const state = {
    ...rest,
    view: "deals",
    lanes: ["Enterprise"],
    deals: dealsState({ tab: "open", filters: filt({ source: ["paid", "events"], stage: ["proposal"], band: ["10to50k"], q: "0062" }), sort: { key: "age", dir: "asc" } }),
  };
  const hash = encodeHash(state, fixture);
  assert.equal(hash, "deals-lanes-enterprise-open-source-paid-events-stage-proposal-amount-10to50k-find-0062-sort-age-asc");
  assert.match(hash, /^[a-z0-9-]+$/);
  assert.deepEqual(decodeHash(`#${hash}`, fixture), state);
});

test("a segment filter is its own word, and the lanes list stops where it starts", () => {
  const state = { ...rest, view: "deals", lanes: ["Enterprise"], deals: dealsState({ filters: filt({ segment: ["enterprise"] }) }) };
  const hash = encodeHash(state, fixture);
  assert.equal(hash, "deals-lanes-enterprise-segment-enterprise");
  assert.deepEqual(decodeHash(hash, fixture), state);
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
    assert.ok(["monthly", "cumulative"].includes(s.chart) && ["closed", "open"].includes(s.deals.tab), junk);
  }
});
