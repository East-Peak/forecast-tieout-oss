// The scorecard's view model, tested on small hand-built documents and on the synthetic fixture.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import {
  fmtPct,
  fmtSignedPct,
  fmtDollars,
  leanText,
  joinSeeds,
  niceDomain,
  buildScorecard,
} from "./scorecard-model.js";

const fixture = JSON.parse(readFileSync(new URL("./scorecard.fixture.json", import.meta.url)));

const BASELINES = { target: { lean: 0.1, typical_miss: 0.3 }, run_rate: { lean: 0, typical_miss: 0.2 }, weighted_pipeline: { lean: -0.5, typical_miss: 0.5 } };
const company = (seed, error, lo = error - 0.1, hi = error + 0.1) => ({
  seed,
  outcome: 10_000_000,
  point: 10_000_000 * (1 + error),
  error,
  range_low: lo,
  range_high: hi,
  baseline_errors: { target: 0.3, run_rate: 0.2, weighted_pipeline: -0.5 },
});
const cell = (variant, label, over = {}) => ({
  variant,
  label,
  as_of: label === "plan" ? "2025-01-24" : "2025-07-31",
  n: 2,
  point: { lean: 0.02, typical_miss: 0.05 },
  mean_lean: 0.01,
  range: { inside: 1, n: 2, mean_width: 0.2 },
  baselines: BASELINES,
  companies: [company(1, 0.05), company(2, -0.05)],
  segments: {},
  ...over,
});
const meta = { draws: 20, seeds: [1, 2], dates: ["plan", "mid"], variants: ["demand_limited", "capacity_constrained"], bias_limit: 0.03, coverage_band: [0.65, 0.95], held_out: false };
const doc = (over = {}) => ({
  meta,
  cells: [cell("demand_limited", "plan"), cell("demand_limited", "mid"), cell("capacity_constrained", "plan"), cell("capacity_constrained", "mid")],
  ...over,
});

test("percentages are shown to one decimal with a true minus", () => {
  assert.equal(fmtPct(0.0612), "6.1%");
  assert.equal(fmtSignedPct(0.0612), "+6.1%");
  assert.equal(fmtSignedPct(-0.0612), "−6.1%");
  assert.equal(fmtSignedPct(-0.00001), "0.0%");
});

test("dollars are abbreviated and signed on request", () => {
  assert.equal(fmtDollars(12_340_000), "$12.34M");
  assert.equal(fmtDollars(-250_000, true), "−$250K");
  assert.equal(fmtDollars(125_000, true), "+$125K");
  assert.equal(fmtDollars(0, true), "$0");
});

test("lean reads high, low or level", () => {
  assert.equal(leanText(0.0123), "1.2% high");
  assert.equal(leanText(-0.0345), "3.5% low");
  assert.equal(leanText(0.00001), "0.0%");
});

test("seeds are joined as ranges where they run on", () => {
  assert.equal(joinSeeds([1, 2, 3, 4, 5]), "1 to 5");
  assert.equal(joinSeeds([101, 102, 103, 120]), "101 to 103 and 120");
  assert.equal(joinSeeds([7]), "7");
});

test("the error domain is symmetric, covers the data and has few round ticks", () => {
  const d = niceDomain(0.23);
  assert.equal(d.max, 0.3);
  assert.deepEqual(d.ticks.map((t) => t.text), ["−30%", "−20%", "−10%", "0%", "+10%", "+20%", "+30%"]);
  assert.equal(d.ticks[3].left, 50);
  assert.equal(niceDomain(0).max > 0, true);
});

test("the headline states the pooled mid-year average miss in plain words", () => {
  const v = buildScorecard(
    doc({
      cells: [
        cell("demand_limited", "plan"),
        cell("demand_limited", "mid", { n: 10, point: { lean: 0, typical_miss: 0.04 } }),
        cell("capacity_constrained", "plan"),
        cell("capacity_constrained", "mid", { n: 30, point: { lean: 0, typical_miss: 0.08 } }),
      ],
    }),
  );
  assert.equal(v.headline, "Midyear average forecast miss: 7.0% across 40 synthetic companies");
});

test("the line under the headline says which companies, how many and how many draws", () => {
  const v = buildScorecard(doc());
  assert.equal(v.subline.text, "4 development synthetic companies");
  assert.equal(v.subline.title, "Development companies, seeds 1 to 2, with 2 of each kind and 20 simulation draws per forecast.");
  const held = buildScorecard(doc({ meta: { ...meta, held_out: true, seeds: [101, 102] } }));
  assert.equal(held.subline.text, "4 held-out synthetic companies");
  assert.equal(
    held.subline.title,
    "Test companies held out of development, seeds 101 to 102. Tested once with this version, with 2 of each kind and 20 simulation draws per forecast.",
  );
});

test("a held-out run takes its company count and draws from the data", () => {
  const seeds = [101, 102, 103];
  const cells = ["demand_limited", "capacity_constrained"].flatMap((v) => [
    cell(v, "plan", { n: 3 }),
    cell(v, "mid", { n: 3 }),
  ]);
  const v = buildScorecard(doc({ cells, meta: { ...meta, held_out: true, seeds, draws: 5 } }));
  assert.match(v.subline.title, /seeds 101 to 103\. .*, with 3 of each kind and 5 simulation draws per forecast\.$/);
  assert.equal(v.subline.text, "6 held-out synthetic companies");
  assert.match(v.headline, /across 6 synthetic companies$/);
});

test("the grid has the two kinds as rows and the two dates as columns", () => {
  const v = buildScorecard(doc());
  assert.deepEqual(v.rows.map((r) => r.name), ["Demand-limited companies", "Capacity-constrained companies"]);
  assert.deepEqual(v.columns, ["Plan date", "Midyear"]);
  assert.deepEqual(v.rows[0].cells.map((c) => c.label), ["plan", "mid"]);
});

test("a cell has three figures: lean, typical miss, range", () => {
  const c = buildScorecard(doc()).rows[0].cells[1];
  assert.equal(c.lean.text, "2.0% high");
  assert.equal(c.miss.text, "5.0%");
  assert.equal(c.range.text, "1 of 2 inside");
  assert.equal(c.range.width, "Average width: 20.0% of bookings");
});

test("only a bad signal is marked: lean past the limit at either date, coverage outside the band", () => {
  const rows = buildScorecard(
    doc({
      cells: [
        cell("demand_limited", "plan", { point: { lean: 0.2, typical_miss: 0.2 } }),
        cell("demand_limited", "mid", { point: { lean: 0.04, typical_miss: 0.05 }, range: { inside: 20, n: 20, mean_width: 0.1 } }),
        cell("capacity_constrained", "plan"),
        cell("capacity_constrained", "mid", { range: { inside: 15, n: 20, mean_width: 0.1 } }),
      ],
    }),
  ).rows;
  assert.equal(rows[0].cells[0].lean.tone, "bad", "the lean limit applies at the plan date too");
  assert.equal(rows[1].cells[0].lean.tone, "", "within the limit is not marked");
  assert.equal(rows[0].cells[1].lean.tone, "bad");
  assert.equal(rows[0].cells[1].range.tone, "bad", "20 of 20 is above the band");
  assert.equal(rows[1].cells[1].range.tone, "", "15 of 20 is inside the band");
  assert.equal(rows[1].cells[1].lean.tone, "");
});

test("bars compare the forecast and the three baselines on one scale shared by the page", () => {
  const v = buildScorecard(
    doc({ cells: doc().cells.map((c, i) => (i === 0 ? { ...c, baselines: { ...BASELINES, weighted_pipeline: { lean: 0, typical_miss: 1 } } } : c)) }),
  );
  const first = v.rows[0].cells[0].bars;
  assert.deepEqual(first.map((b) => b.name), ["Forecast", "Plan", "Run rate", "Weighted pipeline"]);
  assert.equal(first[3].width, 100, "the page's largest miss fills the track");
  assert.equal(first[0].width, 5);
  assert.equal(first[0].own, true);
  assert.equal(first[1].own, false);
  assert.equal(first[1].text, "30.0%");
  const other = v.rows[1].cells[1].bars;
  assert.equal(other[0].width, 5, "the same scale in every cell");
});

test("the strip has one row per company, sorted by error, on an axis shared by all cells", () => {
  const v = buildScorecard(
    doc({ cells: doc().cells.map((c, i) => (i === 2 ? { ...c, companies: [company(9, 0.28, 0.1, 0.4), company(3, -0.1)] } : c)) }),
  );
  assert.equal(v.axis.max, 0.6, "the 0.4 range end sets the domain, with room to spare");
  const strip = v.rows[1].cells[0].strip;
  assert.deepEqual(strip.map((m) => m.seed), [3, 9]);
  assert.ok(Math.abs(strip[1].left - (50 + (0.28 / 0.6) * 50)) < 1e-9);
  assert.ok(Math.abs(strip[1].low - (50 + (0.1 / 0.6) * 50)) < 1e-9);
  assert.ok(Math.abs(strip[1].high - (50 + (0.4 / 0.6) * 50)) < 1e-9);
});

test("a range that misses the outcome is marked, and every mark says what it is", () => {
  const v = buildScorecard(doc({ cells: doc().cells.map((c, i) => (i === 0 ? { ...c, companies: [company(4, 0.2, 0.1, 0.3), company(5, 0.02)] } : c)) }));
  const [missed, inside] = v.rows[0].cells[0].strip.slice().sort((a, b) => b.error - a.error);
  assert.equal(missed.inside, false);
  assert.equal(inside.inside, true);
  assert.equal(missed.title, "Seed 4: outcome $10.00M, forecast $12.00M, error +20.0%, range +10.0% to +30.0%");
});

test("the segment table lists lean in dollars and share, per cell, when segments exist", () => {
  const seg = { SMB: { n: 2, lean_dollars: -250_000, lean: -0.025, outcome_mean: 10_000_000 } };
  const v = buildScorecard(doc({ cells: doc().cells.map((c) => ({ ...c, segments: seg })) }));
  assert.deepEqual(v.segments.columns, ["Plan date", "Midyear"]);
  assert.equal(v.segments.groups[0].name, "Demand-limited companies");
  assert.deepEqual(v.segments.groups[0].rows[0], { name: "SMB", cells: [{ dollars: "−$250K", share: "−2.5%" }, { dollars: "−$250K", share: "−2.5%" }] });
});

test("without segments there is no segment table; without limits no limits list", () => {
  const v = buildScorecard(doc());
  assert.equal(v.segments, null);
  assert.equal(v.limits, null);
  const withLimits = buildScorecard(doc({ meta: { ...meta, limits: ["One.", "Two."] } }));
  assert.deepEqual(withLimits.limits, ["One.", "Two."]);
});

test("the committed synthetic fixture builds a full page model", () => {
  const v = buildScorecard(fixture);
  assert.equal(v.rows.length, 2);
  assert.equal(v.rows[0].cells.every((c) => c.bars.length === 4 && c.strip.length === c.n), true);
  assert.match(v.headline, /^Midyear average forecast miss: \d+\.\d% /);
  assert.ok(v.segments);
  assert.equal(v.limits.length, 2);
});

test("a document with no mid-year cells states the plan-date miss instead", () => {
  const v = buildScorecard(doc({ meta: { ...meta, dates: ["plan"] }, cells: doc().cells.filter((c) => c.label === "plan") }));
  assert.match(v.headline, /^Plan-date average forecast miss: 5\.0%/);
});

test("each cell carries its own date heading, for the stacked layout", () => {
  const v = buildScorecard(doc());
  assert.deepEqual(v.rows[0].cells.map((c) => c.heading), ["Plan date", "Midyear"]);
});

test("the lean tooltip does not call the limit a mid-year one", () => {
  const c = buildScorecard(doc()).rows[0].cells[0];
  assert.match(c.lean.title, /Aim: ±3\.0%/);
  assert.doesNotMatch(c.lean.title, /mid-year/);
});

test("every bar says what it is on hover", () => {
  const bars = buildScorecard(doc()).rows[0].cells[0].bars;
  assert.equal(bars[0].title, "Forecast: average miss 5.0% of bookings");
  assert.equal(bars[1].title, "Plan: average miss 30.0% of bookings");
});

test("the three measures are defined once, for the column headings", () => {
  const { measures } = buildScorecard(doc());
  assert.deepEqual(measures.map((m) => m.label), ["High / low", "Average miss", "Range"]);
  assert.match(measures[0].title, /Aim: ±3\.0%/);
  assert.match(measures[1].title, /Mean absolute percentage error/);
  assert.match(measures[2].title, /65%–95%/);
});

test("the marks of a miss are labeled from the limits in the data", () => {
  const { misses } = buildScorecard(doc());
  assert.deepEqual(misses, [
    { mark: "dot", text: "miss: average past 3.0%" },
    { mark: "dot", text: "miss: inside under 65% or over 95%" },
    { mark: "range", text: "miss: range excludes outcome" },
  ]);
});

test("a cell carries the lean aim band and the average on the strip's axis", () => {
  const v = buildScorecard(doc());
  const c = v.rows[0].cells[1]; // lean 0.02, limit 0.03
  const at = (x) => ((x + v.axis.max) / (2 * v.axis.max)) * 100;
  assert.ok(Math.abs(c.aim.low - at(-0.03)) < 1e-9);
  assert.ok(Math.abs(c.aim.high - at(0.03)) < 1e-9);
  assert.ok(Math.abs(c.aim.mean - at(0.02)) < 1e-9);
  assert.equal(c.aim.off, false);
});

test("the range figure carries a meter: the aim band and where the cell landed, in percent", () => {
  const c = buildScorecard(doc()).rows[0].cells[1]; // 1 of 2 inside, band 65% to 95%
  assert.deepEqual(c.range.meter, { low: 65, high: 95, at: 50, off: true });
});

test("the five column and chart tooltips are short labels, not definitions", () => {
  const v = buildScorecard(doc());
  const limit = fmtPct(meta.bias_limit);
  assert.deepEqual(v.measures.map((m) => m.title), [
    `Mean error / mean actual bookings · Aim: ±${limit}`,
    "Mean absolute percentage error",
    `Outcomes within range · Aim: ${Math.round(meta.coverage_band[0] * 100)}%–${Math.round(meta.coverage_band[1] * 100)}%`,
  ]);
});
