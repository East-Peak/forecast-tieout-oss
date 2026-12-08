// The deals behind a lane's outcome counts: each count opens exactly the deals it counted.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { outcomeDeals, evidenceLanes, cohortLabel } from "./outcome-deals-model.js";
import { registryIndex } from "./registry-model.js";
import { rateView } from "./rate-grid-model.js";
import { evidenceView } from "./model.js";
import { hierarchyView } from "./period-model.js";
import { fmtDollars, fmtDate } from "./model.js";

const at = (f) => new URL(`./data/${f}`, import.meta.url);
const docs = JSON.parse(readFileSync(at("companies.json"))).map((c) => ({ label: c.label, doc: JSON.parse(readFileSync(at(c.file))) }));
const OUTCOMES = ["won", "lost", "unresolved"];
const sizes = (doc, lanes) => Object.fromEntries(OUTCOMES.map((o) => [o, outcomeDeals(doc, lanes, { selected: o, all: true })?.table?.rows.length ?? 0]));

test("every win-rate evidence view: the registry's deals per outcome are the counts the view shows, to the deal", () => {
  let views = 0;
  for (const { label, doc } of docs) {
    for (const [id, ev] of Object.entries(doc.evidence_by_item)) {
      if (ev.metric !== "win_rate") continue;
      const lanes = evidenceLanes(ev);
      assert.ok(lanes.length > 0, `${label} ${id}`);
      assert.deepEqual(sizes(doc, lanes), { won: ev.counts.won, lost: ev.counts.lost, unresolved: ev.counts.censored }, `${label} ${id}`);
      views += 1;
    }
  }
  assert.equal(views, 27);
});

test("every win-rate drawer of every row of the funnel: the registry's deals per outcome are the counts the bar shows", () => {
  let rows = 0;
  for (const { label, doc } of docs) {
    const stage = doc.funnel.stages.find((s) => s.id === "win_rate");
    for (const hierarchy of ["segment", "source-segment"]) {
      const grid = hierarchyView(doc.funnel, hierarchy);
      for (const row of grid.rows) {
        const r = rateView(doc.funnel, row, stage).resolution;
        if (!r) continue;
        assert.deepEqual(sizes(doc, r.lanes), { won: r.won, lost: r.lost, unresolved: r.unresolved }, `${label} ${hierarchy} ${row.id}`);
        rows += 1;
      }
    }
  }
  assert.ok(rows > 100, `${rows} rows`);
});

test("the selected outcome's deals: this outcome only, in the lane, largest amount first, with the table's columns", () => {
  const { doc } = docs[0];
  const lane = "segment=SMB;source=Paid";
  const v = outcomeDeals(doc, [lane], { selected: "won" });
  assert.equal(v.selected, "won");
  assert.deepEqual(v.table.columns.map((c) => c.label), ["Opportunity", "Created", "Won", "Cycle", "Amount"]);
  const index = registryIndex(doc);
  const wanted = index.lanes.findIndex((l) => l.lane === lane);
  const won = doc.deal_registry.deals.filter((r) => r[8] === wanted && r[9] === "won");
  assert.equal(v.parts.find((p) => p.key === "won").count, won.length);
  const shown = v.table.rows.map((r) => won.find((w) => w[0] === r.id));
  assert.ok(shown.every(Boolean));
  const cents = shown.map((r) => r[4] ?? -1);
  assert.deepEqual(cents, [...cents].sort((a, b) => b - a));
  const top = shown[0];
  assert.deepEqual(v.table.rows[0], {
    id: top[0],
    created: fmtDate(top[5], true),
    end: fmtDate(top[10], true),
    cycle: `${Math.round((Date.parse(top[10]) - Date.parse(top[5])) / 864e5)} d`,
    amount: fmtDollars(top[4]),
  });
});

test("the table is capped, says N of M, and shows every deal on request", () => {
  const { doc } = docs[0];
  const lane = "segment=SMB;source=Paid";
  const v = outcomeDeals(doc, [lane], { selected: "lost" });
  assert.equal(v.table.rows.length, 10);
  const m = v.parts.find((p) => p.key === "lost").count;
  assert.equal(v.table.caption, `10 of ${m}, largest first`);
  assert.equal(v.table.hidden, m - 10);
  const all = outcomeDeals(doc, [lane], { selected: "lost", all: true });
  assert.equal(all.table.rows.length, m);
  assert.equal(all.table.hidden, 0);
  assert.equal(all.table.caption, `${m} of ${m}, largest first`);
});

test("no outcome selected: the counts and the window, no table", () => {
  const { doc } = docs[0];
  const v = outcomeDeals(doc, ["segment=SMB;source=Paid"], { selected: null });
  assert.equal(v.table, null);
  assert.deepEqual(v.parts.map((p) => p.text), ["143 won", "479 lost", "25 unresolved"]);
  assert.ok(v.parts.every((p) => p.selected === false));
});

test("an unresolved deal's date is the day it was last counted, labeled Open at, with its age", () => {
  const { doc } = docs[0];
  const v = outcomeDeals(doc, ["segment=SMB;source=Paid"], { selected: "unresolved" });
  assert.deepEqual(v.table.columns.map((c) => c.label), ["Opportunity", "Created", "Open at", "Age", "Amount"]);
});

test("the window is the cohort's created range, from the day after created_after", () => {
  for (const { label, doc } of docs) {
    const c = doc.deal_registry.cohort;
    const text = cohortLabel(doc);
    assert.match(text, /^Created [A-Z][a-z]{2} \d+, \d{4} to [A-Z][a-z]{2} \d+, \d{4}$/);
    const created = doc.deal_registry.deals.filter((r) => r[8] !== null).map((r) => r[5]).sort();
    assert.equal(text, `Created ${fmtDate(created[0], true)} to ${fmtDate(c.created_through, true)}`, label);
  }
});

test("a lane with no cohort deals, or a document with no registry, has no outcomes", () => {
  const { doc } = docs[0];
  assert.equal(outcomeDeals(doc, [], {}), null);
  assert.equal(outcomeDeals({}, ["segment=SMB;source=Paid"], {}), null);
});

test("the evidence view's lanes are its model lanes", () => {
  const { doc } = docs[0];
  const ev = doc.evidence_by_item["win_rate|segment=Enterprise;source.group=Marketing"];
  assert.deepEqual(evidenceLanes(ev).sort(), ["segment=Enterprise;source=ABM", "segment=Enterprise;source=Events", "segment=Enterprise;source=Inbound", "segment=Enterprise;source=Paid"]);
  assert.ok(evidenceView(doc, "win_rate|segment=Enterprise;source.group=Marketing"));
});
