// The deal drawer's model: one deal looked up across the document's collections, and what the drawer says about it.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dealLookup, dealView } from "./deal-model.js";
import { fmtDollars, fmtDate } from "./model.js";

const at = (f) => new URL(`./data/${f}`, import.meta.url);
const docs = JSON.parse(readFileSync(at("companies.json"))).map((c) => ({ label: c.label, doc: JSON.parse(readFileSync(at(c.file))) }));
const sum = (a) => a.reduce((x, y) => x + y, 0);
const fyEnd = (doc) => doc.funnel.window.fiscal_year_end.slice(0, 7);

test("every open and won deal resolves, with its kind", () => {
  for (const { label, doc } of docs) {
    const find = dealLookup(doc);
    for (const d of doc.deals.open) assert.equal(find(d.id)?.kind, "open", `${label} ${d.id}`);
    for (const d of doc.deals.closed_won) assert.equal(find(d.id)?.kind, "won", `${label} ${d.id}`);
  }
});

test("a lost deal known only from the history or the funnel records resolves with the facts it has", () => {
  for (const { label, doc } of docs) {
    const find = dealLookup(doc);
    const known = new Set([...doc.deals.open, ...doc.deals.closed_won].map((d) => d.id));
    const lost = doc.history.deal_index.filter((d) => !known.has(d.id));
    assert.ok(lost.length > 100, label);
    for (const d of lost) {
      const deal = find(d.id);
      assert.ok(deal, `${label} ${d.id}`);
      assert.equal(deal.kind, "other");
      assert.equal(deal.segment, d.segment);
    }
    for (const r of doc.funnel.records.opportunities) assert.ok(find(r.id), `${label} record ${r.id}`);
  }
});

test("the lookup takes the hash's lower-case word as well as the id", () => {
  const { doc } = docs[0];
  const find = dealLookup(doc);
  const id = doc.deals.open[0].id;
  assert.equal(find(id.toLowerCase()).id, id);
  assert.equal(find("nosuchdeal"), null);
});

test("an id the document does not know says so in one line", () => {
  const v = dealView(docs[0].doc, "nosuchdeal");
  assert.equal(v.missing, "This deal is not in this company’s data.");
});

test("an open deal: three figures from its own record and its forecast", () => {
  const { doc } = docs[0];
  const o = doc.deals.open[0];
  const v = dealView(doc, o.id);
  assert.equal(v.id, o.id);
  assert.equal(v.kind, "open");
  assert.deepEqual(v.boxes.map((b) => b.label), ["Amount", "Win chance this fiscal year", "Expected bookings"]);
  const [amount, win, expected] = v.boxes;
  assert.equal(amount.text, fmtDollars(o.amount_cents));
  assert.equal(amount.note, "");
  assert.equal(win.text, `${Math.round(o.win_probability_fiscal_year * 100)}%`);
  assert.equal(win.note, "The win incidence of deals at the same stage and age");
  assert.equal(expected.text, fmtDollars(o.expected_cents_fiscal_year));
  const total = sum(doc.deals.open.map((d) => d.expected_cents_fiscal_year));
  assert.match(expected.note, /^\d+(\.\d)?% of the \$\d+\.\d\dM$/);
  assert.ok(expected.note.endsWith(`of the $${(total / 1e8).toFixed(2)}M`));
});

test("the chips: status, stage, segment, source, region", () => {
  const { doc } = docs[0];
  const o = doc.deals.open[0];
  assert.deepEqual(dealView(doc, o.id).chips, ["Open", o.stage, o.segment, o.source_lane.split(";").pop().split("=")[1], o.region]);
  const w = doc.deals.closed_won[0];
  assert.deepEqual(dealView(doc, w.id).chips.slice(0, 2), ["Won", w.segment]);
});

test("a deal with no amount recorded says which size was used", () => {
  const { doc } = docs[0];
  const o = { ...doc.deals.open[0], expected_uses_lane_average_size: true };
  const copy = { ...doc, deals: { ...doc.deals, open: [o, ...doc.deals.open.slice(1)] } };
  assert.equal(dealView(copy, o.id).boxes[0].note, "none recorded: expected size of its segment and source used");
});

test("expected bookings by month: current fiscal year's months, then what falls after it", () => {
  for (const { label, doc } of docs) {
    const fc = new Map(doc.deal_forecast.deals.map((d) => [d.id, d]));
    for (const o of doc.deals.open) {
      const v = dealView(doc, o.id);
      const f = fc.get(o.id);
      const all = sum(f.expected_cents) + sum(f.reopen_expected_cents);
      const inYear = v.forecast.months.map((m) => m.cents);
      const n = doc.deal_forecast.months.filter((m) => m <= fyEnd(doc)).length;
      assert.equal(inYear.length, n, `${label} ${o.id}`);
      assert.equal(sum(inYear) + v.forecast.after.cents, all, `${label} ${o.id} adds up to all 18 months`);
      assert.ok(Math.abs(sum(inYear) - o.expected_cents_fiscal_year) <= n, `${label} ${o.id}: ${sum(inYear)} vs ${o.expected_cents_fiscal_year}`);
    }
  }
});

test("the bars are scaled to the tallest, which alone is emphasized; each has a label and a title", () => {
  const { doc } = docs[0];
  const o = doc.deals.open[0];
  const { months } = dealView(doc, o.id).forecast;
  assert.equal(Math.max(...months.map((m) => m.pct)), 100);
  assert.equal(months.filter((m) => m.top).length, 1);
  assert.equal(months.find((m) => m.top).pct, 100);
  assert.deepEqual(months.map((m) => m.label), ["Aug", "Sep", "Oct", "Nov", "Dec", "Jan"]);
  assert.match(months[0].title, /^August 2025: \$[\d,]+$/);
  assert.match(months[0].text, /^(\$[\d.]+[KM]?|<\$1K|\$0)$/);
});

test("the after-the-year line appears only when dollars are expected then", () => {
  const { doc } = docs[0];
  const f = doc.deal_forecast;
  const lines = doc.deals.open.map((o) => dealView(doc, o.id).forecast.afterLine);
  assert.ok(lines.some((l) => l === null));
  const first = lines.find(Boolean);
  if (first) assert.match(first, /^\$[\d,]+ more is expected after the fiscal year\.$/);
  assert.ok(f.months.length === 18);
});

test("the close-date fact states only that the CRM close date has passed", () => {
  const { doc } = docs[0];
  const asOf = doc.funnel.window.as_of;
  const passed = doc.deals.open.filter((d) => d.close_date < asOf);
  const ahead = doc.deals.open.filter((d) => d.close_date >= asOf);
  assert.ok(passed.length && ahead.length);
  assert.equal(dealView(doc, passed[0].id).fact, `CRM close date ${fmtDate(passed[0].close_date, true)} has passed.`);
  assert.equal(dealView(doc, ahead[0].id).fact, null);
  assert.equal(dealView(doc, doc.deals.closed_won[0].id).fact, null);
});

test("the facts list: created, age, CRM close date, owner, sourced by, campaign; Unknown and None are muted", () => {
  const { doc } = docs[0];
  const o = doc.deals.open.find((d) => d.sourcing_rep === "Unknown") ?? doc.deals.open[0];
  const facts = dealView(doc, o.id).facts;
  assert.deepEqual(facts.map((f) => f.label), ["Created", "Age", "CRM close date", "Owner", "Sourced by", "Campaign"]);
  assert.equal(facts[0].text, fmtDate(o.created, true));
  assert.equal(facts[1].text, `${o.age_days} days`);
  const rep = facts.find((f) => f.label === "Sourced by");
  assert.equal(rep.text, "Unknown");
  assert.equal(rep.muted, true);
  assert.equal(facts.find((f) => f.label === "Owner").muted, false);
  const none = doc.deals.open.find((d) => d.campaign === "None");
  assert.deepEqual(dealView(doc, none.id).facts.find((f) => f.label === "Campaign"), { label: "Campaign", text: "None", muted: true });
});

test("a won deal: bookings, sales cycle, and the recorded amount only where it differs", () => {
  const { doc } = docs[0];
  const same = doc.deals.closed_won.find((d) => d.recorded_amount_cents === d.amount_cents);
  const differs = doc.deals.closed_won.find((d) => typeof d.recorded_amount_cents === "number" && d.recorded_amount_cents !== d.amount_cents);
  const a = dealView(doc, same.id);
  assert.deepEqual(a.boxes.map((b) => b.label), ["Bookings", "Sales cycle"]);
  assert.equal(a.boxes[0].text, fmtDollars(same.amount_cents));
  assert.equal(a.boxes[1].text, `${same.cycle_days} days`);
  assert.equal(a.forecast, null);
  assert.equal(a.facts.map((f) => f.label).join(), "Created,Closed,Cycle,Owner,Sourced by,Campaign");
  const b = dealView(doc, differs.id);
  assert.deepEqual(b.boxes.map((x) => x.label), ["Bookings", "Sales cycle", "Recorded amount"]);
  assert.equal(b.boxes[2].text, fmtDollars(differs.recorded_amount_cents));
  const unrecorded = doc.deals.closed_won.find((d) => d.recorded_amount_cents === null);
  assert.equal(dealView(doc, unrecorded.id).boxes.length, 2);
});

test("a lost deal shows the facts it has and no forecast", () => {
  const { doc } = docs[0];
  const known = new Set([...doc.deals.open, ...doc.deals.closed_won].map((d) => d.id));
  const h = doc.history.deal_index.find((d) => !known.has(d.id));
  const v = dealView(doc, h.id);
  assert.equal(v.kind, "other");
  assert.equal(v.chips[0], "Lost");
  assert.deepEqual(v.boxes.map((b) => b.label), ["Amount"]);
  assert.equal(v.forecast, null);
  assert.equal(v.fact, null);
  assert.ok(v.facts.every((f) => f.text));
  assert.ok(v.method.length === 0);
});

test("the method: the forecast's basis, this deal's basis, and the split of its dollars", () => {
  const { doc } = docs[0];
  const o = doc.deals.open.find((d) => d.expected_cents_after_reopen_fiscal_year > 0);
  const m = dealView(doc, o.id).method;
  assert.equal(m[0], `${doc.deal_forecast.basis.charAt(0).toUpperCase()}${doc.deal_forecast.basis.slice(1)}.`);
  assert.ok(m[1].includes(doc.deal_forecast.bases.cell.slice(1)));
  assert.equal(m[2], `Of the ${fmtDollars(o.expected_cents_fiscal_year)} expected this fiscal year, ${fmtDollars(o.expected_cents_current_spell_fiscal_year)} is from winning in its current attempt and ${fmtDollars(o.expected_cents_after_reopen_fiscal_year)} from being lost, reopened and won.`);
  assert.equal(dealView(doc, doc.deals.closed_won[0].id).method.length, 0);
});

import { laneTarget, segmentTarget } from "./rate-grid-model.js";

test("the segment and source chips carry where they lead; the others are plain", () => {
  for (const { label, doc } of docs) {
    const o = doc.deals.open[0];
    const v = dealView(doc, o.id);
    assert.equal(v.chipLinks.length, v.chips.length, label);
    const at = (text) => v.chipLinks[v.chips.indexOf(text)];
    assert.deepEqual(at("Open"), null);
    assert.deepEqual(at(o.stage), null);
    assert.deepEqual(at(o.region), null);
    assert.deepEqual(at(o.segment), segmentTarget(doc.funnel, o.segment) && { kind: "segment", target: segmentTarget(doc.funnel, o.segment) });
    const lane = laneTarget(doc.funnel, o.segment, v.chips[3]);
    assert.deepEqual(v.winLane, lane);
  }
  const { doc } = docs[0];
  const o = doc.deals.open[0];
  const v = dealView(doc, o.id);
  assert.equal(v.chipLinks[2]?.kind, "segment");
  assert.equal(v.chipLinks[3]?.kind, "lane");
  assert.ok(v.winLane, "the win chance box has a lane to open");
  assert.equal(dealView(doc, doc.deals.closed_won[0].id).winLane ?? null, null);
});
