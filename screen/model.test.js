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
  fieldLabel,
  PARTS,
  firmness,
  FIRM_BELOW,
  firmnessTriple,
  SOFT_FROM,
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
  assert.equal(wr.evidence.text, fmtValue(doc.evidence_by_item[FOCUS].modeled_rate, "ratio"));
  assert.equal(wr.range.text, "+$425K to +$447K");
  assert.equal(wr.range.low, 42531100);
  assert.equal(wr.range.high, 44684204);
  const cyc = d.items.find((i) => i.metric === "sales_cycle_median");
  assert.equal(cyc.range.low, -20987409);
  assert.equal(cyc.range.high, -10315161);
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
  assert.equal(t.positions[0].text, fmtValue(doc.evidence_by_item[FOCUS].modeled_rate, "ratio"));
  assert.equal(t.positions[1].text, "28%");
  assert.equal(t.on, false);
  assert.equal(itemDrawer(doc, FOCUS, { active: FOCUS }).toggle.on, true);
});

test("a scenario-only item opens a drawer with plan, observed and the toggle, and no rows", () => {
  const bare = clone();
  bare.evidence_by_item = {};
  const paid = itemDrawer(bare, "mql_to_opportunity|source=Paid");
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
  d.evidence_by_item = {};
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
  assert.equal(e.modeled.text, fmtValue(doc.evidence_by_item[FOCUS].modeled_rate, "ratio"));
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
  assert.equal(c.text, `${c.total} of ${c.total} checks pass`);
});

test("a failing check in a mutated copy surfaces as a top-level alert", () => {
  const d = clone();
  d.checks[3].ok = false;
  d.checks[3].status = "failed";
  d.checks[3].difference_cents = 12345;
  d.check_summary = { ok: d.checks.length - 1, skipped: 0, failed: 1 };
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
  const d = clone();
  d.grid.Total.plan_implied_cents = d.grid.Total.target_cents;
  assert.equal(buildView(d).title, "The plan ties in total. Enterprise doesn’t.");
  delete d.meta.focus_segment;
  assert.equal(buildView(d).title, "The plan ties in total.");
});

test("a plan that does not tie says by how much, in total and in the focus segment", () => {
  const d = clone();
  d.grid.Total.target_cents = 1_000_000_000;
  d.grid.Total.plan_implied_cents = 974_000_000;
  d.grid.Enterprise.target_cents = 500_000_000;
  d.grid.Enterprise.plan_implied_cents = 291_000_000;
  assert.equal(
    buildView(d).title,
    "The plan’s own inputs fall $0.26M short of target in total, and $2.09M short in Enterprise.",
  );
  d.grid.Enterprise.plan_implied_cents = 520_000_000;
  assert.equal(
    buildView(d).title,
    "The plan’s own inputs fall $0.26M short of target in total, and run $0.20M above it in Enterprise.",
  );
  d.grid.Total.plan_implied_cents = 1_050_000_000;
  delete d.meta.focus_segment;
  assert.equal(buildView(d).title, "The plan’s own inputs run $0.50M above target in total.");
});

test("the demo company's title", () => {
  assert.equal(
    buildView(doc).title,
    "The plan’s own inputs fall $0.26M short of target in total, and $2.09M short in Enterprise.",
  );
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
    noun: ["deal", "deals"],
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
  const items = allItems().filter((i) => i.evidence_id && !doc.evidence_by_item[i.evidence_id].rows_kind);
  assert.ok(items.length > 0);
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
  assert.equal(d.boxes[1].text, fmtValue(src.modeled_days, "days"));
  assert.equal(d.boxes[2].text, fmtValue(src.raw_won_cycle_days.median, "days"));
  assert.match(d.boxes[2].sub, new RegExp(`mean ${fmtValue(src.raw_won_cycle_days.mean, "days")}`));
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
  assert.equal(d.boxes[1].text, fmtValue(src.modeled_days, "days"));
  assert.equal(d.boxes[2].text, fmtValue(src.raw_won_cycle_days.median, "days"));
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

// ---- the checks footer, from check_summary --------------------------------------------------------

test("the checks line reads check_summary: passes of all, skipped only when there are some", () => {
  const c = checksView(doc);
  assert.equal(c.text, `${doc.check_summary.ok} of ${doc.checks.length} checks pass`);
  assert.ok(!/skipped/.test(c.text));
  const d = clone();
  d.checks[0] = { ...d.checks[0], ok: null, status: "skipped", reason: "nothing was compared", difference_cents: null, difference: null };
  d.check_summary = { ok: d.checks.length - 1, skipped: 1, failed: 0 };
  const v = checksView(d);
  assert.equal(v.text, `${d.checks.length - 1} of ${d.checks.length} checks pass, 1 skipped`);
  assert.equal(v.items[0].status, "skipped");
  assert.equal(v.items[0].reason, "nothing was compared");
  assert.equal(buildView(d).alert, null);
});

test("a failed check keeps the red alert and each row carries its status", () => {
  const d = clone();
  d.checks[1] = { ...d.checks[1], ok: false, status: "failed", difference_cents: 5, difference: 5 };
  d.check_summary = { ok: d.checks.length - 1, skipped: 0, failed: 1 };
  const v = buildView(d);
  assert.equal(v.alert.failing.length, 1);
  assert.match(v.alert.text, /1 of \d+ checks fail/);
  assert.deepEqual(new Set(v.checks.items.map((i) => i.status)), new Set(["ok", "failed"]));
  assert.equal(v.checks.text, `${d.checks.length - 1} of ${d.checks.length} checks pass`);
});

// ---- names ---------------------------------------------------------------------------------------

test("field labels come from the one name map; an unknown key keeps its text, underscores replaced", () => {
  assert.equal(fieldLabel("mqls"), "MQLs");
  assert.equal(fieldLabel("tenured_person_months"), "Tenured person-months");
  assert.equal(fieldLabel("short_of_plan"), "Short of plan");
  assert.equal(fieldLabel("a_key_nobody_named"), "a key nobody named");
  assert.equal(metricLabel("mqls"), "MQLs");
});

// ---- the seven plan inputs that are not deals ------------------------------------------------------

const KINDS = ["monthly_flow", "person_month", "team_month", "person_months", "requisitions", "month"];
const kindOf = (i) => doc.evidence_by_item[i.evidence_id]?.rows_kind;
const idsOf = (kind) => [...new Set(allItems().filter((i) => kindOf(i) === kind).map((i) => i.item_id))];
const near = (a, b, eps = 1e-6) => assert.ok(Math.abs(a - b) <= eps, `${a} vs ${b}`);
const dr = (id, d = doc) => itemDrawer(d, id);

test("every non-deal item opens its evidence in every segment's expansion and plan inputs", () => {
  const metrics = new Set();
  for (const name of SEGMENTS) {
    const d = segmentDetail(doc, name);
    const views = d.items.concat(d.smaller.items);
    for (const v of views) {
      const it = doc.bridge[name].assumptions.items.find((i) => i.item_id === v.itemId);
      const kind = kindOf(it);
      if (!kind) continue;
      metrics.add(it.metric);
      assert.equal(v.hasEvidence, true, `${name} ${v.itemId}`);
      assert.equal(dr(v.itemId).rowsKind, kind);
    }
    for (const row of cellDrawer(doc, name, "plan").inputs) {
      const it = doc.bridge[name].assumptions.items.find((i) => i.item_id === row.itemId);
      if (kindOf(it)) assert.equal(row.hasDrawer, true);
    }
  }
  assert.equal(metrics.size, 7);
  assert.deepEqual(KINDS.filter((k) => idsOf(k).length === 0), []);
});

test("every drawer of a non-deal item has three boxes, formatted by unit, with the bases on hover", () => {
  for (const kind of KINDS) {
    for (const id of idsOf(kind)) {
      const d = dr(id);
      const ev = doc.evidence_by_item[id];
      assert.equal(d.boxes.length, 3, id);
      assert.equal(d.boxes[0].text, fmtValue(ev.plan_value, ev.unit));
      assert.equal(d.boxes[0].hint, ev.plan_basis);
      assert.equal(d.boxes[1].hint ?? d.boxes[1].labelHint, ev.modeled_basis);
      assert.ok(d.window.length > 0 && d.toggle, id);
      assert.equal(d.how.entries[0].text, ev.raw.formula);
      assert.equal(d.notLikeForLike !== null, ev.comparable === false, id);
      if (ev.comparable === false) assert.equal(d.notLikeForLike.reason, ev.comparable_reason);
    }
  }
});

test("a modeled or raw value the document lacks is a quiet not-identified or not-available, never zero", () => {
  const smb = dr("provisional_carrying_capacity_per_ae|segment=SMB");
  assert.equal(smb.boxes[1].na, true);
  assert.equal(smb.boxes[1].text, "not identified");
  assert.equal(smb.boxes[2].na, true);
  assert.equal(smb.boxes[2].text, "not available");
  assert.equal(smb.boxes[2].reason, doc.evidence_by_item["provisional_carrying_capacity_per_ae|segment=SMB"].raw.reason);
  const heads = dr("provisional_planned_heads|role=AE;segment=Enterprise");
  assert.equal(heads.boxes[1].text, "not identified");
  assert.ok(heads.boxes[1].reason.includes("requisitions"));
  const id = "provisional_hire_slip_days|role=AE";
  const d = clone();
  d.evidence_by_item[id].evidence_value = null;
  d.evidence_by_item[id].evidence_note = "survival never reaches one half";
  d.evidence_by_item[id].comparable = false;
  d.evidence_by_item[id].comparable_reason = "survival never reaches one half";
  d.evidence_by_item[id].raw.km_median_days = null;
  const slip = dr(id, d);
  assert.equal(slip.boxes[1].na, true);
  assert.equal(slip.boxes[1].text, "not identified");
  assert.equal(slip.boxes[1].reason, "survival never reaches one half");
  assert.equal(slip.strip.median, null);
  assert.equal(slip.notLikeForLike.reason, "survival never reaches one half");
});

test("how it is counted discloses the formula, the estimator's scalars, and the lanes behind a pooled rate", () => {
  const mql = dr("mql_to_opportunity|source=Paid");
  const labels = mql.how.entries.map((e) => e.label);
  assert.ok(labels.includes("weights note") || labels.includes("method"));
  assert.ok(mql.how.entries.every((e) => e.text !== "undefined" && e.label));
  assert.equal(mql.how.lanes.length, doc.evidence_by_item["mql_to_opportunity|source=Paid"].estimator.by_model_lane.length);
  assert.equal(mql.how.lanes.filter((l) => l.reason).length, 1);
});

test("monthly flow: MQLs with opportunities inside them, months past the window lighter", () => {
  for (const id of idsOf("monthly_flow")) {
    const ev = doc.evidence_by_item[id];
    const c = dr(id).chart;
    const months = [...new Set(ev.rows.map((r) => r.month))];
    assert.equal(c.months.length, months.length);
    const inside = c.months.filter((m) => !m.faded);
    assert.ok(inside.length < c.months.length);
    assert.equal(sum(inside.map((m) => m.bars[0].value)), ev.raw.offers_per_mql.denominator, id);
    assert.equal(sum(inside.map((m) => m.bars[1].value)), ev.raw.numerator, id);
    assert.equal(c.months[0].bars[1].overlay, true);
    // an opportunity can be created the month after its MQL: the inner bar may stand taller than its slot's MQLs
    assert.equal(c.scale.value, Math.max(...c.months.flatMap((m) => [m.bars[0].value, m.bars[1].value])));
    near(Math.max(...c.months.flatMap((m) => [m.bars[0].pct, m.bars[1].pct])), 100);
    assert.ok(c.key.length >= 2);
  }
});

test("monthly flow: the by-source rows sum to the raw figure, rates plain", () => {
  for (const id of idsOf("monthly_flow")) {
    const ev = doc.evidence_by_item[id];
    const t = dr(id).bySource;
    assert.equal(t.rows.length, ev.by_source_lane.length);
    assert.equal(sum(t.rows.map((r) => r.opportunities.count)), ev.raw.numerator, id);
    assert.equal(sum(t.rows.map((r) => r.mqls)), ev.raw.offers_per_mql.denominator, id);
    const r0 = t.rows[0];
    assert.equal(r0.rate, fmtValue(r0.opportunities.count / r0.mqls, "ratio"));
  }
  const paid = dr("mql_to_opportunity|source=Paid").bySource.rows;
  assert.deepEqual(paid.map((r) => r.name), ["Mid-Market, Paid", "SMB, Paid"]);
});

test("monthly flow: an incomplete figure says how many lanes it covers, the rest on hover", () => {
  const paid = dr("mql_to_opportunity|source=Paid").coverage;
  assert.equal(paid.text, "2 of 3 lanes included");
  assert.match(paid.hint, /Enterprise, Paid: no MQLs in the window/);
  assert.equal(dr("mql_to_opportunity|source=Events").coverage, null);
});

test("monthly flow: one pooling line per lane, from the document's own fields; support rows add up", () => {
  const id = "mql_to_opportunity|source=Events";
  const ev = doc.evidence_by_item[id];
  const p = dr(id).pooling;
  assert.equal(p.lines.length, ev.pooling_support.lanes.length);
  assert.equal(p.lines[0].text, `Enterprise, Events borrows from Enterprise: weight ${fmtValue(ev.pooling_support.lanes[0].weight_on_parent, "ratio")}`);
  assert.equal(p.hint, ev.pooling_support.method);
  const others = p.support.rows.filter((r) => r.other);
  assert.equal(sum(others.map((r) => r.numerator)), ev.pooling_support.other_lanes_total.offers);
  assert.equal(sum(others.map((r) => r.denominator)), ev.pooling_support.other_lanes_total.mqls);
  const r = p.support.rows[0];
  assert.equal(r.rate, fmtValue(r.numerator / r.denominator, "count"));
});

test("monthly flow: the team fallback or the floor shows up, and only then", () => {
  assert.deepEqual(dr("mql_to_opportunity|source=Paid").offerRatio.lines, []);
  const abm = dr("mql_to_opportunity|source=ABM").offerRatio;
  assert.equal(abm.lines.length, 1);
  assert.match(abm.lines[0].text, /^Enterprise, ABM: .*its team/);
  const d = clone();
  d.evidence_by_item["mql_to_opportunity|source=Paid"].offer_ratio_support[0].floored_at_one = true;
  assert.match(dr("mql_to_opportunity|source=Paid", d).offerRatio.lines[0].text, /floored at one/);
});

test("sourcing rates: two small charts over the same months, one scale each", () => {
  for (const id of idsOf("person_month")) {
    const ev = doc.evidence_by_item[id];
    const [a, b] = dr(id).charts;
    assert.equal(a.months.length, ev.rows.length);
    assert.equal(b.months.length, ev.rows.length);
    assert.equal(sum(a.months.map((m) => m.bars[0].value)), ev.raw.numerator, id);
    near(sum(b.months.map((m) => m.bars[0].value)), ev.raw.denominator);
    assert.equal(a.scale.value, Math.max(...ev.rows.map((r) => r.opportunities_sourced_by_tenured)));
    near(b.scale.value, Math.max(...ev.rows.map((r) => r.tenured_person_months)));
    assert.notEqual(a.title, b.title);
  }
});

test("sourcing rates: people sum to the raw figure, sortable, and the pooling line says own rate and parent", () => {
  for (const id of idsOf("person_month")) {
    const ev = doc.evidence_by_item[id];
    const d = dr(id);
    const t = arrangeTable(d.table, {});
    assert.equal(t.rows.length, ev.people.length);
    assert.equal(sum(t.rows.map((r) => r.sort.sourced)), ev.raw.numerator);
    near(sum(t.rows.map((r) => r.sort.tenured)), ev.raw.denominator);
    const desc = arrangeTable(d.table, { sortKey: "sourced", dir: "desc" }).rows.map((r) => r.sort.sourced);
    assert.deepEqual(desc, [...desc].sort((x, y) => y - x));
    assert.equal(d.pooling.text, `Own rate ${fmtValue(ev.pooling_support.own_rate, "count")}, pooled toward ${fmtValue(ev.pooling_support.implied_parent_rate, "count")} (weight ${fmtValue(ev.pooling_support.weight_on_parent, "ratio")})`);
    assert.equal(d.pooling.support.rows.length, ev.pooling_support.other_segments.length);
  }
});

test("carrying capacity: load bars, the two hairlines, used months darker and unusable ones hollow", () => {
  for (const id of idsOf("team_month")) {
    const ev = doc.evidence_by_item[id];
    const d = dr(id);
    assert.equal(d.chart.months.length, ev.rows.length);
    assert.equal(d.chart.months.filter((m) => m.bars[0].cls === "used").length, ev.raw.constrained_months, id);
    assert.equal(d.chart.months.filter((m) => m.bars[0].cls !== "off").length, ev.raw.usable_months);
    const plan = d.chart.lines.find((l) => l.key === "plan");
    assert.equal(plan.value, ev.plan_value);
    const modeled = d.chart.lines.find((l) => l.key === "modeled");
    assert.equal(modeled ? modeled.value : null, ev.evidence_value);
    const top = Math.max(...ev.rows.map((r) => r.load_end), ev.plan_value, ev.evidence_value ?? 0);
    assert.equal(d.chart.scale.value, top);
    assert.equal(d.chart.lines.find((l) => l.key === "max").value, ev.raw.historical_maximum.value);
    assert.match(d.chart.lines.find((l) => l.key === "max").text, new RegExp(`${ev.raw.historical_maximum.value}`));
    assert.equal(arrangeTable(d.table, {}).rows.length, ev.rows.length);
  }
  const cap = dr("provisional_carrying_capacity_per_ae|segment=Enterprise");
  assert.equal(cap.chart.lines.find((l) => l.key === "plan").dashed, true);
  const off = clone();
  off.evidence_by_item["provisional_carrying_capacity_per_ae|segment=Enterprise"].rows[0].usable = false;
  assert.equal(dr("provisional_carrying_capacity_per_ae|segment=Enterprise", off).chart.months[0].bars[0].cls, "off");
});

test("carrying capacity: the month table's used column counts the constrained months; SMB draws no model hairline", () => {
  const id = "provisional_carrying_capacity_per_ae|segment=Mid-Market";
  const t = arrangeTable(dr(id).table, {});
  assert.equal(t.rows.filter((r) => r.cells.used.text === "used").length, doc.evidence_by_item[id].raw.constrained_months);
  assert.deepEqual(dr(id).table.columns.map((c) => c.key), ["month", "ramped", "open", "load", "admissions", "exits", "used"]);
  assert.equal(dr("provisional_carrying_capacity_per_ae|segment=SMB").chart.lines.find((l) => l.key === "modeled"), undefined);
});

test("carrying capacity: the two ramps in a line, month by month, only when they differ", () => {
  const d = dr("provisional_carrying_capacity_per_ae|segment=Enterprise");
  assert.equal(d.rampLine, "Plan counts a new AE as 0%, 0%, 100% from month 3; the model as 0%, 50%");
  const same = clone();
  const ev = same.evidence_by_item["provisional_carrying_capacity_per_ae|segment=Enterprise"];
  ev.carry_ramp.identical = true;
  assert.equal(dr("provisional_carrying_capacity_per_ae|segment=Enterprise", same).rampLine, null);
});

test("ramp days: the plan's step and the fitted curve as two lines, raw ratios as dots, the half crossing marked", () => {
  const id = "provisional_ramp_days|role=AE";
  const ev = doc.evidence_by_item[id];
  const r = dr(id).ramp;
  assert.equal(r.months, 12);
  assert.equal(r.dots.length, ev.bins.length);
  near(r.dots[1].y * r.yMax, ev.bins[1].raw_ratio_to_tenured);
  assert.equal(r.plan.length, 2 * r.months);
  assert.equal(r.fitted.length, 2 * r.months);
  assert.deepEqual(r.crossing.plan, 3);
  assert.deepEqual(r.crossing.fitted, 4);
  assert.deepEqual(r.crossing.raw, { first: 4, last: 6 });
  assert.ok(r.yMax >= 1);
  assert.ok(r.key.some((k) => /plan/.test(k.text)) && r.key.some((k) => /fitted/.test(k.text)));
  assert.deepEqual(dr(id).boxes[2].text, "months 4 to 6");
});

test("ramp days: people table sums to the tenured person-months; the person-month rows stay a count", () => {
  const id = "provisional_ramp_days|role=AE";
  const ev = doc.evidence_by_item[id];
  const d = dr(id);
  const t = arrangeTable(d.table, {});
  assert.equal(t.rows.length, ev.people.length);
  near(sum(t.rows.map((r) => r.sort.tenured)), ev.raw.tenured_person_months);
  assert.equal(sum(t.rows.map((r) => r.sort.opportunities)), sum(ev.rows.map((r) => r.opportunities_sourced)));
  assert.equal(d.rowsLine, `${ev.rows.length} person-months behind the fit`);
  assert.equal(d.rows, undefined);
});

test("hire slip: a dot per completed requisition, the median marked, and a sortable table of all of them", () => {
  const id = "provisional_hire_slip_days|role=AE";
  const ev = doc.evidence_by_item[id];
  const d = dr(id);
  assert.equal(d.strip.dots.length, ev.raw.completed);
  assert.equal(d.strip.median.days, ev.raw.km_median_days);
  assert.equal(d.strip.max, Math.max(...ev.rows.filter((r) => r.kind === "hired").map((r) => r.slip_days)));
  const t = arrangeTable(d.table, {});
  assert.equal(t.rows.length, ev.rows.length);
  const open = t.rows.filter((r) => r.cells.start.text === "not yet due");
  assert.equal(open.length, ev.rows.filter((r) => r.kind === "not_yet_due").length);
  assert.equal(open[0].cells.slip.kind, "na");
  const desc = arrangeTable(d.table, { sortKey: "slip", dir: "desc" }).rows.map((r) => r.sort.slip);
  assert.equal(desc[0], 90);
  assert.equal(desc.at(-1), null);
  assert.equal(d.boxes[1].text, "21 d");
  assert.equal(d.notLikeForLike, null);
});

test("hire slip: an open requisition is open, with its wait so far", () => {
  const id = "provisional_hire_slip_days|role=AE";
  const d = clone();
  const rows = d.evidence_by_item[id].rows;
  rows[0] = { ...rows[0], kind: "open", start: null, slip_days: null, waiting_days: 40 };
  const t = arrangeTable(dr(id, d).table, {});
  const r = t.rows.find((x) => x.id === rows[0].id);
  assert.equal(r.cells.start.text, "open");
  assert.match(r.cells.slip.text, /40/);
});

test("planned heads: employed bars (roster solid, projected light) against the planned tick", () => {
  const id = "provisional_planned_heads|role=AE;segment=Enterprise";
  const ev = doc.evidence_by_item[id];
  const d = dr(id);
  assert.equal(d.chart.months.length, ev.rows.length);
  assert.deepEqual(d.chart.months.map((m) => m.bars[0].cls), ev.rows.map((r) => (r.employed_source === "roster" ? "roster" : "projected")));
  assert.deepEqual(d.chart.months.map((m) => m.tick.value), ev.rows.map((r) => r.planned_heads));
  assert.equal(d.chart.scale.value, Math.max(...ev.rows.map((r) => Math.max(r.employed_heads, r.planned_heads))));
  const t = arrangeTable(d.table, {});
  assert.equal(t.rows.length, ev.rows.length);
  assert.deepEqual(t.rows[0].cells.source.text, "roster");
  assert.equal(t.rows.filter((r) => r.cells.short.text.startsWith("−")).length, ev.rows.filter((r) => r.short_of_plan < 0).length);
  assert.equal(d.boxes[2].text, fmtValue(ev.rows.filter((r) => r.employed_source === "roster").at(-1).employed_heads, "count"));
  assert.ok(d.chart.key.length >= 3);
});

test("a drawer's table says what it counts, with no deal wording", () => {
  const t = arrangeTable(dr("provisional_ramp_days|role=AE").table, {});
  assert.match(t.total.line, /people/);
  assert.ok(!/deal|without an amount/.test(t.total.line));
});

// ---- the document's schema ---------------------------------------------------------------------

test("the view model reads schema version 4 and refuses any other, saying which it found", () => {
  assert.equal(doc.schema_version, 4);
  assert.doesNotThrow(() => buildView(doc));
  for (const v of [2, 3, undefined]) {
    const d = clone();
    d.schema_version = v;
    assert.throws(() => buildView(d), new RegExp(`schema version 4.*${v === undefined ? "none" : v}`, "s"));
  }
});

// ---- how firm an assumption's dollars are -------------------------------------------------------

const SENS = () => doc.sensitivity.items;
const addBackOf = (id) => doc.scenario_by_item[id].add_back_cents;
const GRADE_OF = Object.fromEntries(
  Object.entries(SENS())
    .filter(([, v]) => !v.not_varied)
    .map(([id]) => [id, firmness(doc, id, addBackOf(id))]),
);

test("firmness: three rows in add-back dollars, from the item's own sensitivity entry", () => {
  const f = firmness(doc, FOCUS, addBackOf(FOCUS));
  const s = SENS()[FOCUS].add_back_cents;
  assert.equal(f.kind, "varied");
  assert.deepEqual(
    f.rows.map((r) => r.label),
    ["As modeled", "Leaning least on the wider company", "Leaning most on the wider company"],
  );
  assert.deepEqual(
    f.rows.map((r) => r.cents),
    [s.best, s.borrow_least, s.borrow_most],
  );
  assert.deepEqual(
    f.rows.map((r) => r.text),
    [s.best, s.borrow_least, s.borrow_most].map(fmtSignedThousands),
  );
  assert.equal(f.spread.cents, Math.max(s.best, s.borrow_least, s.borrow_most) - Math.min(s.best, s.borrow_least, s.borrow_most));
  assert.equal(f.spread.text, fmtThousands(f.spread.cents));
});

test("firmness: the grade is the spread over the size of the as-modeled figure, cut at one quarter and at one", () => {
  assert.equal(FIRM_BELOW, 0.25);
  assert.equal(SOFT_FROM, 1);
  for (const [id, f] of Object.entries(GRADE_OF)) {
    const ratio = f.spread.cents / Math.abs(f.rows[0].cents);
    assert.equal(f.ratio, ratio);
    assert.equal(f.grade, ratio < 0.25 ? "firm" : ratio < 1 ? "moderate" : "soft", id);
  }
  const counts = { firm: 0, moderate: 0, soft: 0 };
  for (const f of Object.values(GRADE_OF)) counts[f.grade]++;
  assert.deepEqual(counts, { firm: 10, moderate: 8, soft: 19 });
});

test("firmness: an unchanged end is said so and does not widen the spread", () => {
  const id = "mql_to_opportunity|source=Paid";
  const f = firmness(doc, id, addBackOf(id));
  const s = SENS()[id].add_back_cents;
  assert.equal(f.rows[2].kind, "unchanged");
  assert.equal(f.rows[2].text, "no change");
  assert.equal(f.rows[2].cents, undefined);
  assert.equal(f.spread.cents, Math.abs(s.best - s.borrow_least));
});

test("firmness: an unavailable alternate reads not available with its reason and the grade is incomplete, never firm", () => {
  const d = clone();
  d.sensitivity.items[FOCUS].add_back_cents.borrow_most = { status: "unavailable", reason: "the run did not finish" };
  const f = firmness(d, FOCUS, addBackOf(FOCUS));
  assert.equal(f.rows[2].kind, "na");
  assert.equal(f.rows[2].text, "not available");
  assert.equal(f.rows[2].reason, "the run did not finish");
  assert.equal(f.grade, "incomplete");
  assert.equal(f.spread, null);
  d.sensitivity.items[FOCUS].add_back_cents.borrow_least = { status: "unavailable", reason: "x" };
  assert.equal(firmness(d, FOCUS, addBackOf(FOCUS)).grade, "incomplete");
  assert.equal(itemDrawer(d, FOCUS).firmness.grade, "incomplete");
});

test("firmness: unchanged at both ends is firm; at one end it grades on the figures that remain", () => {
  const d = clone();
  const e = d.sensitivity.items[FOCUS].add_back_cents;
  const same = { status: "unchanged", reason: "r" };
  Object.assign(e, { borrow_least: same, borrow_most: same });
  const f = firmness(d, FOCUS, addBackOf(FOCUS));
  assert.equal(f.grade, "firm");
  assert.equal(f.spread.cents, 0);
  e.borrow_most = e.best + 10;
  assert.equal(firmness(d, FOCUS, addBackOf(FOCUS)).spread.cents, 10);
});

test("firmness: alternates on both sides of zero count their full distance", () => {
  const id = "sales_cycle_median|segment=Mid-Market;source.group=Marketing";
  const f = firmness(doc, id, addBackOf(id));
  const v = f.rows.map((r) => r.cents);
  assert.ok(Math.min(...v) < 0 && Math.max(...v) > 0);
  assert.equal(f.spread.cents, Math.max(...v) - Math.min(...v));
});

test("firmness: a zero as-modeled figure with any spread is soft; with none, firm", () => {
  const d = clone();
  const e = d.sensitivity.items[FOCUS].add_back_cents;
  Object.assign(e, { best: 0, borrow_least: 5, borrow_most: 0 });
  assert.equal(firmness(d, FOCUS, 0).grade, "soft");
  Object.assign(e, { borrow_least: 0 });
  assert.equal(firmness(d, FOCUS, 0).grade, "firm");
});

test("firmness: an item with no fitted strength gets the reason and no grade or rows", () => {
  const id = "provisional_ramp_days|role=AE";
  const f = firmness(doc, id, 1);
  assert.deepEqual(f, { kind: "not_varied", reason: SENS()[id].not_varied });
  assert.equal(firmness(doc, "provisional_planned_heads|role=AE;segment=Enterprise", 1).kind, "not_varied");
});

test("firmness: absence says which case it is", () => {
  // the entry is for other dollars than the one shown (a segment's copy of a company-wide input)
  const m = firmness(doc, FOCUS, addBackOf(FOCUS) + 1);
  assert.equal(m.kind, "mismatch");
  assert.match(m.text, /company-wide figure, not this segment's/);
  // the item is not in a block that ran
  const a = firmness(doc, "no such item", 1);
  assert.equal(a.kind, "absent");
  assert.match(a.text, /not measured for this input/);
  // the block is missing, or says it was not run
  const missing = clone();
  delete missing.sensitivity;
  assert.equal(firmness(missing, FOCUS, addBackOf(FOCUS)).kind, "not_run");
  const notRun = clone();
  notRun.sensitivity = { status: "not_run", reason: "no --sensitivity" };
  assert.equal(firmness(notRun, FOCUS, addBackOf(FOCUS)).kind, "not_run");
  assert.deepEqual(
    [m.kind, a.kind, firmness(doc, "provisional_ramp_days|role=AE", 1).kind],
    ["mismatch", "absent", "not_varied"],
  );
});

test("page level: a document whose sensitivity was not run says so once, and marks nothing", () => {
  assert.equal(buildView(doc).firmnessLine, null);
  for (const mutate of [(d) => delete d.sensitivity, (d) => (d.sensitivity = { status: "not_run" })]) {
    const d = clone();
    mutate(d);
    assert.equal(buildView(d).firmnessLine, "Firmness of assumption dollars was not run for this data.");
    for (const n of Object.keys(d.bridge)) {
      const s = segmentDetail(d, n);
      assert.ok(s.items.concat(s.smaller.items).every((i) => !i.soft));
    }
    assert.equal(itemDrawer(d, FOCUS).firmness.kind, "not_run");
  }
});

test("firmness: the longer reading says how many fitted strengths sat on the search bound; coverage differences pass through", () => {
  const f = firmness(doc, FOCUS, addBackOf(FOCUS));
  const s = SENS()[FOCUS];
  assert.match(f.how, new RegExp(`least end, ${s.borrow_least_at_bound.at_bound} of ${s.borrow_least_at_bound.moved}`));
  assert.match(f.how, new RegExp(`most end, ${s.borrow_most_at_bound.at_bound} of ${s.borrow_most_at_bound.moved}`));
  const none = firmness(doc, "mql_to_opportunity|source=Paid", addBackOf("mql_to_opportunity|source=Paid"));
  assert.doesNotMatch(none.how, /most end/);
  assert.equal(f.coverage, null);
  const d = clone();
  d.sensitivity.items[FOCUS].add_back_cents.coverage_differs = "the high run forecast one lane fewer";
  assert.equal(firmness(d, FOCUS, addBackOf(FOCUS)).coverage, "the high run forecast one lane fewer");
});

test("firmness: one short sentence on the block; the longer reading sits in a separate hover text", () => {
  const f = firmness(doc, FOCUS, addBackOf(FOCUS));
  assert.equal(f.sentence.split(/[.!?]/).filter(Boolean).length, 1);
  assert.ok(f.sentence.length < 110);
  assert.match(f.how, /not a confidence interval/i);
  assert.match(f.how, /need not/i);
});

test("the drawer carries the firmness of the add-back it shows; an item with no what-if carries none", () => {
  assert.equal(itemDrawer(doc, FOCUS).firmness.rows[0].cents, addBackOf(FOCUS));
  assert.equal(itemDrawer(doc, "provisional_ramp_days|role=AE").firmness.kind, "not_varied");
  const d = clone();
  delete d.scenario_by_item[FOCUS];
  assert.equal(itemDrawer(d, FOCUS).firmness, null);
});

const bridgeItems = (d, n) => {
  const s = segmentDetail(d, n);
  return s.items.concat(s.smaller.items);
};
const ownItem = (n, id) => doc.bridge[n].assumptions.items.find((x) => x.item_id === id);

test("a bridge row is soft when its removal triple or its add-back triple grades soft", () => {
  const id = "sales_cycle_median|segment=Enterprise;source.group=Partner";
  const e = SENS()[id];
  assert.equal(firmness(doc, id, addBackOf(id)).grade, "moderate");
  assert.ok(Math.max(...["best", "borrow_least", "borrow_most"].map((k) => e.removal_cents[k])) - Math.min(...["best", "borrow_least", "borrow_most"].map((k) => e.removal_cents[k])) > Math.abs(e.removal_cents.best));
  assert.equal(bridgeItems(doc, "Enterprise").find((i) => i.itemId === id).soft, true);
});

test("bridge rows: soft exactly when either of their own triples grades soft, and only against their own dollars", () => {
  const grade = (e, own) => {
    if (!e || e.best !== own) return null;
    const v = ["best", "borrow_least", "borrow_most"].map((k) => (typeof e[k] === "number" ? e[k] : null)).filter((x) => x !== null);
    const r = (Math.max(...v) - Math.min(...v)) / Math.abs(e.best);
    return r >= 1 ? "soft" : "other";
  };
  let marked = 0;
  for (const n of Object.keys(doc.bridge)) {
    for (const i of bridgeItems(doc, n)) {
      const own = ownItem(n, i.itemId);
      const s = SENS()[i.itemId];
      const expect = !!s && !s.not_varied && (grade(s.add_back_cents, own.add_back_cents) === "soft" || grade(s.removal_cents, own.removal_cents) === "soft");
      assert.equal(i.soft, expect, `${n} ${i.itemId}`);
      marked += i.soft ? 1 : 0;
    }
  }
  assert.ok(marked > 0);
  const paid = bridgeItems(doc, "Mid-Market").find((i) => i.itemId === "mql_to_opportunity|source=Paid");
  assert.equal(paid.soft, false);
});

test("an incomplete triple never marks a row; a soft triple still does when the other is incomplete", () => {
  const id = "sales_cycle_median|segment=Enterprise;source.group=Partner";
  const d = clone();
  d.sensitivity.items[id].removal_cents.borrow_most = { status: "unavailable", reason: "x" };
  d.sensitivity.items[id].add_back_cents.borrow_most = { status: "unavailable", reason: "x" };
  assert.equal(bridgeItems(d, "Enterprise").find((i) => i.itemId === id).soft, false);
  assert.equal(bridgeItems(d, "Enterprise").find((i) => i.itemId === id).firmGrade, "incomplete");
  const e = d.sensitivity.items[id].add_back_cents;
  Object.assign(e, { borrow_least: e.best * 10, borrow_most: { status: "unavailable", reason: "x" } });
  assert.equal(bridgeItems(d, "Enterprise").find((i) => i.itemId === id).firmGrade, "incomplete");
});

test("the drawer's hover gains a line when the removal figure is the softer one", () => {
  const id = "sales_cycle_median|segment=Enterprise;source.group=Partner";
  assert.match(itemDrawer(doc, id).firmness.how, /The removal figure moves more\./);
  assert.doesNotMatch(itemDrawer(doc, FOCUS).firmness.how, /removal figure/);
});

test("a soft row keeps its flag while its what-if is active", () => {
  const live = segmentDetail(doc, "Total", { active: FOCUS });
  const it = live.items.concat(live.smaller.items).find((i) => i.itemId === FOCUS);
  assert.equal(it.live, true);
  assert.equal(it.soft, true);
});

test("grade counts over the varied items, by add-back, by removal, and by the row's worst", () => {
  const rank = { firm: 0, moderate: 1, soft: 2 };
  const count = (key) => {
    const c = { firm: 0, moderate: 0, soft: 0, incomplete: 0 };
    for (const [id, s] of Object.entries(SENS())) if (!s.not_varied) c[firmnessTriple(s[key]).grade]++;
    return c;
  };
  assert.deepEqual(count("add_back_cents"), { firm: 10, moderate: 8, soft: 19, incomplete: 0 });
  const rows = { firm: 0, moderate: 0, soft: 0 };
  for (const [, s] of Object.entries(SENS())) {
    if (s.not_varied) continue;
    const worst = [s.add_back_cents, s.removal_cents].map((e) => firmnessTriple(e).grade).sort((a, b) => rank[b] - rank[a])[0];
    rows[worst]++;
  }
  assert.deepEqual(rows, { firm: 10, moderate: 7, soft: 20 });
});

test("the evidence boxes carry a verdict tone for the running-at figures: behind or ahead of the plan, days the other way", () => {
  const win = evidenceView(doc, FOCUS).boxes.map((b) => b.tone);
  assert.deepEqual(win, ["neutral", "behind", "behind"]);
  const cycle = evidenceView(doc, "sales_cycle_median|segment=Enterprise;source.group=Marketing").boxes;
  assert.equal(cycle[1].tone, "ahead"); // 207 days against a plan of 250
});

// ---- the cumulative view of the monthly chart (the burn-up) -------------------------------------

const lastClosed = (d) => d.cumulative.months.filter((m) => m.closed).at(-1);

test("the burn-up ends where the figures above the chart end: closed to date, target, and the forecast", () => {
  for (const name of SEGMENTS) {
    for (const cell of ["closed", "forecast"]) {
      const d = cellDrawer(doc, name, cell);
      const c = d.cumulative;
      const g = doc.grid[name];
      assert.equal(c.end.closed, g.closed_to_date_cents, `${name} ${cell} closed`);
      assert.equal(c.end.target, g.target_cents, `${name} ${cell} target`);
      assert.equal(c.end.forecast, g.forecast_cents, `${name} ${cell} forecast`);
      assert.equal(lastClosed(d).closedTo, g.closed_to_date_cents);
      assert.equal(c.months.at(-1).targetTo, g.target_cents);
      assert.equal(c.months.at(-1).forecastTo, g.forecast_cents);
    }
    const shown = (d, label) => d.totals.find((t) => t.label === label)?.cents;
    const closed = cellDrawer(doc, name, "closed");
    assert.equal(lastClosed(closed).closedTo, shown(closed, "Closed to date"));
    assert.equal(lastClosed(closed).targetTo, shown(closed, "Target for those months"), name);
    const fc = cellDrawer(doc, name, "forecast");
    assert.equal(fc.cumulative.end.forecast, shown(fc, "Forecast"));
    assert.equal(fc.cumulative.end.target, shown(fc, "Target"));
  }
});

test("the burn-up spans the whole fiscal year; closed is solid to the as-of month, the forecast continues from there", () => {
  const d = cellDrawer(doc, "Enterprise", "forecast");
  const months = d.cumulative.months;
  assert.equal(months.length, 12);
  assert.deepEqual(months.map((m) => m.month), doc.monthly.Enterprise.map((m) => m.month));
  const closed = months.filter((m) => m.closed);
  assert.ok(closed.length > 0 && closed.length < 12);
  assert.ok(closed.every((m) => typeof m.closedTo === "number"));
  assert.ok(months.filter((m) => !m.closed).every((m) => m.closedTo === null), "no closed line past the as-of month");
  closed.reduce((prev, m) => {
    assert.ok(m.closedTo >= prev, "a running total never falls");
    return m.closedTo;
  }, 0);
  const asOf = closed.at(-1);
  assert.equal(asOf.forecastTo, asOf.closedTo, "the dashed line starts where the solid one stops");
  assert.ok(months.filter((m) => m.month < asOf.month).every((m) => m.forecastTo === null));
  months.filter((m) => !m.closed).reduce((prev, m) => {
    assert.ok(m.forecastTo >= prev);
    return m.forecastTo;
  }, asOf.forecastTo);
  assert.equal(d.cumulative.hasForecast, true);
  assert.equal(d.cumulative.asOf, asOf.month);
});

test("each month's running totals add its own figure to the one before", () => {
  const rows = doc.monthly.SMB;
  const d = cellDrawer(doc, "SMB", "closed");
  let t = 0;
  let c = 0;
  d.cumulative.months.forEach((m, i) => {
    t += rows[i].target_cents;
    assert.equal(m.targetTo, t);
    if (rows[i].closed) {
      c += rows[i].actual_closed_cents;
      assert.equal(m.closedTo, c);
      assert.equal(m.monthClosed, rows[i].actual_closed_cents);
    }
    assert.equal(m.monthTarget, rows[i].target_cents);
  });
});

test("with no forecast in the months, the closed line stops at the as-of month and nothing is added", () => {
  const bare = structuredClone(doc);
  bare.monthly.Enterprise = bare.monthly.Enterprise.map(({ forecast_cents, ...rest }) => rest);
  const c = cellDrawer(bare, "Enterprise", "closed").cumulative;
  assert.equal(c.hasForecast, false);
  assert.ok(c.months.every((m) => m.forecastTo === null));
  assert.equal(c.end.forecast, null);
  assert.equal(c.end.closed, doc.grid.Enterprise.closed_to_date_cents);
});

test("a month with no target ends the target line there instead of guessing", () => {
  const gap = structuredClone(doc);
  gap.monthly.SMB[3].target_cents = { status: "unavailable", reason: "no target stated" };
  const c = cellDrawer(gap, "SMB", "closed").cumulative;
  assert.ok(typeof c.months[2].targetTo === "number");
  assert.ok(c.months.slice(3).every((m) => m.targetTo === null));
  assert.equal(c.end.target, null);
  assert.match(c.months[3].title, /target not available/);
});

test("the scale is the tallest running total, labelled like the monthly chart's", () => {
  const c = cellDrawer(doc, "Enterprise", "forecast").cumulative;
  const top = Math.max(...c.months.flatMap((m) => [m.closedTo, m.forecastTo, m.targetTo].filter((v) => v !== null)));
  assert.equal(c.scale.cents, top);
  assert.equal(c.scale.text, `$${(top / 1e8).toFixed(1)}M`);
  for (const m of c.months) for (const v of Object.values(m.pct)) assert.ok(v === null || (v >= 0 && v <= 100));
  assert.ok(c.months.some((m) => m.pct.target === 100 || m.pct.closed === 100 || m.pct.forecast === 100));
});

test("hover names the month, its own closed and target, and the running totals", () => {
  const c = cellDrawer(doc, "Enterprise", "forecast").cumulative;
  const may = c.months.find((m) => m.month === "2025-05");
  assert.match(may.title, /^May 2025: /);
  assert.ok(may.title.includes(`closed ${fmtMillions(19210000)}`));
  assert.ok(may.title.includes(`target ${fmtMillions(16157372)}`));
  assert.ok(may.title.includes(`closed so far ${fmtMillions(may.closedTo)}`));
  assert.ok(may.title.includes(`target so far ${fmtMillions(may.targetTo)}`));
  const aug = c.months.find((m) => m.month === "2025-08");
  assert.ok(aug.title.includes(`forecast ${fmtMillions(22454005)}`));
  assert.ok(aug.title.includes(`forecast so far ${fmtMillions(aug.forecastTo)}`));
  assert.ok(!aug.title.includes("closed so far"));
});

test("only the cells whose chart shows closed money have a burn-up", () => {
  assert.equal(cellDrawer(doc, "SMB", "target").cumulative, null);
  assert.equal(cellDrawer(doc, "SMB", "plan").cumulative, null);
});
