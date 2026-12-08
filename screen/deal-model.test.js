// The deal drawer's model: one deal looked up across the document's collections, and what the drawer says about it.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dealLookup, dealView } from "./deal-model.js";
import { fmtDollars, fmtDate, fmtThousands } from "./model.js";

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
  assert.equal(v.missing, "Deal not found");
});

test("an open deal: three figures from its own record and its forecast", () => {
  const { doc } = docs[0];
  const o = doc.deals.open[0];
  const v = dealView(doc, o.id);
  assert.equal(v.id, o.id);
  assert.equal(v.kind, "open");
  assert.deepEqual(v.boxes.map((b) => b.label), ["Amount", "FY win chance", "Expected bookings"]);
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
  assert.deepEqual(facts.map((f) => f.label), ["Created · sales accepted", "Age", "CRM close date", "Owner", "Sourced by", "Campaign"]);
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
  assert.equal(a.facts.map((f) => f.label).join(), "Created · sales accepted,Closed,Cycle,Owner,Sourced by,Campaign");
  const b = dealView(doc, differs.id);
  assert.deepEqual(b.boxes.map((x) => x.label), ["Bookings", "Sales cycle"]);
  assert.equal(b.reconcile.recordedText, fmtDollars(differs.recorded_amount_cents));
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
  assert.deepEqual(v.method, ["History is the recorded changes, not a business timeline: each row is dated by when it was recorded."]); // the registry's own basis, the only line
});

test("the method: the forecast's basis, this deal's basis, and the split of its dollars", () => {
  const { doc } = docs[0];
  const o = doc.deals.open.find((d) => d.expected_cents_after_reopen_fiscal_year > 0);
  const m = dealView(doc, o.id).method;
  assert.equal(m[0], `${doc.deal_forecast.basis.charAt(0).toUpperCase()}${doc.deal_forecast.basis.slice(1)}.`);
  assert.ok(m[1].includes(doc.deal_forecast.bases.cell.slice(1)));
  assert.equal(m[2], `Of the ${fmtDollars(o.expected_cents_fiscal_year)} expected this fiscal year, ${fmtDollars(o.expected_cents_current_spell_fiscal_year)} is from winning in its current attempt and ${fmtDollars(o.expected_cents_after_reopen_fiscal_year)} from being lost, reopened and won.`);
  assert.equal(dealView(doc, doc.deals.closed_won[0].id).method.length, 1); // the registry's basis only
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

// ---- the lane context, span, reconciliation and record flags
const dl1 = JSON.parse(readFileSync(at("demand_limited_1.json")));
const WON = "006SY0000003441";
const OPEN = "006SY0000003671";
const wonOf = (doc, id) => doc.deals.closed_won.find((d) => d.id === id);
const median = (xs) => {
  const s = [...xs].sort((a, b) => a - b);
  const m = s.length >> 1;
  return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
};
const clone = (o) => JSON.parse(JSON.stringify(o));
/** The deal's view from a fresh copy of the document with `change` applied (the lookup is cached per document). */
const altered = (id, change) => {
  const doc = clone(dl1);
  change(doc, doc.deals.open.find((d) => d.id === id) ?? wonOf(doc, id));
  return dealView(doc, id);
};

test("a won deal's span runs from created to won, labeled with both dates and the days between", () => {
  const w = wonOf(dl1, WON);
  const s = dealView(dl1, WON).span;
  assert.equal(s.kind, "won");
  assert.deepEqual(s.points.map((p) => [p.key, p.x, p.label, p.date]), [["created", 0, "Created", fmtDate(w.created, true)], ["won", 1, "Won", fmtDate(w.closed, true)]]);
  assert.equal(s.middle, "106 days");
  assert.equal(s.behind, null);
});

test("an open deal's span runs from created to the as-of date, with the CRM close tick where it falls inside", () => {
  const o = dl1.deals.open.find((d) => d.id === OPEN);
  const asOf = dl1.funnel.window.as_of;
  const ms = (x) => Date.parse(x);
  const at01 = (d) => (ms(d) - ms(o.created)) / (ms(asOf) - ms(o.created));
  // close date after the as-of date: outside the drawn range, no tick
  let s = dealView(dl1, OPEN).span;
  assert.equal(s.kind, "open");
  assert.deepEqual(s.points.map((p) => [p.key, p.x, p.text]), [["created", 0, `Created ${fmtDate(o.created, true)}`], ["asof", 1, `As of ${fmtDate(asOf, true)}`]]);
  assert.equal(s.behind, null);
  // close date inside the range, before as-of: tick and the behind stretch
  s = altered(OPEN, (doc, d) => (d.close_date = "2025-07-01")).span;
  assert.deepEqual(s.points.map((p) => p.key), ["created", "crm", "asof"]);
  const crm = s.points[1];
  assert.equal(crm.text, "CRM close Jul 1, 2025");
  assert.ok(Math.abs(crm.x - at01("2025-07-01")) < 1e-9);
  assert.deepEqual(s.behind, { from: crm.x, to: 1 });
  // close date equal to as-of: a tick at the end, nothing behind
  s = altered(OPEN, (doc, d) => (d.close_date = asOf)).span;
  assert.equal(s.points.find((p) => p.key === "crm").x, 1);
  assert.equal(s.behind, null);
  // before it was created: not drawn
  s = altered(OPEN, (doc, d) => (d.close_date = "2025-01-01")).span;
  assert.deepEqual(s.points.map((p) => p.key), ["created", "asof"]);
});

test("a won deal's lane context: peers are the other deals won in its lane, two strips with numeric positions", () => {
  const w = wonOf(dl1, WON);
  const lane = dl1.deals.closed_won.filter((d) => d.source_lane === w.source_lane);
  const peers = lane.filter((d) => d.id !== w.id);
  const lc = dealView(dl1, WON).laneContext;
  assert.equal(lc.caption, `${lane.length} Mid-Market Inbound deals won this year`);
  assert.deepEqual(lc.strips.map((s) => s.label), ["Sales cycle", "Bookings"]);
  assert.deepEqual(lc.strips.map((s) => s.key), ["cycle", "bookings"]);
  const [cycle, book] = lc.strips;
  assert.equal(cycle.dots.length, peers.length);
  assert.equal(cycle.median.text, "lane median 74 d");
  assert.equal(cycle.min.text, "44 d");
  assert.equal(cycle.max.text, "178 d");
  const lo = 44, hi = 178;
  assert.ok(Math.abs(cycle.self.x - (106 - lo) / (hi - lo)) < 1e-9);
  assert.ok(Math.abs(cycle.median.x - (74 - lo) / (hi - lo)) < 1e-9);
  assert.equal(cycle.self.title, `${w.id}: 106 days`);
  for (const d of cycle.dots) {
    const p = peers.find((x) => x.id === d.id);
    assert.ok(Math.abs(d.x - (p.cycle_days - lo) / (hi - lo)) < 1e-9, d.id);
    assert.equal(d.title, `${p.id}: ${p.cycle_days} days`);
  }
  assert.equal(book.median.value, median(lane.map((d) => d.amount_cents)));
  assert.equal(book.min.text, "$9K");
  assert.equal(book.max.text, "$168K");
  assert.equal(book.dots[0].title.split(": ")[1], fmtDollars(peers.find((x) => x.id === book.dots[0].id).amount_cents));
  assert.ok(cycle.dots.concat(cycle.self, book.dots, book.self).every((d) => d.x >= 0 && d.x <= 1));
});

test("peers with exactly equal values stack: same x, successive rows, and the strip counts its rows", () => {
  const lc = dealView(dl1, WON).laneContext;
  const cycle = lc.strips[0]; // two peers at 70 days, two at 74
  const at70 = cycle.dots.filter((d) => d.value === 70);
  assert.equal(at70.length, 2);
  assert.equal(at70[0].x, at70[1].x);
  assert.deepEqual(at70.map((d) => d.row).sort(), [0, 1]);
  assert.equal(cycle.rows, 2);
  assert.equal(lc.strips[1].rows, 1);
  const seen = new Set(cycle.dots.map((d) => `${d.x}/${d.row}`));
  assert.equal(seen.size, cycle.dots.length, "no two dots share a place");
});

test("an open deal's lane context places its age and amount among the lane's won cycles and bookings", () => {
  const o = dl1.deals.open.find((d) => d.id === OPEN);
  const wins = dl1.deals.closed_won.filter((d) => d.source_lane === o.source_lane);
  const lc = dealView(dl1, OPEN).laneContext;
  assert.equal(lc.caption, `${wins.length} Mid-Market Paid deals won this year`);
  assert.deepEqual(lc.strips.map((s) => s.label), ["Age vs won cycles", "Amount"]);
  assert.deepEqual(lc.strips.map((s) => s.key), ["age", "amount"]);
  const [age, amount] = lc.strips;
  assert.equal(age.dots.length, wins.length, "an open deal is not itself a peer");
  const cyc = wins.map((d) => d.cycle_days);
  const lo = Math.min(...cyc, o.age_days), hi = Math.max(...cyc, o.age_days);
  assert.ok(Math.abs(age.self.x - (o.age_days - lo) / (hi - lo)) < 1e-9);
  assert.equal(age.median.value, median(cyc));
  const am = wins.map((d) => d.amount_cents);
  const alo = Math.min(...am, o.amount_cents), ahi = Math.max(...am, o.amount_cents);
  assert.ok(Math.abs(amount.self.x - (o.amount_cents - alo) / (ahi - alo)) < 1e-9);
  assert.equal(amount.max.text, fmtThousands(ahi));
  assert.equal(amount.self.title, `${o.id}: ${fmtDollars(o.amount_cents)}`);
  assert.ok(age.dots.every((d) => d.id !== o.id));
});

test("an open deal with no recorded amount has no Amount strip", () => {
  const doc = clone(dl1);
  doc.deals.open.find((d) => d.id === OPEN).expected_uses_lane_average_size = true;
  assert.deepEqual(dealView(doc, OPEN).laneContext.strips.map((s) => s.label), ["Age vs won cycles"]);
});

test("the lane context is omitted with fewer than three peers", () => {
  const doc = clone(dl1);
  const w = wonOf(doc, WON);
  const keep = doc.deals.closed_won.filter((d) => d.source_lane !== w.source_lane || d.id === w.id);
  const peers = doc.deals.closed_won.filter((d) => d.source_lane === w.source_lane && d.id !== w.id);
  doc.deals.closed_won = [...keep, ...peers.slice(0, 2)];
  const v = dealView(doc, WON);
  assert.equal(v.laneContext, null);
  assert.deepEqual(v.boxes.map((b) => b.note), ["", ""].slice(0, v.boxes.length));
  doc.deals.closed_won.push(peers[2]);
  assert.ok(dealView(doc, WON).laneContext);
  assert.equal(dealView(dl1, "nosuchdeal").laneContext, undefined);
  assert.equal(dealView(dl1, doc.history.deal_index.find((d) => !dl1.deals.open.concat(dl1.deals.closed_won).some((x) => x.id === d.id)).id).laneContext, null);
});

test("a won deal's headline figures carry the lane medians", () => {
  const v = dealView(dl1, WON);
  assert.deepEqual(v.boxes.map((b) => [b.label, b.text, b.note]), [["Bookings", "$35,700", "lane median $39,500"], ["Sales cycle", "106 days", "lane median 74 days"]]);
});

test("booked against recorded: only a won deal whose two amounts differ", () => {
  const r = dealView(dl1, WON).reconcile;
  assert.equal(r.bookedText, "$35,700");
  assert.equal(r.recordedText, "$37,200");
  assert.equal(r.diffText, "$1,500");
  assert.equal(r.direction, "below");
  assert.ok(Math.abs(r.solidPct - (3570000 / 3720000) * 100) < 1e-9);
  assert.ok(Math.abs(r.solidPct + r.diffPct - 100) < 1e-9);
  const above = altered(WON, (doc, w) => (w.recorded_amount_cents = 3000000)).reconcile;
  assert.equal(above.direction, "above");
  assert.equal(above.diffText, "$5,700");
  assert.ok(Math.abs(above.solidPct - (3000000 / 3570000) * 100) < 1e-9);
  assert.equal(altered(WON, (doc, w) => (w.recorded_amount_cents = w.amount_cents)).reconcile, null);
  assert.equal(altered(WON, (doc, w) => (w.recorded_amount_cents = null)).reconcile, null);
  assert.equal(dealView(dl1, OPEN).reconcile, null);
});

test("record flags: each only when true", () => {
  assert.deepEqual(dealView(dl1, WON).flags, ["No sourcing rep", "Booked differs from recorded"]);
  assert.deepEqual(dealView(dl1, OPEN).flags, ["No sourcing rep"]);
  const rep = (doc, o) => (o.sourcing_rep = "005SY0000000024");
  assert.deepEqual(altered(OPEN, rep).flags, []);
  assert.deepEqual(altered(OPEN, (doc, o) => { rep(doc, o); o.close_date = "2025-07-01"; o.expected_uses_lane_average_size = true; }).flags, ["Past close date", "No amount recorded"]);
  assert.equal(altered(OPEN, (doc, o) => (o.sourcing_rep = "")).flags[0], "No sourcing rep");
  assert.deepEqual(altered(WON, (doc, w) => { rep(doc, w); w.recorded_amount_cents = w.amount_cents; }).flags, []);
});
