// The pure view model, tested against the committed document. No DOM here.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import {
  fmtMillions,
  fmtSignedMillions,
  fmtThousands,
  fmtSignedThousands,
  fmtDollars,
  fmtDate,
  fmtValue,
  cellView,
  barSegments,
  buildView,
  segmentDetail,
  evidenceView,
  checksView,
  unusedView,
  cellDrawer,
  itemDrawer,
  arrangeTable,
  toggleScenario,
  metricLabel,
  PARTS,
} from "./model.js";

const doc = JSON.parse(
  readFileSync(new URL("./data/demand_limited_1.json", import.meta.url)),
);
const clone = () => structuredClone(doc);
const sum = (xs) => xs.reduce((a, b) => a + b, 0);
const row = (view, name) => view.rows.find((r) => r.name === name);
const FOCUS = "win_rate|segment=Enterprise;source.group=Marketing";
const SEGMENTS = ["Total", "Enterprise", "Mid-Market", "SMB"];
const allItems = () => Object.values(doc.bridge).flatMap((b) => b.assumptions.items);

// ---- money and dates -------------------------------------------------------------------------

test("millions: two decimals, minus sign handled in one place", () => {
  assert.equal(fmtMillions(1220615718), "$12.21M");
  assert.equal(fmtMillions(-128084760), "−$1.28M");
  assert.equal(fmtMillions(0), "$0.00M");
  assert.equal(fmtMillions(1357436600), "$13.57M");
});

test("signed millions always carry a sign except zero", () => {
  assert.equal(fmtSignedMillions(190758864), "+$1.91M");
  assert.equal(fmtSignedMillions(-50758059), "−$0.51M");
  assert.equal(fmtSignedMillions(0), "$0.00M");
});

test("thousands for ranges: K below a million, M above, signed", () => {
  assert.equal(fmtThousands(46810518), "$468K");
  assert.equal(fmtSignedThousands(46810518), "+$468K");
  assert.equal(fmtSignedThousands(-21611766), "−$216K");
  assert.equal(fmtSignedThousands(0), "$0");
  assert.equal(fmtSignedThousands(150000000), "+$1.50M");
});

test("whole dollars with separators", () => {
  assert.equal(fmtDollars(3940000), "$39,400");
  assert.equal(fmtDollars(19210000), "$192,100");
  assert.equal(fmtDollars(1234567), "$12,346");
  assert.equal(fmtDollars(-100000), "−$1,000");
});

test("dates read as written, with no timezone drift", () => {
  assert.equal(fmtDate("2025-07-31", true), "Jul 31, 2025");
  assert.equal(fmtDate("2025-01-24", false), "Jan 24");
  assert.equal(fmtDate("2024-09-03", true), "Sep 3, 2024");
});

test("assumption values by unit", () => {
  assert.equal(fmtValue(0.28, "ratio"), "28%");
  assert.equal(fmtValue(0.1262011594284287, "ratio"), "12.6%");
  assert.equal(fmtValue(250, "days"), "250 d");
  assert.equal(fmtValue(200.80357142857142, "days"), "201 d");
  assert.equal(fmtValue(58000000, "cents"), "$580K");
  assert.equal(fmtValue(0.4439266426703168, "count"), "0.44");
  assert.equal(fmtValue(7, "count"), "7");
});

// ---- unavailable ----------------------------------------------------------------------------

test("an unavailable cell is an explicit not-available view value, never zero", () => {
  const v = cellView({ status: "unavailable", reason: "no run" }, fmtMillions);
  assert.deepEqual(v, { kind: "na", text: "not available", reason: "no run" });
  const s = cellView(
    { status: "substituted", cents: 5, reason: "stand-in" },
    fmtMillions,
  );
  assert.equal(s.kind, "substituted");
  assert.equal(s.reason, "stand-in");
  assert.equal(cellView(0, fmtMillions).kind, "value");
  assert.equal(cellView(0, fmtMillions).text, "$0.00M");
});

test("a mutated unavailable open amount reaches the grid as not available", () => {
  const d = clone();
  d.grid.SMB.open_amount_cents = { status: "unavailable", reason: "missing" };
  const smb = row(buildView(d), "SMB");
  assert.equal(smb.open.amount.kind, "na");
  assert.equal(smb.open.amount.reason, "missing");
});

test("the forecast carries no range: the view says so, with the reason", () => {
  const total = row(buildView(doc), "Total");
  assert.equal(total.forecastRange.kind, "na");
  assert.ok(total.forecastRange.reason.length > 0);
});

// ---- headline and rows -----------------------------------------------------------------------

test("headline gap equals the document's Total gap", () => {
  const v = buildView(doc);
  assert.equal(v.headline.gap.cents, doc.grid.Total.gap_cents);
  assert.equal(v.headline.gap.text, fmtMillions(doc.grid.Total.gap_cents));
  assert.equal(v.headline.forecast.cents, doc.grid.Total.forecast_cents);
  assert.equal(v.headline.target.cents, doc.grid.Total.target_cents);
});

test("rows: Total first, then the segments in document order", () => {
  const names = buildView(doc).rows.map((r) => r.name);
  assert.deepEqual(names, ["Total", "Enterprise", "Mid-Market", "SMB"]);
});

test("each row's four parts sum to its gap", () => {
  const v = buildView(doc);
  for (const r of v.rows) {
    assert.equal(sum(r.parts.map((p) => p.cents)), r.gap.cents, r.name);
  }
});

test("a negative gap is ahead: green, minus sign, noted ahead", () => {
  const mm = row(buildView(doc), "Mid-Market");
  assert.equal(mm.gap.tone, "good");
  assert.ok(mm.gap.text.startsWith("−$"));
  assert.equal(mm.gapNote, "ahead");
  const ent = row(buildView(doc), "Enterprise");
  assert.equal(ent.gap.tone, "bad");
  assert.equal(ent.gapNote, "short");
  assert.ok(!ent.gap.text.startsWith("−"));
});

test("the focus row is the document's focus segment", () => {
  const v = buildView(doc);
  assert.equal(row(v, "Enterprise").focus, true);
  assert.equal(row(v, "SMB").focus, false);
});

// ---- the diverging bar ------------------------------------------------------------------------

test("bar segments are proportional to the parts and share one zero line", () => {
  const v = buildView(doc);
  const unit = v.barUnit; // percent of the bar per cent
  for (const r of v.rows) {
    for (const seg of r.bar) {
      const part = r.parts.find((p) => p.key === seg.key);
      assert.ok(Math.abs(seg.width - Math.abs(part.cents) * unit) < 1e-9);
      if (part.cents >= 0) assert.ok(seg.left >= v.barZero - 1e-9);
      else assert.ok(seg.left + seg.width <= v.barZero + 1e-9);
    }
  }
});

test("bar segments stack outward from zero in the parts' order, and fit the bar", () => {
  const v = buildView(doc);
  for (const r of v.rows) {
    const right = r.bar.filter((s) => s.cents > 0);
    let at = v.barZero;
    for (const s of right) {
      assert.ok(Math.abs(s.left - at) < 1e-9);
      at += s.width;
    }
    assert.ok(at <= 100 + 1e-9);
    const left = r.bar.filter((s) => s.cents < 0);
    let edge = v.barZero;
    for (const s of left) {
      assert.ok(Math.abs(s.left + s.width - edge) < 1e-9);
      edge -= s.width;
    }
    assert.ok(edge >= -1e-9);
  }
});

test("the bar scale comes from the data: doubling every part leaves the widest at the limit", () => {
  const d = clone();
  for (const s of Object.values(d.bridge)) {
    for (const k of PARTS) {
      const p = s.parts[k];
      if (typeof p === "number") s.parts[k] = p * 2;
    }
  }
  const a = buildView(doc);
  const b = buildView(d);
  assert.ok(Math.abs(a.barUnit - 2 * b.barUnit) < 1e-12);
});

test("barSegments drops a part that is not available and flags it", () => {
  const segs = barSegments(
    {
      plan_never_tied: 100,
      state_against_phasing: { status: "unavailable", reason: "x" },
      evidence_refresh_of_unstated_inputs: -50,
      assumptions_not_holding: 0,
    },
    0.1,
    27,
  );
  const missing = segs.find((s) => s.key === "state_against_phasing");
  assert.equal(missing.width, 0);
  assert.equal(missing.unavailable, true);
});

// ---- segment detail ---------------------------------------------------------------------------

test("segment detail: four parts in the design's order with the gap total", () => {
  const d = segmentDetail(doc, "Enterprise");
  assert.deepEqual(
    d.parts.map((p) => p.key),
    [
      "plan_never_tied",
      "state_against_phasing",
      "assumptions_not_holding",
      "evidence_refresh_of_unstated_inputs",
    ],
  );
  assert.deepEqual([...PARTS].sort(), d.parts.map((p) => p.key).sort());
  assert.equal(d.total.cents, doc.grid.Enterprise.gap_cents);
  assert.equal(d.reconciles, true);
});

test("segment detail items: plan, evidence, and the dollar range removal to add-back", () => {
  const d = segmentDetail(doc, "Enterprise");
  const wr = d.items.find((i) => i.itemId === FOCUS);
  assert.ok(wr);
  assert.equal(wr.plan.text, "28%");
  assert.equal(wr.evidence.text, "12.6%");
  assert.equal(wr.range.text, "+$468K to +$492K");
  assert.equal(wr.range.low, 46810518);
  assert.equal(wr.range.high, 49216904);
  const cyc = d.items.find((i) => i.metric === "sales_cycle_median");
  assert.equal(cyc.range.low, -21611766);
  assert.equal(cyc.range.high, -10091549);
  assert.equal(cyc.range.tone, "good");
});

test("segment detail: items sorted by size, the rest folded with the shared remainder", () => {
  const d = segmentDetail(doc, "Enterprise");
  const all = doc.bridge.Enterprise.assumptions;
  assert.equal(d.items.length + d.smaller.items.length, all.items.length);
  assert.ok(d.items.length <= 6);
  const size = (i) => Math.max(Math.abs(i.range.low), Math.abs(i.range.high));
  const shown = Math.min(...d.items.map(size));
  for (const i of d.smaller.items) assert.ok(size(i) <= shown);
  assert.equal(d.smaller.range.low, all.add_back_remainder_cents);
  assert.equal(d.smaller.range.high, all.removal_remainder_cents);
});

test("an item opens a drawer when the document has evidence or a scenario for it", () => {
  for (const name of SEGMENTS) {
    const d = segmentDetail(doc, name);
    const views = d.items.concat(d.smaller.items);
    const items = doc.bridge[name].assumptions.items;
    assert.equal(views.length, items.length);
    for (const v of views) {
      const it = items.find((i) => i.item_id === v.itemId);
      assert.equal(v.hasEvidence, it.evidence_id !== null, v.itemId);
      assert.equal(v.hasDrawer, it.evidence_id !== null || it.scenario_id !== null, v.itemId);
    }
  }
  assert.ok(segmentDetail(doc, "Mid-Market").items.some((i) => i.hasEvidence));
});

test("an item with no evidence value is not available, with its note as reason", () => {
  const heads = segmentDetail(doc, "Enterprise")
    .items.concat(segmentDetail(doc, "Enterprise").smaller.items)
    .find((i) => i.metric === "provisional_planned_heads");
  assert.equal(heads.evidence.kind, "na");
  assert.ok(heads.evidence.reason.includes("requisitions"));
});

// ---- the what-if ------------------------------------------------------------------------------

const SC = (id) => doc.scenario_by_item[id];

test("the toggle moves Total forecast by exactly the add-back; reset restores it", () => {
  const base = buildView(doc);
  const plan = buildView(doc, { active: FOCUS });
  assert.equal(plan.headline.forecast.cents - base.headline.forecast.cents, SC(FOCUS).add_back_cents);
  assert.equal(plan.headline.gap.cents, doc.grid.Total.gap_cents - SC(FOCUS).add_back_cents);
  assert.deepEqual(buildView(doc, { active: null }), base);
  assert.equal(base.headline.forecast.cents, doc.grid.Total.forecast_cents);
});

test("the what-if reaches every grid row and says what was held", () => {
  const plan = buildView(doc, { active: FOCUS });
  for (const r of plan.rows) {
    assert.equal(r.forecast.cents, SC(FOCUS).forecast_cents[r.name]);
    assert.equal(r.gap.cents, SC(FOCUS).gap_cents[r.name]);
    if (r.forecastWas) assert.equal(r.forecastWas.cents, doc.grid[r.name].forecast_cents);
  }
  assert.equal(plan.scenario.conditional, SC(FOCUS).conditional);
  assert.equal(buildView(doc).scenario, null);
  assert.equal(plan.scenario.on, true);
});

test("any item with a scenario block drives the grid from its own block", () => {
  for (const id of Object.keys(doc.scenario_by_item)) {
    const v = buildView(doc, { active: id });
    for (const r of v.rows) {
      assert.equal(r.forecast.cents, SC(id).forecast_cents[r.name], id);
      assert.equal(r.gap.cents, SC(id).gap_cents[r.name], id);
    }
  }
});

test("exactly one what-if is active: turning on a second turns the first off", () => {
  const other = Object.keys(doc.scenario_by_item).find(
    (k) => k !== FOCUS && k.startsWith("mql_to_opportunity|source=Paid"),
  );
  let active = toggleScenario(null, FOCUS, "plan");
  assert.equal(active, FOCUS);
  active = toggleScenario(active, other, "plan");
  assert.equal(active, other);
  const v = buildView(doc, { active });
  assert.equal(v.headline.forecast.cents, SC(other).forecast_cents.Total);
  assert.equal(v.headline.gap.cents, SC(other).gap_cents.Total);
  assert.match(v.scenario.chip, /^What if: /);
  assert.match(v.scenario.chip, /as planned$/);
  assert.equal(buildView(doc, { active: FOCUS }).scenario.chip, "What if: Enterprise win rate (marketing-sourced) as planned");
});

test("as observed turns off only its own what-if; reset restores the base", () => {
  const other = "mql_to_opportunity|source=Paid";
  assert.equal(toggleScenario(FOCUS, FOCUS, "observed"), null);
  assert.equal(toggleScenario(FOCUS, other, "observed"), FOCUS);
  const base = buildView(doc);
  assert.deepEqual(buildView(doc, { active: toggleScenario(other, other, "observed") }), base);
});

test("an unknown or unusable scenario id changes nothing", () => {
  assert.deepEqual(buildView(doc, { active: "nope|x" }), buildView(doc));
  const d = clone();
  d.scenario_by_item[FOCUS] = { status: "unavailable", reason: "none" };
  assert.equal(buildView(d, { active: FOCUS }).headline.forecast.cents, d.grid.Total.forecast_cents);
});

test("the toggle has two points: observed and planned, from the item's own scenario", () => {
  const t = itemDrawer(doc, FOCUS).toggle;
  assert.equal(t.positions.length, 2);
  assert.equal(t.positions[0].text, "12.6%");
  assert.equal(t.positions[1].text, "28%");
  assert.equal(t.on, false);
  assert.equal(itemDrawer(doc, FOCUS, { active: FOCUS }).toggle.on, true);
});

test("a scenario-only item opens a drawer with plan, observed and the toggle, and no rows", () => {
  const paid = itemDrawer(doc, "mql_to_opportunity|source=Paid");
  assert.equal(paid.hasEvidence, false);
  assert.equal(paid.noRows, "no deal rows behind this input");
  assert.equal(paid.table, null);
  assert.equal(paid.toggle.positions[1].text, "17%");
  assert.equal(paid.toggle.positions[0].text, "21.6%");
  assert.equal(paid.toggle.addBack.cents, SC("mql_to_opportunity|source=Paid").add_back_cents);
});

test("an observed value the engine lacks is an explicit not-available", () => {
  const id = "provisional_carrying_capacity_per_ae|segment=SMB";
  const t = itemDrawer(doc, id).toggle;
  assert.equal(t.positions[0].kind, "na");
  assert.equal(t.positions[0].text, "not available");
  assert.ok(t.positions[0].reason.length > 0);
  assert.equal(t.positions[1].text, "11");
});

test("the line under the toggle is the block's own conditional; compound ones keep their baseline", () => {
  const scalar = itemDrawer(doc, FOCUS).toggle;
  assert.equal(scalar.conditional, SC(FOCUS).conditional);
  assert.equal(scalar.baseline, null);
  const id = "provisional_ramp_days|role=AE";
  const comp = itemDrawer(doc, id).toggle;
  assert.equal(comp.conditional, SC(id).conditional);
  assert.equal(comp.baseline, SC(id).baseline);
  assert.equal(comp.positions[0].text, "");
  assert.equal(comp.positions[1].label, `as planned: ${SC(id).label}`);
  assert.equal(comp.positions[1].text, "");
});

test("the header chip carries the additive reason once, on hover", () => {
  const v = buildView(doc, { active: FOCUS });
  assert.equal(v.scenario.hint, SC(FOCUS).additive_reason);
  assert.equal(v.scenario.conditional, SC(FOCUS).conditional);
});

test("an item with neither evidence nor scenario has no drawer", () => {
  const d = clone();
  const it = d.bridge.Total.assumptions.items.find((i) => i.item_id === "mql_to_opportunity|source=Paid");
  for (const b of Object.values(d.bridge)) for (const i of b.assumptions.items) if (i.item_id === it.item_id) i.scenario_id = null;
  d.scenario_by_item = {};
  assert.equal(itemDrawer(d, it.item_id), null);
  const views = segmentDetail(d, "Total");
  assert.equal(views.items.concat(views.smaller.items).find((i) => i.itemId === it.item_id).hasDrawer, false);
});

// ---- evidence ---------------------------------------------------------------------------------

test("win rate evidence shows both rates, labeled, and the counts with unresolved", () => {
  const e = evidenceView(doc, FOCUS);
  assert.equal(e.raw.text, "16.7%");
  assert.equal(e.raw.label, "of resolved deals");
  assert.equal(e.raw.detail, "8 of 48");
  assert.equal(e.modeled.text, "12.6%");
  assert.equal(e.modeled.label, "modeled");
  assert.equal(e.counts.text, "8 won · 40 lost · 8 unresolved in window");
  assert.ok(e.estimator.length > 0);
});

test("evidence deals: resolved only, whole dollars, filterable, sortable", () => {
  const e = evidenceView(doc, FOCUS);
  const src = doc.evidence_by_item[FOCUS];
  assert.equal(e.table.rows.length, src.deals.length);
  const won = arrangeTable(e.table, { filter: "won" });
  assert.equal(won.matching, src.counts.won);
  assert.equal(
    won.total.cents,
    sum(src.deals.filter((x) => x.outcome === "won").map((x) => x.amount_cents)),
  );
  assert.match(won.rows[0].cells.amount.text, /^\$[\d,]+$/);
  assert.match(won.rows[0].cells.days.text, /^\d+ d$/);
  assert.deepEqual(e.table.filterOptions.map((o) => o.value), ["won", "lost"]);
});

test("evidence stacks by quarter and source from the document's counts", () => {
  const e = evidenceView(doc, FOCUS);
  assert.equal(e.quarters.length, doc.evidence.by_fiscal_quarter_of_creation.length);
  assert.equal(e.quarters[0].label, "FY23 Q3");
  const tallest = Math.max(...e.quarters.map((q) => q.won + q.lost + q.unresolved));
  const heights = e.quarters.map((q) => q.heightPct.won + q.heightPct.lost + q.heightPct.unresolved);
  assert.ok(Math.abs(Math.max(...heights) - 100) < 1e-9);
  assert.equal(tallest > 0, true);
  const abm = e.sources.find((s) => s.name === "ABM");
  assert.equal(abm.won, 5);
  assert.ok(Math.abs(abm.widthPct.won + abm.widthPct.lost + abm.widthPct.unresolved - 100) < 1e-9);
});

test("unavailable evidence gives no drawer", () => {
  const d = clone();
  for (const k of Object.keys(d.evidence_by_item)) d.evidence_by_item[k] = { status: "unavailable", reason: "no trace" };
  assert.equal(evidenceView(d, FOCUS), null);
  assert.ok(segmentDetail(d, "Enterprise").items.every((i) => !i.hasEvidence));
});

// ---- checks, unused inputs ---------------------------------------------------------------------

test("all checks passing: no alert, and the footer counts them", () => {
  const v = buildView(doc);
  assert.equal(v.alert, null);
  const c = checksView(doc);
  assert.equal(c.total, doc.checks.length);
  assert.equal(c.passing, doc.checks.length);
  assert.equal(c.independent, doc.checks.filter((x) => x.kind === "independent").length);
  assert.equal(c.text, `${c.total} of ${c.total} checks pass (${c.independent} independent)`);
});

test("a failing check in a mutated copy surfaces as a top-level alert", () => {
  const d = clone();
  d.checks[3].ok = false;
  d.checks[3].difference_cents = 12345;
  const v = buildView(d);
  assert.ok(v.alert);
  assert.equal(v.alert.failing.length, 1);
  assert.equal(v.alert.failing[0].name, d.checks[3].name);
  assert.match(v.alert.text, /1 of \d+ checks fail/);
  assert.equal(checksView(d).passing, d.checks.length - 1);
});

test("unused plan inputs: one quiet count and a plain list", () => {
  const u = unusedView(doc);
  assert.ok(u.count > 0);
  assert.equal(u.text, `${u.count} plan inputs not used by the forecast`);
  assert.equal(u.items.length, u.count);
  assert.ok(u.items.every((i) => i.reason.length > 0));
});

test("notes appear only when there are some", () => {
  assert.equal(unusedView(doc).notes.length, doc.notes.length);
  const d = clone();
  d.notes = ["a note"];
  assert.deepEqual(unusedView(d).notes, ["a note"]);
});

// ---- header ------------------------------------------------------------------------------------

test("header reads the plan, freeze and as-of dates from meta", () => {
  const h = buildView(doc).header;
  assert.equal(h.asOf, "As of Jul 31, 2025");
  assert.equal(h.plan, "Plan FY25-v1, frozen Jan 24");
  assert.equal(h.synthetic, "Synthetic company");
});

test("the title names the focus segment when the plan ties in total", () => {
  const t = buildView(doc).title;
  assert.equal(t, "The plan ties in total. Enterprise doesn’t.");
});

test("the old figure is struck through only where the displayed value differs", () => {
  const plan = buildView(doc, { active: FOCUS });
  for (const name of ["Mid-Market", "SMB"]) {
    const r = row(plan, name);
    assert.equal(r.forecastWas, null, name);
    assert.equal(r.gapWas, null, name);
  }
  const ent = row(plan, "Enterprise");
  assert.equal(ent.forecastWas.text, fmtMillions(doc.grid.Enterprise.forecast_cents));
  assert.equal(ent.gapWas.text, fmtMillions(doc.grid.Enterprise.gap_cents));
  assert.ok(plan.headline.forecastWas && plan.headline.gapWas);
  for (const r of buildView(doc).rows) assert.equal(r.forecastWas, null);
});

test("a change that rounds to the same text is unchanged on screen", () => {
  const d = clone();
  d.scenario_by_item[FOCUS].forecast_cents.SMB += 300;
  d.scenario_by_item[FOCUS].gap_cents.SMB -= 300;
  assert.equal(row(buildView(d, { active: FOCUS }), "SMB").forecastWas, null);
});

test("the win rate's count reads as won of created deals", () => {
  const wr = segmentDetail(doc, "Enterprise").items.find((i) => i.itemId === FOCUS);
  assert.equal(wr.count, "8 won of 56 deals");
});

// ---- the cell drawers -------------------------------------------------------------------------

const lastClosedMonth = (m) => m.filter((x) => x.closed).length;

test("every grid cell has a drawer view for every row, the gap cell has none", () => {
  for (const name of SEGMENTS) {
    for (const cell of ["target", "plan", "closed", "forecast"]) {
      const d = cellDrawer(doc, name, cell);
      assert.ok(d, `${name} ${cell}`);
      assert.equal(d.cell, cell);
      assert.equal(d.segment, name);
      assert.equal(d.chart.months.length, cell === "closed" ? lastClosedMonth(doc.monthly[name]) : 12);
    }
    assert.equal(cellDrawer(doc, name, "gap"), null);
  }
});

const barSum = (chart, role) =>
  sum(chart.months.flatMap((m) => m.bars.filter((b) => b.role === role && b.cents !== null).map((b) => b.cents)));

test("target and plan charts: the monthly series sum to the grid figures; closed months are marked", () => {
  for (const name of SEGMENTS) {
    const d = cellDrawer(doc, name, "target");
    assert.equal(tickSum(d.chart), doc.grid[name].target_cents, name);
    assert.equal(barSum(d.chart, "plan"), doc.grid[name].plan_implied_cents, name);
    assert.deepEqual(
      d.chart.months.map((m) => m.closed),
      doc.monthly[name].map((m) => m.closed),
    );
    assert.equal(d.chart.months[0].label, "Feb");
    assert.equal(d.chart.months[11].label, "J");
    assert.equal(d.totals[0].text, fmtMillions(doc.grid[name].target_cents));
    assert.equal(d.totals[1].text, fmtMillions(doc.grid[name].plan_implied_cents));
  }
});

test("plan implied lists the plan's stated inputs for the segment", () => {
  for (const name of SEGMENTS) {
    const inputs = cellDrawer(doc, name, "plan").inputs;
    const items = doc.bridge[name].assumptions.items;
    assert.equal(inputs.length, items.length);
    const wr = inputs.find((i) => i.metric === "Win rate" && i.lane.includes("marketing"));
    if (name === "Enterprise") assert.equal(wr.plan, "28%");
  }
  assert.equal(cellDrawer(doc, "Enterprise", "target").inputs, null);
});

test("a target the plan does not state is a not-available bar, never zero", () => {
  const d = clone();
  d.monthly.SMB[2].target_cents = { status: "unavailable", reason: "no target stated" };
  const m = cellDrawer(d, "SMB", "target").chart.months[2];
  const bar = m.tick;
  assert.equal(bar.kind, "na");
  assert.equal(bar.cents, null);
  assert.equal(bar.reason, "no target stated");
  assert.match(m.title, /target not available/);
});

test("closed to date: actual by month with the target tick, summing to the grid", () => {
  for (const name of SEGMENTS) {
    const d = cellDrawer(doc, name, "closed");
    assert.equal(barSum(d.chart, "actual"), doc.grid[name].closed_to_date_cents, name);
    assert.ok(d.chart.months.every((m) => m.closed && m.tick !== null));
    assert.equal(d.totals[0].text, fmtMillions(doc.grid[name].closed_to_date_cents));
  }
});

test("closed to date: won deals sum to the closed figure and the total line matches the grid", () => {
  for (const name of SEGMENTS) {
    const t = cellDrawer(doc, name, "closed").table;
    const all = arrangeTable(t, {});
    assert.equal(all.total.cents, doc.grid[name].closed_to_date_cents, name);
    assert.equal(all.total.text, fmtMillions(doc.grid[name].closed_to_date_cents), name);
    assert.equal(all.total.count, doc.deals.reconciliation[name === "Total" ? "Total" : name].closed_won_count);
    assert.deepEqual(
      t.columns.map((c) => c.key),
      ["id", "source", "created", "closed", "cycle", "amount"],
    );
  }
});

test("a deals table sorts by closed date descending first, then by any column, both ways", () => {
  const t = cellDrawer(doc, "Mid-Market", "closed").table;
  assert.deepEqual([t.defaultSort.key, t.defaultSort.dir], ["closed", "desc"]);
  const first = arrangeTable(t, {}).rows.map((r) => r.sort.closed);
  assert.deepEqual(first, [...first].sort().reverse());
  const asc = arrangeTable(t, { sortKey: "amount", dir: "asc" }).rows.map((r) => r.sort.amount);
  assert.deepEqual(asc, [...asc].sort((a, b) => a - b));
  const desc = arrangeTable(t, { sortKey: "cycle", dir: "desc" }).rows.map((r) => r.sort.cycle);
  assert.deepEqual(desc, [...desc].sort((a, b) => b - a));
  const ids = arrangeTable(t, { sortKey: "id", dir: "asc" }).rows.map((r) => r.id);
  assert.deepEqual(ids, [...ids].sort());
});

test("sorting keeps rows with no value last in either direction and ties in a stable order", () => {
  const t = {
    columns: [{ key: "n" }],
    defaultSort: { key: "n", dir: "asc" },
    filterOptions: [],
    rows: [
      { id: "a", cells: {}, sort: { n: 2 }, tags: {}, cents: 1 },
      { id: "b", cells: {}, sort: { n: null }, tags: {}, cents: 1 },
      { id: "c", cells: {}, sort: { n: 2 }, tags: {}, cents: 1 },
      { id: "d", cells: {}, sort: { n: 1 }, tags: {}, cents: 1 },
    ],
  };
  assert.deepEqual(arrangeTable(t, {}).rows.map((r) => r.id), ["d", "a", "c", "b"]);
  assert.deepEqual(arrangeTable(t, { dir: "desc" }).rows.map((r) => r.id), ["a", "c", "d", "b"]);
});

test("filter by source lane: options come from the data, counts add up, total follows the filter", () => {
  const t = cellDrawer(doc, "Total", "closed").table;
  const opts = t.filterOptions;
  assert.equal(opts[0].value, null);
  assert.equal(opts[0].label, "All");
  assert.equal(opts[0].count, t.rows.length);
  assert.equal(sum(opts.slice(1).map((o) => o.count)), t.rows.length);
  const names = new Set(doc.deals.closed_won.map((d) => d.source_lane.split("=").pop()));
  assert.deepEqual(new Set(opts.slice(1).map((o) => o.value)), names);
  const ev = opts.find((o) => o.value === "Events");
  const a = arrangeTable(t, { filter: "Events" });
  assert.equal(a.matching, ev.count);
  assert.equal(a.total.cents, sum(doc.deals.closed_won.filter((d) => d.source_lane.endsWith("=Events")).map((d) => d.amount_cents)));
  assert.ok(a.rows.every((r) => r.tags.source === "Events"));
});

test("the first paint is capped and says how many more there are", () => {
  const t = cellDrawer(doc, "Total", "closed").table;
  const a = arrangeTable(t, { limit: 100 });
  assert.equal(a.rows.length, 100);
  assert.equal(a.matching, t.rows.length);
  assert.equal(a.hidden, t.rows.length - 100);
  assert.equal(arrangeTable(t, {}).hidden, 0);
  assert.equal(arrangeTable(t, { limit: 100, filter: "Partner" }).hidden, 0);
});

test("forecast composition: four parts sum to the forecast and the bar is proportional", () => {
  for (const name of SEGMENTS) {
    const c = cellDrawer(doc, name, "forecast").composition;
    assert.deepEqual(c.parts.map((p) => p.key), ["closed_to_date_cents", "from_open_deals_cents", "from_lost_deals_reopening_cents", "from_future_pipeline_not_yet_created_cents"]);
    assert.deepEqual(c.parts.map((p) => p.label), ["Closed to date", "Expected from open deals", "Lost deals reopening", "Pipeline not yet created"]);
    assert.ok(Math.abs(sum(c.parts.map((p) => p.cents)) - doc.grid[name].forecast_cents) <= 12, name);
    assert.ok(Math.abs(sum(c.parts.map((p) => p.width)) - 100) < 1e-9);
    const total = sum(c.parts.map((p) => p.cents));
    for (const p of c.parts) assert.ok(Math.abs(p.width - (p.cents / total) * 100) < 1e-9);
    assert.equal(c.parts[0].left, 0);
    assert.ok(Math.abs(c.parts[1].left - c.parts[0].width) < 1e-9);
    assert.equal(c.parts[0].text, fmtMillions(doc.forecast_composition[name].closed_to_date_cents));
    assert.equal(c.forecast.text, fmtMillions(doc.grid[name].forecast_cents));
  }
});

test("the open-deal line carries the document's own definition", () => {
  const c = cellDrawer(doc, "Enterprise", "forecast").composition;
  assert.equal(c.parts[1].hint, doc.forecast_composition.Total.definitions.from_open_deals_cents);
  assert.equal(c.parts[2].hint, doc.forecast_composition.Total.definitions.from_lost_deals_reopening_cents);
});

test("forecast chart: actual for closed months, forecast for the rest, against target", () => {
  for (const name of SEGMENTS) {
    const d = cellDrawer(doc, name, "forecast");
    const roles = d.chart.months.map((m) => m.bars[0].role);
    assert.deepEqual(roles, doc.monthly[name].map((m) => (m.closed ? "actual" : "forecast")));
    assert.equal(sum(d.chart.months.map((m) => m.bars[0].cents)), doc.grid[name].forecast_cents, name);
    assert.ok(d.chart.months.every((m) => m.tick !== null));
  }
});

test("forecast: open deals sum to the listed amount, sortable, filterable by stage", () => {
  for (const name of SEGMENTS) {
    const t = cellDrawer(doc, name, "forecast").table;
    const all = arrangeTable(t, {});
    assert.equal(all.total.cents, doc.grid[name].open_amount_cents, name);
    assert.equal(all.total.count, doc.grid[name].open_deal_count, name);
    assert.deepEqual(t.columns.map((c) => c.key), ["id", "source", "stage", "age", "amount", "prob", "expected"]);
  }
  const t = cellDrawer(doc, "Total", "forecast").table;
  assert.equal(t.filterField, "stage");
  assert.deepEqual(new Set(t.filterOptions.slice(1).map((o) => o.value)), new Set(doc.deals.open.map((d) => d.stage)));
  const prop = arrangeTable(t, { filter: "Proposal", sortKey: "age", dir: "desc" });
  assert.ok(prop.rows.every((r) => r.tags.stage === "Proposal"));
  const ages = prop.rows.map((r) => r.sort.age);
  assert.deepEqual(ages, [...ages].sort((a, b) => b - a));
});

test("an open deal with no amount is not available, not zero, and the total says so", () => {
  const d = clone();
  d.deals.open[0].amount_cents = { status: "unavailable", reason: "none on record" };
  const t = cellDrawer(d, "Total", "forecast").table;
  const r = arrangeTable(t, {});
  const na = r.rows.find((x) => x.id === d.deals.open[0].id);
  assert.equal(na.cells.amount.kind, "na");
  assert.equal(na.cells.amount.reason, "none on record");
  assert.equal(r.total.unknown, 1);
});

test("won deals in the open month are reported apart and kept out of the closed table", () => {
  const d = clone();
  d.deals.closed_won[0].closed = "2025-08-05";
  d.deals.reconciliation[d.deals.closed_won[0].segment].won_after_last_closed_month_cents = d.deals.closed_won[0].amount_cents;
  const t = cellDrawer(d, "Total", "closed").table;
  assert.equal(t.rows.length, d.deals.closed_won.length - 1);
  assert.match(t.note, /open month/);
});

// ---- the item drawers --------------------------------------------------------------------------

test("every item with an evidence_id yields a drawer with the fields its metric needs", () => {
  const items = allItems().filter((i) => i.evidence_id);
  assert.equal(new Set(items.map((i) => i.evidence_id)).size, Object.keys(doc.evidence_by_item).length);
  for (const it of items) {
    const d = itemDrawer(doc, it.item_id);
    assert.ok(d && d.hasEvidence, it.item_id);
    assert.equal(d.boxes.length, 3);
    assert.ok(d.boxes.every((b) => b.text && b.label), it.item_id);
    assert.ok(d.quarters.length > 0 && d.sources.length > 0 && d.table.rows.length > 0, it.item_id);
    assert.ok(d.window.length > 0);
    assert.ok(d.toggle, it.item_id);
    const src = doc.evidence_by_item[it.evidence_id];
    assert.equal(d.table.rows.length, src.deals.length);
    const keys = d.table.columns.map((c) => c.key);
    if (it.metric === "sales_cycle_median") assert.ok(keys.includes("cycle") && !keys.includes("amount"));
    if (it.metric === "average_deal") assert.ok(keys.includes("amount") && !keys.includes("days"));
    if (it.metric === "win_rate") assert.ok(keys.includes("days") && keys.includes("amount"));
  }
});

test("sales cycle: plan days, modeled days, raw median and mean with the count, the note on hover", () => {
  const id = "sales_cycle_median|segment=Enterprise;source.group=Marketing";
  const d = itemDrawer(doc, id);
  const src = doc.evidence_by_item[id];
  assert.equal(d.title, "Sales cycle");
  assert.equal(d.boxes[0].text, "250 d");
  assert.equal(d.boxes[1].text, "201 d");
  assert.equal(d.boxes[2].text, "143 d");
  assert.match(d.boxes[2].sub, /mean 201 d/);
  assert.match(d.boxes[2].sub, new RegExp(`${src.raw_won_cycle_days.won} won`));
  assert.equal(d.boxes[2].hint, src.definitions.raw_won_cycle_days);
});

test("average deal: plan, modeled, raw mean and median of won amounts", () => {
  const id = "average_deal|segment=Enterprise;source.group=Marketing";
  const d = itemDrawer(doc, id);
  const src = doc.evidence_by_item[id];
  assert.equal(d.boxes[0].text, fmtThousands(src.plan_value));
  assert.equal(d.boxes[1].text, fmtThousands(src.modeled_cents));
  assert.equal(d.boxes[2].text, fmtThousands(src.raw_won_amount_cents.mean));
  assert.match(d.boxes[2].sub, new RegExp(fmtThousands(src.raw_won_amount_cents.median).replace("$", "\\$")));
  assert.equal(d.hasLost, false);
  assert.equal(arrangeTable(d.table, {}).total.cents, sum(src.deals.map((x) => x.amount_cents)));
});

test("an item drawer names its segment and lane", () => {
  const d = itemDrawer(doc, FOCUS);
  assert.equal(d.title, "Win rate");
  assert.equal(d.subtitle, "Enterprise · marketing-sourced");
  assert.equal(d.boxes[0].text, "28%");
  assert.equal(d.hasLost, true);
});

test("the item rows carry the ids the drawer needs", () => {
  const wr = segmentDetail(doc, "Enterprise").items.find((i) => i.itemId === FOCUS);
  assert.equal(wr.hasEvidence, true);
  assert.equal(wr.scenarioId, FOCUS);
  const live = segmentDetail(doc, "Enterprise", { active: FOCUS }).items.find((i) => i.itemId === FOCUS);
  assert.equal(live.live, true);
  assert.equal(wr.live, false);
});

// ---- final field names ---------------------------------------------------------------------------

test("a sales cycle that is not like for like says so, with its reason, on the drawer and the row", () => {
  const id = "sales_cycle_median|segment=Enterprise;source.group=Marketing";
  const src = doc.evidence_by_item[id];
  assert.equal(src.comparable, false);
  const e = itemDrawer(doc, id);
  assert.equal(e.notLikeForLike.text, "not like for like");
  assert.equal(e.notLikeForLike.reason, src.comparable_reason);
  const row = segmentDetail(doc, "Enterprise").items.concat(segmentDetail(doc, "Enterprise").smaller.items).find((i) => i.itemId === id);
  assert.equal(row.notLikeForLike.reason, src.comparable_reason);
  assert.ok(row.range.low !== undefined);
  assert.equal(itemDrawer(doc, FOCUS).notLikeForLike, null);
  const wr = segmentDetail(doc, "Enterprise").items.find((i) => i.itemId === FOCUS);
  assert.equal(wr.notLikeForLike, null);
});

test("the plan and modeled boxes of a cycle carry their own basis on hover", () => {
  const id = "sales_cycle_median|segment=Enterprise;source.group=Marketing";
  const src = doc.evidence_by_item[id];
  const d = itemDrawer(doc, id);
  assert.equal(d.boxes[0].hint, src.plan_basis);
  assert.equal(d.boxes[1].hint, src.modeled_basis);
  assert.equal(d.boxes[1].text, "201 d");
  assert.equal(d.boxes[2].text, "143 d");
  assert.equal(d.boxes[1].low, false);
});

// ---- the month charts --------------------------------------------------------------------------

const tickSum = (chart) => sum(chart.months.map((m) => m.tick.cents ?? 0));

test("every month chart reads the same way: filled bar is the cell's own quantity, tick is the target", () => {
  for (const name of SEGMENTS) {
    const t = cellDrawer(doc, name, "target").chart;
    assert.equal(barSum(t, "plan"), doc.grid[name].plan_implied_cents);
    assert.equal(tickSum(t), doc.grid[name].target_cents);
    assert.ok(t.months.every((m) => m.bars.length === 1 && m.bars[0].role === "plan"));
    assert.equal(cellDrawer(doc, name, "plan").chart.months.length, 12);
  }
});

test("each chart has a one-line key naming its tick and its bars", () => {
  const key = (cell) => cellDrawer(doc, "Total", cell).key.map((k) => `${k.shape}:${k.text}`);
  assert.deepEqual(key("target"), ["tick:target", "bar:plan’s inputs imply"]);
  assert.deepEqual(key("closed"), ["tick:target", "bar:closed"]);
  assert.deepEqual(key("forecast"), ["tick:target", "bar:closed", "bar:forecast"]);
});

test("the chart names its top value, and the longest bar or tick reaches it", () => {
  for (const name of SEGMENTS) {
    for (const cell of ["target", "closed", "forecast"]) {
      const c = cellDrawer(doc, name, cell).chart;
      assert.match(c.scale.text, /^\$\d+(\.\d)?M$|^\$\d+K$/);
      const tops = c.months.flatMap((m) => [...m.bars, m.tick].map((b) => b.pct));
      assert.ok(Math.abs(Math.max(...tops) - 100) < 1e-9);
    }
  }
  const total = cellDrawer(doc, "Total", "target").chart;
  const max = Math.max(...doc.monthly.Total.flatMap((m) => [m.target_cents, m.plan_implied_cents]));
  assert.equal(total.scale.cents, max);
});

test("month labels: three letters for the first and every third, initials otherwise, the fiscal year start marked", () => {
  const c = cellDrawer(doc, "Total", "target").chart;
  assert.deepEqual(c.months.map((m) => m.label), ["Feb", "M", "A", "May", "J", "J", "Aug", "S", "O", "Nov", "D", "J"]);
  assert.deepEqual(c.months.map((m) => m.fyStart), [true, ...Array(11).fill(false)]);
  assert.equal(c.months[0].fyTag, "FY25");
  const closed = cellDrawer(doc, "Total", "closed").chart;
  assert.equal(closed.months[0].label, "Feb");
});

// ---- plan inputs, humanized, clickable ------------------------------------------------------------

test("provisional metrics have human names from one map; unknown ones fall back to their id, not dropped", () => {
  assert.equal(metricLabel("provisional_ae_self_sourced_per_ramped_month"), "AE self-sourced opportunities per ramped month");
  assert.equal(metricLabel("provisional_bdr_opps_per_ramped_month"), "BDR opportunities per ramped month");
  assert.equal(metricLabel("provisional_carrying_capacity_per_ae"), "Carrying capacity per AE");
  assert.equal(metricLabel("provisional_planned_heads"), "Planned heads");
  assert.equal(metricLabel("provisional_ramp_days"), "Ramp days");
  assert.equal(metricLabel("provisional_hire_slip_days"), "Hire slip days");
  assert.equal(metricLabel("win_rate"), "Win rate");
  assert.equal(metricLabel("sales_cycle_median"), "Sales cycle");
  assert.equal(metricLabel("brand_new_metric"), "brand new metric");
});

test("every metric in the document has a name from the map, none left as an id", () => {
  for (const it of allItems()) assert.ok(!/_/.test(metricLabel(it.metric)), it.metric);
});

test("plan inputs rows open the item's drawer when the document has one", () => {
  for (const name of SEGMENTS) {
    const inputs = cellDrawer(doc, name, "plan").inputs;
    const items = doc.bridge[name].assumptions.items;
    inputs.forEach((row, i) => {
      assert.equal(row.itemId, items[i].item_id);
      assert.equal(row.hasDrawer, items[i].evidence_id !== null || items[i].scenario_id !== null);
    });
  }
});

// ---- the forecast drawer under a what-if --------------------------------------------------------------

test("under a what-if the forecast drawer shows the what-if figure with the base struck, composition before it", () => {
  const base = cellDrawer(doc, "Enterprise", "forecast");
  assert.equal(base.totals[0].was, null);
  const on = cellDrawer(doc, "Enterprise", "forecast", { active: FOCUS });
  assert.equal(on.totals[0].cents, SC(FOCUS).forecast_cents.Enterprise);
  assert.equal(on.totals[0].was.text, fmtMillions(doc.grid.Enterprise.forecast_cents));
  assert.equal(on.composition.forecast.text, fmtMillions(doc.grid.Enterprise.forecast_cents));
  assert.equal(on.beforeWhatIf, true);
  const same = cellDrawer(doc, "Mid-Market", "forecast", { active: FOCUS });
  assert.equal(same.totals[0].was, null);
});

// ---- round 3 -----------------------------------------------------------------------------------

test("the what-if forecast label stays short; the full description rides on hover", () => {
  const on = buildView(doc, { active: FOCUS });
  assert.equal(on.headline.forecastLabel, "Forecast, what-if");
  assert.equal(on.headline.forecastWhy, `${on.scenario.name} as planned: ${SC(FOCUS).conditional}`);
  assert.equal(buildView(doc).headline.forecastLabel, "Forecast today");
});

test("the document's conditional text is sentence-cased for display, never rewritten", () => {
  const t = itemDrawer(doc, FOCUS).toggle;
  assert.equal(t.conditional, SC(FOCUS).conditional);
  assert.equal(t.sentence, SC(FOCUS).conditional.charAt(0).toUpperCase() + SC(FOCUS).conditional.slice(1));
  assert.match(t.sentence, /^Conditional what-if/);
});

// ---- what the forecast expects from each open deal --------------------------------------------------

const TOL = 12; // the document's own composition tolerance, in cents
const expectedSum = (rows) => sum(rows.map((r) => r.sort.expected));

test("open deals: expected values per segment add up to the forecast's open-deal part", () => {
  for (const name of SEGMENTS) {
    const t = cellDrawer(doc, name, "forecast").table;
    const open = doc.forecast_composition[name].from_open_deals_cents;
    assert.ok(Math.abs(expectedSum(t.rows) - open) <= TOL, name);
    assert.equal(arrangeTable(t, {}).total.expectedCents, expectedSum(t.rows));
  }
});

test("open deals table: win probability and expected after the amount, expected descending first", () => {
  const t = cellDrawer(doc, "Total", "forecast").table;
  assert.deepEqual(t.columns.map((c) => c.key), ["id", "source", "stage", "age", "amount", "prob", "expected"]);
  assert.deepEqual([t.defaultSort.key, t.defaultSort.dir], ["expected", "desc"]);
  const a = arrangeTable(t, {}).rows.map((r) => r.sort.expected);
  assert.deepEqual(a, [...a].sort((x, y) => y - x));
  const p = arrangeTable(t, { sortKey: "prob", dir: "asc" }).rows.map((r) => r.sort.prob);
  assert.deepEqual(p, [...p].sort((x, y) => x - y));
});

test("the win probability reads as a whole percent, the expected figure in dollars", () => {
  const t = cellDrawer(doc, "Total", "forecast").table;
  const src = doc.deals.open.find((d) => d.id === t.rows[0].id);
  const r = t.rows[0];
  assert.equal(r.cells.prob.text, `${Math.round(src.win_probability_fiscal_year * 100)}%`);
  assert.equal(r.cells.expected.text, fmtDollars(src.expected_cents_fiscal_year));
  assert.match(r.cells.prob.text, /^\d+%$/);
});

test("the probability header carries the document's own basis, nothing else", () => {
  const t = cellDrawer(doc, "Total", "forecast").table;
  assert.equal(t.columns.find((c) => c.key === "prob").hint, doc.deals.expected_by_deal.basis);
  assert.equal(t.columns.find((c) => c.key === "expected").hint ?? null, null);
});

test("the expected bar is scaled to the largest expected value among the visible rows", () => {
  const t = cellDrawer(doc, "Total", "forecast").table;
  const all = arrangeTable(t, {});
  const top = Math.max(...all.rows.map((r) => r.sort.expected));
  for (const r of all.rows) assert.ok(Math.abs(r.bar - (r.sort.expected / top) * 100) < 1e-9);
  const stage = arrangeTable(t, { filter: "Discovery" });
  const top2 = Math.max(...stage.rows.map((r) => r.sort.expected));
  assert.ok(Math.abs(Math.max(...stage.rows.map((r) => r.bar)) - 100) < 1e-9);
  assert.ok(top2 <= top);
  assert.equal(arrangeTable(cellDrawer(doc, "Total", "closed").table, {}).rows[0].bar, undefined);
});

test("the totals line names the listed and the expected dollars", () => {
  const a = arrangeTable(cellDrawer(doc, "Enterprise", "forecast").table, {});
  assert.equal(
    a.total.line,
    `${a.total.count} deals, ${fmtMillions(a.total.cents)} listed, ${fmtMillions(a.total.expectedCents)} expected this year`,
  );
  const c = arrangeTable(cellDrawer(doc, "Enterprise", "closed").table, {});
  assert.equal(c.total.line, `${c.total.count} deals, ${fmtMillions(c.total.cents)}`);
});

test("each stage filter carries its expected dollars and they add to the whole", () => {
  const t = cellDrawer(doc, "Total", "forecast").table;
  const stages = t.filterOptions.slice(1);
  for (const o of stages) {
    const rows = t.rows.filter((r) => r.tags.stage === o.value);
    assert.equal(o.expected.cents, expectedSum(rows));
    assert.equal(o.expected.text, fmtMillions(expectedSum(rows)));
  }
  assert.equal(sum(stages.map((o) => o.expected.cents)), t.filterOptions[0].expected.cents);
  assert.equal(cellDrawer(doc, "Total", "closed").table.filterOptions[1].expected, undefined);
});

test("a deal with no recorded amount shows its expected figure marked as the lane's average size", () => {
  const d = clone();
  Object.assign(d.deals.open[0], { amount_cents: { status: "unavailable", reason: "none on record" }, expected_uses_lane_average_size: true });
  const r = arrangeTable(cellDrawer(d, "Total", "forecast").table, {}).rows.find((x) => x.id === d.deals.open[0].id);
  assert.equal(r.cells.amount.kind, "na");
  assert.equal(r.cells.expected.imputed, true);
  assert.match(r.cells.expected.reason, /average/);
  assert.equal(arrangeTable(cellDrawer(doc, "Total", "forecast").table, {}).rows.every((x) => !x.cells.expected.imputed), true);
});

test("the open-deal figure carries its two sources on hover", () => {
  const parts = cellDrawer(doc, "Enterprise", "forecast").composition.parts;
  const c = doc.forecast_composition.Enterprise;
  assert.equal(parts[1].detail, `${fmtThousands(c.from_open_deals_current_spell_cents)} on each deal’s current run, ${fmtThousands(c.from_open_deals_after_reopen_cents)} from being lost and reopened later`);
  assert.equal(parts.length, 4);
  assert.equal(parts.some((p) => p.split !== undefined), false);
});

test("a row's win and expected cells say how much is after a loss and a reopening, only when there is some", () => {
  const t = cellDrawer(doc, "Total", "forecast").table;
  const some = doc.deals.open.find((d) => d.expected_cents_after_reopen_fiscal_year > 0);
  const r = t.rows.find((x) => x.id === some.id);
  assert.match(r.cells.prob.detail, /^of which [\d.]+% after being lost and reopened$/);
  assert.equal(r.cells.expected.detail, `of which ${fmtDollars(some.expected_cents_after_reopen_fiscal_year)} after being lost and reopened`);
  const d = clone();
  Object.assign(d.deals.open[0], { win_probability_after_reopen_fiscal_year: 0, expected_cents_after_reopen_fiscal_year: 0 });
  const z = cellDrawer(d, "Total", "forecast").table.rows.find((x) => x.id === d.deals.open[0].id);
  assert.equal(z.cells.prob.detail, undefined);
  assert.equal(z.cells.expected.detail, undefined);
});

test("small figures read in thousands, never as zero millions", () => {
  const parts = cellDrawer(doc, "Enterprise", "forecast").composition.parts;
  assert.equal(parts[2].text, fmtThousands(doc.forecast_composition.Enterprise.from_lost_deals_reopening_cents));
  assert.match(parts[2].text, /^\$\d+K$/);
  for (const name of SEGMENTS) {
    for (const p of cellDrawer(doc, name, "forecast").composition.parts) assert.doesNotMatch(p.text, /^\$0\.00M$/);
  }
});

test("nothing on the screen's model still speaks of an allowance", () => {
  assert.equal(JSON.stringify(cellDrawer(doc, "Total", "forecast")).includes("allowance"), false);
});

test("the closed cell's sub-line adds the expected dollars from open deals", () => {
  for (const r of buildView(doc).rows) {
    const c = doc.forecast_composition[r.name];
    assert.equal(r.open.expected, `${fmtMillions(c.from_open_deals_cents)} expected`);
    assert.equal(r.open.text, `${r.open.count} open · ${r.open.amount.text} listed · ${fmtMillions(c.from_open_deals_cents)} expected`);
  }
});

test("the open deals table has no created column; the created date rides on the age cell", () => {
  const t = cellDrawer(doc, "Total", "forecast").table;
  assert.equal(t.columns.some((c) => c.key === "created"), false);
  const src = doc.deals.open.find((d) => d.id === t.rows[0].id);
  assert.equal(t.rows[0].cells.age.detail, `Created ${fmtDate(src.created, true)}`);
  assert.equal(t.rows[0].cells.age.text, `${src.age_days} d`);
});
