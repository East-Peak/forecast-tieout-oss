// Filtering, sorting and hash state for the deal tables. Pure; tested against the committed document.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { cellDrawer, arrangeTable } from "./model.js";
import {
  BANDS,
  bandOf,
  emptyFilters,
  emptyDeals,
  normalizeFilters,
  filterBar,
  toggleValue,
  clearField,
  setQuery,
  nextSort,
  switchTab,
  encodeDeals,
  decodeDeals,
  slug,
} from "./deals-model.js";

const doc = JSON.parse(readFileSync(new URL("./data/demand_limited_1.json", import.meta.url)));
const sum = (xs) => xs.reduce((a, b) => a + b, 0);
const closed = () => cellDrawer(doc, "Total", "closed", { segmentColumn: true }).table;
const open = () => cellDrawer(doc, "Total", "forecast", { segmentColumn: true }).table;
const withF = (over) => ({ ...emptyFilters(), ...over });

// ---- amount bands -------------------------------------------------------------------------------

test("amount bands cut at $10K, $50K and $250K, each edge in the band above", () => {
  assert.deepEqual(BANDS.map((b) => b.label), ["Under $10K", "$10K to $50K", "$50K to $250K", "$250K and up"]);
  assert.equal(bandOf(0), "under10k");
  assert.equal(bandOf(999_999), "under10k");
  assert.equal(bandOf(1_000_000), "10to50k");
  assert.equal(bandOf(4_999_999), "10to50k");
  assert.equal(bandOf(5_000_000), "50to250k");
  assert.equal(bandOf(24_999_999), "50to250k");
  assert.equal(bandOf(25_000_000), "250kplus");
  assert.equal(bandOf(null), null);
  assert.equal(bandOf({ status: "unavailable" }), null);
});

test("every deal in the document falls in exactly one band, and the bands are all used", () => {
  for (const t of [closed(), open()]) {
    const bar = filterBar(t, emptyFilters());
    const amount = bar.controls.find((c) => c.id === "band");
    assert.equal(sum(amount.options.map((o) => o.count)), t.rows.length);
    assert.ok(amount.options.every((o) => o.count > 0), "a band with no deals would be an empty promise");
  }
});

// ---- filtering ----------------------------------------------------------------------------------

test("no filters is every row; the filtered total follows the filter and ties to the grid", () => {
  const t = closed();
  assert.equal(arrangeTable(t, { filters: emptyFilters() }).matching, t.rows.length);
  const a = arrangeTable(t, { filters: withF({ segment: ["enterprise"] }) });
  assert.equal(a.total.cents, doc.grid.Enterprise.closed_to_date_cents);
  assert.ok(a.rows.every((r) => r.cells.segment.text === "Enterprise"));
  assert.equal(a.total.line, `${a.matching} ${a.matching === 1 ? "deal" : "deals"}, ${a.total.text}`);
});

test("values within one filter add (or); different filters narrow (and)", () => {
  const t = closed();
  const one = arrangeTable(t, { filters: withF({ source: ["paid"] }) }).matching;
  const two = arrangeTable(t, { filters: withF({ source: ["paid", "events"] }) }).matching;
  const events = arrangeTable(t, { filters: withF({ source: ["events"] }) }).matching;
  assert.equal(two, one + events);
  const both = arrangeTable(t, { filters: withF({ source: ["paid", "events"], segment: ["smb"] }) });
  assert.ok(both.matching < two && both.matching > 0);
  assert.ok(both.rows.every((r) => r.tags.segment === "SMB" && ["Paid", "Events"].includes(r.tags.source)));
});

test("closed months, stages, amount bands and the id search each narrow the table", () => {
  const t = closed();
  const may = arrangeTable(t, { filters: withF({ month: ["202505"] }) });
  assert.equal(may.matching, doc.deals.closed_won.filter((d) => d.closed.startsWith("2025-05")).length);
  const big = arrangeTable(t, { filters: withF({ band: ["250kplus"] }) });
  assert.ok(big.matching > 0 && big.rows.every((r) => r.cents >= 25_000_000));
  const one = doc.deals.closed_won[7].id;
  const found = arrangeTable(t, { filters: setQuery(emptyFilters(), one.slice(-6)) });
  assert.ok(found.rows.some((r) => r.id === one));
  assert.ok(found.rows.every((r) => r.id.toLowerCase().includes(one.slice(-6).toLowerCase())));
  const o = open();
  const proposal = arrangeTable(o, { filters: withF({ stage: ["proposal"] }) });
  assert.equal(proposal.matching, doc.deals.open.filter((d) => d.stage === "Proposal").length);
});

test("the open table's summary adds the expected value of the filtered rows", () => {
  const o = open();
  const a = arrangeTable(o, { filters: withF({ stage: ["negotiation"] }) });
  const expected = sum(doc.deals.open.filter((d) => d.stage === "Negotiation").map((d) => d.expected_cents_fiscal_year));
  assert.equal(a.total.expectedCents, expected);
  assert.match(a.total.line, /annual forecast$/);
});

test("filters the table has no field for, and values it has no rows for, are dropped", () => {
  const t = closed();
  const f = normalizeFilters(t, withF({ stage: ["proposal"], source: ["paid", "nope"], month: ["209901"] }));
  assert.deepEqual(f.stage, []);
  assert.deepEqual(f.source, ["paid"]);
  assert.deepEqual(f.month, []);
  const bad = arrangeTable(t, { filters: withF({ source: ["nope"] }) });
  assert.equal(bad.matching, t.rows.length, "an unknown value is no filter, not an empty page");
});

test("a filter that matches nothing says so with zero rows and a plain total", () => {
  const t = closed();
  const a = arrangeTable(t, { filters: withF({ segment: ["enterprise"], band: ["under10k"] }) });
  assert.equal(a.matching, 0);
  assert.match(a.total.line, /^0 deals/);
});

// ---- the bar: controls, counts, chips -----------------------------------------------------------

test("the closed table offers segment, source, closed month and amount; the open one stage in place of month", () => {
  assert.deepEqual(filterBar(closed(), emptyFilters()).controls.map((c) => c.id), ["segment", "source", "month", "band"]);
  assert.deepEqual(filterBar(open(), emptyFilters()).controls.map((c) => c.id), ["segment", "source", "stage", "band"]);
  const labels = filterBar(closed(), emptyFilters()).controls.map((c) => c.label);
  assert.deepEqual(labels, ["Segment", "Source", "Close month", "Amount"]);
});

test("a drawer for one segment has no segment filter", () => {
  const t = cellDrawer(doc, "Enterprise", "closed").table;
  assert.deepEqual(filterBar(t, emptyFilters()).controls.map((c) => c.id), ["source", "month", "band"]);
});

test("option counts follow the other filters but not their own", () => {
  const t = closed();
  const f = withF({ segment: ["smb"], source: ["paid"] });
  const bar = filterBar(t, f);
  const source = bar.controls.find((c) => c.id === "source");
  const smbRows = doc.deals.closed_won.filter((d) => d.segment === "SMB");
  for (const o of source.options) assert.equal(o.count, smbRows.filter((d) => d.source_lane.endsWith(`=${o.label}`)).length, o.label);
  assert.equal(source.options.find((o) => o.value === "paid").selected, true);
  const segment = bar.controls.find((c) => c.id === "segment");
  const paid = doc.deals.closed_won.filter((d) => d.source_lane.endsWith("=Paid"));
  assert.equal(segment.options.find((o) => o.value === "enterprise").count, paid.filter((d) => d.segment === "Enterprise").length);
});

test("options keep a natural order: segments as the document has them, months by date, stages down the funnel, bands by size", () => {
  assert.deepEqual(filterBar(closed(), emptyFilters()).controls[0].options.map((o) => o.label), ["Enterprise", "Mid-Market", "SMB"]);
  const months = filterBar(closed(), emptyFilters()).controls.find((c) => c.id === "month").options;
  assert.deepEqual(months.map((o) => o.value), [...months.map((o) => o.value)].sort());
  assert.equal(months[0].label, "Feb 2025");
  assert.deepEqual(filterBar(open(), emptyFilters()).controls.find((c) => c.id === "stage").options.map((o) => o.label), ["Discovery", "Evaluation", "Proposal", "Negotiation"]);
  assert.deepEqual(filterBar(closed(), emptyFilters()).controls.find((c) => c.id === "band").options.map((o) => o.value), BANDS.map((b) => b.id));
});

test("each active filter is one chip, named for the field; one or two values are named, more are counted", () => {
  const t = closed();
  const f = withF({ source: ["paid"], month: ["202502", "202503"], band: ["10to50k", "50to250k", "250kplus"] });
  const bar = filterBar(t, setQuery(f, "0062"));
  assert.deepEqual(bar.chips.map((c) => [c.field, c.label]), [
    ["source", "Source: Paid"],
    ["month", "Close month: Feb 2025, Mar 2025"],
    ["band", "Amount: 3 selected"],
    ["q", "ID: 0062"],
  ]);
  assert.equal(bar.active, true);
  assert.equal(filterBar(t, emptyFilters()).chips.length, 0);
  assert.equal(filterBar(t, emptyFilters()).active, false);
});

test("toggling, clearing one field, and clearing all", () => {
  let f = emptyFilters();
  f = toggleValue(f, "source", "paid");
  f = toggleValue(f, "source", "events");
  assert.deepEqual(f.source, ["paid", "events"]);
  f = toggleValue(f, "source", "paid");
  assert.deepEqual(f.source, ["events"]);
  f = setQuery(toggleValue(f, "segment", "smb"), "ab c");
  assert.equal(f.q, "abc", "the search is kept as letters and digits, like the hash");
  assert.deepEqual(clearField(f, "source").source, []);
  assert.equal(clearField(f, "q").q, "");
  assert.deepEqual(clearField(f, "segment"), { ...f, segment: [] });
  assert.deepEqual(emptyFilters(), { segment: [], source: [], stage: [], status: [], month: [], band: [], q: "" });
});

// ---- sorting ------------------------------------------------------------------------------------

test("a header sorts: text columns ascending first, figures and dates descending first, a second click reverses", () => {
  assert.deepEqual(nextSort({ key: "closed", dir: "desc" }, "id"), { key: "id", dir: "asc" });
  assert.deepEqual(nextSort({ key: "closed", dir: "desc" }, "amount"), { key: "amount", dir: "desc" });
  assert.deepEqual(nextSort({ key: "closed", dir: "desc" }, "closed"), { key: "closed", dir: "asc" });
  assert.deepEqual(nextSort({ key: "id", dir: "asc" }, "id"), { key: "id", dir: "desc" });
  assert.deepEqual(nextSort({ key: "closed", dir: "desc" }, "segment"), { key: "segment", dir: "asc" });
});

test("sorting by any column works on the filtered rows, and a key the table lacks falls back to its default", () => {
  const t = closed();
  const f = withF({ segment: ["mid-market".replace("-", "")] });
  for (const c of t.columns) {
    const a = arrangeTable(t, { filters: f, sortKey: c.key, dir: "asc" });
    assert.equal(a.sortKey, c.key);
    assert.equal(a.matching, doc.deals.closed_won.filter((d) => d.segment === "Mid-Market").length);
  }
  const a = arrangeTable(t, { filters: f, sortKey: "stage", dir: "asc" });
  assert.deepEqual([a.sortKey, a.dir], ["closed", "desc"]);
});

test("the Deals page table has a segment column; the drawer's does not unless asked", () => {
  assert.deepEqual(closed().columns.map((c) => c.key), ["id", "segment", "source", "created", "closed", "cycle", "amount"]);
  assert.deepEqual(open().columns.map((c) => c.key), ["id", "segment", "source", "stage", "age", "amount", "prob", "expected"]);
  assert.ok(!cellDrawer(doc, "Total", "closed").table.columns.some((c) => c.key === "segment"));
});

// ---- the hash -----------------------------------------------------------------------------------

test("deals state at rest is no tokens", () => {
  assert.deepEqual(encodeDeals(emptyDeals()), []);
  assert.deepEqual(decodeDeals([]), emptyDeals());
});

test("filters, tab and sort are plain words, and round-trip", () => {
  const deals = { ...emptyDeals(), tab: "open", filters: withF({ segment: ["smb", "enterprise"], source: ["bdroutbound"], stage: ["proposal", "negotiation"], band: ["10to50k"], q: "006sy" }), sort: { key: "age", dir: "desc" } };
  const tokens = encodeDeals(deals);
  assert.equal(tokens.join("-"), "segment-smb-enterprise-source-bdroutbound-stage-proposal-negotiation-amount-10to50k-find-006sy-sort-age-desc");
  assert.deepEqual(decodeDeals(tokens), deals);
  const c = { ...emptyDeals(), tab: "closed", filters: withF({ month: ["202502", "202503"] }), sort: { key: "id", dir: "asc" } };
  assert.equal(encodeDeals(c).join("-"), "won-closed-202502-202503-sort-id-asc");
  assert.deepEqual(decodeDeals(encodeDeals(c)), c);
});

test("the tab's own filters only: months belong to closed won, stages to open", () => {
  assert.deepEqual(decodeDeals("open-closed-202502-stage-proposal".split("-")).filters, withF({ stage: ["proposal"] }));
  assert.deepEqual(decodeDeals("stage-proposal-closed-202502".split("-")).filters, withF({ month: ["202502"] }));
});

test("junk in the hash gives a usable state", () => {
  for (const junk of ["sort", "sort-nope-up", "sort-closed", "find", "segment", "source-source-segment", "closed-x-y", "amount-nope", "open-open", "sort-closed-desc-sort-id-asc"]) {
    const d = decodeDeals(junk.split("-"));
    assert.ok(["closed", "open", "build"].includes(d.tab), junk);
    assert.ok(Array.isArray(d.filters.source) && typeof d.filters.q === "string", junk);
    assert.ok(d.sort === null || ["asc", "desc"].includes(d.sort.dir), junk);
  }
  assert.equal(decodeDeals(["sort", "nope", "asc"]).sort, null);
  assert.equal(decodeDeals(["sort", "id", "up"]).sort, null);
});

test("switching tabs keeps what both tables share and drops the rest", () => {
  const deals = { ...emptyDeals(), tab: "closed", filters: withF({ segment: ["smb"], source: ["paid"], month: ["202502"], band: ["10to50k"], q: "x" }), sort: { key: "closed", dir: "asc" } };
  const open = switchTab(deals, "open");
  assert.equal(open.tab, "open");
  assert.deepEqual(open.filters, withF({ segment: ["smb"], source: ["paid"], band: ["10to50k"], q: "x" }));
  assert.equal(open.sort, null);
  assert.equal(switchTab(open, "open"), open);
});

test("slugs are letters and digits in lower case", () => {
  assert.equal(slug("BDR Outbound"), "bdroutbound");
  assert.equal(slug("2025-02"), "202502");
});

test("the Pipeline page opens on Build; open and closed won are named in the hash", () => {
  assert.equal(emptyDeals().tab, "build");
  assert.deepEqual(encodeDeals(emptyDeals()), []);
  const won = switchTab(emptyDeals(), "closed");
  assert.deepEqual(encodeDeals(won), ["won"]);
  assert.equal(decodeDeals(["won"]).tab, "closed");
  assert.equal(decodeDeals(["open"]).tab, "open");
  assert.deepEqual(encodeDeals(switchTab(emptyDeals(), "open")), ["open"]); // the tab at rest is Build now, so Open says so
  assert.equal(decodeDeals("closed-202502".split("-")).tab, "closed"); // a close month only exists on the closed-won table
  assert.deepEqual(decodeDeals("closed-202502".split("-")).filters.month, ["202502"]);
});

test("links made before Build keep their tab: filters or a sort with no tab word mean Open", () => {
  for (const old of ["segment-smb", "stage-proposal", "source-paid-amount-10to50k", "find-0062", "sort-age-desc"]) {
    assert.equal(decodeDeals(old.split("-")).tab, "open", old);
  }
  assert.equal(decodeDeals("stage-proposal".split("-")).filters.stage.join(), "proposal");
  assert.deepEqual(encodeDeals(decodeDeals("segment-smb-sort-age-desc".split("-"))), ["segment", "smb", "sort", "age", "desc"]);
  assert.equal(decodeDeals([]).tab, "build");
});

// ---- the Build tab ------------------------------------------------------------------------------

test("Build state: measure, stack and week are words, and only when they are not the defaults", () => {
  const b = emptyDeals();
  assert.deepEqual([b.measure, b.stack, b.week], ["dollars", "sourcegroup", null]);
  assert.deepEqual(encodeDeals({ ...b, measure: "count" }), ["build", "measure", "count"]);
  assert.deepEqual(encodeDeals({ ...b, stack: "source" }), ["build", "stack", "source"]);
  assert.deepEqual(encodeDeals({ ...b, week: "20250630" }), ["build", "week", "20250630"]);
  const all = { ...b, measure: "count", stack: "segment", week: "20250630", filters: withF({ source: ["paid"], band: ["10to50k"] }), sort: { key: "today", dir: "desc" } };
  const tokens = encodeDeals(all);
  assert.equal(tokens.join("-"), "build-measure-count-stack-segment-week-20250630-source-paid-amount-10to50k-sort-today-desc");
  assert.deepEqual(decodeDeals(tokens), all);
});

test("Build filters with no other state still name the tab, so they do not read as Open", () => {
  const b = { ...emptyDeals(), filters: withF({ segment: ["smb"] }) };
  assert.deepEqual(encodeDeals(b), ["build", "segment", "smb"]);
  assert.deepEqual(decodeDeals(encodeDeals(b)), b);
});

test("Build words alone name the Build tab; junk values fall back to the defaults", () => {
  assert.equal(decodeDeals(["measure", "count"]).tab, "build");
  const junk = decodeDeals("build-measure-euros-stack-nope-week-xx".split("-"));
  assert.deepEqual([junk.tab, junk.measure, junk.stack, junk.week], ["build", "dollars", "sourcegroup", null]);
  assert.equal(decodeDeals("stack-source".split("-")).stack, "source"); // a value that is also a filter word
  assert.deepEqual(decodeDeals("stack-source-source-paid".split("-")).filters.source, ["paid"]);
});

test("Build keeps segment, source, status and amount filters, and drops months and stages", () => {
  const closedState = { ...emptyDeals(), tab: "closed", filters: withF({ segment: ["smb"], status: ["won"], month: ["202502"], band: ["10to50k"] }) };
  const build = switchTab(closedState, "build");
  assert.deepEqual(build.filters, withF({ segment: ["smb"], status: ["won"], band: ["10to50k"] }));
  assert.equal(build.sort, null);
  const open = switchTab({ ...build, measure: "count", week: "20250630" }, "open");
  assert.deepEqual([open.measure, open.week], ["dollars", null]); // build state belongs to the tab: the hash would not keep it
});

test("Month grain: grain-month is a word, a selected month is month-YYYYMM, and week is the default and writes nothing", () => {
  const b = emptyDeals();
  assert.deepEqual([b.grain, b.month], ["week", null]);
  assert.deepEqual(encodeDeals({ ...b, grain: "month" }), ["build", "grain", "month"]);
  assert.deepEqual(encodeDeals({ ...b, grain: "month", month: "202504" }), ["build", "grain", "month", "month", "202504"]);
  assert.deepEqual(encodeDeals({ ...b, grain: "week", week: "20250630" }), ["build", "week", "20250630"]);
  const all = { ...b, measure: "count", grain: "month", month: "202504", filters: withF({ source: ["paid"] }) };
  assert.equal(encodeDeals(all).join("-"), "build-measure-count-grain-month-month-202504-source-paid");
  assert.deepEqual(decodeDeals(encodeDeals(all)), all);
});

test("Month grain: a month word names the Build tab and the grain; junk falls back; a week does not travel into months", () => {
  const m = decodeDeals(["month", "202504"]);
  assert.deepEqual([m.tab, m.grain, m.month], ["build", "month", "202504"]);
  const junk = decodeDeals("grain-yearly-month-xx".split("-"));
  assert.deepEqual([junk.tab, junk.grain, junk.month], ["build", "week", null]);
  const both = decodeDeals("grain-month-week-20250630".split("-"));
  assert.deepEqual(encodeDeals(both), ["build", "grain", "month"]);
  assert.deepEqual(decodeDeals("grain-month-source-paid".split("-")).filters.source, ["paid"]);
  assert.deepEqual(encodeDeals(switchTab({ ...emptyDeals(), grain: "month", month: "202504" }, "open")), ["open"]);
});

test("Basis: basis-evaluation is a word, created is the default and writes nothing", () => {
  const b = emptyDeals();
  assert.equal(b.basis, "created");
  assert.deepEqual(encodeDeals({ ...b, basis: "evaluation" }), ["build", "basis", "evaluation"]);
  const all = { ...b, measure: "count", stack: "source", basis: "evaluation", grain: "month", month: "202504" };
  assert.equal(encodeDeals(all).join("-"), "build-measure-count-stack-source-basis-evaluation-grain-month-month-202504");
  assert.deepEqual(decodeDeals(encodeDeals(all)), all);
  const m = decodeDeals(["basis", "evaluation"]);
  assert.deepEqual([m.tab, m.basis], ["build", "evaluation"]);
  assert.equal(decodeDeals("basis-nope".split("-")).basis, "created");
  assert.equal(switchTab({ ...b, basis: "evaluation" }, "open").basis, "created");
});

// ---- no empty options ---------------------------------------------------------------------------

import { docs as allDocs } from "./drawer-sweep.js";
import { createdDeals } from "./created-deals-model.js";

for (const { label, doc: d } of allDocs) {
  test(`${label}: no table filter menu lists an option no deal has`, () => {
    const tables = [cellDrawer(d, "Total", "closed", { segmentColumn: true }).table, cellDrawer(d, "Total", "forecast", { segmentColumn: true }).table, createdDeals(d, {}).table];
    for (const t of tables) {
      for (const filters of [emptyFilters()]) {
        for (const c of filterBar(t, filters).controls) {
          for (const o of c.options) assert.ok(o.count > 0 || o.selected, `${c.label}: ${o.label} has ${o.count} deals`);
        }
      }
    }
  });
}
