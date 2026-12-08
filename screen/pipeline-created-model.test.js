// The Overview's Pipeline created card: the Build tab's first two figures, a sparkline of its shown weeks, a link to the Build tab.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createdSummary } from "./pipeline-created-model.js";
import { pipelineBuild } from "./pipeline-build-model.js";
import { createdDeals } from "./created-deals-model.js";
import { decodeRoute, pullsTo } from "./route.js";
import { emptyFilters } from "./deals-model.js";

const load = (name) => JSON.parse(readFileSync(new URL(`./data/${name}.json`, import.meta.url)));
const docs = ["demand_limited_1", "capacity_constrained_9", "demand_limited_4"].map(load);
const FILTERS = [{}, { segment: ["Enterprise"] }, { source_group: ["Marketing"] }];

test("the two figures are the Build tab's own, for every document and filter", () => {
  for (const doc of docs) {
    for (const filters of FILTERS) {
      const c = createdSummary(doc, filters);
      const b = pipelineBuild(doc, { filters });
      assert.deepEqual(c.tiles, b.tiles.slice(0, 2));
      assert.deepEqual(c.tiles.map((t) => t.id), ["last4", "against"]);
    }
  }
});

test("title, subtitle with the selection, and one bar per shown week", () => {
  const [doc] = docs;
  const c = createdSummary(doc, {});
  assert.equal(c.title, "Pipeline created");
  assert.equal(c.sub, "Amount at creation, last 13 weeks");
  assert.equal(createdSummary(doc, { segment: ["Enterprise"] }).sub, "Amount at creation, last 13 weeks · Enterprise");
  const b = pipelineBuild(doc);
  assert.equal(c.bars.length, b.columns.length);
  assert.deepEqual(c.bars.map((x) => x.partial), b.columns.map((x) => x.partial));
  assert.deepEqual(c.bars.map((x) => x.cents), b.columns.map((x) => x.cents));
  assert.equal(Math.max(...c.bars.map((x) => x.height)), 100);
  assert.deepEqual([c.first, c.last], [b.columns[0].label, b.columns.at(-1).label]);
});

test("the link goes to the Build tab, carrying the page filter", () => {
  const [doc] = docs;
  assert.equal(createdSummary(doc, {}).href, "deals");
  const href = createdSummary(doc, { segment: ["Enterprise"] }).href;
  assert.notEqual(href, "deals");
  assert.ok(href.startsWith("deals") && /enterprise/i.test(href), href);
});

test("no registry or no weeks: no card", () => {
  const [doc] = docs;
  assert.equal(createdSummary({ ...doc, deal_registry: undefined }, {}), null);
  assert.equal(createdSummary({ ...doc, history: { ...doc.history, weeks: [] } }, {}), null);
});

const FILTER_STATE = { segment: ["Enterprise"] };
const onBuild = (doc, hash) => decodeRoute(`#${hash}`, doc.funnel);

test("each bar links to the Build tab with exactly its week and the page filter, named as the Build chart names it", () => {
  for (const doc of docs) {
    for (const filters of [{}, FILTER_STATE]) {
      const c = createdSummary(doc, filters);
      const b = pipelineBuild(doc, { filters });
      const overview = onBuild(doc, "overview");
      c.bars.forEach((bar, n) => {
        const s = onBuild(doc, bar.href);
        assert.equal(s.view, "deals");
        assert.equal(s.deals.tab, "build");
        assert.equal(s.deals.week, b.columns[n].week);
        assert.equal(s.deals.month, null);
        assert.deepEqual(s.filters.segment ?? [], filters.segment ?? []);
        assert.equal(bar.tip, b.columns[n].aria);
        assert.equal(pullsTo(overview, s), "created-deals");
        const rows = createdDeals(doc, { week: bar.week, selection: filters, filters: emptyFilters() }).table.rows.length;
        assert.equal(rows, b.columns[n].count);
        assert.ok(bar.tip.includes(`${rows} ${rows === 1 ? "deal" : "deals"}`), bar.tip);
        assert.equal(bar.tip.includes("partial week"), bar.partial);
      });
    }
  }
});

test("the tiles link to the Build tab with the page filter and no week", () => {
  for (const doc of docs) {
    for (const filters of [{}, FILTER_STATE]) {
      const s = onBuild(doc, createdSummary(doc, filters).href);
      assert.equal(s.deals.tab, "build");
      assert.equal(s.deals.week, null);
      assert.deepEqual(s.filters.segment ?? [], filters.segment ?? []);
    }
  }
});
