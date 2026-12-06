// The Month, Open-pipeline-week and Forecast drawers' view models: every figure reconciles to the document, to the cent.
import { test } from "node:test";
import assert from "node:assert/strict";
import { fmtMillions, fmtSignedMillions, fmtDollars } from "./model.js";
import { decodeRoute, encodeRoute } from "./route.js";
import { DEFAULT_DIMS } from "./orders.js";
import { docs } from "./drawer-sweep.js";
import { monthView } from "./overview-drawers-model.js";

const sum = (xs) => xs.reduce((a, b) => a + b, 0);
const value = (r) => (r.closed ? r.actual_closed_cents : r.forecast_cents);
const segmentsOf = (doc) => Object.keys(doc.monthly).filter((k) => k !== "Total");
const clone = (doc) => structuredClone(doc);

// ---- the month drawer ----------------------------------------------------------------------------------

test("the month chart is booked-or-forecast minus plan for every month, to the cent, with the selected month marked", () => {
  for (const { label, doc } of docs) {
    for (const sel of doc.monthly.Total.map((r) => r.month)) {
      const v = monthView(doc, sel);
      assert.equal(v.chart.length, 12, label);
      v.chart.forEach((c, i) => {
        const r = doc.monthly.Total[i];
        assert.equal(c.month, r.month);
        assert.equal(c.cents, value(r) - r.target_cents, `${label} ${r.month}`);
        assert.equal(c.closed, r.closed);
        assert.equal(c.selected, r.month === sel);
        assert.equal(c.id, `month:${r.month}`);
        assert.equal(c.tone, c.cents < 0 ? "behind" : c.cents > 0 ? "ahead" : "on");
        assert.ok(c.pct >= 0 && c.pct <= 100);
      });
      assert.equal(Math.max(...v.chart.map((c) => c.pct)), 100, "the largest column fills the height");
    }
  }
});

test("a forecast month's three figures: its forecast with plan, the signed gap, and what comes from deals open today", () => {
  for (const { label, doc } of docs) {
    const r = doc.monthly.Total.find((x) => !x.closed);
    const v = monthView(doc, r.month);
    const f = doc.deal_forecast;
    const open = f.open_book.current_cents[0] + f.open_book.reopen_cents[0];
    assert.equal(r.month, f.months[0]);
    assert.deepEqual(v.figures.map((x) => x.label), ["Forecast for the month", "Against plan", "From deals open today"], label);
    assert.equal(v.figures[0].text, fmtMillions(r.forecast_cents));
    assert.equal(v.figures[0].note, `Plan ${fmtMillions(r.target_cents)}`);
    assert.equal(v.figures[1].text, fmtSignedMillions(r.forecast_cents - r.target_cents));
    assert.equal(v.figures[1].tone, r.forecast_cents < r.target_cents ? "behind" : "ahead");
    assert.equal(v.figures[2].text, fmtMillions(open));
    assert.equal(v.figures[2].note, `${Math.round((open / r.forecast_cents) * 100)}% of the month`);
  }
});

test("a closed month's third figure is the count of deals won in it, and its deal table lists exactly those deals", () => {
  for (const { label, doc } of docs) {
    for (const r of doc.monthly.Total.filter((x) => x.closed)) {
      const v = monthView(doc, r.month);
      const won = doc.deals.closed_won.filter((d) => d.closed.startsWith(r.month));
      assert.deepEqual(v.figures.map((x) => x.label), ["Booked in the month", "Against plan", "Deals won"], label);
      assert.equal(v.figures[0].text, fmtMillions(r.actual_closed_cents));
      assert.equal(v.figures[2].text, String(won.length));
      assert.equal(v.deals.kind, "won");
      assert.deepEqual(v.deals.rows.map((x) => x.id).sort(), won.map((d) => d.id).sort(), `${label} ${r.month}`);
      assert.equal(sum(v.deals.rows.map((x) => x.cents)), sum(won.map((d) => d.amount_cents)));
      assert.deepEqual(v.deals.columns.map((c) => c.label), ["Opportunity", "Segment", "Source", "Close date", "Bookings"]);
    }
  }
});

test("a forecast month lists the five open deals with the most expected dollars in it", () => {
  for (const { label, doc } of docs) {
    const f = doc.deal_forecast;
    f.months.slice(0, 6).forEach((month, i) => {
      const v = monthView(doc, month);
      if (v.deals.kind !== "open") return;
      const want = [...f.deals].sort((a, b) => b.expected_cents[i] - a.expected_cents[i]).slice(0, 5);
      assert.deepEqual(v.deals.rows.map((x) => x.cents), want.map((d) => d.expected_cents[i]), `${label} ${month}`);
      const open = new Map(doc.deals.open.map((d) => [d.id, d]));
      v.deals.rows.forEach((row, k) => {
        const d = open.get(row.id);
        assert.equal(row.id, want[k].id);
        assert.equal(row.amount, d.amount_cents === undefined ? "–" : fmtDollars(d.amount_cents));
        assert.equal(row.stage, d.stage);
        assert.equal(row.expected, fmtDollars(want[k].expected_cents[i]));
        assert.equal(row.win, want[k].win_probability[i]);
      });
      assert.deepEqual(v.deals.columns.map((c) => c.label), ["Opportunity", "Segment", "Source", "Stage", "Amount", "Win chance in " + v.name.slice(0, 3), "Expected in " + v.name.slice(0, 3)]);
    });
  }
});

test("each segment's row is its own value and plan for the month, to the cent, and the bar and tick share one scale", () => {
  let ahead = 0;
  for (const { label, doc } of docs) {
    for (const r of doc.monthly.Total) {
      const v = monthView(doc, r.month);
      assert.deepEqual(v.segments.map((s) => s.name), segmentsOf(doc));
      for (const s of v.segments) {
        const m = doc.monthly[s.name].find((x) => x.month === r.month);
        assert.equal(s.cents, value(m), `${label} ${s.name} ${r.month}`);
        assert.equal(s.planCents, m.target_cents);
        assert.equal(s.diffCents, value(m) - m.target_cents);
        assert.equal(s.text, fmtMillions(value(m)));
        assert.equal(s.diffText, `${fmtSignedMillions(value(m) - m.target_cents)} vs plan`);
        if (s.diffCents > 0) ahead++;
        assert.ok(s.pct <= 100 && s.planPct <= 100);
      }
      assert.ok(v.segments.some((s) => s.pct === 100 || s.planPct === 100));
    }
  }
  assert.ok(ahead > 0, "the data has a segment ahead of plan");
});

test("a segment row links to the Funnel's bookings cell for that segment and month, and the address round trips", () => {
  for (const { label, doc } of docs) {
    const v = monthView(doc, "2025-08");
    for (const s of v.segments) {
      assert.deepEqual(s.link, { row: s.name, stage: "bookings", period: "202508" }, label);
      const state = { lanes: [], cell: { row: s.link.row, stage: s.link.stage }, period: s.link.period, all: false, view: "funnel", hierarchy: "segment", dims: [...DEFAULT_DIMS], order: [], filters: {} };
      const back = decodeRoute(`#${encodeRoute(state, doc.funnel)}`, doc.funnel);
      assert.deepEqual(back.cell, { row: s.name, stage: "bookings" }, label);
      assert.equal(back.period, "202508");
      assert.equal(back.view, "funnel");
    }
  }
});

test("a month with zero difference reads on plan, and a month with no plan has no bar and says so", () => {
  const doc = clone(docs[0].doc);
  const r = doc.monthly.Total.find((x) => !x.closed);
  r.target_cents = r.forecast_cents;
  let v = monthView(doc, r.month);
  assert.equal(v.figures[1].text, "$0.00M");
  assert.equal(v.figures[1].tone, "on");
  assert.equal(v.figures[1].note, "On plan");
  assert.equal(v.chart.find((c) => c.selected).tone, "on");
  assert.equal(v.chart.find((c) => c.selected).pct, 0);
  const nop = clone(docs[0].doc);
  const n = nop.monthly.Total.find((x) => !x.closed);
  n.target_cents = null;
  v = monthView(nop, n.month);
  assert.equal(v.figures[0].note, "No plan");
  assert.equal(v.figures[1].text, "No plan");
  const col = v.chart.find((c) => c.selected);
  assert.deepEqual([col.cents, col.pct, col.text], [null, 0, "–"]);
  assert.ok(!JSON.stringify(v).includes("NaN"));
});

test("a month the forecast does not cover has no open-deal split, and an unknown month has no view", () => {
  const doc = clone(docs[0].doc);
  doc.deal_forecast.months = doc.deal_forecast.months.slice(1);
  const aug = monthView(doc, "2025-08");
  assert.deepEqual(aug.figures.map((x) => x.label), ["Forecast for the month", "Against plan"]);
  assert.equal(aug.deals, null);
  assert.equal(monthView(docs[0].doc, "2031-01"), null);
});
