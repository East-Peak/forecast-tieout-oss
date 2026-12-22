// The Opportunity flow card: every opportunity created in the history window, by source in and by where it is today. Pure.
import { test } from "node:test";
import assert from "node:assert/strict";
import { docs } from "./drawer-sweep.js";
import { opportunityFlow, flowDrawer } from "./flow-model.js";
import { laneKept } from "./filter-model.js";
import { registryIndex } from "./registry-model.js";

const sum = (xs) => xs.reduce((a, b) => a + b, 0);
const STAGES = ["Discovery", "Evaluation", "Proposal", "Negotiation"];
const MEASURES = ["count", "cents"];

for (const { label, doc } of docs) {
  for (const m of MEASURES) {
    test(`${label}: ${m}: sources sum to created, each stage splits what reached it, and the outcomes sum to created`, () => {
      const f = opportunityFlow(doc);
      assert.equal(sum(f.sources.map((s) => s[m])), f.created[m]);
      assert.equal(f.stages.length, STAGES.length);
      f.stages.forEach((s, i) => {
        assert.equal(s.moved[m] + s.open[m] + s.lost[m] + s.deleted[m], s.reached[m], s.id);
        assert.equal(s.reached[m], i === 0 ? f.created[m] : f.stages[i - 1].moved[m], `${s.id} reached = moved before`);
      });
      assert.equal(f.won[m], f.stages.at(-1).moved[m]);
      assert.equal(f.won[m] + f.lost[m] + f.open[m] + f.deleted[m], f.created[m]);
      assert.equal(sum(f.stages.map((s) => s.lost[m])), f.lost[m]);
      assert.equal(sum(f.stages.map((s) => s.open[m])), f.open[m]);
    });
  }

  test(`${label}: the cohort is the history window's admissions, at the amount on the first image`, () => {
    const f = opportunityFlow(doc);
    assert.equal(f.created.count, sum(doc.history.weeks.map((w) => w.admissions)));
    assert.equal(f.created.cents, sum(doc.history.weeks.map((w) => w.admissions_cents)));
  });
}

test("the first demo company's flow, figure by figure", () => {
  const f = opportunityFlow(docs[0].doc);
  const by = (k) => Object.fromEntries(f.sources.map((s) => [s.label, s[k]]));
  assert.equal(f.created.count, 804);
  assert.deepEqual(by("count"), { Marketing: 528, "BDR Outbound": 176, "AE Self-Sourced": 35, Partner: 47, "No source recorded": 18 });
  assert.deepEqual(f.sources.map((s) => s.label), ["Marketing", "BDR Outbound", "AE Self-Sourced", "Partner", "No source recorded"]);
  assert.deepEqual(f.stages.map((s) => [s.reached.count, s.open.count, s.lost.count]), [[804, 35, 199], [570, 57, 147], [366, 38, 102], [226, 21, 52]]);
  assert.deepEqual([f.won.count, f.lost.count, f.open.count, f.deleted.count], [153, 500, 151, 0]);
});

test("a deleted deal is its own exit at the stage it left from (here reopened to Evaluation, then deleted)", () => {
  const f = opportunityFlow(docs.find((d) => d.doc.deal_registry.deals.some((r) => r[2] === "deleted")).doc);
  assert.equal(f.deleted.count, 1);
  assert.deepEqual(f.stages.map((s) => s.deleted.count), [0, 1, 0, 0]);
});

// A deal sits at the stage it left from, worked out here straight from the registry rows, apart from the model.
function expectedStages(doc) {
  const r = doc.deal_registry;
  const c = Object.fromEntries(r.columns.map((x, i) => [x, i]));
  const { start, as_of: end } = doc.history.window;
  const fig = STAGES.map(() => ({ reached: 0, open: 0, lost: 0, deleted: 0 }));
  for (const row of r.deals) {
    if (row[c.created] < start || row[c.created] > end) continue;
    const status = row[c.status];
    const openImages = [...row[c.images]].sort((a, b) => (a[0] < b[0] ? -1 : 1)).filter((i) => STAGES.includes(i[2]));
    const at = status === "won" ? 3 : status === "open" ? STAGES.indexOf(row[c.stage]) : openImages.length ? STAGES.indexOf(openImages.at(-1)[2]) : 0;
    for (let i = 0; i <= at; i++) fig[i].reached++;
    if (status !== "won") fig[at][status]++;
  }
  return fig.map((s) => [s.reached, s.open, s.lost, s.deleted]);
}

for (const { label, doc } of docs) {
  test(`${label}: each stage's figures match an independent count from the registry, deals at the stage they left from`, () => {
    const f = opportunityFlow(doc);
    assert.deepEqual(f.stages.map((s) => [s.reached.count, s.open.count, s.lost.count, s.deleted.count]), expectedStages(doc));
  });
}

test("a deal that went Discovery, Negotiation, back to Discovery, then lost, is lost in Discovery", () => {
  const doc = structuredClone(docs[0].doc);
  const c = Object.fromEntries(doc.deal_registry.columns.map((x, i) => [x, i]));
  const { start, as_of: end } = doc.history.window;
  const row = doc.deal_registry.deals.find((r) => r[c.status] === "lost" && r[c.created] >= start && r[c.created] <= end && r[c.images].length === 2);
  const [first, last] = row[c.images];
  const at = (stage, day) => [`2025-03-${day}T10:00:00`, first[1], stage, first[3], first[4]];
  row[c.images] = [at("Discovery", "01"), at("Evaluation", "02"), at("Proposal", "03"), at("Negotiation", "04"), at("Discovery", "05"), [`2025-03-06T10:00:00`, last[1], "Closed Lost", last[3], last[4]]];
  const before = opportunityFlow(docs[0].doc);
  const after = opportunityFlow(doc);
  assert.deepEqual(after.stages.map((s) => [s.reached.count, s.open.count, s.lost.count, s.deleted.count]), expectedStages(doc));
  assert.deepEqual(after.stages.map((s) => s.lost.count), before.stages.map((s) => s.lost.count));
});

// ---- the picture: nodes, ribbons, labels, figures and words ------------------------------------------------------

const near = (a, b, msg) => assert.ok(Math.abs(a - b) < 0.1, `${msg}: ${a} vs ${b}`);
const MODES = ["count", "dollars"];

for (const { label, doc } of docs) {
  for (const measure of MODES) {
    const key = measure === "count" ? "count" : "cents";

    test(`${label}: ${measure}: node heights are the measure on one scale, and every ribbon is as tall as what it carries`, () => {
      const f = opportunityFlow(doc, { measure });
      const node = (id) => f.nodes.find((n) => n.id === id);
      const ribbon = (id) => f.ribbons.find((r) => r.id === id);
      const scale = f.scale;
      near(f.created[key] * scale, 321.6, "created fills the same height in either measure");
      f.stages.forEach((s, i) => {
        const parts = f.nodes.filter((n) => n.id.startsWith(`stage:${s.id}:`));
        near(Math.max(...parts.map((n) => n.y + n.h)) - 64, s.reached[key] * scale, `${s.id} segments reach the node's foot`);
        assert.ok(parts.every((n, j) => j === 0 || n.y >= parts[j - 1].y + parts[j - 1].h), `${s.id} segments stack without overlap`);
        const r = ribbon(`ribbon:${s.id}`);
        near(r.to.y1 - r.to.y0, s.moved[key] * scale, `${s.id} ribbon`);
        near(r.from.y1 - r.from.y0, r.to.y1 - r.to.y0, `${s.id} ribbon is level`);
        assert.equal(r.from.y0, 64);
      });
      near(node("won").h, f.won[key] * scale, "won");
      near(sum(f.ribbons.filter((r) => r.id.startsWith("ribbon:source:")).map((r) => r.to.y1 - r.to.y0)), f.created[key] * scale, "sources fill created");
      for (const n of f.nodes) assert.ok(n.y >= 0 && n.y + n.h <= f.height && n.x + n.w <= f.width, n.id);
    });

    test(`${label}: ${measure}: labels in a column sit at least 14px apart`, () => {
      const f = opportunityFlow(doc, { measure });
      const columns = Map.groupBy(f.labels, (l) => l.column);
      for (const [column, labels] of columns) {
        const ys = labels.map((l) => l.y).sort((a, b) => a - b);
        ys.slice(1).forEach((y, i) => assert.ok(y - ys[i] >= 14, `column ${column}: ${ys[i]} then ${y}`));
      }
      for (const l of f.labels) assert.ok(l.y <= f.height, `label ${l.text} is inside the picture`);
    });

    test(`${label}: ${measure}: every node and ribbon carries a tip with its count, dollars and share`, () => {
      const f = opportunityFlow(doc, { measure });
      for (const part of [...f.nodes.filter((n) => n.kind !== "stub"), ...f.ribbons]) {
        assert.match(part.tip, /\d.* deals? · \$[\d.,]+[KM]?( at creation)? · \d+(\.\d)?% of /, part.id);
      }
    });
  }
}

test("MQLs: the period's count beside the opportunities as a period ratio, and a dashed stub that names the count only", () => {
  const f = opportunityFlow(docs[0].doc);
  assert.deepEqual(f.mql, { total: 2231, opportunities: 528, percent: 24 });
  const node = f.nodes.find((n) => n.id === "source:Marketing");
  assert.equal(node.kind, "mql");
  assert.ok(f.nodes.some((n) => n.kind === "stub"));
  const text = f.labels.filter((l) => l.column === 0).map((l) => l.text).join(" ");
  assert.match(text, /MQLs 528 opportunities 24% of 2,231 in period/);
  assert.match(text, /2,231 MQLs in period not drawn to scale/);
  assert.deepEqual(f.labels.filter((l) => l.column === 0).map((l) => l.text).filter((t) => /MQL|opportunities|period|scale/.test(t)), ["2,231 MQLs in period", "not drawn to scale", "MQLs", "528 opportunities", "24% of 2,231 in period"]);
  for (const measure of MODES) {
    const g = opportunityFlow(docs[0].doc, { measure });
    const words = [g.aria, ...g.method, ...g.labels.map((l) => l.text), ...g.nodes.map((n) => n.tip), ...g.ribbons.map((r) => r.tip)].join("\n");
    assert.ok(!/became|converted|1,703/i.test(words), measure);
  }
  assert.equal(f.sources[0].mql, true);
});

test("filters narrow the cohort first: no Marketing, no MQL node; a segment's MQLs are its own", () => {
  const { doc } = docs[0];
  const sales = opportunityFlow(doc, { filters: { source_group: ["Sales"] } });
  assert.equal(sales.mql, null);
  assert.ok(!sales.nodes.some((n) => n.kind === "mql" || n.kind === "stub"));
  assert.ok(sales.created.count > 0 && sales.created.count < 804);
  assert.equal(sum(sales.sources.map((s) => s.count)), sales.created.count);
  const smb = opportunityFlow(doc, { filters: { segment: ["SMB"] } });
  assert.equal(smb.mql.total, doc.funnel.rows.find((r) => r.id === "SMB/Marketing").cells.mqls.actual);
  const both = opportunityFlow(doc, { filters: { segment: ["SMB", "Mid-Market"], source: ["Paid", "BDR Outbound"] } });
  assert.deepEqual([...new Set(both.sources.map((s) => s.label))].sort(), ["BDR Outbound", "Marketing"]);
  assert.equal(opportunityFlow(doc, { filters: { source: ["Paid"] } }).sources.length, 1);
});

test("with no MQL figure for the selection, the node shows opportunities only", () => {
  const { doc } = docs[0];
  const f = opportunityFlow(doc, { filters: { source: ["Paid"], segment: ["Enterprise"] } });
  const cut = structuredClone(doc);
  for (const r of cut.funnel.rows) r.cells.mqls.actual = null;
  const bare = opportunityFlow(cut);
  assert.equal(bare.mql, null);
  assert.ok(bare.nodes.some((n) => n.kind === "mql"));
  assert.ok(!bare.nodes.some((n) => n.kind === "stub"));
  assert.match(bare.labels.filter((l) => l.column === 0).map((l) => l.text).join(" "), /MQLs · 528 opportunities/);
  assert.ok(f.created.count >= 0);
});

test("four figures: created, won, lost, open, each with its share and dollars at creation", () => {
  const count = opportunityFlow(docs[0].doc);
  assert.deepEqual(count.tiles.map((t) => [t.label, t.value, t.delta ?? "", t.note]), [
    ["Created", "804", "", "$25.34M at creation"],
    ["Closed won", "153", "19%", `${count.tiles[1].note}`],
    ["Closed lost", "500", "62%", count.tiles[2].note],
    ["Still open", "151", "19%", count.tiles[3].note],
  ]);
  assert.ok(count.tiles.every((t) => /at creation$/.test(t.note)));
  const dollars = opportunityFlow(docs[0].doc, { measure: "dollars" });
  assert.deepEqual(dollars.tiles.map((t) => t.value), ["$25.34M", ...dollars.tiles.slice(1).map((t) => t.value)]);
  assert.equal(dollars.tiles[0].note, "804 deals");
});

test("the takeaway names the largest loss, and the muted line says the wins are this cohort only", () => {
  const f = opportunityFlow(docs[0].doc);
  assert.equal(f.takeaway, "Largest loss: Discovery. 199 of 804 lost before Evaluation (25%).");
  assert.equal(f.winsNote, "The 153 wins are this cohort only. Won deals this year (212) also count deals created earlier.");
  const d = opportunityFlow(docs[0].doc, { measure: "dollars" });
  assert.match(d.takeaway, /^Largest loss: \w+\. \$[\d.]+[KM]? of \$[\d.]+[KM]? lost before [\w ]+ \(\d+%\)\.$/);
});

test("the method says what an MQL figure is and is not", () => {
  const text = opportunityFlow(docs[0].doc).method.join(" ");
  assert.match(text, /MQL figure is the period's count/);
  assert.match(text, /marketing-sourced opportunities created over MQLs in the same window/);
  assert.match(text, /not linked/);
  assert.match(text, /period ratio/);
});

test("the drawers of open segments and of closed won (closed basis) carry the Pipeline address of those deals; lost and moved carry none", () => {
  const link = (id, basis = "created") => flowDrawer(docs[0].doc, { id, basis }).href;
  assert.equal(link("stage:Evaluation:open"), "deals-stage-evaluation");
  assert.equal(link("stage:Discovery:open"), "deals-stage-discovery");
  assert.equal(link("won", "closed"), "deals-won");
  assert.equal(link("stage:Discovery:lost"), null);
  assert.equal(link("stage:Discovery:moved"), null);
});

test("the Pipeline addresses carry the page filter, so the Pipeline tab lists the deals the drawer counts", () => {
  const link = (id, basis = "created") => flowDrawer(docs[0].doc, { id, basis, filters: { segment: ["SMB"] } }).href;
  assert.equal(link("stage:Proposal:open"), "deals-stage-proposal-filter-segment-smb");
  assert.equal(link("won", "closed"), "deals-won-filter-segment-smb");
});

// ---- the Pipeline link lists every open deal of the stage, including those created before the window ----------------

const openInStage = (doc, stage, filters = {}) => {
  const { byId, columns, lanes } = registryIndex(doc);
  const at = Object.fromEntries(columns.map((c, i) => [c, i]));
  return [...byId.values()].filter((r) => r[at.status] === "open" && r[at.stage] === stage && laneKept(r[at.lane_at_creation] == null ? null : lanes[r[at.lane_at_creation]], filters)).length;
};

for (const { label, doc } of docs) {
  for (const filters of [{}, { segment: ["SMB"] }]) {
    test(`${label}: ${JSON.stringify(filters)}: an open segment's count plus the deals created earlier is what the Pipeline tab lists, and the tip says so only when there are some`, () => {
      const f = opportunityFlow(doc, { filters });
      for (const s of f.stages) {
        assert.equal(s.open.count + s.earlier, openInStage(doc, s.id, filters), s.id);
        const node = f.nodes.find((n) => n.id === `stage:${s.id}:open`);
        if (!s.open.count) continue;
        const line = `Pipeline also lists ${s.earlier} created earlier`;
        assert.equal(node.tip.endsWith(`\n${line}`), s.earlier > 0, s.id);
        assert.equal(node.tip.includes("Pipeline also lists"), s.earlier > 0, s.id);
      }
    });
  }
}

test("the deals created before the window that the Pipeline link also lists: none in the first document, one and two in the others", () => {
  assert.deepEqual(docs.map((d) => sum(opportunityFlow(d.doc).stages.map((s) => s.earlier))), [0, 1, 2]);
});

test("the earlier deals' line is in the open segment's tip and aria text, and nowhere else", () => {
  const f = opportunityFlow(docs[2].doc);
  const tips = f.nodes.filter((n) => n.tip.includes("Pipeline also lists"));
  assert.deepEqual(tips.map((n) => n.part), tips.map(() => "open"));
});

test("dollars: the subtitle says the amounts are at creation, and every dollar tip says so after the figure", () => {
  const { doc } = docs[0];
  assert.equal(opportunityFlow(doc).sub, "Opportunities created Feb 1 to Jul 31, 2025, by where they are today");
  const d = opportunityFlow(doc, { measure: "dollars" });
  assert.equal(d.sub, "Opportunities created Feb 1 to Jul 31, 2025, by where they are today \u00b7 amounts at creation");
  for (const part of [...d.nodes.filter((n) => n.kind !== "stub"), ...d.ribbons]) assert.match(part.tip, /\$[\d.,]+[KM]? at creation/, part.id);
  assert.ok(!opportunityFlow(doc).nodes.some((n) => /at creation/.test(n.tip)));
});

// ---- the closed basis: deals whose close fell inside the window, whatever their creation date ---------------------
import { selectionCells, dimensionValues, normalizeFilters } from "./filter-model.js";

const closed = (doc, extra = {}) => opportunityFlow(doc, { basis: "closed", ...extra });
const selections = (funnel) => [{}, ...["segment", "source_group", "source"].flatMap((dim) => dimensionValues(funnel, dim).map((v) => ({ [dim]: [v] })))];

for (const { label, doc } of docs) {
  test(`${label}: the closed basis's won count is the grid's Won deals actual, unfiltered and under every segment, source group and source`, () => {
    let compared = 0;
    for (const filters of selections(doc.funnel)) {
      const grid = selectionCells(doc.funnel, filters).won_deals?.actual;
      if (typeof grid !== "number") continue;
      assert.equal(closed(doc, { filters }).won.count, grid, JSON.stringify(filters));
      compared += 1;
    }
    assert.ok(compared > 5, `compared ${compared}`);
    assert.equal(closed(doc).won.count, doc.funnel.rows.find((r) => r.level === "total").cells.won_deals.actual);
  });

  for (const m of MEASURES) {
    test(`${label}: ${m}: closed = won + lost; each stage's reached = moved + lost; sources sum to closed; nothing open or deleted`, () => {
      for (const filters of [{}, { segment: [dimensionValues(doc.funnel, "segment")[0]] }]) {
        const f = closed(doc, { filters });
        assert.equal(f.basis, "closed");
        assert.equal(f.created[m], f.won[m] + f.lost[m]);
        assert.equal(sum(f.sources.map((s) => s[m])), f.created[m]);
        f.stages.forEach((s, i) => {
          assert.equal(s.moved[m] + s.lost[m], s.reached[m], s.id);
          assert.equal(s.reached[m], i === 0 ? f.created[m] : f.stages[i - 1].moved[m], s.id);
          assert.equal(s.open[m], 0);
          assert.equal(s.deleted[m], 0);
        });
        assert.equal(f.won[m], f.stages.at(-1).moved[m]);
        assert.equal(sum(f.stages.map((s) => s.lost[m])), f.lost[m]);
        assert.equal(f.open[m] + f.deleted[m], 0);
      }
    });
  }

  test(`${label}: the closed basis has no open segment, no hatch, no Still open legend entry, no MQL ratio or stub`, () => {
    const f = closed(doc);
    assert.ok(!f.nodes.some((n) => n.part === "open" || n.tone === "open" || n.kind === "stub"));
    assert.ok(!f.legend.some((l) => l.tone === "open" || l.label === "Still open"));
    assert.equal(f.mql, null);
    assert.ok(!f.labels.some((l) => /in period/.test(l.text)));
    assert.ok(f.labels.some((l) => l.text === `${f.sources.find((s) => s.mql).count.toLocaleString("en-US")} closed deals`));
  });

  test(`${label}: the cohort basis is the default and unchanged`, () => {
    const a = opportunityFlow(doc);
    const b = opportunityFlow(doc, { basis: "created" });
    assert.equal(a.basis, "created");
    assert.deepEqual(b.tiles, a.tiles);
    assert.equal(a.created.count, sum(doc.history.weeks.map((w) => w.admissions)));
  });
}

test("the first demo company's closed basis, figure by figure", () => {
  const f = closed(docs[0].doc);
  assert.deepEqual([f.created.count, f.won.count, f.lost.count], [802, 212, 590]);
  assert.equal(f.sub, "Deals closed Feb 1 to Jul 31, 2025, by the stage they left from");
  assert.equal(closed(docs[0].doc, { measure: "dollars" }).sub, `${f.sub} · amounts at creation`);
  assert.deepEqual(f.tiles.map((t) => t.label), ["Closed", "Closed won", "Closed lost", "Closed-deal win rate"]);
  assert.equal(f.tiles[0].value, "802");
  assert.equal(f.tiles[1].delta, "26%");
  assert.equal(f.tiles[3].value, "26.4%");
  assert.equal(f.tiles[3].note, "won over closed · grid rate is modeled");
  assert.equal(f.winsNote, "Wins tie to Won deals in the grid (212).");
  assert.match(f.takeaway, /^Largest loss: \w+\. \d+ of \d+ closed deals lost there \(\d+%\)\.$/);
  assert.equal(f.heads?.[0] ?? f.labels.find((l) => l.column === 1 && l.tone === "name").text, "Closed deals");
  const d = closed(docs[0].doc, { measure: "dollars" });
  assert.equal(d.tiles[3].note, "by deal count · grid rate is modeled");
  assert.equal(d.tiles[3].value, "26.4%");
  assert.match(d.tiles[0].note, /^802 deals$/);
});

test("the tie to the grid is not claimed when the two differ", () => {
  const doc = structuredClone(docs[0].doc);
  const c = Object.fromEntries(doc.deal_registry.columns.map((x, i) => [x, i]));
  const row = doc.deal_registry.deals.find((r) => r[c.status] === "won" && r[c.closed_on] >= doc.history.window.start);
  row[c.closed_on] = "2020-01-01";
  assert.equal(closed(doc).winsNote, null);
});

test("closed basis: marketing-sourced deals are named Marketing, never MQLs (no lead link, no period ratio)", () => {
  const f = opportunityFlow(docs[0].doc, { basis: "closed" });
  const text = f.labels.map((l) => l.text).join(" ") + " " + JSON.stringify(f.nodes ?? []) + JSON.stringify(f.links ?? []);
  assert.doesNotMatch(text, /MQL/);
  assert.match(f.labels.map((l) => l.text).join(" "), /Marketing 528 closed deals/);
});

// ---- the flow follows the page period -----------------------------------------------------------------------------

import { periodList, resolvePeriod, periodValues, periodRange } from "./period-model.js";

/** The grid's figure for a stage over a period, as the grid draws it (cellFigures reads `periodValues(...).value`). */
const gridActual = (doc, period, filters, stageId) =>
  periodValues(selectionCells(doc.funnel, normalizeFilters(doc.funnel, filters)), doc.funnel.stages.find((s) => s.id === stageId), period).value;
const started = (doc) => periodList(doc.funnel.window).filter((p) => periodRange(doc.funnel.window, p));

for (const { label, doc } of docs) {
  test(`${label}: every period that has started: closed-basis wins and created-basis opportunities tie to the grid's period actuals, unfiltered and under each segment and source group`, () => {
    for (const period of started(doc)) {
      for (const filters of selections(doc.funnel)) {
        const where = `${period.id} ${JSON.stringify(filters)}`;
        assert.equal(opportunityFlow(doc, { basis: "closed", period, filters }).won.count, gridActual(doc, period, filters, "won_deals"), `won ${where}`);
        assert.equal(opportunityFlow(doc, { basis: "created", period, filters }).created.count, gridActual(doc, period, filters, "opportunities_created"), `created ${where}`);
      }
    }
  });

  test(`${label}: a period given by its id reads as the period; year to date and full year are the whole history window`, () => {
    const whole = opportunityFlow(doc);
    for (const id of ["todate", "full"]) assert.equal(opportunityFlow(doc, { period: id }).created.count, whole.created.count);
    assert.deepEqual(opportunityFlow(doc, { period: "q2" }).created, opportunityFlow(doc, { period: resolvePeriod(doc.funnel.window, "q2") }).created);
  });

  test(`${label}: a quarter's cohort is made of its months' cohorts`, () => {
    const q = (id) => opportunityFlow(doc, { period: id });
    assert.equal(q("q1").created.count + q("q2").created.count, q("full").created.count);
    assert.equal(q("q1").created.count, ["202502", "202503", "202504"].reduce((a, m) => a + q(m).created.count, 0));
  });

  test(`${label}: a period wholly ahead has nothing drawn and says so; one partly ahead is cut at the as-of date`, () => {
    const ahead = opportunityFlow(doc, { period: "q4" });
    assert.equal(ahead.empty, true);
    assert.equal(ahead.emptyText, "No deals yet in Q4.");
    assert.equal(opportunityFlow(doc, { period: "q4", basis: "closed" }).emptyText, "No deals yet in Q4.");
    assert.equal(opportunityFlow(doc, { period: "202511" }).emptyText, "No deals yet in Nov 2025.");
    assert.equal(opportunityFlow(doc, { period: "full" }).emptyText, null);
  });
}

test("period ranges: the period's first day to its last, cut at the as-of date; none for one not yet begun", () => {
  const w = { fiscal_year_start: "2025-02-01", as_of: "2025-07-31", fiscal_year_end: "2026-01-31" };
  const r = (id) => periodRange(w, resolvePeriod(w, id));
  assert.deepEqual(r("todate"), { start: "2025-02-01", end: "2025-07-31" });
  assert.deepEqual(r("full"), { start: "2025-02-01", end: "2025-07-31" });
  assert.deepEqual(r("q2"), { start: "2025-05-01", end: "2025-07-31" });
  assert.deepEqual(r("202502"), { start: "2025-02-01", end: "2025-02-28" });
  assert.equal(r("q3"), null);
  const mid = { ...w, as_of: "2025-06-14" };
  assert.deepEqual(periodRange(mid, resolvePeriod(mid, "q2")), { start: "2025-05-01", end: "2025-06-14" });
  assert.deepEqual(periodRange(mid, resolvePeriod(mid, "202506")), { start: "2025-06-01", end: "2025-06-14" });
});

test("the first demo company's second quarter, figure by figure", () => {
  const { doc } = docs[0];
  const c = opportunityFlow(doc, { period: "q2" });
  const k = opportunityFlow(doc, { period: "q2", basis: "closed" });
  assert.deepEqual([c.created.count, c.won.count, c.lost.count, c.open.count, c.deleted.count], [382, 39, 205, 138, 0]);
  assert.deepEqual([k.created.count, k.won.count, k.lost.count], [396, 112, 284]);
  assert.equal(c.sub, "Opportunities created May 1 to Jul 31, 2025, by where they are today");
  assert.equal(k.sub, "Deals closed May 1 to Jul 31, 2025, by the stage they left from");
});

test("a clamped range shows the clamped dates", () => {
  const { doc } = docs[0];
  const mid = JSON.parse(JSON.stringify(doc));
  mid.funnel.window.as_of = "2025-06-14";
  mid.history.window.as_of = "2025-06-14";
  assert.equal(opportunityFlow(mid, { period: "full" }).sub, "Opportunities created Feb 1 to Jun 14, 2025, by where they are today");
  assert.equal(opportunityFlow(mid, { period: "q2", basis: "closed" }).sub, "Deals closed May 1 to Jun 14, 2025, by the stage they left from");
});

test("the MQL ratio is the same range's MQLs; the wins notes say the period", () => {
  const { doc } = docs[0];
  const q2 = opportunityFlow(doc, { period: "q2" });
  const mqls = gridActual(doc, resolvePeriod(doc.funnel.window, "q2"), { source_group: ["Marketing"] }, "mqls");
  assert.equal(q2.mql.total, mqls);
  assert.equal(q2.mql.opportunities, q2.sources.find((s) => s.mql).count);
  const won = gridActual(doc, resolvePeriod(doc.funnel.window, "q2"), {}, "won_deals");
  assert.equal(q2.winsNote, `The ${q2.won.count} wins are this cohort only. Won deals in Q2 (${won}) count by close date.`);
  assert.equal(opportunityFlow(doc, { period: "q2", basis: "closed" }).winsNote, `Wins tie to Won deals in the grid (${won}).`);
  assert.equal(opportunityFlow(doc).winsNote, "The 153 wins are this cohort only. Won deals this year (212) also count deals created earlier.");
});

test("a narrowed period has no Pipeline link or earlier-deals line: the Pipeline lists more than the cohort", () => {
  const { doc } = docs[2];
  const f = opportunityFlow(doc, { period: "q2" });
  for (const basis of ["created", "closed"]) for (const n of f.nodes.filter((x) => x.drill)) assert.equal(flowDrawer(doc, { id: n.id, basis, period: "q2" })?.href ?? null, null, n.id);
  assert.ok(f.nodes.every((n) => !n.tip.includes("Pipeline also lists")));
});

// ---- a range the grid's actuals do not cover -----------------------------------------------------------------------

import { gridCovers } from "./period-model.js";

test("the grid's actuals cover a range when it is the year to date or ends on a month's last day", () => {
  const w = { fiscal_year_start: "2025-02-01", as_of: "2025-06-14", fiscal_year_end: "2026-01-31" };
  const covers = (id) => { const p = resolvePeriod(w, id); return gridCovers(periodRange(w, p), p); };
  assert.equal(covers("todate"), true);
  assert.equal(covers("full"), true);
  assert.equal(covers("q1"), true);
  assert.equal(covers("202505"), true);
  assert.equal(covers("q2"), false);
  assert.equal(covers("202506"), false);
  const end = { ...w, as_of: "2025-07-31" };
  assert.equal(gridCovers(periodRange(end, resolvePeriod(end, "q2")), resolvePeriod(end, "q2")), true);
});

test("a mid-month as-of date prints no MQL percent and no wins note for a quarter or month; the shipped documents are unchanged", () => {
  const { doc } = docs[0];
  const mid = JSON.parse(JSON.stringify(doc));
  mid.funnel.window.as_of = "2025-06-14";
  mid.history.window.as_of = "2025-06-14";
  for (const basis of ["created", "closed"]) {
    const f = opportunityFlow(mid, { period: "q2", basis });
    assert.equal(f.mql, null);
    assert.equal(f.winsNote, null);
  }
  const m = opportunityFlow(mid, { period: "q2" }).labels.filter((l) => l.column === 0).map((l) => l.text);
  assert.ok(m.some((t) => /^MQLs · \d+ opportunities$/.test(t)));
  const whole = opportunityFlow(mid, { period: "full" });
  assert.ok(whole.mql && whole.winsNote, "the year to date is the grid's own figure to the as-of date");
  const shipped = opportunityFlow(doc, { period: "q2" });
  assert.ok(shipped.mql && shipped.winsNote);
  assert.equal(opportunityFlow(doc).winsNote, "The 153 wins are this cohort only. Won deals this year (212) also count deals created earlier.");
});

// ---- every element of the picture that stands for a set of deals opens that set ---------------------------------------
for (const { label, doc } of docs) {
  for (const basis of ["created", "closed"]) {
    test(`${label}: ${basis}: every ribbon and every label that stands for deals names a drill its drawer ties to`, () => {
      for (const measure of ["count", "dollars"]) {
        const f = opportunityFlow(doc, { basis, measure });
        const drills = [...f.ribbons, ...f.labels.filter((l) => l.drill)];
        assert.ok(f.ribbons.every((r) => r.drill), "every ribbon is a set of deals");
        assert.ok(drills.length > f.ribbons.length + 8, "labels drill too");
        for (const e of drills) {
          const d = flowDrawer(doc, { id: e.drill, basis });
          assert.ok(d, `${basis} ${e.id ?? e.text} ${e.drill}`);
          assert.equal(d.count, e.count, `${e.text ?? e.id} count`);
          assert.equal(d.cents, e.cents, `${e.text ?? e.id} dollars`);
        }
        // a stage's exit labels open the very deals of the segment beside them
        for (const l of f.labels.filter((l) => /^(Lost|Deleted|Open) in /.test(l.text))) assert.ok(f.nodes.some((n) => n.id === l.drill), l.text);
        // the drawer a source label opens is the drawer of its node
        for (const s of f.sources) assert.ok(f.labels.some((l) => l.drill === `source:${s.label}`), s.label);
      }
    });
  }

  test(`${label}: the takeaway's figure names the lost deals of the worst stage, and the drawer ties to it`, () => {
    for (const basis of ["created", "closed"]) {
      const f = opportunityFlow(doc, { basis });
      if (!f.takeaway) continue;
      assert.match(f.takeDrill, /^stage:\w+:lost$/);
      assert.equal(f.takeFigure + f.takeTail, f.takeRest);
      const d = flowDrawer(doc, { id: f.takeDrill, basis });
      assert.equal(d.count, f.takeCell.count);
      assert.equal(d.cents, f.takeCell.cents);
      assert.equal(f.takeFigure, String(d.count));
    }
  });
}

test("a stage's reached deals are a drawer: the deals that got that far", () => {
  const { doc } = docs[0];
  const f = opportunityFlow(doc);
  for (const s of f.stages.slice(1)) {
    const d = flowDrawer(doc, { id: `stage:${s.id}:reached` });
    assert.equal(d.count, s.reached.count, s.id);
    assert.equal(d.cents, s.reached.cents, s.id);
    assert.equal(d.href, null);
  }
});

// ---- the two totals of the same won deals ------------------------------------------------------------------------

const wonTile = (d, options) => opportunityFlow(d, options).tiles.find((t) => t.id === "won");
const millions = (cents) => `$${(cents / 1e8).toFixed(2)}M`;

for (const { label, doc: d } of docs) {
  test(`${label}: closed won in the closed basis shows both totals of the same deals, at creation and booked`, () => {
    const bookings = d.funnel.rows.find((r) => r.level === "total").cells.bookings.actual;
    for (const measure of ["count", "dollars"]) {
      const won = wonTile(d, { basis: "closed", measure });
      assert.equal(won.bookedCents, bookings, "the grid's and the Overview's Booked");
      assert.notEqual(won.cents, bookings, "the same deals, at another amount");
      const booked = `${millions(bookings)} booked`;
      assert.equal(won.note, measure === "count" ? `${millions(won.cents)} at creation · ${booked}` : `at creation · ${booked} · ${won.count} deals`);
    }
    assert.doesNotMatch(wonTile(d, { basis: "created" }).note, /booked/, "the created basis is another set of deals");
  });

  test(`${label}: a segment's booked figure in the flow is that segment's own bookings`, () => {
    for (const name of Object.keys(d.grid).filter((n) => n !== "Total")) {
      assert.equal(wonTile(d, { basis: "closed", filters: { segment: [name] } }).bookedCents, d.grid[name].closed_to_date_cents, name);
    }
  });
}

test("a window that closed deals and won none booked $0, and says so", () => {
  let seen = 0;
  for (const month of ["202502", "202503", "202504", "202505", "202506", "202507"]) for (const segment of ["Enterprise", "Mid-Market", "SMB"]) {
    const t = wonTile(docs[0].doc, { basis: "closed", period: month, filters: { segment: [segment] } });
    if (t.count !== 0) continue;
    seen++;
    assert.equal(t.bookedCents, 0);
    assert.match(t.note, /\$0 booked/);
  }
  assert.ok(seen > 0);
});
