// The Overview under a filter: the headline and the tiles of a selection, and the laws that keep them tied to the company's figures.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { filteredOverview, heldTitles, bridgeNarrower, forecastScope, vintageDoc, HELD_TITLE, HELD_SUB } from "./overview-filter-model.js";
import { walks, forecastWalk, pipelineTile } from "./overview-model.js";
import { vintageSeries } from "./vintage-model.js";
import { dealLane } from "./registry-model.js";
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
  assert.deepEqual(o.tiles.map((t) => t.id), ["booked", "forecast", "plan", "won", "pipeline"]);
  assert.deepEqual([tile(o, "booked").value, tile(o, "booked").note], ["$1.12M", "47% of forecast"]);
  assert.deepEqual([tile(o, "forecast").value, tile(o, "forecast").delta, tile(o, "forecast").tone], ["$2.37M", "−57% vs plan", "behind"]);
  assert.deepEqual([tile(o, "plan").label, tile(o, "plan").value, tile(o, "plan").note], ["Plan", "$5.48M", "Stated target"]);
});

test("a name ending in s takes the bare apostrophe", () => {
  assert.equal(filteredOverview(doc, { source_group: ["Sales"] }).headline.explanation, "Sales' contribution to the company forecast · full year");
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

// ---- the cards a filter brings back: every figure a sum of the selection's own parts --------------------------------

const sumBy = (rows, f) => rows.reduce((a, r) => a + f(r), 0);
const dealsIn = (col) => Number(col.sub.match(/^(\d+) deal/)[1]);
const signed = (c) => (c.signed < 0 ? -c.cents : c.cents);

test("what stays held under a filter: segments bring back the forecast's parts, no other grain does", () => {
  assert.deepEqual(heldTitles(doc, { segment: ["Enterprise"] }), ["Bookings burn-up"]);
  assert.deepEqual(heldTitles(doc, { source_group: ["Marketing"] }), ["Bookings burn-up", "Forecast composition", "Forecast by vintage"]);
  assert.deepEqual(heldTitles(doc, { segment: ["Enterprise"], source: ["Paid"] }), ["Bookings burn-up", "Forecast composition", "Forecast by vintage"]);
  assert.equal(forecastScope(doc, { source: ["Paid"] }), null);
  assert.equal(vintageDoc(doc, { source_group: ["Sales"] }), null);
});

test("a filtered walk keeps the count of the selection's deals left out for having no amount", () => {
  const b = structuredClone(doc.history.bridges[0].bridge);
  const idOf = (segment) => b.closing.items.find((i) => dealLane(doc, i.id)?.segment === segment).id;
  b.without_amount = { opening: 1, closing: 2, deals: [idOf("Enterprise"), idOf("SMB")] };
  assert.deepEqual(bridgeNarrower(doc, { segment: ["Enterprise"] })(b).without_amount, { opening: 1, closing: 1, deals: [idOf("Enterprise")] });
  assert.deepEqual(bridgeNarrower(doc, { segment: ["Enterprise", "SMB"] })(b).without_amount, b.without_amount);
});

test("Hasty Hare, Enterprise: the quarter walks and the open pipeline are the segment's own deals", () => {
  const narrow = bridgeNarrower(doc, { segment: ["Enterprise"] });
  const [now, next] = walks(doc, narrow);
  assert.equal(now.title, "This quarter: May 1 to Jul 31");
  assert.ok(now.ties && next.ties);
  assert.ok(now.columns[0].cents < walks(doc)[0].columns[0].cents);
  const t = pipelineTile(doc, narrow);
  assert.equal(t.id, "pipeline");
  assert.equal(t.value, `$${(next.columns.at(-1).cents / 1e8).toFixed(2)}M`);
  assert.equal(t.note, "", "no plan left by lane: nothing stands for it");
  assert.ok(!next.foot.some((f) => /^Plan|forecast/.test(f)), "the quarter's company plan is not the selection's");
});

for (const name of NAMES) {
  const d = load(name);
  const u = universe(d.funnel);
  const whole = walks(d);

  for (const [dim, values] of PARTS) {
    test(`${name}: the quarter walks of every ${dim} add up to the company's walks, to the cent and to the deal`, () => {
      const parts = values(u).map((v) => walks(d, bridgeNarrower(d, { [dim]: [v] })));
      whole.forEach((w, q) => {
        assert.deepEqual(w.columns.map((c) => c.id), parts[0][q].columns.map((c) => c.id));
        w.columns.forEach((c, i) => {
          assert.equal(sumBy(parts, (p) => signed(p[q].columns[i])), signed(c), `${w.title} ${c.id}`);
          assert.equal(sumBy(parts, (p) => dealsIn(p[q].columns[i])), dealsIn(c), `${w.title} ${c.id} deals`);
        });
        assert.ok(parts.every((p) => p[q].ties), `${w.title} ties`);
      });
    });

    test(`${name}: the open pipeline of every ${dim} adds up to the company's`, () => {
      const tiles = values(u).map((v) => pipelineTile(d, bridgeNarrower(d, { [dim]: [v] })));
      const deals = (t) => Number(t.delta.match(/^\d+/)[0]);
      assert.equal(sumBy(tiles, deals), deals(pipelineTile(d)));
    });
  }

  test(`${name}: the forecast's parts of every segment add up to the company's, with the gap steps and the plan`, () => {
    const company = forecastWalk(d);
    const parts = u.segments.map((v) => forecastWalk(d, forecastScope(d, { segment: [v] })));
    for (const id of ["booked", "open", "new", "reopen", "forecast", "plan"]) {
      assert.equal(sumBy(parts, (p) => p.columns.find((c) => c.id === id).cents), company.columns.find((c) => c.id === id).cents, id);
    }
    const open = (w) => Number(w.columns.find((c) => c.id === "open").sub.match(/^\d+/)[0]);
    assert.equal(sumBy(parts, open), open(company), "open deals");
    assert.deepEqual(parts.map((p) => p.columns.filter((c) => c.kind === "gap").map((c) => c.label)), u.segments.map((v) => [v]));
    assert.ok(parts.every((p) => p.reconciled));
  });

  test(`${name}: the forecast by vintage of every segment adds up to the company's, vintage by vintage`, () => {
    const company = vintageSeries(d);
    const parts = u.segments.map((v) => vintageSeries(vintageDoc(d, { segment: [v] })));
    company.columns.forEach((col, i) => {
      col.parts.forEach((p, k) => assert.equal(sumBy(parts, (s) => s.columns[i].parts[k].cents), p.cents, `${col.label} ${p.label}`));
      assert.equal(sumBy(parts, (s) => s.columns[i].cents), col.cents, `${col.label} forecast`);
    });
    assert.equal(sumBy(parts, (s) => s.plan.cents), company.plan.cents, "plan");
  });
}
