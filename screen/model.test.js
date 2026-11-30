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
  PARTS,
} from "./model.js";

const doc = JSON.parse(
  readFileSync(new URL("./data/demand_limited_1.json", import.meta.url)),
);
const clone = () => structuredClone(doc);
const sum = (xs) => xs.reduce((a, b) => a + b, 0);
const row = (view, name) => view.rows.find((r) => r.name === name);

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
  const wr = d.items.find((i) => i.metric === "win_rate" && i.hasEvidence);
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

test("only the focus item has an evidence affordance", () => {
  for (const name of ["Enterprise", "Mid-Market", "SMB", "Total"]) {
    const withEv = segmentDetail(doc, name).items.filter((i) => i.hasEvidence);
    assert.ok(withEv.length <= 1, name);
    for (const i of withEv) {
      assert.equal(i.metric, doc.evidence.metric);
      assert.equal(i.planLane, doc.evidence.plan_lane);
    }
  }
  const mm = segmentDetail(doc, "Mid-Market").items;
  assert.ok(mm.every((i) => !i.hasEvidence));
});

test("an item with no evidence value is not available, with its note as reason", () => {
  const heads = segmentDetail(doc, "Enterprise")
    .items.concat(segmentDetail(doc, "Enterprise").smaller.items)
    .find((i) => i.metric === "provisional_planned_heads");
  assert.equal(heads.evidence.kind, "na");
  assert.ok(heads.evidence.reason.includes("requisitions"));
});

// ---- the what-if ------------------------------------------------------------------------------

test("the toggle moves Total forecast by exactly the add-back; reset restores it", () => {
  const base = buildView(doc, { scenario: "observed" });
  const plan = buildView(doc, { scenario: "plan" });
  assert.equal(
    plan.headline.forecast.cents - base.headline.forecast.cents,
    doc.scenario.add_back_cents,
  );
  assert.equal(
    plan.headline.gap.cents,
    doc.grid.Total.gap_cents - doc.scenario.add_back_cents,
  );
  const reset = buildView(doc, { scenario: "observed" });
  assert.deepEqual(reset, base);
  assert.equal(base.headline.forecast.cents, doc.grid.Total.forecast_cents);
});

test("the what-if reaches every grid row and says what was held", () => {
  const plan = buildView(doc, { scenario: "plan" });
  for (const r of plan.rows) {
    assert.equal(r.forecast.cents, doc.scenario.forecast_cents[r.name]);
    assert.equal(r.gap.cents, doc.scenario.gap_cents[r.name]);
    if (r.forecastWas) assert.equal(r.forecastWas.cents, doc.grid[r.name].forecast_cents);
  }
  assert.match(plan.scenario.holding, /everything else as observed/);
  assert.equal(buildView(doc).scenario.on, false);
  assert.equal(plan.scenario.on, true);
});

test("the scenario exists at two points only: the evidence value and the plan value", () => {
  const sc = buildView(doc).scenario;
  assert.equal(sc.positions.length, 2);
  assert.equal(sc.positions[0].text, "12.6%");
  assert.equal(sc.positions[1].text, "28%");
});

test("without a scenario block there is no what-if", () => {
  const d = clone();
  d.scenario = { status: "unavailable", reason: "none" };
  assert.equal(buildView(d).scenario, null);
  assert.equal(buildView(d, { scenario: "plan" }).headline.forecast.cents, d.grid.Total.forecast_cents);
});

// ---- evidence ---------------------------------------------------------------------------------

test("evidence shows both rates, labeled, and the counts with unresolved", () => {
  const e = evidenceView(doc);
  assert.equal(e.raw.text, "16.7%");
  assert.equal(e.raw.label, "of resolved deals");
  assert.equal(e.raw.detail, "8 of 48");
  assert.equal(e.modeled.text, "12.6%");
  assert.equal(e.modeled.label, "modeled");
  assert.equal(e.counts.text, "8 won · 40 lost · 8 unresolved in window");
  assert.ok(e.estimator.length > 0);
});

test("evidence deals: resolved only, newest first, whole dollars, filterable", () => {
  const e = evidenceView(doc);
  assert.equal(e.deals.length, doc.evidence.deals.length);
  assert.equal(e.deals[0].id, doc.evidence.deals[0].id);
  const won = e.deals.filter((x) => x.outcome === "won");
  assert.equal(won.length, doc.evidence.counts.won);
  assert.equal(
    e.totals.won.cents,
    sum(doc.evidence.deals.filter((x) => x.outcome === "won").map((x) => x.amount_cents)),
  );
  assert.match(e.deals[0].amount.text, /^\$[\d,]+$/);
  assert.match(e.deals[0].days, /^\d+ d$/);
});

test("evidence stacks by quarter and source from the document's counts", () => {
  const e = evidenceView(doc);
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
  d.evidence = { status: "unavailable", reason: "no trace" };
  assert.equal(evidenceView(d), null);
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
  const plan = buildView(doc, { scenario: "plan" });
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
  d.scenario.forecast_cents.SMB += 300;
  d.scenario.gap_cents.SMB -= 300;
  assert.equal(row(buildView(d, { scenario: "plan" }), "SMB").forecastWas, null);
});

test("the win rate's count reads as won of created deals", () => {
  const wr = segmentDetail(doc, "Enterprise").items.find((i) => i.hasEvidence);
  assert.equal(wr.count, "8 won of 56 deals");
});
