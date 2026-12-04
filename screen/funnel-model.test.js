// The funnel grid's view model: cell figures, rows, drill, hash state. Pure; no DOM.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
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
} from "./funnel-model.js";

const fixture = JSON.parse(readFileSync(new URL("./funnel.fixture.json", import.meta.url)));
const stage = (id) => fixture.stages.find((s) => s.id === id);
const cell = (over = {}) => ({ actual: null, forecast: null, plan: null, plan_to_date: null, plan_basis: "absent", plan_note: null, basis: null, evidence_id: null, ...over });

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
  const f = cellFigures(cell({ actual: 0.14, plan: 0.28, plan_to_date: 0.28, plan_basis: "stated", basis: { count: 56, noun: "deals" } }), stage("win_rate"), "full");
  assert.equal(f.text, "14%");
  assert.equal(f.pct, "−50%");
  assert.equal(f.verdict, "behind");
  assert.deepEqual(f.bar, { solid: 50, hatch: 0 });
  assert.equal(f.left, "56 deals");
  assert.equal(f.right, "plan 28%");
});

test("fewer days is better: the percent keeps its sign, the verdict follows the direction", () => {
  const f = cellFigures(cell({ actual: 207, plan: 250, plan_to_date: 250, plan_basis: "stated", basis: { count: 8, noun: "won deals" } }), stage("sales_cycle_median"), "full");
  assert.equal(f.text, "207 d");
  assert.equal(f.pct, "−17%");
  assert.equal(f.verdict, "ahead");
  assert.equal(f.left, "8 won deals");
  const slow = cellFigures(cell({ actual: 300, plan: 250, plan_basis: "stated" }), stage("sales_cycle_median"), "full");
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
  const row = fixture.rows.find((r) => r.id === "enterprise.marketing");
  assert.deepEqual(cellTitle(fixture, row, stage("win_rate"), "full"), ["Enterprise, Marketing: Win rate", "The CRM shows 13.3% (56 deals)", "Plan 28%"]);
  const won = fixture.rows.find((r) => r.id === "enterprise");
  assert.deepEqual(cellTitle(fixture, won, stage("won_deals"), "full"), ["Enterprise: Deals won", "Actual to date 7", "Forecast for the year 13", "Plan for the year 9.4"]);
  assert.deepEqual(cellTitle(fixture, won, stage("won_deals"), "todate").slice(-1), ["Plan to date 3.7"]);
});

test("a missing plan says why, a missing actual says nothing was measured", () => {
  const row = fixture.rows.find((r) => r.id === "enterprise");
  assert.deepEqual(cellTitle(fixture, row, stage("mqls"), "full"), ["Enterprise: MQLs", "Actual to date 51", "Forecast for the year 95", "No plan: The plan states MQLs by marketing program only"]);
  const none = fixture.rows.find((r) => r.id === "enterprise.sales");
  assert.equal(cellTitle(fixture, none, stage("mqls"), "full")[1], "Not measured: Only marketing sources have an MQL stage");
});

// ---- the drawer for a cell with nothing further behind it ---------------------------------------------

test("a plain cell's drawer: its path, its figures, the plan or why there is none, and one line", () => {
  const row = fixture.rows.find((r) => r.id === "enterprise.marketing");
  const d = figuresDrawer(fixture, row, stage("bookings"), "full");
  assert.equal(d.crumb, "Enterprise › Marketing");
  assert.equal(d.title, "Bookings");
  assert.deepEqual(d.boxes, [
    { label: "Actual to date", text: "$773K" },
    { label: "Forecast for the year", text: "$1.46M" },
    { label: "Plan for the year", text: "Not stated" },
  ]);
  assert.equal(d.note, "The plan states no bookings at this grain");
  assert.equal(d.line, "Nothing further sits behind this number.");
});

test("the drawer follows the period, and the total reads as all segments", () => {
  const total = fixture.rows.find((r) => r.id === "total");
  const d = figuresDrawer(fixture, total, stage("mqls"), "todate");
  assert.equal(d.crumb, "All segments");
  assert.deepEqual(d.boxes.map((b) => b.label), ["Actual to date", "Forecast for the year", "Plan to date"]);
  assert.equal(d.boxes[2].text, "1,980");
  assert.equal(d.note, "Sum of the stated lines over the window");
});

// ---- the rows and the drill ---------------------------------------------------------------------

const ids = (rows) => rows.map((r) => r.id);

test("at rest: the total and the three segments", () => {
  assert.deepEqual(ids(funnelRows(fixture, [])), ["total", "enterprise", "mid-market", "smb"]);
});

test("an expanded lane shows its children in place, indented a level deeper", () => {
  const rows = funnelRows(fixture, ["enterprise"]);
  assert.deepEqual(ids(rows).slice(0, 6), ["total", "enterprise", "enterprise.marketing", "enterprise.sales", "enterprise.partner", "mid-market"]);
  const [total, ent, marketing] = rows;
  assert.deepEqual([total.indent, ent.indent, marketing.indent], [0, 0, 1]);
  assert.equal(ent.open, true);
  assert.equal(ent.expandable, true);
  assert.equal(total.expandable, false);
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
  assert.deepEqual(ids(funnelRows(fixture, ["enterprise.marketing"])), ["total", "enterprise", "mid-market", "smb"]);
});

test("toggling a lane opens it; toggling again closes it and everything under it", () => {
  const opened = toggleLane(fixture, toggleLane(fixture, [], "enterprise"), "enterprise.marketing");
  assert.deepEqual(opened, ["enterprise", "enterprise.marketing"]);
  assert.deepEqual(toggleLane(fixture, opened, "enterprise"), []);
  assert.deepEqual(toggleLane(fixture, ["smb", "enterprise"], "smb"), ["enterprise"]);
});

test("toggling a lane that cannot open changes nothing", () => {
  assert.deepEqual(toggleLane(fixture, [], "total"), []);
  assert.deepEqual(toggleLane(fixture, [], "enterprise.marketing.abm"), []);
  assert.deepEqual(toggleLane(fixture, [], "nope"), []);
});

test("split by opens every lane at the shallowest level still closed", () => {
  const one = splitNext(fixture, []);
  assert.deepEqual(one, ["enterprise", "mid-market", "smb"]);
  const two = splitNext(fixture, one);
  assert.deepEqual(two.filter((id) => id.split(".").length === 2).sort(), fixture.rows.filter((r) => r.level === "source_group").map((r) => r.id).sort());
  assert.deepEqual(splitNext(fixture, ["enterprise"]), ["enterprise", "mid-market", "smb"]);
});

test("the path: the segment chip alone at rest, with the highlighter on it", () => {
  assert.deepEqual(drillChips(fixture, []), [{ id: null, label: "Segment", last: true }]);
});

test("the path lists each open lane, the last chip is the one underlined, each lane's chip removes that lane", () => {
  const chips = drillChips(fixture, ["enterprise", "enterprise.marketing"]);
  assert.deepEqual(chips, [
    { id: null, label: "Segment", last: false },
    { id: "enterprise", label: "Enterprise by source group", last: false },
    { id: "enterprise.marketing", label: "Enterprise, Marketing by source", last: true },
  ]);
});

test("the path skips lanes that are open but hidden under a closed parent", () => {
  assert.deepEqual(drillChips(fixture, ["enterprise.marketing"]).map((c) => c.label), ["Segment"]);
});

// ---- state in the URL hash ----------------------------------------------------------------------

const rest = { lanes: [], cell: null, period: "full", all: false, view: "funnel" };

test("a lane's slug is letters and digits only", () => {
  assert.equal(slug("mid-market"), "midmarket");
  assert.equal(slug("enterprise.marketing"), "enterprisemarketing");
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
  const state = { ...rest, lanes: ["enterprise", "enterprise.marketing"], cell: { row: "enterprise.marketing", stage: "win_rate" } };
  const hash = encodeHash(state, fixture);
  assert.equal(hash, "lanes-enterprise-enterprisemarketing-cell-enterprisemarketing-winrate");
  assert.deepEqual(decodeHash(`#${hash}`, fixture), state);
});

test("period, columns and view round-trip", () => {
  const state = { lanes: ["smb"], cell: { row: "total", stage: "bookings" }, period: "todate", all: true, view: "funnel" };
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
  assert.deepEqual(decodeHash("lanes-nope-smb", fixture).lanes, ["smb"]);
  assert.equal(decodeHash("cell-smb", fixture).cell, null);
});

test("an open cell opens its lane's ancestors so it can be seen", () => {
  const s = decodeHash("cell-enterprisemarketingabm-bookings", fixture);
  assert.deepEqual(s.cell, { row: "enterprise.marketing.abm", stage: "bookings" });
  assert.deepEqual(s.lanes, ["enterprise", "enterprise.marketing"]);
});

// ---- which drawer a cell opens ------------------------------------------------------------------

const known = { evidence: new Set(["win_rate|segment=Enterprise;source.group=Marketing"]), grid: new Set(["Total", "Enterprise", "Mid-Market", "SMB"]) };
const rowOf = (id) => fixture.rows.find((r) => r.id === id);

test("a cell that is a plan assumption opens its evidence", () => {
  assert.deepEqual(drawerFor(rowOf("enterprise.marketing"), "win_rate", known), { kind: "item", id: "win_rate|segment=Enterprise;source.group=Marketing" });
});

test("deals won open the closed deals; bookings open the month chart and the open deals", () => {
  assert.deepEqual(drawerFor(rowOf("enterprise"), "won_deals", known), { kind: "cell", segment: "Enterprise", cell: "closed" });
  assert.deepEqual(drawerFor(rowOf("total"), "won_deals", known), { kind: "cell", segment: "Total", cell: "closed" });
  assert.deepEqual(drawerFor(rowOf("smb"), "bookings", known), { kind: "cell", segment: "SMB", cell: "forecast" });
});

test("a cell with nothing further behind it opens its own figures", () => {
  assert.deepEqual(drawerFor(rowOf("enterprise"), "mqls", known), { kind: "figures" });
  assert.deepEqual(drawerFor(rowOf("enterprise.marketing"), "bookings", known), { kind: "figures" });
  assert.deepEqual(drawerFor(rowOf("mid-market.marketing"), "win_rate", { ...known, evidence: new Set() }), { kind: "figures" });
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
  for (const [parent, stageId, field] of [["total", "bookings", "actual"], ["total", "bookings", "forecast"], ["total", "won_deals", "actual"], ["enterprise", "bookings", "actual"], ["enterprise", "won_deals", "actual"]]) {
    const kids = fixture.rows.filter((r) => r.parent === parent);
    const sum = kids.reduce((a, k) => a + k.cells[stageId][field], 0);
    assert.ok(Math.abs(sum - byId.get(parent).cells[stageId][field]) <= 1, `${parent} ${stageId} ${field}`);
  }
});
