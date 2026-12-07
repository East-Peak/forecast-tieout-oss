// A drawer the screen can open must lead somewhere: no drawer is a dead end.
// A dead end is a drawer whose rendered HTML has no onward control: no `data-action` that goes to another drawer or page or
// selects something that changes what the drawer shows, and no link to another page. The close button, the Method disclosure
// and a toggle that only restyles the same data (Monthly/Cumulative) do not count.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { docs, companies } from "./drawer-sweep.js";
import { overviewHtml, overviewDrawerHtml } from "./overview-view.js";
import { drawerFor } from "./overview-model.js";
import { ui, drawerModel, drawerHtml } from "./drawer.js";
import { drawerFor as funnelDrawerFor } from "./funnel-model.js";
import { resolvePeriod, hierarchyView } from "./period-model.js";
import { dealView } from "./deal-model.js";
import { dealDrawerHtml } from "./deal-view.js";

// ---- every action the screen has, classified ---------------------------------------------------------------------

const ONWARD = "onward";
const INERT = "inert";
const PAGE = "page";

/** Each name in the `actions` table of screen.js. Onward: opens another drawer or page, or selects what the drawer shows. */
const ACTIONS = {
  // opens another drawer, a deal, or another page
  cell: [ONWARD, "opens a funnel cell's drawer"],
  openlane: [ONWARD, "opens the drawer of a lane, source or segment"],
  dealsegment: [ONWARD, "a deal's segment: the Funnel on that row"],
  ov: [ONWARD, "opens an Overview drawer"],
  segmonth: [ONWARD, "a segment's month: the Funnel on its bookings"],
  assump: [ONWARD, "a segment's forecast: Plan assumptions on its tab"],
  item: [ONWARD, "opens an assumption drawer"],
  deal: [ONWARD, "opens a deal drawer"],
  // selects what the drawer shows
  pickmonth: [ONWARD, "marks a month and its table row"],
  month: [ONWARD, "chooses the period the figures cover"],
  records: [ONWARD, "chooses which records the table lists"],
  lanedeals: [ONWARD, "chooses Open, Won or Lost deals"],
  scenario: [ONWARD, "a what-if that changes the figures"],
  sort: [ONWARD, "sorts a deal table"],
  filter: [ONWARD, "filters a deal table by status"],
  fmenu: [ONWARD, "opens a column filter on a deal table"],
  ftoggle: [ONWARD, "toggles one column filter value"],
  fclear: [ONWARD, "clears one column filter"],
  fclearall: [ONWARD, "clears every column filter"],
  showall: [ONWARD, "shows the rest of a table's rows"],
  // does not count
  close: [INERT, "closes the drawer"],
  dealback: [INERT, "goes back to where the deal was opened from"],
  chart: [INERT, "Monthly/Cumulative: restyles the same data"],
  small: [INERT, "shows or hides the smaller assumptions"],
  unused: [INERT, "shows or hides the unused inputs"],
  support: [INERT, "shows or hides the pooling support table"],
  reset: [INERT, "clears the what-if; exists only beside one"],
  // controls of a page, not of a drawer
  segment: [PAGE, "Plan assumptions segment tab"],
  deals: [PAGE, "Pipeline Closed/Open tab"],
  lane: [PAGE, "expands a Funnel row's split"],
  expandall: [PAGE, "Funnel"],
  collapse: [PAGE, "Funnel"],
  columns: [PAGE, "Funnel"],
  addmenu: [PAGE, "Funnel"],
  addfiltermenu: [PAGE, "Funnel"],
  pickdim: [PAGE, "Funnel"],
  fvmenu: [PAGE, "Funnel"],
  fvtoggle: [PAGE, "Funnel"],
  fvclear: [PAGE, "Funnel"],
  fremove: [PAGE, "Funnel"],
  clearfilters: [PAGE, "Funnel"],
  adddim: [PAGE, "Funnel"],
  period: [PAGE, "Funnel period control"],
  pmenu: [PAGE, "Funnel period menu"],
  comenu: [PAGE, "company menu"],
};

const screenSource = readFileSync(new URL("./screen.js", import.meta.url), "utf8");
const actionsInScreen = () => {
  const start = screenSource.indexOf("const actions = {");
  const body = screenSource.slice(start, screenSource.indexOf("\n};", start));
  return [...body.matchAll(/^ {2}(\w+)[:(]/gm)].map((m) => m[1]);
};

/** What a drawer's controls amount to: the action names it carries, the ones nobody classified, and the onward ones. */
export function controls(html) {
  const open = html.replace(/<details class="method"[\s\S]*?<\/details>/g, "");
  const names = [...open.matchAll(/data-action="([^"]*)"/g)].map((m) => m[1]);
  const links = [...open.matchAll(/<a\b[^>]*\shref=/g)].length;
  const unclassified = [...new Set(names.filter((n) => !ACTIONS[n]))];
  const onward = [...names.filter((n) => ACTIONS[n]?.[0] === ONWARD), ...Array(links).fill("a[href]")];
  return { unclassified, onward };
}

test("every action in the screen's actions table is classified, and nothing classified is gone", () => {
  const real = actionsInScreen();
  assert.ok(real.length > 40, `${real.length} actions found`);
  assert.deepEqual(real.filter((a) => !ACTIONS[a]), [], "classify a new action as onward, inert or page");
  assert.deepEqual(Object.keys(ACTIONS).filter((a) => !real.includes(a)), [], "a classified action no longer exists");
});

// ---- the drawers -------------------------------------------------------------------------------------------------

/** Drawers that are dead ends today. A kind listed here must be a dead end in every instance, or the test says to take it off. */
const KNOWN_DEAD_ENDS = [
  { kind: "overview wf:new", companies: "all", why: "a forecast-walk column that shows its figure and Method only: no deal list, no link to the deals or assumption behind it" },
  { kind: "overview wf:reopen", companies: "all", why: "a forecast-walk column that shows its figure and Method only: no deal list, no link to the deals or assumption behind it" },
  { kind: "overview wf:forecast", companies: "all", why: "a forecast-walk column that shows its figure and Method only: no deal list, no link to the deals or assumption behind it" },
  { kind: "overview wf:gap", companies: "all", why: "a forecast-walk column that shows its figure and Method only: no deal list, no link to the deals or assumption behind it" },
  { kind: "overview wf:plan", companies: "all", why: "a forecast-walk column that shows its figure and Method only: no deal list, no link to the deals or assumption behind it" },
  { kind: "funnel total mql_to_opportunity (figures)", companies: "all", why: "the MQL-to-opportunity rate drawer is two figures and Method: no deals, lane grid or assumption to open" },
  { kind: "funnel segment mql_to_opportunity (figures)", companies: "all", why: "the MQL-to-opportunity rate drawer is two figures and Method: no deals, lane grid or assumption to open" },
  { kind: "funnel source_group mql_to_opportunity (figures)", companies: "all", why: "the MQL-to-opportunity rate drawer is two figures and Method: no deals, lane grid or assumption to open" },
  { kind: "funnel source mql_to_opportunity (figures)", companies: "all", why: "the MQL-to-opportunity rate drawer is two figures and Method: no deals, lane grid or assumption to open" },
  { kind: "funnel source with deals mql_to_opportunity (figures)", companies: "all", why: "the MQL-to-opportunity rate drawer is two figures and Method: no deals, lane grid or assumption to open" },
  { kind: "funnel source sales_cycle_median (figures)", companies: "all", why: "the sales cycle drawer on a single source is figures and Method only: the lane grid and deal list exist only on rows above it" },
  { kind: "funnel source with deals sales_cycle_median (figures)", companies: "all", why: "the sales cycle drawer on a single source is figures and Method only: the lane grid and deal list exist only on rows above it" },
  { kind: "funnel source win_rate (figures)", companies: ["a", "b"], why: "the first source (Paid) has no deals in this document, so its win rate drawer has no lane grid and no deal list" },
];

const knownFor = (company, kind) => KNOWN_DEAD_ENDS.find((k) => k.kind === kind && (k.companies === "all" || k.companies.includes(company)));

const overviewKind = (id) => id.replace(/^walk:\d+:/, "walk:").replace(/^(month|week|open):.*/, "$1:");

/** Every Overview drawer: the ones the page opens, and the ones those drawers open in turn. */
function overviewList(doc) {
  const seen = new Map();
  const queue = [...overviewHtml(doc).matchAll(/data-ov="([^"]+)"/g)].map((m) => m[1]);
  const unescape = (s) => s.replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&amp;/g, "&");
  while (queue.length) {
    const id = unescape(queue.shift());
    if (seen.has(id)) continue;
    const model = drawerFor(doc, id);
    if (!model) continue;
    const html = overviewDrawerHtml(model);
    seen.set(id, { kind: `overview ${overviewKind(id)}`, id, html });
    for (const m of html.matchAll(/data-ov="([^"]+)"/g)) queue.push(m[1]);
  }
  return [...seen.values()];
}

/** The Funnel's cell drawers: every stage of the first row of each level (total, segment, source group, source) and of the first source with deals, full year and to date. */
function funnelList(doc) {
  const { funnel } = doc;
  const known = { evidence: new Set([...Object.keys(doc.evidence_by_item ?? {}), ...Object.keys(doc.scenario_by_item ?? {})]), grid: new Set(Object.keys(doc.grid ?? {})) };
  const grid = hierarchyView(funnel, "segment");
  const first = (level) => grid.rows.find((r) => r.level === level);
  const withDeals = grid.rows.find((r) => r.level === "source" && r.cells.win_rate.aggregate?.deals > 0);
  const rows = [["total", first("total")], ["segment", first("segment")], ["source_group", first("source_group")], ["source", first("source")], ["source with deals", withDeals]].filter(([, r]) => r);
  const out = [];
  for (const [level, row] of rows) {
    for (const stage of funnel.stages) {
      for (const period of ["full", "todate"].map((p) => resolvePeriod(funnel.window, p))) {
        const drawer = funnelDrawerFor(row, stage.id, known, grid);
        ui.how = false;
        const model = drawerModel(doc, grid, drawer, { row, stage, period, filters: {} });
        if (model) out.push({ kind: `funnel ${level} ${stage.id} (${drawer.kind})`, id: `${row.id}/${stage.id}/${period.id}`, html: drawerHtml(drawer, model) });
      }
    }
  }
  return out;
}

/** Every assumption drawer the document has evidence or a what-if for. */
function itemList(doc) {
  const out = [];
  for (const id of new Set([...Object.keys(doc.evidence_by_item ?? {}), ...Object.keys(doc.scenario_by_item ?? {})])) {
    const drawer = { kind: "item", id };
    ui.how = false;
    const model = drawerModel(doc, doc.funnel, drawer, {});
    if (model) out.push({ kind: `item ${model.rowsKind ?? "plain"}`, id, html: drawerHtml(drawer, model) });
  }
  return out;
}

/** A won deal, an open deal, and the first deal of each other kind the history has. */
function dealList(doc) {
  const { open, closed_won: won } = doc.deals;
  const picks = [open[0], won[0], ...doc.history.deal_index].filter(Boolean);
  const out = new Map();
  for (const d of picks) {
    const view = dealView(doc, d.id);
    const kind = `deal ${view.kind ?? "missing"}`;
    if (!view.missing && !out.has(kind)) out.set(kind, { kind, id: d.id, html: dealDrawerHtml(view, { title: "Forecast, All segments" }) });
  }
  return [...out.values()].map((d) => ({ ...d, kind: d.kind }));
}

const byKind = (list) => {
  const kinds = new Map();
  for (const d of list) kinds.set(d.kind, [...(kinds.get(d.kind) ?? []), d]);
  return kinds;
};

const counts = [];
for (const [i, { label, doc }] of docs.entries()) {
  const company = companies[i].id;
  const all = [...overviewList(doc), ...funnelList(doc), ...itemList(doc), ...dealList(doc)];
  counts.push({ company, drawers: all.length, kinds: byKind(all).size });
  for (const [kind, drawers] of byKind(all)) {
    test(`${company} ${label}: ${kind} (${drawers.length}) leads somewhere`, () => {
      const stuck = [];
      for (const d of drawers) {
        const c = controls(d.html);
        assert.deepEqual(c.unclassified, [], `${d.id} has an action nobody classified`);
        if (!c.onward.length) stuck.push(d.id);
      }
      const known = knownFor(company, kind);
      if (known) {
        assert.equal(stuck.length, drawers.length, `${kind} is on KNOWN_DEAD_ENDS (${known.why}) but ${drawers.length - stuck.length} of its drawers lead somewhere now: take it off the list`);
      } else {
        assert.deepEqual(stuck, [], `${kind} is a dead end: it has only the close button, Method and restyling toggles`);
      }
    });
  }
}

test("every KNOWN_DEAD_ENDS entry names a drawer kind that exists", () => {
  const seen = new Set();
  for (const { doc } of docs) for (const d of [...overviewList(doc), ...funnelList(doc), ...itemList(doc), ...dealList(doc)]) seen.add(d.kind);
  assert.deepEqual(KNOWN_DEAD_ENDS.filter((k) => !seen.has(k.kind)).map((k) => k.kind), []);
});

test("the sweep covers all three documents and every drawer family", () => {
  assert.equal(counts.length, 3);
  for (const c of counts) assert.ok(c.drawers > 150, `${c.company}: ${c.drawers} drawers in ${c.kinds} kinds`);
  const kinds = new Set(docs.flatMap(({ doc }) => [...overviewList(doc), ...funnelList(doc), ...itemList(doc), ...dealList(doc)].map((d) => d.kind.split(" ")[0])));
  assert.deepEqual([...kinds].sort(), ["deal", "funnel", "item", "overview"]);
  console.log(counts.map((c) => `${c.company}: ${c.drawers} drawers, ${c.kinds} kinds`).join("; "));
});

// ---- the detector can fail -------------------------------------------------------------------------------------

test("detector: a drawer stripped of its onward controls is a dead end", () => {
  const doc = docs[0].doc;
  const rich = overviewList(doc).find((d) => d.id === "tile:forecast");
  assert.ok(controls(rich.html).onward.length > 0, "the real drawer leads somewhere");
  const stripped = rich.html.replace(/data-action="(\w+)"/g, (m, a) => (ACTIONS[a][0] === ONWARD ? 'data-action="close"' : m)).replace(/<a\b[^>]*>/g, "<span>");
  assert.deepEqual(controls(stripped).onward, [], "close, Method and toggles alone do not count");
});

test("detector: close, chart toggle and Method alone are a dead end; one link or one onward action is not", () => {
  const bare = `<aside class="drawer"><button data-action="close">x</button><button data-action="chart" data-value="cumulative">Cumulative</button><details class="method"><summary>Method</summary><button data-action="deal" data-deal-id="x">hidden</button></details></aside>`;
  assert.deepEqual(controls(bare).onward, []);
  assert.equal(controls(`${bare}<a href="#deals">Pipeline</a>`).onward.length, 1);
  assert.equal(controls(`${bare}<button data-action="openlane">Paid</button>`).onward.length, 1);
});

test("detector: an action nobody classified is reported", () => {
  assert.deepEqual(controls(`<button data-action="teleport">x</button>`).unclassified, ["teleport"]);
});
