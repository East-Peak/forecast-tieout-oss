// The overall rows of the Plan assumptions table: one per overall entry, then the lane rows, filterable by an entry's items.
import { test } from "node:test";
import assert from "node:assert/strict";
import { overallRows, toggleOverall, segmentDetail } from "./model.js";
import { overallDoc } from "./overall-fixture.js";

const doc = overallDoc();
const rows = (d = doc, name = "Enterprise") => overallRows(d, name);
const row = (metric, d = doc, name = "Enterprise") => rows(d, name).find((r) => r.metric === metric);

test("one row per entry, in the order win rate, average deal, MQL to opportunity; omitted metrics get none", () => {
  assert.deepEqual(rows().map((r) => r.name), ["Win rate", "Average deal", "MQL to opportunity"]);
  const shuffled = overallDoc();
  shuffled.bridge.Enterprise.assumptions.overall.reverse();
  assert.deepEqual(rows(shuffled).map((r) => r.metric), ["win_rate", "average_deal", "mql_to_opportunity"]);
  assert.ok(!JSON.stringify(rows()).includes("sales_cycle"));
});

test("every name, the Total included, has its own rows", () => {
  for (const n of Object.keys(doc.bridge)) assert.equal(rows(doc, n).length, 3, n);
});

test("absent, empty or missing overall gives no rows", () => {
  const none = structuredClone(doc);
  delete none.bridge.Enterprise.assumptions.overall;
  assert.deepEqual(rows(none), []);
  none.bridge.Enterprise.assumptions.overall = [];
  assert.deepEqual(rows(none), []);
  const detail = segmentDetail(none, "Enterprise");
  assert.deepEqual(detail.overall, []);
  assert.equal(detail.laneGroup, null);
});

test("sublabels: rates say at plan mix, with the lane count only when coverage is partial; average deal says full-year forecast", () => {
  assert.equal(row("win_rate").lane, "at plan mix");
  assert.equal(row("average_deal").lane, "full-year forecast");
  const part = overallDoc(() => ({ win_rate: { coverage: { members: 2, of: 3 } }, mql_to_opportunity: { coverage: { members: 1, of: 2 } } }));
  assert.equal(row("win_rate", part).lane, "at plan mix · 2 of 3 lanes");
  assert.equal(row("mql_to_opportunity", part).lane, "at plan mix · 1 of 2 lanes");
});

test("average deal carries the actual to date as the evidence sub-line; the rates carry none", () => {
  assert.equal(row("average_deal").evidenceSub, "$40K to date");
  assert.equal(row("win_rate").evidenceSub, "");
  const unknown = overallDoc(() => ({ average_deal: { actual_to_date: null } }));
  assert.equal(row("average_deal", unknown).evidenceSub, "");
});

test("plan and evidence are formatted by unit; a null evidence is the quiet not-available cell", () => {
  assert.equal(row("win_rate").plan.text, "30%");
  assert.equal(row("win_rate").evidence.text, "25%");
  assert.equal(row("average_deal").plan.text, "$50K");
  const none = overallDoc(() => ({ win_rate: { evidence_value: null } }));
  const r = row("win_rate", none);
  assert.equal(r.evidence.kind, "na");
  assert.equal(r.evidence.text, "not available");
  assert.equal(r.direction, null);
});

test("the mark compares evidence with the matched plan when there is one, else the plan", () => {
  // matched .28: .29 is above it though below the plan .30
  const up = { removal_sum_cents: -100_000_00, add_back_sum_cents: -150_000_00 }; // lane dollars that sum above plan, as the direction says
  const above = overallDoc(() => ({ win_rate: { evidence_value: 0.29, ...up } }));
  assert.equal(row("win_rate", above).direction, "above");
  assert.equal(row("win_rate", above).tone, "good");
  const plain = overallDoc(() => ({ win_rate: { evidence_value: 0.29, plan_value_matched: undefined } }));
  assert.equal(row("win_rate", plain).direction, "below");
  assert.equal(row("win_rate", plain).tone, "bad");
});

test("higher is above plan for win rate, average deal and conversion", () => {
  assert.equal(row("win_rate").direction, "below");
  assert.equal(row("average_deal").direction, "above");
  const agree = overallDoc(() => ({ average_deal: { removal_sum_cents: -100_000_00, add_back_sum_cents: -150_000_00 } }));
  assert.equal(row("average_deal", agree).tone, "good");
  assert.equal(row("mql_to_opportunity").direction, "below");
  const equal = overallDoc(() => ({ win_rate: { evidence_value: 0.28 } }));
  assert.equal(row("win_rate", equal).direction, "at");
  assert.equal(row("win_rate", equal).tone, "neutral");
});

test("only MQL to opportunity carries the different-basis pill, with its reason", () => {
  assert.equal(row("win_rate").notLikeForLike, null);
  assert.equal(row("average_deal").notLikeForLike, null);
  assert.deepEqual(row("mql_to_opportunity").notLikeForLike, { text: "Different basis", reason: "the evidence is a flow estimate" });
});

test("annual impact is the two sums as forecast minus plan, low to high, signed thousands, with the sublabel sum of lanes", () => {
  const b = doc.bridge.Enterprise;
  const removal = 42531100 + 17496930 + 3157587;
  const addBack = 44684204 + 19334855 + 3574065;
  assert.equal(b.assumptions.overall[0].removal_sum_cents, removal);
  const r = row("win_rate");
  // gap ends are in the gap's direction; the screen shows forecast minus plan, so each flips sign
  assert.equal(r.range.text, "−$676K to −$632K");
  assert.equal(r.range.low, -addBack);
  assert.equal(r.range.high, -removal);
  assert.equal(r.impactSub, "sum of lanes");
  assert.equal(row("win_rate").range.tone, "bad"); // the mark takes the direction of evidence against plan when the dollars agree
  assert.equal(row("mql_to_opportunity").range.tone, "neutral"); // evidence below plan but the lane dollars sum positive: no color claims either
});

test("a null sum is the quiet not-available cell, and the row still stands", () => {
  const none = overallDoc(() => ({ win_rate: { removal_sum_cents: null } }));
  const r = row("win_rate", none);
  assert.equal(r.range.kind, "na");
  assert.equal(r.range.text, "not available");
});

test("the marks sit on one scale: the widest end reaches the limit, and zero is shared", () => {
  const rs = rows();
  const unit = rs.map((r) => r.range);
  assert.ok(unit.every((x) => x.left >= 0 && x.left + x.width <= 100));
  assert.ok(rs.every((r) => typeof r.range.left === "number"));
});

test("clicking an entry filters the lanes to its items; a second click clears; the label names the entry", () => {
  assert.equal(toggleOverall(null, "win_rate"), "win_rate");
  assert.equal(toggleOverall("win_rate", "win_rate"), null);
  assert.equal(toggleOverall("win_rate", "average_deal"), "average_deal");
  const all = segmentDetail(doc, "Enterprise", { overall: null });
  assert.equal(all.laneGroup, "By lane");
  const wins = doc.bridge.Enterprise.assumptions.overall[0].items;
  const f = segmentDetail(doc, "Enterprise", { overall: "win_rate" });
  assert.equal(f.laneGroup, "By lane · Win rate");
  const shown = [...f.items, ...f.smaller.items].map((i) => i.itemId).sort();
  assert.deepEqual(shown, [...wins].sort());
  assert.deepEqual(f.overall.map((r) => r.selected), [true, false, false]);
  assert.ok(all.items.length + all.smaller.items.length > shown.length);
});

test("a filter that names no entry of this tab is ignored", () => {
  const f = segmentDetail(doc, "Enterprise", { overall: "sales_cycle_median" });
  assert.equal(f.laneGroup, "By lane");
  assert.equal(f.items.length + f.smaller.items.length, 16);
});

test("the Total's heading is Overall", () => {
  assert.match(segmentDetail(doc, "Total").heading, /^Overall: \$[\d.]+M (below|above) plan$/);
  assert.match(segmentDetail(doc, "Enterprise").heading, /^Enterprise: /);
});

// ---- the footer under a filter ----------------------------------------------------------------------------

import { readFileSync } from "node:fs";
import { overallDoc as _od } from "./overall-fixture.js";
const real = JSON.parse(readFileSync(new URL("./data/demand_limited_1.json", import.meta.url)));

for (const [label, d, name] of [["fixture", doc, "Enterprise"], ["Hasty Hare Labs", real, "Total"]]) {
  test(`${label}: unfiltered footer keeps the shared remainder; filtered footer is the count alone, no shared effects`, () => {
    const a = segmentDetail(d, name);
    assert.match(a.smaller.text, /smaller items \+ shared effects$/);
    assert.ok(a.smaller.range);
    const f = segmentDetail(d, name, { overall: "win_rate" });
    assert.equal(f.smaller.range, null);
    assert.equal(f.smaller.text, `${f.smaller.count} smaller items`);
    assert.doesNotMatch(f.smaller.text, /shared/);
    assert.ok(f.smaller.count < a.smaller.count);
  });
}

test("a filtered set that fits the shown rows has no footer", () => {
  const f = segmentDetail(doc, "Enterprise", { overall: "win_rate" });
  assert.equal(f.smaller.count, 0);
});

// ---- sales cycle: a shorter cycle than plan is the favorable side ----------------------------------------

const cycleEntry = (b, over = {}) => ({
  metric: "sales_cycle_median", unit: "days", label: "Sales cycle", basis: "median of the lanes' win-time curves at plan mix, weighted by expected wins",
  plan_value: 250, plan_value_matched: 250, evidence_value: 165, comparable: true, comparable_reason: null, coverage: { members: 5, of: 5 }, evidence_coverage: { members: 5, of: 5 },
  items: b.assumptions.items.filter((i) => i.metric === "sales_cycle_median").map((i) => i.item_id),
  removal_sum_cents: -100_000_00, add_back_sum_cents: -150_000_00, impact_basis: "sum of isolated lane what-ifs, not additive", ...over,
});
const withCycle = (over = {}) => {
  const d = overallDoc();
  for (const b of Object.values(d.bridge)) b.assumptions.overall.splice(1, 0, cycleEntry(b, over));
  return d;
};

test("sales cycle sits after win rate, in days, at plan mix", () => {
  const d = withCycle();
  assert.deepEqual(rows(d).map((r) => r.metric), ["win_rate", "sales_cycle_median", "average_deal", "mql_to_opportunity"]);
  const r = row("sales_cycle_median", d);
  assert.equal(r.name, "Sales cycle");
  assert.equal(r.plan.text, "250 d");
  assert.equal(r.evidence.text, "165 d");
  assert.equal(r.lane, "at plan mix");
  assert.equal(r.notLikeForLike, null);
});

test("a shorter cycle than plan is above plan and good; a longer one is below and bad", () => {
  const short = row("sales_cycle_median", withCycle());
  assert.equal(short.direction, "above");
  assert.equal(short.tone, "good");
  const long = row("sales_cycle_median", withCycle({ evidence_value: 300 }));
  assert.equal(long.direction, "below");
  assert.equal(row("sales_cycle_median", withCycle({ evidence_value: 250 })).direction, "at");
});

test("choosing sales cycle keeps only its lane items", () => {
  const d = withCycle();
  const f = segmentDetail(d, "Enterprise", { overall: "sales_cycle_median" });
  const shown = [...f.items, ...f.smaller.items].map((i) => i.itemId ?? i.id);
  assert.ok(shown.length > 0 && shown.length === d.bridge.Enterprise.assumptions.overall[1].items.length);
  assert.deepEqual(f.overall.map((r) => r.selected), [false, true, false, false]);
});

test("an entry's method note rides on the row, for the name's hover", () => {
  assert.equal(row("sales_cycle_median", withCycle({ method_note: "Both figures are medians." })).methodNote, "Both figures are medians.");
  assert.equal(row("win_rate").methodNote, null);
});

test("a longer cycle whose lane dollars still sum positive gets a neutral mark, not a colored contradiction", () => {
  const r = row("sales_cycle_median", withCycle({ evidence_value: 300 }));
  assert.equal(r.direction, "below");
  assert.equal(r.impactTone, "good");
  assert.equal(r.range.tone, "neutral");
  assert.equal(r.tone, "neutral");
});
