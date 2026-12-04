// The checks page: 700-odd engine checks grouped into families, one row each.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { checkStem, memberLabel, familyLabel, checkFamilies } from "./checks-model.js";
import { checksView } from "./model.js";

const doc = JSON.parse(readFileSync(new URL("./data/demand_limited_1.json", import.meta.url)));

const item = (raw, over = {}) => ({ raw, status: "ok", kind: "document_consistency", reason: null, basis: null, difference: 0, unit: "cents", ...over });

test("a check's family is its name without the part that varies", () => {
  assert.equal(checkStem("parts_sum_to_target_less_forecast:Enterprise"), "parts_sum_to_target_less_forecast");
  assert.equal(checkStem("funnel_monthly_children_sum_to_parent:bookings:actual"), "funnel_monthly_children_sum_to_parent");
  assert.equal(checkStem("evidence_lane_weights_reproduce_modeled_value@win_rate|segment=Enterprise;source.group=Marketing"), "evidence_lane_weights_reproduce_modeled_value");
  assert.equal(checkStem("open_deal_win_probabilities_within_zero_and_one"), "open_deal_win_probabilities_within_zero_and_one");
});

test("the varying part reads as a short path, not as engine syntax", () => {
  assert.equal(memberLabel("evidence_x@win_rate|segment=Enterprise;source.group=Marketing"), "Win rate · Enterprise · Marketing");
  assert.equal(memberLabel("evidence_x@mql_to_opportunity|source=Paid"), "MQL to opportunity · Paid");
  assert.equal(memberLabel("evidence_x@provisional_planned_heads|role=AE;segment=Enterprise"), "Planned headcount · AE · Enterprise");
  assert.equal(memberLabel("funnel_monthly_children_sum_to_parent:mqls:actual"), "MQLs · actual");
  assert.equal(memberLabel("segments_sum_to_total:target"), "Plan");
  assert.equal(memberLabel("parts_sum_to_target_less_forecast:Mid-Market"), "Mid-Market");
  assert.equal(memberLabel("sensitivity_best_equals_bridge_forecast:win_probability:Total"), "Win probability · Total");
  assert.equal(memberLabel("open_deal_win_probabilities_within_zero_and_one"), "All");
});

test("a family has a plain label in the page's own words", () => {
  assert.equal(familyLabel("parts_sum_to_target_less_forecast"), "Parts sum to plan less forecast");
  assert.equal(familyLabel("evidence_by_source_lane_sum_to_counts"), "Evidence by source sum to counts");
  assert.equal(familyLabel("funnel_children_sum_to_parent"), "Children sum to parent");
  assert.equal(familyLabel("sensitivity_every_family_present"), "Sensitivity every family present");
  assert.ok(!/target|lane/i.test(familyLabel("scenario_gap_equals_target_less_forecast")));
});

test("families keep document order, count their members and say how many passed", () => {
  const f = checkFamilies([item("a:x"), item("b:x"), item("a:y"), item("b:y"), item("c")]);
  assert.deepEqual(f.map((x) => x.stem), ["a", "b", "c"]);
  assert.deepEqual(f.map((x) => [x.passed, x.total, x.status]), [[2, 2, "ok"], [2, 2, "ok"], [1, 1, "ok"]]);
  assert.deepEqual(f[0].members.map((m) => m.label), ["X", "Y"]);
});

test("failed families sort first and open, then skipped; passing ones are closed", () => {
  const f = checkFamilies([item("a:x"), item("b:x"), item("b:y", { status: "failed", difference: 5 }), item("c:x", { status: "skipped", reason: "no data" }), item("d:x")]);
  assert.deepEqual(f.map((x) => x.stem), ["b", "c", "a", "d"]);
  assert.deepEqual(f.map((x) => x.status), ["failed", "skipped", "ok", "ok"]);
  assert.deepEqual(f.map((x) => x.open), [true, true, false, false]);
  assert.deepEqual([f[0].passed, f[0].total], [1, 2]);
});

test("a failed member is never hidden: it keeps its difference and its place among the members", () => {
  const f = checkFamilies([item("b:x"), item("b:y", { status: "failed", difference: 5 }), item("b:z")]);
  assert.deepEqual(f[0].members.map((m) => [m.label, m.status]), [["Y", "failed"], ["X", "ok"], ["Z", "ok"]]);
  assert.equal(f[0].members[0].difference, 5);
});

test("a family that has an independent check says so", () => {
  const f = checkFamilies([item("a:x"), item("a:y", { kind: "independent" })]);
  assert.equal(f[0].independent, 1);
});

test("the real document: every check is in exactly one family, far fewer families than checks, all passing", () => {
  const items = checksView(doc).items;
  const families = checkFamilies(items);
  assert.equal(families.reduce((n, f) => n + f.total, 0), items.length);
  assert.equal(families.reduce((n, f) => n + f.members.length, 0), items.length);
  assert.ok(families.length < items.length / 5, `${families.length} families`);
  assert.ok(families.every((f) => f.status === "ok" && !f.open));
  assert.ok(families.every((f) => f.label && f.members.every((m) => m.label)));
});

test("the real document with one failure: that family leads, open, and counts one short", () => {
  const d = structuredClone(doc);
  d.checks[10].status = "failed";
  d.checks[10].ok = false;
  const families = checkFamilies(checksView(d).items);
  assert.equal(families[0].status, "failed");
  assert.equal(families[0].open, true);
  assert.equal(families[0].passed, families[0].total - 1);
});
