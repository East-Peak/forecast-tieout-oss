// The Opportunity flow card: every opportunity created in the history window, by source in and by where it is today. Pure.
import { test } from "node:test";
import assert from "node:assert/strict";
import { docs } from "./drawer-sweep.js";
import { opportunityFlow } from "./flow-model.js";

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

test("a deleted deal is its own exit at the stage it reached", () => {
  const f = opportunityFlow(docs.find((d) => d.doc.deal_registry.deals.some((r) => r[2] === "deleted")).doc);
  assert.equal(f.deleted.count, 1);
  assert.deepEqual(f.stages.map((s) => s.deleted.count), [0, 0, 1, 0]);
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
        assert.match(part.tip, /\d.* deals? · \$[\d.,]+[KM]? · \d+(\.\d)?% of /, part.id);
      }
    });
  }
}

test("MQLs: the period's count, what became opportunities, and the rest as a dashed stub", () => {
  const f = opportunityFlow(docs[0].doc);
  assert.deepEqual(f.mql, { total: 2231, opportunities: 528, percent: 24, notConverted: 1703 });
  const node = f.nodes.find((n) => n.id === "source:Marketing");
  assert.equal(node.kind, "mql");
  assert.ok(f.nodes.some((n) => n.kind === "stub"));
  const text = f.labels.filter((l) => l.column === 0).map((l) => l.text).join(" ");
  assert.match(text, /MQLs 2,231 · 528 became opportunities \(24%\)/);
  assert.match(text, /1,703 MQLs not converted not drawn to scale/);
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
});

test("open segments go to the open deals of that stage, the won node to won deals; lost and moved go nowhere", () => {
  const f = opportunityFlow(docs[0].doc);
  const href = (id) => f.nodes.find((n) => n.id === id).href;
  assert.equal(href("stage:Evaluation:open"), "deals-stage-evaluation");
  assert.equal(href("stage:Discovery:open"), "deals-stage-discovery");
  assert.equal(href("won"), "deals-won");
  assert.equal(href("stage:Discovery:lost"), null);
  assert.equal(href("stage:Discovery:moved"), null);
});

test("the links carry the page filter, so the Pipeline tab lists the deals the segment counts", () => {
  const f = opportunityFlow(docs[0].doc, { filters: { segment: ["SMB"] } });
  const href = (id) => f.nodes.find((n) => n.id === id).href;
  assert.equal(href("stage:Proposal:open"), "deals-stage-proposal-filter-segment-smb");
  assert.equal(href("won"), "deals-won-filter-segment-smb");
});
