// The Build tab's page filter: it narrows the deals before anything is computed, and the narrowing obeys the aggregation law
// (the parts of a dimension add up to the whole, a two-dimension selection is the intersection). Pure.
import { test } from "node:test";
import assert from "node:assert/strict";
import { docs } from "./drawer-sweep.js";
import { pipelineBuild, createdPeriods, filterPeriods } from "./pipeline-build-model.js";
import { createdDeals } from "./created-deals-model.js";
import { universe, FILTER_DIMS } from "./filter-model.js";

const sum = (xs) => xs.reduce((a, b) => a + b, 0);
const BUILD = { week: ["week"], month: ["month"] };
const columns = (b) => Object.fromEntries(b.columns.map((c) => [c.key, { count: c.count, cents: c.cents, unpriced: c.unpriced }]));

for (const { label, doc } of docs) {
  const u = universe(doc.funnel);

  test(`${label}: no filter leaves the periods exactly as they are`, () => {
    const all = createdPeriods(doc, "week");
    assert.equal(filterPeriods(all, {}), all);
  });

  test(`${label}: a filter keeps the matching deals and recomputes each period's count, cents and unpriced from them`, () => {
    const all = createdPeriods(doc, "week");
    const [segment] = u.values.segment;
    const kept = filterPeriods(all, { segment: [segment] });
    assert.equal(kept.length, all.length);
    kept.forEach((p, n) => {
      const mine = all[n].items.filter((i) => i.lane.segment === segment);
      assert.deepEqual(p.items, mine);
      assert.deepEqual([p.count, p.cents, p.unpriced], [mine.length, sum(mine.map((i) => i.cents ?? 0)), mine.filter((i) => i.cents === null).length]);
      assert.deepEqual([p.start, p.end, p.days, p.complete], [all[n].start, all[n].end, all[n].days, all[n].complete]);
    });
  });

  for (const basis of ["created", "evaluation"]) {
    for (const grain of Object.keys(BUILD)) {
      test(`${label}: every deal is reachable by a filter value (${basis}, ${grain})`, () => {
        const unreachable = createdPeriods(doc, grain, basis).flatMap((p) => p.items).filter((i) => !i.lane).map((i) => i.id);
        assert.deepEqual(unreachable, [], `deals no filter value can reach: ${unreachable.join(", ")}`);
        for (const dim of FILTER_DIMS) {
          const items = createdPeriods(doc, grain, basis).flatMap((p) => p.items);
          for (const i of items) assert.ok(u.values[dim].includes(i.lane[dim]), `${i.id} ${dim} ${i.lane[dim]}`);
        }
      });

      for (const dim of FILTER_DIMS) {
        test(`${label}: the ${dim} values add up to the unfiltered columns (${basis}, ${grain}, dollars and count)`, () => {
          const whole = columns(pipelineBuild(doc, { grain, basis }));
          const parts = u.values[dim].map((v) => columns(pipelineBuild(doc, { grain, basis, filters: { [dim]: [v] } })));
          for (const [key, c] of Object.entries(whole)) {
            assert.equal(sum(parts.map((p) => p[key].count)), c.count, `${key} count`);
            assert.equal(sum(parts.map((p) => p[key].cents)), c.cents, `${key} dollars`);
            assert.equal(sum(parts.map((p) => p[key].unpriced)), c.unpriced, `${key} unpriced`);
          }
        });
      }

      test(`${label}: a two-dimension selection is the intersection (${basis}, ${grain})`, () => {
        const all = createdPeriods(doc, grain, basis);
        for (const segment of u.values.segment) {
          for (const group of u.values.source_group) {
            const got = filterPeriods(all, { segment: [segment], source_group: [group] });
            got.forEach((p, n) => {
              const mine = all[n].items.filter((i) => i.lane.segment === segment && i.lane.source_group === group);
              assert.equal(p.count, mine.length);
              assert.equal(p.cents, sum(mine.map((i) => i.cents ?? 0)));
            });
          }
        }
        const wanted = { segment: u.values.segment.slice(0, 2), source: u.values.source.slice(0, 3) };
        filterPeriods(all, wanted).forEach((p, n) => {
          assert.equal(p.count, all[n].items.filter((i) => wanted.segment.includes(i.lane.segment) && wanted.source.includes(i.lane.source)).length);
        });
      });
    }
  }

  test(`${label}: the chart, the figures and the table all run on the filtered deals`, () => {
    const filters = { segment: [u.values.segment[0]] };
    for (const grain of ["week", "month"]) {
      for (const basis of ["created", "evaluation"]) {
        const b = pipelineBuild(doc, { grain, basis, filters });
        const rows = createdDeals(doc, { grain, basis, selection: filters });
        assert.equal(rows.table.rows.length, sum(b.columns.map((c) => c.count)));
        assert.equal(sum(rows.table.rows.map((r) => r.cents ?? 0)), sum(b.columns.map((c) => c.cents)));
        assert.ok(rows.table.rows.every((r) => r.cells.segment.text === filters.segment[0]));
        for (const c of b.columns) assert.equal(sum(c.parts.map((p) => p.value)), c.total);
      }
    }
  });

  test(`${label}: with no filter the chart's subtitle is as it was, and with one it names the selection`, () => {
    assert.equal(pipelineBuild(doc, {}).sub, "Amount at creation, by week created");
    assert.equal(pipelineBuild(doc, { filters: { segment: ["Enterprise"] } }).sub, "Amount at creation, by week created · Enterprise");
    assert.equal(pipelineBuild(doc, { filters: { source_group: ["Marketing"] }, basis: "evaluation", grain: "month" }).sub, "Amount at Evaluation, by month reached Evaluation · Marketing-sourced");
  });
}

// ---- the Creation pace card under a filter ----------------------------------------------------------------------
import { creationPace } from "./creation-pace-model.js";
import { selectionCells } from "./filter-model.js";

for (const { label, doc } of docs) {
  const u = universe(doc.funnel);

  test(`${label}: under a filter the pace card compares the selection's created with the selection's modeled creation`, () => {
    for (const filters of [{ segment: [u.values.segment[0]] }, { source_group: ["Marketing"] }, { segment: [u.values.segment[1]], source: ["Paid"] }]) {
      const monthly = selectionCells(doc.funnel, filters).opportunities_created.monthly;
      const p = creationPace(doc, filters);
      assert.equal(p.none, undefined, JSON.stringify(filters));
      assert.deepEqual(p.rows.map((r) => r.month), doc.history.monthly.map((m) => m.month));
      for (const r of p.rows) {
        const m = monthly.find((x) => x.month === r.month);
        assert.equal(r.created, m.actual, `${r.month} created`);
        assert.equal(r.modeled, m.plan === null ? null : Math.round(m.plan), `${r.month} modeled`);
      }
      assert.equal(p.modeledLabel, "Modeled creation");
    }
  });

  test(`${label}: a selection with no modeled creation keeps the frame and says so once, with no counts`, () => {
    const p = creationPace(doc, { source_group: ["Marketing"], source: ["Unknown"] });
    assert.equal(p.title, "Creation pace");
    assert.equal(p.none, "No modeled creation for this selection.");
    assert.deepEqual(p.rows, []);
    assert.equal(p.total, null);
  });

  test(`${label}: no filter leaves the pace card as it was`, () => {
    assert.deepEqual(creationPace(doc, {}), creationPace(doc));
    assert.equal(creationPace(doc).none, undefined);
  });
}

// ---- the table's own chips, old links, and the address ----------------------------------------------------------
import { decodeRoute, encodeRoute } from "./route.js";

for (const { label, doc } of docs) {
  const u = universe(doc.funnel);

  test(`${label}: the Build table's own chips are Status and Amount (and search); Segment and Source are the page filter's job`, () => {
    const ids = createdDeals(doc, {}).table.fields.map((f) => f.id);
    assert.deepEqual(ids, ["status", "band"]);
  });

  test(`${label}: an old Build link with segment and source table words opens as the page filter, and writes it back as filter words`, () => {
    const state = decodeRoute("#deals-build-segment-enterprise-source-paid-events-amount-10to50k", doc.funnel);
    assert.equal(state.view, "deals");
    assert.equal(state.deals.tab, "build");
    assert.deepEqual(state.filters, { segment: ["Enterprise"], source: ["Paid", "Events"] });
    assert.deepEqual([state.deals.filters.segment, state.deals.filters.source], [[], []]);
    assert.deepEqual(state.deals.filters.band, ["10to50k"]);
    assert.equal(encodeRoute(state, doc.funnel), "deals-build-amount-10to50k-filter-segment-enterprise-source-paid+events");
  });

  test(`${label}: an old link's no-source word reaches the source nobody recorded, and joins a page filter already there`, () => {
    const state = decodeRoute("#deals-build-source-nosourcerecorded-filter-segment-smb", doc.funnel);
    assert.deepEqual(state.filters, { segment: ["SMB"], source: ["Unknown"] });
  });

  test(`${label}: the other tabs keep their Segment and Source table words`, () => {
    const state = decodeRoute("#deals-open-segment-enterprise-source-paid", doc.funnel);
    assert.deepEqual(state.deals.filters.segment, ["enterprise"]);
    assert.deepEqual(state.filters, {});
  });

  test(`${label}: filter, measure, stack, grain, basis and week round-trip through the address`, () => {
    const filters = { segment: [u.values.segment[0], u.values.segment[1]], source_group: ["Marketing"], source: ["Paid", "Events"] };
    const week = createdPeriods(doc, "week").at(-3).start.replaceAll("-", "");
    const month = createdPeriods(doc, "month").at(-3).start.slice(0, 7).replace("-", "");
    for (const pick of [{ grain: "week", week, month: null }, { grain: "month", week: null, month }]) {
      const start = decodeRoute("#deals", doc.funnel);
      const state = { ...start, filters, deals: { ...start.deals, tab: "build", measure: "count", stack: "segment", basis: "evaluation", ...pick } };
      const hash = encodeRoute(state, doc.funnel);
      assert.match(hash, /^deals-build-measure-count-stack-segment-basis-evaluation-/);
      assert.match(hash, /-filter-segment-enterprise\+midmarket-group-marketing-source-paid\+events$/);
      const back = decodeRoute(`#${hash}`, doc.funnel);
      assert.deepEqual(back.filters, filters);
      assert.deepEqual(back.deals, state.deals);
      assert.equal(encodeRoute(back, doc.funnel), hash);
    }
  });
}

// ---- the Build tab as markup ------------------------------------------------------------------------------------
import { ui } from "./drawer.js";
import { pipelineBuildHtml } from "./pipeline-build-view.js";
import { emptyDeals } from "./deals-model.js";

const cardsOf = (html) => [...html.matchAll(/<section class="ov-card[^"]*">[\s\S]*?<\/section>/g)].map((m) => m[0]);
const build = (doc, filters = {}, menu = null) => {
  Object.assign(ui, { page: emptyDeals(), filters, menu, fsearch: "", table: {} });
  return pipelineBuildHtml(doc);
};

for (const { label, doc } of docs) {
  test(`${label}: the shared filter bar sits in a card of its own, above the chart`, () => {
    const [bar, chart] = cardsOf(build(doc));
    assert.ok(bar.startsWith('<section class="ov-card ov-filter"><div class="pfilter">'));
    assert.match(bar, /data-action="addfiltermenu"/);
    assert.ok(!bar.includes("fchip") && !bar.includes("Clear filters"));
    assert.match(chart, /<h2>Pipeline created<\/h2>/);
    assert.equal(cardsOf(build(doc)).length, 4);
  });

  test(`${label}: a filter shows as a chip with Clear filters, names itself in the chart's subtitle, and narrows the table card`, () => {
    const html = build(doc, { segment: ["Enterprise"], source: ["Unknown"] });
    const [bar, chart, , deals] = cardsOf(html);
    assert.ok(bar.includes(">Segment: Enterprise</button>") && bar.includes(">Source: No source recorded</button>") && bar.includes('data-action="clearfilters"'));
    assert.ok(chart.includes("Amount at creation, by week created · Enterprise · No source recorded"));
    assert.ok(!deals.includes('data-field="segment"') && !deals.includes('data-field="source"'));
    const n = createdDeals(doc, { selection: { segment: ["Enterprise"], source: ["Unknown"] } }).table.rows.length;
    assert.equal([...deals.matchAll(/data-deal-row="/g)].length, Math.min(n, 100));
  });

  test(`${label}: an open Add filter menu is the bar's own`, () => {
    assert.match(cardsOf(build(doc, {}, "addfilter"))[0], /role="menu" aria-label="Add filter"/);
  });

  test(`${label}: with no modeled creation for the selection the pace card keeps its frame and says so in one muted line`, () => {
    const pace = cardsOf(build(doc, { source_group: ["Marketing"], source: ["Unknown"] }))[2];
    assert.match(pace, /<h2>Creation pace<\/h2>/);
    assert.ok(pace.includes("No modeled creation for this selection."));
    assert.ok(!pace.includes("od-row") && !pace.includes("Complete months to date"));
  });
}
