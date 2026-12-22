// The lane drawer (one segment and source) and the volume drawer's by-source rows, as the models state them and as a reader sees them.
import { test } from "node:test";
import assert from "node:assert/strict";
import { docs, visibleBlocks } from "./drawer-sweep.js";
import { ui, drawerModel, drawerHtml } from "./drawer.js";
import { hierarchyView, resolvePeriod, periodValues } from "./period-model.js";
import { drawerFor } from "./funnel-model.js";
import { laneView, axisFor } from "./lane-model.js";
import { sourceVolume } from "./source-volume-model.js";
import { sourceVolumeHtml } from "./lane-volume-view.js";
import { filteredView } from "./filter-model.js";

const { doc } = docs[0];
const funnel = doc.funnel;
const stageOf = (id) => funnel.stages.find((s) => s.id === id);
const rowIn = (hierarchy, id) => hierarchyView(funnel, hierarchy).rows.find((r) => r.id === id);
const LANE = "Mid-Market/Marketing/Inbound";

const open = (rowId, stageId, { hierarchy = "segment", period = "todate" } = {}) => {
  const grid = hierarchyView(funnel, hierarchy);
  const row = grid.rows.find((r) => r.id === rowId);
  const stage = stageOf(stageId);
  const drawer = drawerFor(row, stageId, { evidence: new Set() });
  ui.how = false;
  const model = drawerModel(doc, grid, drawer, { row, stage, period: resolvePeriod(funnel.window, period), filters: {} });
  return { model, html: drawerHtml(drawer, model) };
};

const raw = (lanes) => {
  const won = lanes.reduce((n, l) => n + l.won, 0);
  const lost = lanes.reduce((n, l) => n + l.lost, 0);
  return won / (won + lost);
};
const figured = funnel.lanes.filter((l) => l.win !== null);

// ---- the lane drawer's model ---------------------------------------------------------------------------------------

test("the lane's three figures are raw counts: win rate won over resolved, the modeled rate on a second line, the cycle, the open deals", () => {
  const v = laneView(doc, hierarchyView(funnel, "segment"), rowIn("segment", LANE));
  assert.deepEqual(v.figures.map((f) => f.label), ["Win rate", "Modeled cycle", "Open today"]);
  assert.equal(v.figures[0].text, "27.4%");
  assert.deepEqual(v.figures[0].subs, ["observed: 32 of 117 resolved", "modeled 30.8%"]);
  assert.equal(v.figures[1].text, "80 d");
  assert.deepEqual(v.figures[1].subs, [], "a modeled figure is not called observed");
  const mine = doc.deals.open.filter((d) => d.source_lane === "segment=Mid-Market;source=Inbound");
  assert.equal(mine.length, 13);
  assert.equal(v.figures[2].text, "13");
  const cents = mine.reduce((n, d) => n + d.expected_cents_fiscal_year, 0);
  assert.equal(v.figures[2].subs[0], `$${(cents / 1e8).toFixed(2)}M expected this year`);
});

test("the modeled line shows only where the modeled rate is half a point or more from the raw one", () => {
  let shown = 0;
  let hidden = 0;
  for (const l of figured.filter((x) => x.won + x.lost > 0)) {
    const row = hierarchyView(funnel, "segment").rows.find((r) => r.level === "source" && r.label === l.source && r.id.startsWith(`${l.segment}/`));
    if (!row) continue;
    const v = laneView(doc, hierarchyView(funnel, "segment"), row);
    const far = Math.abs(l.win - l.won / (l.won + l.lost)) >= 0.005;
    assert.equal(v.figures[0].subs.length, far ? 2 : 1, `${l.segment} ${l.source}`);
    if (far) shown++;
    else hidden++;
  }
  assert.ok(shown > 0 && hidden > 0, `${shown} with the line, ${hidden} without: the fixture exercises both`);
});

test("four rates on one raw basis: the lane, its segment, its source, all deals; the axis ends at the next multiple of ten above the largest", () => {
  const v = laneView(doc, hierarchyView(funnel, "segment"), rowIn("segment", LANE));
  assert.deepEqual(v.rates.map((r) => r.key), ["lane", "segment", "source", "all"]);
  assert.deepEqual(v.rates.map((r) => r.name), ["Mid-Market Inbound", "All Mid-Market", "All Inbound", "All deals"]);
  const want = [
    raw(figured.filter((l) => l.segment === "Mid-Market" && l.source === "Inbound")),
    raw(funnel.lanes.filter((l) => l.segment === "Mid-Market")),
    raw(funnel.lanes.filter((l) => l.source === "Inbound")),
    raw(funnel.lanes),
  ];
  v.rates.forEach((r, i) => assert.ok(Math.abs(r.rate - want[i]) < 1e-12, r.name));
  assert.deepEqual(v.rates.map((r) => r.text), ["27.4%", "24.8%", "27.2%", "23.5%"]);
  assert.equal(v.axis.max, 30);
  assert.deepEqual(v.axis.ticks.map((t) => [t.text, t.at]), [["0%", 0], ["10%", (10 / 30) * 100], ["20%", (20 / 30) * 100], ["30%", 100]]);
  v.rates.forEach((r) => assert.ok(Math.abs(r.at - ((r.rate * 100) / 30) * 100) < 1e-9, `${r.name} sits at its rate on the axis`));
  assert.equal(v.rates[0].target, null, "this lane is not a button");
  assert.deepEqual(v.rates[1].target, { hierarchy: "segment", row: "Mid-Market" });
  assert.deepEqual(v.rates[2].target, { hierarchy: "source-segment", row: "source-segment:Inbound" });
  assert.deepEqual(v.rates[3].target, { hierarchy: "segment", row: "total" });
});

test("the axis starts at zero and ends strictly above the largest rate, at a multiple of ten", () => {
  assert.equal(axisFor([0.274, 0.248]).max, 30);
  assert.equal(axisFor([0.3, 0.1]).max, 40);
  assert.equal(axisFor([0.05]).max, 10);
  assert.deepEqual(axisFor([0.05]).ticks.map((t) => t.text), ["0%", "10%"]);
});

test("only a single segment and source lane has a lane drawer", () => {
  const grid = hierarchyView(funnel, "segment");
  for (const id of ["total", "Mid-Market", "Mid-Market/Marketing"]) assert.equal(laneView(doc, grid, rowIn("segment", id)), null, id);
  assert.equal(laneView(doc, hierarchyView(funnel, "source-segment"), rowIn("source-segment", "source-segment:Inbound")), null);
  assert.ok(laneView(doc, hierarchyView(funnel, "source-segment"), rowIn("source-segment", "source-segment:Inbound/Mid-Market")), "the same lane, reached by source first");
  assert.equal(laneView(doc, grid, rowIn("segment", "Mid-Market/Unknown/Unknown")), null, "a lane with no modeled rate keeps the plain drawer");
});

test("the deals of a lane: counts from the last twelve months of records, open by expected, won and lost newest closed first", () => {
  const v = laneView(doc, hierarchyView(funnel, "segment"), rowIn("segment", LANE));
  const recs = funnel.records.opportunities.filter((o) => o.segment === "Mid-Market" && o.source === "Inbound");
  const n = (s) => recs.filter((o) => o.status === s).length;
  assert.deepEqual(v.deals.counts, { open: n("open"), won: n("won"), lost: n("lost") });
  const open = v.deals.rows.open;
  assert.equal(open.length, n("open"));
  const expected = open.map((r) => r.sortExpected);
  assert.deepEqual(expected, [...expected].sort((a, b) => b - a));
  const byId = new Map(doc.deals.open.map((d) => [d.id, d]));
  const top = byId.get(open[0].id);
  assert.equal(open[0].stage, top.stage);
  assert.equal(open[0].age, `${top.age_days} d`);
  assert.equal(open[0].chance, `${Math.round(top.win_probability_fiscal_year * 100)}%`);
  assert.equal(open[0].chanceAt, Math.round(top.win_probability_fiscal_year * 100));
  for (const k of ["won", "lost"]) {
    const closed = v.deals.rows[k].map((r) => r.sortClosed);
    assert.deepEqual(closed, [...closed].sort().reverse());
    assert.equal(v.deals.rows[k].length, n(k));
  }
  assert.equal(v.caption, "129 deals, 24 months");
});

// ---- the lane drawer as a reader sees it ------------------------------------------------------------------------------

test("the lane drawer: three figures, the outcomes bar with its cohort, the four-row axis, the deals toggle", () => {
  ui.laneDeals = null;
  const { html, model } = open(LANE, "win_rate");
  assert.ok(model.lane);
  const text = visibleBlocks(html).join(" | ");
  assert.match(text, /Win rate \| 27\.4% \| observed: 32 of 117 resolved \| modeled 30\.8% \| Modeled cycle \| 80 d \| Open today \| 13 \|/);
  assert.match(text, /Deal outcomes \| Created Aug 1, 2023 to Jul 21, 2025 \| Won \| 32 \| Lost \| 85 \| Unresolved \| 12 \|/); // the cohort window, once, in the header; the counts are the controls
  assert.match(text, /Win rate: lane and parent groups/);
  assert.ok(!/Estimate|Sources in this row/.test(text), "the lane's old figures and one-row table are gone");
  const buttons = [...html.matchAll(/<button[^>]*data-action="openlane"[^>]*>/g)].map((m) => m[0]);
  assert.equal(buttons.length, 3);
  assert.ok(buttons.every((b) => b.includes('data-stage="win_rate"')));
  assert.ok(buttons.some((b) => b.includes('data-row="Mid-Market"') && b.includes('data-hierarchy="segment"')));
  assert.ok(buttons.some((b) => b.includes('data-row="source-segment:Inbound"') && b.includes('data-hierarchy="source-segment"')));
  assert.ok(buttons.some((b) => b.includes('data-row="total"')));
  assert.match(html, /<div class="arow me"[^>]*>/, "this lane's row is emphasized and not a button");
  assert.equal([...html.matchAll(/class="atick"/g)].length, 4, "labeled ticks once, under the rows");
  assert.ok(!/class="part|<i class="fill/.test(html.slice(html.indexOf("lane and parent"))), "no filled bars in the comparison");
});

test("the deals toggle holds its choice, defaults to Open, and each row opens its deal", () => {
  ui.laneDeals = null;
  const first = open(LANE, "win_rate");
  assert.match(first.html, /data-action="lanedeals" data-value="open"[^>]*aria-pressed="true">Open 13</);
  assert.match(first.html, /data-action="lanedeals" data-value="won"[^>]*aria-pressed="false">Won 6</);
  assert.match(first.html, /data-action="lanedeals" data-value="lost"[^>]*aria-pressed="false">Lost 19</);
  assert.match(first.html, /created Feb 1 to Jul 31/);
  assert.ok(!/last 12 months/.test(first.html));
  assert.match(visibleBlocks(first.html).join(" | "), /Opportunity \| Stage \| Age \| Amount \| Win chance \| Expected/);
  assert.equal([...first.html.matchAll(/data-action="deal"/g)].length, 13);
  assert.ok(first.html.includes(`data-deal-id="${first.model.lane.deals.rows.open[0].id}"`));
  ui.laneDeals = "lost";
  const lost = open(LANE, "win_rate");
  assert.match(lost.html, /data-value="lost"[^>]*aria-pressed="true"/);
  assert.match(visibleBlocks(lost.html).join(" | "), /Opportunity \| Created \| Closed \| Amount/);
  assert.equal([...lost.html.matchAll(/data-action="deal"/g)].length, 19);
  ui.laneDeals = null;
});

test("the click table has the new toggle once, and the lane's tab choice is cleared when another drawer opens", async () => {
  const { readFileSync } = await import("node:fs");
  const src = readFileSync(new URL("./screen.js", import.meta.url), "utf8");
  assert.equal([...src.matchAll(/^  lanedeals\(el\) \{/gm)].length, 1);
  for (const name of ["cell", "openlane"]) {
    const at = src.indexOf(`  ${name}(el) {`);
    assert.ok(src.slice(at, src.indexOf("\n  },", at)).includes("Object.assign(ui, freshDrawer()"), name);
  }
  const { freshDrawer } = await import("./drawer.js");
  assert.equal(freshDrawer().laneDeals, null);
});

// ---- the volume drawer's rows by source -----------------------------------------------------------------------------------

const BOOKINGS = stageOf("bookings");
const full = resolvePeriod(funnel.window, "full");
const todate = resolvePeriod(funnel.window, "todate");

test("bookings on the total row: a row per source, the biggest forecast first, each on one shared scale", () => {
  const v = sourceVolume(funnel, rowIn("segment", "total"), BOOKINGS, full);
  assert.equal(v.title, "Bookings by source");
  assert.deepEqual(v.headers, ["Full-year forecast", "vs modeled plan"]);
  assert.equal(v.implied, true);
  assert.deepEqual(v.rows.map((r) => r.name), ["Paid", "Events", "BDR Outbound", "Inbound", "ABM", "AE Self-Sourced", "Partner", "No source recorded"]);
  const src = funnel.rows.filter((r) => r.hierarchy === "source-segment" && r.level === "source");
  for (const r of v.rows) {
    const cell = src.find((s) => s.id === r.row).cells.bookings;
    assert.equal(r.actual, cell.actual);
    assert.equal(r.forecast, cell.forecast);
    assert.equal(r.plan, cell.plan);
  }
  const forecasts = v.rows.map((r) => r.forecast);
  assert.deepEqual(forecasts, [...forecasts].sort((a, b) => b - a));
  const top = Math.max(...v.rows.map((r) => Math.max(r.forecast, r.plan ?? 0)));
  assert.equal(v.scale, top);
  const paid = v.rows[0];
  assert.ok(Math.abs(paid.bar.solid - (paid.actual / top) * 100) < 0.01);
  assert.ok(Math.abs(paid.bar.solid + paid.bar.hatch - (paid.forecast / top) * 100) < 0.01);
  assert.ok(Math.abs(paid.bar.plan - (paid.plan / top) * 100) < 0.01);
  assert.equal(paid.vsPlan, "−6%");
  assert.equal(paid.tone, "behind");
  assert.deepEqual(v.rows[2].tone, "ahead", "BDR Outbound is over plan");
});

test("the sources add up to the total cell's actual and forecast; the plans do not, and the model says by how much", () => {
  const total = rowIn("segment", "total").cells.bookings;
  const v = sourceVolume(funnel, rowIn("segment", "total"), BOOKINGS, full);
  const sum = (k) => v.rows.reduce((n, r) => n + (r[k] ?? 0), 0);
  assert.equal(sum("actual"), total.actual);
  assert.ok(Math.abs(sum("forecast") - total.forecast) <= v.rows.length, "within a cent of rounding a row");
  assert.equal(v.tie.actual, 0);
  assert.ok(Math.abs(v.tie.forecast) <= v.rows.length);
  assert.equal(v.tie.plan, sum("plan") - total.plan);
  assert.notEqual(v.tie.plan, 0, "the implied source plans are not the stated total plan");
});

test("a segment row's sources come from the segment-first hierarchy", () => {
  const v = sourceVolume(funnel, rowIn("segment", "Mid-Market"), BOOKINGS, full);
  const mine = funnel.rows.filter((r) => r.hierarchy === "segment-source" && r.level === "source" && r.parent === "segment-source:Mid-Market");
  assert.equal(v.rows.length, mine.filter((r) => r.cells.bookings.actual || r.cells.bookings.forecast).length);
  assert.ok(v.rows.every((r) => r.target.hierarchy === "segment-source" && r.row.startsWith("segment-source:Mid-Market/")));
  assert.equal(sourceVolume(funnel, rowIn("segment", "Mid-Market/Marketing"), BOOKINGS, full), null);
  assert.equal(sourceVolume(funnel, rowIn("segment", LANE), BOOKINGS, full), null);
  assert.equal(sourceVolume(funnel, rowIn("segment", "total"), stageOf("average_deal"), full), null);
  assert.equal(sourceVolume(funnel, rowIn("segment", "total"), stageOf("win_rate"), full), null);
});

test("year to date: the actual against the plan to date, nothing hatched, the header says so", () => {
  const v = sourceVolume(funnel, rowIn("segment", "total"), BOOKINGS, todate);
  assert.deepEqual(v.headers, ["Actual to date", "vs modeled plan"]);
  for (const r of v.rows) {
    assert.equal(r.bar.hatch, 0);
    assert.equal(r.forecast, r.actual);
    const cell = funnel.rows.find((x) => x.id === r.row).cells.bookings;
    assert.equal(r.plan, cell.plan_to_date);
  }
  assert.deepEqual(v.rows.map((r) => r.name).slice(0, 2), ["Paid", "BDR Outbound"], "ordered by what is shown");
});

test("a quarter reads its closed months as actual and the rest as forecast, like the figures above", () => {
  const q = resolvePeriod(funnel.window, "q1");
  const v = sourceVolume(funnel, rowIn("segment", "total"), BOOKINGS, q);
  const cells = funnel.rows.find((r) => r.id === v.rows[0].row).cells;
  const pv = periodValues(cells, BOOKINGS, q);
  assert.equal(v.rows[0].plan, pv.plan);
});

test("each stage names its title; MQLs and counts are formatted as counts", () => {
  const mqls = sourceVolume(funnel, rowIn("segment", "total"), stageOf("mqls"), full);
  assert.equal(mqls.title, "MQLs by source");
  assert.ok(mqls.rows.every((r) => /^[\d,]+$/.test(r.text)));
  assert.equal(sourceVolume(funnel, rowIn("segment", "total"), stageOf("won_deals"), full).title, "Won deals by source");
});

test("rows with neither an actual nor a forecast are left out", () => {
  const lean = JSON.parse(JSON.stringify(funnel));
  const row = lean.rows.find((r) => r.id === "source-segment:Partner");
  row.cells.bookings.actual = 0;
  row.cells.bookings.forecast = null;
  row.cells.bookings.plan = null;
  const names = sourceVolume(lean, lean.rows.find((r) => r.id === "total"), BOOKINGS, full).rows.map((r) => r.name);
  assert.ok(!names.includes("Partner"));
});

test("the bookings drawer for the total row shows the section: bars as one clipped shape, a plan tick, two headed columns, one legend", () => {
  const { html, model } = open("total", "bookings", { period: "full" });
  assert.ok(model.bySource);
  const text = visibleBlocks(html).join(" | ");
  assert.match(text, /Bookings by source/);
  assert.match(text, /Full-year forecast \| vs modeled plan/);
  assert.match(text, /actual \| remaining forecast \| 5% or more below plan \| modeled plan/);
  assert.equal([...html.matchAll(/class="vrow /g)].length, 8);
  assert.equal([...html.matchAll(/class="vfill"/g)].length, 8);
  assert.equal([...html.matchAll(/class="vplan"/g)].length, 8);
  const buttons = [...html.matchAll(/<button[^>]*class="vrow[^>]*>/g)].map((m) => m[0]);
  assert.equal(buttons.length, 8);
  assert.ok(buttons[0].includes('data-action="openlane"') && buttons[0].includes('data-row="source-segment:Paid"') && buttons[0].includes('data-hierarchy="source-segment"') && buttons[0].includes('data-stage="bookings"'));
  assert.equal([...html.matchAll(/class="vlegend"/g)].length, 1);
  assert.match(html, /class="vrow behind"/);
  assert.match(html, /class="vrow ahead"/);
});

test("a row with no plan has no tick and a blank vs plan", () => {
  const lean = JSON.parse(JSON.stringify(funnel));
  lean.rows.find((r) => r.id === "source-segment:Partner").cells.bookings.plan = null;
  const v = sourceVolume(lean, lean.rows.find((r) => r.id === "total"), BOOKINGS, full);
  const partner = v.rows.find((r) => r.name === "Partner");
  assert.equal(partner.vsPlan, "");
  assert.equal(partner.bar.plan, null);
  assert.equal(partner.tone, "none");
});

test("the deals caption is read from the document's fiscal year start and as-of date", () => {
  const v = laneView(doc, hierarchyView(funnel, "segment"), rowIn("segment", LANE));
  assert.equal(v.deals.caption, "created Feb 1 to Jul 31");
  const moved = JSON.parse(JSON.stringify(doc));
  moved.funnel.window = { ...funnel.window, fiscal_year_start: "2025-03-01", as_of: "2025-06-30" };
  assert.equal(laneView(moved, hierarchyView(moved.funnel, "segment"), moved.funnel.rows.find((r) => r.id === LANE)).deals.caption, "created Mar 1 to Jun 30");
});

test("the group rates count every lane's won and lost, the lane with no modeled rate included; the lane's own cohort is unchanged", () => {
  const v = laneView(doc, hierarchyView(funnel, "segment"), rowIn("segment", LANE));
  assert.ok(Math.abs(v.rates[3].rate - 587 / (587 + 1909)) < 1e-12);
  assert.equal(v.caption, "129 deals, 24 months");
});

test("a row with a plan and nothing booked stays; a row with no plan, actual or forecast goes", () => {
  const ent = rowIn("segment", "Enterprise");
  const v = sourceVolume(funnel, ent, BOOKINGS, todate);
  const ae = funnel.rows.find((r) => r.id === "segment-source:Enterprise/AE Self-Sourced");
  assert.equal(ae.cells.bookings.actual ?? 0, 0);
  assert.ok(ae.cells.bookings.plan_to_date > 0);
  const row = v.rows.find((r) => r.name === "AE Self-Sourced");
  assert.ok(row, "kept for its plan");
  assert.equal(row.plan, ae.cells.bookings.plan_to_date);
  const lean = JSON.parse(JSON.stringify(funnel));
  const c = lean.rows.find((r) => r.id === "segment-source:Enterprise/AE Self-Sourced").cells.bookings;
  Object.assign(c, { actual: 0, forecast: null, plan: null, plan_to_date: null });
  assert.ok(!sourceVolume(lean, lean.rows.find((r) => r.id === "Enterprise"), BOOKINGS, todate).rows.some((r) => r.name === "AE Self-Sourced"));
});

test("a plan that is not implied is called a plan, and the legend says which", () => {
  const stated = JSON.parse(JSON.stringify(funnel));
  for (const r of stated.rows) if (r.hierarchy === "source-segment" && r.level === "source") r.cells.bookings.plan_basis = "stated";
  const v = sourceVolume(stated, stated.rows.find((r) => r.id === "total"), BOOKINGS, full);
  assert.equal(v.implied, false);
  assert.deepEqual(v.headers, ["Full-year forecast", "vs plan"]);
  assert.match(sourceVolumeHtml(v, "bookings"), /<\/i>plan<\/span>/);
  assert.match(sourceVolumeHtml(sourceVolume(funnel, rowIn("segment", "total"), BOOKINGS, full), "bookings"), /<\/i>modeled plan<\/span>/);
});

test("under page filters the source rows are the selection's own: they add up to the drawer's figures", () => {
  const filters = { segment: ["SMB"] };
  const view = filteredView(funnel, "segment", Infinity, filters);
  const row = view.rows.find((r) => r.level === "total");
  const cell = row.cells.bookings;
  const v = sourceVolume(funnel, row, BOOKINGS, full, filters);
  assert.ok(v.rows.length > 0);
  const sum = (k) => v.rows.reduce((n, r) => n + (r[k] ?? 0), 0);
  assert.equal(sum("actual"), cell.actual);
  assert.ok(Math.abs(sum("forecast") - cell.forecast) <= v.rows.length);
  assert.ok(sum("forecast") < sourceVolume(funnel, rowIn("segment", "total"), BOOKINGS, full).rows.reduce((n, r) => n + r.forecast, 0) / 2);
  const mid = filteredView(funnel, "segment", Infinity, { source: ["Inbound"] }).rows.find((r) => r.level === "total");
  assert.deepEqual(sourceVolume(funnel, mid, BOOKINGS, full, { source: ["Inbound"] }).rows.map((r) => r.name), ["Inbound"]);
});
