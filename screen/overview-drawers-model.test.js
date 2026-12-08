// The Month, Open-pipeline-week and Forecast drawers' view models: every figure reconciles to the document, to the cent.
import { test } from "node:test";
import assert from "node:assert/strict";
import { fmtMillions, fmtSignedMillions, fmtDollars, fmtThousands } from "./model.js";
import { decodeRoute, encodeRoute } from "./route.js";
import { DEFAULT_DIMS } from "./orders.js";
import { docs } from "./drawer-sweep.js";
import { monthView, openWeekView, forecastView, partView, gapView } from "./overview-drawers-model.js";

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
    assert.deepEqual(v.figures.map((x) => x.label), ["Forecast for the month", "Against plan", "From open deals"], label);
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

// ---- the open-pipeline week drawer ---------------------------------------------------------------------

const weeksOf = (doc) => doc.history.open_balance.weeks;

test("the three figures are the week's open deals, face value and average deal, each against the week before, to the cent", () => {
  for (const { label, doc } of docs) {
    const wk = weeksOf(doc);
    wk.forEach((w, i) => {
      const v = openWeekView(doc, w.date);
      const prev = wk[i - 1];
      assert.deepEqual(v.figures.map((f) => f.label), ["Open deals", "Face value", "Average open deal"], label);
      assert.equal(v.figures[0].text, String(w.count));
      assert.equal(v.figures[1].text, fmtMillions(w.face_cents));
      assert.equal(v.figures[1].cents, w.face_cents);
      assert.equal(v.figures[2].text, fmtThousands(Math.round(w.face_cents / (w.count - w.without_amount))));
      if (prev) {
        const d = w.count - prev.count;
        assert.equal(v.figures[0].note, d === 0 ? "No change on the week before" : `${d > 0 ? "+" : "−"}${Math.abs(d)} on the week before`);
        assert.equal(v.figures[1].note, `${fmtSignedMillions(w.face_cents - prev.face_cents)} on the week before`);
      } else assert.equal(v.figures[0].note, "First week shown");
      assert.equal(v.figures[2].note, `${fmtThousands(Math.round(wk[0].face_cents / (wk[0].count - wk[0].without_amount)))} at ${["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][Number(wk[0].date.slice(5, 7)) - 1]} ${Number(wk[0].date.slice(8))}`);
    });
  }
});

test("both small charts run over every week end, the selected week marked, each week a target for its own drawer", () => {
  for (const { label, doc } of docs) {
    const wk = weeksOf(doc);
    const date = wk[Math.floor(wk.length / 2)].date;
    const v = openWeekView(doc, date);
    assert.deepEqual(v.charts.map((c) => c.label), ["Face value", "Open deals"], label);
    for (const [c, key] of [[v.charts[0], "face_cents"], [v.charts[1], "count"]]) {
      assert.equal(c.points.length, wk.length);
      c.points.forEach((p, i) => {
        assert.equal(p.id, `open:${wk[i].date}`);
        assert.equal(p.value, wk[i][key]);
        assert.equal(p.selected, wk[i].date === date);
        assert.ok(p.x >= 0 && p.x <= 100 && p.y >= 0 && p.y <= 100, `${label} ${p.id}`);
      });
      assert.equal(c.points.filter((p) => p.selected).length, 1);
      const hi = Math.max(...wk.map((w) => w[key]));
      assert.equal(c.points.find((p) => p.value === hi).y, Math.min(...c.points.map((p) => p.y)), "higher is higher");
    }
  }
  const flat = structuredClone(docs[0].doc);
  for (const w of weeksOf(flat)) w.count = 7;
  assert.ok(openWeekView(flat, weeksOf(flat)[2].date).charts[1].points.every((p) => p.y === 50));
});

test("what moved that week is the matching history week's created, won and lost, each opening that week's drawer", () => {
  for (const { label, doc } of docs) {
    for (const w of weeksOf(doc)) {
      const v = openWeekView(doc, w.date);
      const h = doc.history.weeks.find((x) => x.end === w.date);
      assert.deepEqual(v.moved.map((m) => m.name), ["Created", "Won", "Lost"]);
      assert.deepEqual(v.moved.map((m) => m.cents), [h.admissions_cents, h.won_cents, h.lost_cents], `${label} ${w.date}`);
      assert.deepEqual(v.moved.map((m) => m.count), [h.admissions, h.won, h.lost]);
      assert.deepEqual(v.moved.map((m) => m.text), [`+${fmtMillions(h.admissions_cents)}`, `−${fmtMillions(h.won_cents)}`, `−${fmtMillions(h.lost_cents)}`]);
      assert.ok(v.moved.every((m) => m.id === `week:${w.date}`));
      assert.equal(Math.max(...v.moved.map((m) => m.pct)), 100);
    }
  }
});

test("the deals created that week are the history's own admissions, largest first, and add up to the week's created dollars", () => {
  for (const { label, doc } of docs) {
    for (const w of weeksOf(doc)) {
      const h = doc.history.weeks.find((x) => x.end === w.date);
      const v = openWeekView(doc, w.date);
      assert.deepEqual(v.created.rows.map((r) => r.id).sort(), h.deals.admissions.map((d) => d.id).sort(), `${label} ${w.date}`);
      assert.equal(sum(v.created.rows.map((r) => r.cents ?? 0)), h.admissions_cents);
      assert.deepEqual(v.created.rows.map((r) => r.cents ?? -1), [...v.created.rows.map((r) => r.cents ?? -1)].sort((a, b) => b - a));
      assert.deepEqual(v.created.columns.map((c) => c.label), ["Opportunity", "Event", "Amount"]);
    }
  }
});

test("a week with no history entry or no deal list leaves those parts out, and an unknown week has no view", () => {
  const doc = structuredClone(docs[0].doc);
  const date = weeksOf(doc)[3].date;
  doc.history.weeks.find((x) => x.end === date).deals = undefined;
  assert.equal(openWeekView(doc, date).created, null);
  doc.history.weeks = doc.history.weeks.filter((x) => x.end !== date);
  assert.equal(openWeekView(doc, date).moved, null);
  assert.equal(openWeekView(docs[0].doc, "2031-01-01"), null);
});

// ---- the forecast drawer -------------------------------------------------------------------------------

const PARTS = ["closed_to_date_cents", "from_open_deals_cents", "from_future_pipeline_not_yet_created_cents", "from_lost_deals_reopening_cents"];
const asOfDays = (doc, iso) => Math.round((Date.parse(doc.funnel.window.as_of) - Date.parse(iso)) / 864e5);

test("the four parts of the forecast add up to the full-year forecast to the cent, for the company and for every segment", () => {
  for (const { label, doc } of docs) {
    for (const name of Object.keys(doc.grid)) {
      const c = doc.forecast_composition[name];
      assert.equal(sum(PARTS.map((k) => c[k])), doc.grid[name].forecast_cents, `${label} ${name}`);
    }
    const v = forecastView(doc);
    assert.deepEqual(v.composition.parts.map((p) => p.cents), PARTS.map((k) => doc.forecast_composition.Total[k]));
    assert.equal(v.composition.total, doc.grid.Total.forecast_cents);
    assert.equal(sum(v.composition.parts.map((p) => p.cents)), v.composition.total);
    assert.ok(Math.abs(sum(v.composition.parts.map((p) => p.pct)) - 100) < 1e-9);
    assert.deepEqual(v.composition.parts.map((p) => p.id), ["wf:booked", "wf:open", "wf:new", "wf:reopen"]);
    assert.deepEqual(v.composition.parts.map((p) => p.hatched), [false, false, true, true]);
  }
});

test("the three figures: share booked, share on deals not yet created, and what the ten largest open deals carry", () => {
  for (const { label, doc } of docs) {
    const c = doc.forecast_composition.Total;
    const full = doc.grid.Total.forecast_cents;
    const v = forecastView(doc);
    const top = [...doc.deals.open].sort((a, b) => b.expected_cents_fiscal_year - a.expected_cents_fiscal_year).slice(0, 10);
    const carried = sum(top.map((d) => d.expected_cents_fiscal_year));
    assert.deepEqual(v.figures.map((f) => f.label), ["Booked", "From future pipeline", "Top 10 open deals"], label);
    assert.deepEqual(v.figures.map((f) => f.text), [`${Math.round((c.closed_to_date_cents / full) * 100)}%`, `${Math.round((c.from_future_pipeline_not_yet_created_cents / full) * 100)}%`, fmtMillions(carried)]);
    assert.deepEqual(v.figures.map((f) => f.note), [fmtMillions(c.closed_to_date_cents), fmtMillions(c.from_future_pipeline_not_yet_created_cents), `${Math.round((carried / c.from_open_deals_cents) * 100)}% of the open-deal part`]);
    assert.equal(v.figures[2].cents, carried);
  }
});

test("a company where a part is zero draws that part as nothing, without a stray value", () => {
  const doc = clone(docs[0].doc);
  const c = doc.forecast_composition.Total;
  doc.grid.Total.forecast_cents -= c.from_lost_deals_reopening_cents;
  c.from_lost_deals_reopening_cents = 0;
  const v = forecastView(doc);
  assert.equal(v.composition.parts[3].cents, 0);
  assert.equal(v.composition.parts[3].pct, 0);
  assert.equal(v.composition.parts[3].text, "$0.00M");
  assert.ok(!JSON.stringify(v).includes("NaN"));
});

test("each segment's bar is its four parts on one scale with a tick at its plan, and the gap is the forecast less the plan", () => {
  let ahead = 0;
  for (const { label, doc } of docs) {
    const v = forecastView(doc);
    const names = Object.keys(doc.grid).filter((n) => n !== "Total");
    assert.deepEqual(v.segments.map((s) => s.name), names);
    const scale = Math.max(...names.flatMap((n) => [doc.grid[n].forecast_cents, doc.grid[n].target_cents]));
    for (const s of v.segments) {
      const g = doc.grid[s.name];
      assert.equal(s.cents, g.forecast_cents);
      assert.equal(sum(s.parts.map((p) => p.cents)), g.forecast_cents, `${label} ${s.name}`);
      assert.ok(Math.abs(sum(s.parts.map((p) => p.pct)) - (g.forecast_cents / scale) * 100) < 1e-9);
      assert.ok(Math.abs(s.planPct - (g.target_cents / scale) * 100) < 1e-9);
      assert.equal(s.gapCents, g.forecast_cents - g.target_cents);
      assert.equal(s.gapText, `${fmtSignedMillions(g.forecast_cents - g.target_cents)} vs plan`);
      assert.equal(s.tone, g.forecast_cents < g.target_cents ? "behind" : g.forecast_cents > g.target_cents ? "ahead" : "on");
      if (s.gapCents > 0) ahead++;
    }
  }
  assert.ok(ahead > 0, "the data has a segment ahead of plan");
});

test("the scatter has one dot per open deal: days past close date across, expected dollars up, and counts the late ones", () => {
  for (const { label, doc } of docs) {
    const v = forecastView(doc);
    const open = doc.deals.open;
    assert.equal(v.scatter.dots.length, open.length, label);
    const byId = new Map(v.scatter.dots.map((d) => [d.id, d]));
    for (const o of open) {
      const d = byId.get(o.id);
      assert.equal(d.days, asOfDays(doc, o.close_date), `${label} ${o.id}`);
      assert.equal(d.cents, o.expected_cents_fiscal_year);
      assert.equal(d.stage, o.stage);
      assert.match(d.aria, new RegExp(`^${o.id}: ${o.stage}, close date [A-Z][a-z]{2} \\d{1,2}, \\d{4}, \\$[\\d,]+ expected$`));
      assert.ok(d.x >= 0 && d.x <= v.scatter.width && d.y >= 0 && d.y <= v.scatter.height);
    }
    const late = open.filter((o) => asOfDays(doc, o.close_date) > 0);
    assert.equal(v.scatter.late.count, late.length);
    assert.equal(v.scatter.late.cents, sum(late.map((o) => o.expected_cents_fiscal_year)));
    assert.equal(v.scatter.late.text, `${late.length} past close date, ${fmtMillions(sum(late.map((o) => o.expected_cents_fiscal_year)))} expected`);
    const zero = v.scatter.zeroX;
    assert.ok(v.scatter.dots.filter((d) => d.days > 0).every((d) => d.x > zero) && v.scatter.dots.filter((d) => d.days < 0).every((d) => d.x < zero));
    assert.ok(v.scatter.stages.length >= 2);
  }
});

test("a deal with no close date has no dot, and with no dated deal there is no scatter", () => {
  const doc = clone(docs[0].doc);
  delete doc.deals.open[0].close_date;
  assert.equal(forecastView(doc).scatter.dots.length, doc.deals.open.length - 1);
  for (const o of doc.deals.open) delete o.close_date;
  assert.equal(forecastView(doc).scatter, null);
});

test("the forecast's four parts carry one name each: Booked, Open deals, Future pipeline, Lost deals reopening", () => {
  const { doc } = docs[0];
  assert.deepEqual(forecastView(doc).composition.parts.map((p) => p.label), ["Booked", "Open deals", "Future pipeline", "Lost deals reopening"]);
  assert.equal(forecastView(doc).heading, forecastView(doc).heading.replace(" against a plan of ", " vs plan "));
});

// ---- the future pipeline and lost deals reopening drawers -----------------------------------------------

const PART_KEY = { new: "from_future_pipeline_not_yet_created_cents", reopen: "from_lost_deals_reopening_cents" };
const segs = (doc) => Object.keys(doc.grid).filter((n) => n !== "Total");

test("a part's drawer: its amount against the forecast, its segments add up to it, each against its own forecast", () => {
  for (const { label, doc } of docs) {
    for (const id of ["new", "reopen"]) {
      const v = partView(doc, id);
      const total = doc.forecast_composition.Total[PART_KEY[id]];
      const forecast = doc.grid.Total.forecast_cents;
      assert.equal(v.figures[0].cents, total, `${label} ${id}`);
      assert.equal(v.figures[0].text, total < 1e7 ? fmtThousands(total) : fmtMillions(total), "under $100K reads in thousands, never $0.00M");
      for (const x of v.segments) assert.equal(x.text, x.cents < 1e7 ? fmtThousands(x.cents) : fmtMillions(x.cents));
      const share = total > 0 && Math.round((total / forecast) * 100) === 0 ? "<1%" : `${Math.round((total / forecast) * 100)}%`;
      assert.equal(v.figures[0].note, `${share} of the ${fmtMillions(forecast)} forecast`);
      assert.deepEqual(v.segments.map((s) => s.name), segs(doc));
      assert.equal(sum(v.segments.map((s) => s.cents)), total, "the segments add up to the part, to the cent");
      for (const s of v.segments) {
        assert.equal(s.cents, doc.forecast_composition[s.name][PART_KEY[id]]);
        const own = Math.round((s.cents / doc.grid[s.name].forecast_cents) * 100);
        assert.equal(s.shareText, `${s.cents > 0 && own === 0 ? "<1%" : `${own}%`} of its forecast`, s.name);
        assert.equal(s.text, (s.cents < 1e7 ? fmtThousands(s.cents) : fmtMillions(s.cents)));
      }
      assert.equal(Math.max(...v.segments.map((s) => s.pct)), total > 0 ? 100 : 0, "the largest segment fills its track");
    }
  }
});

test("months ahead are the forecast's open months, counted from the document's own monthly rows", () => {
  for (const { label, doc } of docs) {
    const open = doc.monthly.Total.filter((r) => !r.closed);
    const v = partView(doc, "new");
    assert.equal(v.figures[1].label, "Months ahead");
    assert.equal(v.figures[1].text, String(open.length), label);
    assert.match(v.figures[1].note, /^[A-Z][a-z]{2} to [A-Z][a-z]{2}$/);
    assert.deepEqual(v.figures.map((f) => f.label).filter((l) => /month$/i.test(l) && l !== "Months ahead"), [], "no largest-month tile: the document has no figure by month");
  }
});

test("a part's inputs are real places: the Funnel's cells and Plan assumptions", () => {
  const { doc } = docs[0];
  assert.deepEqual(partView(doc, "new").inputs, [
    { label: "Opportunities created", action: "funnelcell", row: "total", stage: "opportunities_created" },
    { label: "Win rate", action: "funnelcell", row: "total", stage: "win_rate" },
    { label: "Plan assumptions", action: "assump", value: "Total" },
  ]);
  assert.deepEqual(partView(doc, "reopen").inputs.map((i) => i.label), ["Win rate", "Plan assumptions"]);
  for (const { doc: d } of docs) for (const i of partView(d, "new").inputs.filter((x) => x.action === "funnelcell")) {
    assert.ok(d.funnel.rows.some((r) => r.id === i.row), i.row);
    assert.ok(d.funnel.stages.some((s) => s.id === i.stage), i.stage);
  }
  assert.equal(partView(doc, "nonsense"), null);
});

// ---- the gap to plan drawer ------------------------------------------------------------------------------

test("gap to plan: forecast, plan and the signed gap with its percent, to the cent", () => {
  for (const { label, doc } of docs) {
    const g = doc.grid.Total;
    const v = gapView(doc);
    assert.deepEqual(v.figures.map((f) => f.label), ["Forecast", "Plan", "Gap"], label);
    assert.deepEqual(v.figures.slice(0, 2).map((f) => f.cents), [g.forecast_cents, g.target_cents]);
    const gap = g.forecast_cents - g.target_cents;
    assert.equal(v.figures[2].cents, gap);
    assert.equal(v.figures[2].text, fmtSignedMillions(gap));
    assert.equal(v.figures[2].note, `${Math.round((Math.abs(gap) / g.target_cents) * 100)}% ${gap < 0 ? "below" : "above"} plan`);
    assert.equal(v.figures[2].tone, gap < 0 ? "behind" : "ahead");
  }
});

test("gap to plan by segment: forecast bar, plan tick, signed gap; the segments' gaps add up to the total gap", () => {
  for (const { label, doc } of docs) {
    const v = gapView(doc);
    assert.deepEqual(v.segments.map((s) => s.name), segs(doc));
    assert.equal(sum(v.segments.map((s) => s.gapCents)), doc.grid.Total.forecast_cents - doc.grid.Total.target_cents, label);
    const scale = Math.max(...segs(doc).flatMap((n) => [doc.grid[n].forecast_cents, doc.grid[n].target_cents]));
    for (const s of v.segments) {
      const g = doc.grid[s.name];
      assert.equal(s.cents, g.forecast_cents);
      assert.equal(s.gapCents, g.forecast_cents - g.target_cents);
      assert.equal(s.gapText, fmtSignedMillions(s.gapCents), s.name);
      assert.ok(Math.abs(s.pct - (g.forecast_cents / scale) * 100) < 1e-9 && Math.abs(s.planPct - (g.target_cents / scale) * 100) < 1e-9);
      assert.equal(s.tone, s.gapCents < 0 ? "behind" : s.gapCents > 0 ? "ahead" : "on");
    }
  }
});

test("a segment with no plan says No plan and has no tick; a company with no plan has no gap drawer", () => {
  const doc = clone(docs[0].doc);
  doc.grid.SMB.target_cents = null;
  const s = gapView(doc).segments.find((x) => x.name === "SMB");
  assert.equal(s.gapText, "No plan");
  assert.equal(s.planPct, null);
  assert.equal(s.gapCents, null);
});
