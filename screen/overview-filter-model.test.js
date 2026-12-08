// The Overview under a filter: the headline and the tiles of a selection, and the laws that keep them tied to the company's figures.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { filteredOverview, HELD_TITLE, HELD_SUB } from "./overview-filter-model.js";
import { universe, normalizeFilters, filterWords, readFilter } from "./filter-model.js";
import { decodeRoute, encodeRoute } from "./route.js";

const load = (name) => JSON.parse(readFileSync(new URL(`./data/${name}.json`, import.meta.url)));
const NAMES = ["demand_limited_1", "capacity_constrained_9", "demand_limited_4"];
const doc = load("demand_limited_1");
const totalOf = (d) => d.funnel.rows.find((r) => r.level === "total").cells.bookings;
const tile = (o, id) => o.tiles.find((t) => t.id === id);

test("no filter has nothing to say: the page is the company's", () => {
  assert.equal(filteredOverview(doc, {}), null);
});

test("a segment: the stated target applies, and the forecast is the segment's contribution to the company's", () => {
  const o = filteredOverview(doc, { segment: ["Enterprise"] });
  assert.equal(o.headline.text, "Enterprise: $2.37M forecast vs $5.48M plan, 57% behind");
  assert.equal(o.headline.explanation, "Enterprise's contribution to the company forecast · full year");
  assert.equal(o.plan.kind, "stated");
  assert.deepEqual(o.tiles.map((t) => t.id), ["booked", "forecast", "plan", "won"]);
  assert.deepEqual([tile(o, "booked").value, tile(o, "booked").note], ["$1.12M", "47% of forecast"]);
  assert.deepEqual([tile(o, "forecast").value, tile(o, "forecast").delta, tile(o, "forecast").tone], ["$2.37M", "−57% vs plan", "behind"]);
  assert.deepEqual([tile(o, "plan").label, tile(o, "plan").value, tile(o, "plan").note], ["Plan", "$5.48M", "Stated target"]);
});

test("a source group: the plan states no target by source, so it is the modeled plan, named so everywhere", () => {
  const o = filteredOverview(doc, { source_group: ["Marketing"] });
  assert.equal(o.headline.text, "Marketing-sourced: $8.60M forecast vs $8.88M modeled plan, 3% behind");
  assert.equal(o.headline.explanation, "Marketing's contribution to the company forecast · full year");
  assert.equal(o.plan.kind, "modeled");
  assert.deepEqual([tile(o, "booked").value, tile(o, "booked").note], ["$4.11M", "48% of forecast"]);
  assert.equal(tile(o, "forecast").delta, "−3% vs modeled plan");
  assert.deepEqual([tile(o, "plan").label, tile(o, "plan").value, tile(o, "plan").note], ["Modeled plan", "$8.88M", "No stated target by source"]);
  for (const t of o.tiles) assert.ok(!/stated target/i.test(`${t.label} ${t.delta} ${t.note}`) || t.id === "plan", t.id);
});

test("a source nobody recorded reads as the page says it elsewhere, and several values read as a list", () => {
  assert.match(filteredOverview(doc, { source: ["Unknown"] }).headline.text, /^No source recorded: /);
  assert.match(filteredOverview(doc, { segment: ["Enterprise", "SMB"] }).headline.text, /^Enterprise or SMB: /);
  assert.match(filteredOverview(doc, { source: ["Paid", "Events"] }).headline.text, /^Sourced from Paid or Events: /);
  assert.match(filteredOverview(doc, { segment: ["Enterprise"], source_group: ["Marketing"] }).headline.text, /^Enterprise · Marketing-sourced: /);
  assert.equal(filteredOverview(doc, { segment: ["Enterprise", "SMB"] }).headline.explanation, "Contribution to the company forecast · Enterprise or SMB · full year");
});

test("two segments add their stated targets, and the target is still a target", () => {
  const o = filteredOverview(doc, { segment: ["Enterprise", "SMB"] });
  assert.equal(o.plan.kind, "stated");
  assert.equal(o.figures.plan, 547555400 + 296675600);
});

test("a selection with no plan of one basis says so, and shows no percent", () => {
  const bare = structuredClone(doc);
  for (const r of bare.funnel.rows) Object.assign(r.cells.bookings, { plan: null, plan_basis: "absent" });
  const o = filteredOverview(bare, { source_group: ["Marketing"] });
  assert.equal(o.plan.kind, "none");
  assert.equal(o.headline.text, "Marketing-sourced: $8.60M forecast. No annual plan available for this selection");
  assert.ok(!/%/.test(`${o.headline.text} ${tile(o, "forecast").delta}`));
  assert.deepEqual([tile(o, "plan").value, tile(o, "plan").note], ["None", "No annual plan available for this selection"]);
  assert.equal(tile(o, "forecast").delta, "");
});

test("a selection nothing matches says that, not a figure", () => {
  const sparse = load("capacity_constrained_9");
  const o = filteredOverview(sparse, { segment: ["Enterprise"], source: ["Inbound"] });
  assert.equal(o.headline.text, "No matching rows");
  assert.deepEqual(o.tiles, [], "no figure, and no tile that only says it is missing");
});

test("what a filter leaves out is said in one place", () => {
  assert.equal(HELD_TITLE, "Company-wide only");
  assert.equal(HELD_SUB, "Not shown under a filter");
});

test("a won-deals tile compares with the plan to date in the plan's own words", () => {
  const seg = tile(filteredOverview(doc, { segment: ["Enterprise"] }), "won");
  assert.equal(seg.label, "Won deals to date");
  assert.match(seg.delta, /vs plan to date$/);
  const src = tile(filteredOverview(doc, { source_group: ["Marketing"] }), "won");
  assert.ok(!src.delta || /vs modeled plan to date$/.test(src.delta), src.delta);
});

// ---- the laws: a filter's figures are parts of the company's, and add up to it --------------------------------------

const PARTS = [["segment", (u) => u.segments], ["source_group", (u) => u.groups], ["source", (u) => u.sources]];

for (const name of NAMES) {
  const d = load(name);
  const u = universe(d.funnel);
  const company = totalOf(d);

  for (const [dim, values] of PARTS) {
    test(`${name}: booked to date and the forecast of every ${dim} add up to the company's, to the cent`, () => {
      const parts = values(u).map((v) => filteredOverview(d, { [dim]: [v] }).figures);
      assert.equal(parts.length, values(u).length);
      assert.equal(parts.reduce((a, f) => a + f.booked, 0), company.actual, "booked");
      assert.equal(parts.reduce((a, f) => a + f.forecast, 0), company.forecast, "forecast");
    });
  }

  test(`${name}: a segment's plan is the stated one; a source's plan is never called a target`, () => {
    for (const v of u.segments) {
      const o = filteredOverview(d, { segment: [v] });
      assert.equal(o.plan.kind, "stated", v);
      assert.equal(o.figures.plan, d.funnel.rows.find((r) => r.id === v).cells.bookings.plan, v);
      assert.ok(o.headline.text.includes(" plan, ") && !o.headline.text.includes("modeled"), v);
    }
    assert.equal(u.segments.reduce((a, v) => a + filteredOverview(d, { segment: [v] }).figures.plan, 0), company.plan, "the stated targets add up to the company's");
    for (const dim of ["source_group", "source"]) {
      for (const v of u.values[dim]) {
        const o = filteredOverview(d, { [dim]: [v] });
        const shown = `${o.headline.text} ${o.tiles.map((t) => `${t.label} ${t.delta} ${t.note}`).join(" ")}`;
        assert.equal(o.plan.kind, "modeled", `${dim} ${v}`);
        assert.ok(/modeled plan/.test(o.headline.text) && !/stated target\b(?! by source)/i.test(shown) && !/ vs plan\b/.test(shown), `${dim} ${v}: ${shown}`);
      }
    }
  });

  test(`${name}: the filter's hash round-trips on the Overview and reads the same on the Funnel`, () => {
    const cases = [{ segment: [u.segments[0]] }, { source_group: [u.groups[0]], source: [u.sources[0]] }, { segment: u.segments.slice(0, 2), source: [u.sources.at(-1)] }];
    for (const filters of cases) {
      const f = normalizeFilters(d.funnel, filters);
      const hash = encodeRoute({ ...decodeRoute("#funnel", d.funnel), view: "overview", filters: f }, d.funnel);
      assert.ok(hash.startsWith("overview-filter-"), hash);
      assert.deepEqual(decodeRoute(`#${hash}`, d.funnel).filters, f, hash);
      const words = filterWords(f).join("-");
      assert.deepEqual(decodeRoute(`#${words}`, d.funnel).filters, f, `the Funnel reads ${words}`);
      assert.deepEqual(readFilter(d.funnel, filterWords(f), 0).filters, f);
    }
  });
}

test("a plan to date of less than one deal is said as that, with no percent against it", () => {
  const o = filteredOverview(doc, { segment: ["Enterprise"], source: ["AE Self-Sourced"] });
  const won = tile(o, "won");
  assert.equal(won.note, "Modeled plan to date under 1");
  assert.equal(won.delta, "");
  assert.equal(won.tone, "neutral");
});
