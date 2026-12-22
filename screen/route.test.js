// The address of each page: the Overview is the empty address, the Funnel keeps every old link.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { decodeRoute, encodeRoute, changesView, pullsTo, tabOf, itemOf } from "./route.js";
import { overviewHtml } from "./overview-view.js";
import { emptyDeals, emptyFilters } from "./deals-model.js";
import { decodeHash, encodeHash } from "./funnel-model.js";

const funnel = JSON.parse(readFileSync(new URL("./data/demand_limited_1.json", import.meta.url))).funnel;

test("an empty address is the Overview, and so is its own word", () => {
  for (const hash of ["", "#", "#overview"]) assert.equal(decodeRoute(hash, funnel).view, "overview", hash);
});

test("the Funnel has a word of its own, and every old funnel link still opens the Funnel", () => {
  assert.equal(decodeRoute("#funnel", funnel).view, "funnel");
  for (const hash of ["#lanes-enterprise", "#todate", "#period-q2", "#cell-total-bookings", "#rows-source-segment", "#columns", "#cumulative"]) {
    assert.equal(decodeRoute(hash, funnel).view, "funnel", hash);
    assert.deepEqual(decodeRoute(hash, funnel), decodeHash(hash, funnel), hash);
  }
});

test("the other pages keep their route words", () => {
  for (const view of ["deals", "assumptions", "checks"]) assert.equal(decodeRoute(`#${view}`, funnel).view, view);
  assert.equal(decodeRoute("#deals-lanes-enterprise", funnel).view, "deals");
});

test("the Overview writes an empty address; the Funnel at rest writes its word, and otherwise as before", () => {
  const rest = decodeRoute("#funnel", funnel);
  assert.equal(encodeRoute({ ...rest, view: "overview" }, funnel), "");
  assert.equal(encodeRoute(rest, funnel), "funnel");
  const busy = decodeRoute("#lanes-enterprise-todate", funnel);
  assert.equal(encodeRoute(busy, funnel), encodeHash(busy, funnel));
  assert.equal(encodeRoute({ ...rest, view: "deals" }, funnel), "deals");
  assert.deepEqual(decodeRoute(`#${encodeRoute(busy, funnel)}`, funnel), busy);
  assert.deepEqual(decodeRoute(`#${encodeRoute(rest, funnel)}`, funnel), rest);
});

test("an open deal is a word of the address, on any page", () => {
  const id = "006sy0000003244";
  for (const hash of [`#deals-deal-${id}`, `#deals-won-sort-closed-desc-deal-${id}`, `#lanes-enterprise-cell-enterprise-bookings-deal-${id}`, `#overview-deal-${id}`, `#deal-${id}`]) {
    const state = decodeRoute(hash, funnel);
    assert.equal(state.deal, id, hash);
    assert.equal(encodeRoute(state, funnel), hash.slice(1), hash);
  }
  assert.equal(decodeRoute("#overview-deal-x", funnel).view, "overview");
  assert.equal(decodeRoute("#deals-deal-x", funnel).view, "deals");
  assert.ok(!decodeRoute("#deals", funnel).deal);
  assert.equal(encodeRoute({ ...decodeRoute("#overview", funnel) }, funnel), "");
});

test("a deal word does not swallow, or get swallowed by, the words around it", () => {
  const state = decodeRoute("#deals-open-find-0062-stage-proposal-deal-006sy0000003244", funnel);
  assert.equal(state.deals.filters.q, "0062");
  assert.deepEqual(state.deals.filters.stage, ["proposal"]);
  assert.equal(state.deal, "006sy0000003244");
  assert.ok(!decodeRoute("#deals-deal", funnel).deal);
});

test("the Pipeline page opens on Build; its links, and every older one, keep their tab", () => {
  const tab = (hash) => decodeRoute(hash, funnel).deals.tab;
  assert.deepEqual(["#deals", "#deals-lanes-enterprise", "#deals-build"].map(tab), ["build", "build", "build"]);
  assert.deepEqual(["#deals-open", "#deals-segment-smb", "#deals-stage-proposal", "#deals-find-0062", "#deals-open-find-0062-stage-proposal"].map(tab), Array(5).fill("open"));
  assert.deepEqual(["#deals-won", "#deals-closed-202502", "#deals-won-sort-closed-desc"].map(tab), Array(3).fill("closed"));
  for (const hash of ["deals", "deals-open", "deals-won", "deals-build-measure-count-stack-source-week-20250630-filter-segment-smb", "deals-sort-age-desc-filter-segment-smb", "deals-filter-segment-smb"]) {
    assert.equal(encodeRoute(decodeRoute(`#${hash}`, funnel), funnel), hash, hash);
  }
  assert.equal(encodeRoute(decodeRoute("#deals-segment-smb-sort-age-desc", funnel), funnel), "deals-sort-age-desc-filter-segment-smb"); // an older Open link's segment word is the page filter, too
  // an older Build link's segment word is the page filter now, and says so when written again
  assert.equal(encodeRoute(decodeRoute("#deals-build-segment-smb", funnel), funnel), "deals-filter-segment-smb");
  assert.equal(encodeRoute(decodeRoute("#deals-build-measure-count-stack-source-week-20250630-segment-smb", funnel), funnel), "deals-build-measure-count-stack-source-week-20250630-filter-segment-smb");
  assert.equal(encodeRoute(decodeRoute("#deals-measure-count", funnel), funnel), "deals-build-measure-count");
});

test("the Overview carries the filter in the same words the Funnel uses, so a link reads the same on either page", () => {
  const filters = { segment: ["Enterprise"], source_group: ["Marketing", "Sales"], source: ["Paid"] };
  const words = "filter-segment-enterprise-group-marketing+sales-source-paid";
  const onOverview = { ...decodeRoute("#funnel", funnel), view: "overview", filters };
  assert.equal(encodeRoute(onOverview, funnel), `overview-${words}`);
  const back = decodeRoute(`#overview-${words}`, funnel);
  assert.equal(back.view, "overview");
  assert.deepEqual(back.filters, filters);
  assert.equal(encodeRoute({ ...onOverview, view: "funnel" }, funnel).includes(words), true);
  assert.deepEqual(decodeRoute(`#${words}`, funnel).filters, filters, "the same words on the Funnel");
  assert.equal(encodeRoute({ ...onOverview, deal: "abc" }, funnel), `overview-${words}-deal-abc`);
  assert.equal(decodeRoute(`#overview-${words}-deal-abc`, funnel).deal, "abc");
  assert.equal(encodeRoute({ ...onOverview, filters: {} }, funnel), "", "no filter: the empty address, as before");
  assert.deepEqual(decodeRoute("#overview-filter-segment-nobody", funnel).filters, {}, "an unknown value is ignored");
});

test("Month grain links round-trip, and a month word alone opens Build in months", () => {
  for (const hash of ["deals-build-grain-month", "deals-build-measure-count-grain-month-month-202504", "deals-build-grain-month-month-202504-filter-segment-smb"]) {
    assert.equal(encodeRoute(decodeRoute(`#${hash}`, funnel), funnel), hash, hash);
  }
  assert.equal(encodeRoute(decodeRoute("#deals-month-202504", funnel), funnel), "deals-build-grain-month-month-202504");
});

test("the Opportunity flow's dollars measure is the word flow-dollars on the Funnel; deals is the default and writes nothing", () => {
  const rest = decodeRoute("#funnel", funnel);
  assert.equal(rest.flow ?? "count", "count");
  assert.equal(encodeRoute(rest, funnel), "funnel");
  assert.equal(encodeRoute({ ...rest, flow: "dollars" }, funnel), "flow-dollars");
  const busy = decodeRoute("#lanes-enterprise-flow-dollars-filter-segment-smb-period-q2", funnel);
  assert.equal(busy.flow, "dollars");
  assert.deepEqual(busy.filters, { segment: ["SMB"] });
  assert.deepEqual(decodeRoute(`#${encodeRoute(busy, funnel)}`, funnel), busy);
  assert.equal(decodeRoute("#flow-dollars-cell-enterprise-bookings", funnel).cell.stage, "bookings");
  assert.equal(decodeRoute("#flow-sideways", funnel).flow ?? "count", "count");
  assert.equal(encodeRoute({ ...busy, view: "deals" }, funnel).includes("flow"), false, "no other page carries it");
});

test("an address from the old weekly card still opens the Overview, with nothing else in it", () => {
  const state = decodeRoute("#overview-week-2025-02-09", funnel);
  assert.equal(state.view, "overview");
  assert.ok(!state.deal && !state.cell, "no deal and no cell open");
});

test("only a change of page sends the reader back to the top", () => {
  const at = (hash) => decodeRoute(hash, funnel);
  assert.equal(changesView(at(""), at("#deals")), true);
  assert.equal(changesView(at("#deals"), at("#funnel")), true);
  assert.equal(changesView(at("#assumptions"), at("")), true);
  assert.equal(changesView(at("#deals"), at("#deals-lanes-enterprise")), false, "a filter stays put");
  assert.equal(changesView(at("#funnel"), at("#funnel-cell-total-bookings")), false, "a drawer stays put");
  assert.equal(changesView(at(""), at("#overview")), false, "the same page by another address");
  assert.equal(changesView(null, at("")), false, "nothing to leave on the first draw");
});

test("the Opportunity flow's closed basis is the word pair basis-closed on the Funnel, beside flow-dollars; created writes nothing", () => {
  const rest = decodeRoute("#funnel", funnel);
  assert.equal(rest.basis ?? "created", "created");
  assert.equal(encodeRoute({ ...rest, basis: "closed" }, funnel), "basis-closed");
  assert.equal(encodeRoute({ ...rest, basis: "closed", flow: "dollars" }, funnel), "flow-dollars-basis-closed");
  for (const hash of ["basis-closed", "flow-dollars-basis-closed", "basis-closed-flow-dollars", "lanes-enterprise-basis-closed-filter-segment-smb-period-q2"]) {
    const state = decodeRoute(`#${hash}`, funnel);
    assert.equal(state.basis, "closed", hash);
    assert.equal(state.view, "funnel");
    assert.deepEqual(decodeRoute(`#${encodeRoute(state, funnel)}`, funnel), state, hash);
  }
  assert.equal(decodeRoute("#basis-closed-flow-dollars", funnel).flow, "dollars");
  assert.equal(decodeRoute("#basis-sideways", funnel).basis ?? "created", "created");
  assert.equal(encodeRoute({ ...decodeRoute("#basis-closed", funnel), view: "deals" }, funnel).includes("closed"), false, "no other page carries it");
});

test("basis-closed (Funnel) and basis-evaluation (Pipeline Build) each read only their own", () => {
  const funnelPage = decodeRoute("#basis-evaluation", funnel);
  assert.equal(funnelPage.view, "funnel");
  assert.equal(funnelPage.basis ?? "created", "created");
  assert.equal(funnelPage.deals.basis, "created");
  const build = decodeRoute("#deals-build-basis-evaluation", funnel);
  assert.equal(build.deals.basis, "evaluation");
  assert.equal(build.basis ?? "created", "created");
  assert.equal(encodeRoute(build, funnel), "deals-build-basis-evaluation");
  const stray = decodeRoute("#deals-build-basis-closed", funnel);
  assert.equal(stray.basis ?? "created", "created");
  assert.equal(stray.deals.basis, "created");
});

test("an open flow drawer is the word pair drill-<figure> on the Funnel, round trips with the period, basis and filters, and rests as nothing", () => {
  const rest = decodeRoute("#funnel", funnel);
  assert.equal(rest.drill ?? null, null);
  assert.equal(encodeRoute({ ...rest, drill: "stageproposallost" }, funnel), "drill-stageproposallost");
  assert.equal(encodeRoute({ ...rest, basis: "closed", period: "q2", drill: "won" }, funnel), "period-q2-basis-closed-drill-won");
  for (const hash of ["drill-won", "drill-tilecreated-period-q2", "period-q2-basis-closed-drill-sourcebdroutbound-filter-segment-smb", "lanes-enterprise-drill-stagediscoveryopen-deal-006sy0000000001", "drill-sourcemarketing-deal-006sy0000000001"]) {
    const state = decodeRoute(`#${hash}`, funnel);
    assert.equal(state.view, "funnel", hash);
    assert.ok(state.drill, hash);
    assert.deepEqual(decodeRoute(`#${encodeRoute(state, funnel)}`, funnel), state, hash);
  }
  assert.equal(decodeRoute("#drill-won-deal-006sy0000000001", funnel).deal, "006sy0000000001", "a deal opened over the drawer keeps both");
  assert.equal(decodeRoute("#drill-stageproposallost-basis-closed", funnel).basis, "closed", "the word before another word stops at it");
  assert.equal(encodeRoute({ ...decodeRoute("#drill-won", funnel), view: "deals" }, funnel).includes("drill"), false, "no other page carries it");
});

test("a new week or month on the Build tab pulls the reader to the Created deals card; clearing it, or any other change, does not", () => {
  const at = (hash) => decodeRoute(hash, funnel);
  const rest = at("#deals");
  const wk = (d) => ({ ...rest, deals: { ...rest.deals, ...d } });
  assert.equal(pullsTo(rest, wk({ week: "20250630" })), "created-deals");
  assert.equal(pullsTo(wk({ week: "20250630" }), wk({ week: "20250623" })), "created-deals", "another week");
  assert.equal(pullsTo(wk({ grain: "month" }), wk({ grain: "month", month: "202506" })), "created-deals", "a month");
  assert.equal(pullsTo(wk({ week: "20250630" }), wk({ grain: "month", month: "202506" })), "created-deals", "a Creation pace row, from a week");
  assert.equal(pullsTo(wk({ week: "20250630" }), rest), null, "Clear week");
  assert.equal(pullsTo(wk({ week: "20250630" }), wk({ week: "20250630", measure: "count" })), null, "the same week under another measure");
  assert.equal(pullsTo(wk({ week: "20250630" }), wk({ week: "20250630", filters: { ...rest.deals.filters, status: ["open"] } })), null, "the table's own filter");
  assert.equal(pullsTo(wk({ week: "20250630" }), wk({ week: "20250630", sort: { key: "today", dir: "asc" } })), null, "the table's own sort");
  assert.equal(pullsTo(rest, { ...rest, filters: { segment: ["smb"] } }), null, "the page filter");
  assert.equal(pullsTo(wk({ week: "20250630" }), { ...wk({ week: "20250630" }), cell: null, period: "q2" }), null);
});

test("a link or a first draw that carries a selection lands on its table; one that carries none starts at the top", () => {
  const at = (hash) => decodeRoute(hash, funnel);
  const week = encodeRoute({ ...at("#deals"), deals: { ...at("#deals").deals, week: "20250630" } }, funnel);
  assert.equal(pullsTo(null, at(`#${week}`)), "created-deals", "a deep link to a week");
  assert.equal(pullsTo(at(""), at(`#${week}`)), "created-deals", "from another page");
  assert.equal(pullsTo(null, at("#deals")), null, "a first draw with nothing selected");
  assert.equal(pullsTo(at(""), at("#deals")), null);
  const stage = encodeRoute({ ...at("#deals"), view: "deals", deals: { ...emptyDeals(), tab: "open", filters: { ...emptyFilters(), stage: ["evaluation"] } } }, funnel);
  assert.equal(pullsTo(at("#funnel"), at(`#${stage}`)), "deals-table", "the Funnel's stage link into the Open table");
  assert.equal(pullsTo(null, at(`#${stage}`)), "deals-table");
  assert.equal(pullsTo(at("#funnel"), at("#deals-closed")), null, "a link that narrows nothing");
  assert.equal(pullsTo(at("#deals-open-find-0062"), at("#deals-open-find-0063")), null, "typing in the table's search");
  assert.equal(pullsTo(at("#deals-open-find-0062"), at("#deals-closed-find-0062")), null, "a tab switch keeps its filters and stays put");
  assert.equal(pullsTo(at("#funnel"), at("#assumptions")), null);
});

// ---- the segment tab and the open drawers ------------------------------------------------------------------------------

const COMPANIES = JSON.parse(readFileSync(new URL("./data/companies.json", import.meta.url)));
const docs = (COMPANIES.companies ?? COMPANIES).map((c) => JSON.parse(readFileSync(new URL(`./data/${c.file}`, import.meta.url))));
const trip = (state) => decodeRoute(`#${encodeRoute(state, funnel)}`, funnel);

test("a segment tab of Plan assumptions is a word of the address; Overall is the page at rest", () => {
  const rest = decodeRoute("#assumptions", funnel);
  assert.equal(tabOf(rest), "Total");
  assert.equal(encodeRoute({ ...rest, segment: "Total" }, funnel), "assumptions");
  const mm = { ...rest, segment: "Mid-Market" };
  assert.equal(encodeRoute(mm, funnel), "assumptions-tab-midmarket");
  assert.equal(tabOf(trip(mm)), "Mid-Market");
  assert.equal(tabOf(decodeRoute("#assumptions-tab-nonsense", funnel)), "Total");
});

test("a filter on one segment opens that segment's tab, and another tab can still be chosen", () => {
  const ent = decodeRoute("#assumptions-filter-segment-enterprise", funnel);
  assert.equal(tabOf(ent), "Enterprise");
  assert.equal(encodeRoute(ent, funnel), "assumptions-filter-segment-enterprise");
  for (const segment of ["Total", "SMB"]) {
    const s = trip({ ...ent, segment });
    assert.equal(tabOf(s), segment);
    assert.deepEqual(s.filters, ent.filters, "the filter stays for the other pages");
  }
  assert.equal(tabOf(decodeRoute("#assumptions-filter-segment-enterprise+smb", funnel)), "Total", "two segments have no tab of their own");
  assert.equal(tabOf(decodeRoute("#assumptions-filter-source-paid", funnel)), "Total");
});

test("every assumption a page can open round-trips, over a tab, a filter, a deal and the Funnel's own words", () => {
  for (const doc of docs) {
    const ids = [...new Set([...Object.keys(doc.evidence_by_item), ...Object.keys(doc.scenario_by_item ?? {})])];
    assert.ok(ids.length > 20);
    for (const id of ids) {
      for (const from of ["#assumptions", "#assumptions-tab-smb-filter-segment-enterprise", "#assumptions-deal-006sy0000003244", "#lanes-enterprise-cell-enterprise-bookings-todate", "#funnel", "#deals-won-sort-closed-desc"]) {
        const state = { ...decodeRoute(from, funnel), item: id };
        const back = trip(state);
        assert.equal(itemOf(doc, back.item), id, `${from} ${encodeRoute(state, funnel)}`);
        assert.deepEqual({ ...back, item: null }, { ...state, item: null }, from);
      }
    }
  }
  assert.equal(itemOf(docs[0], "nonsense"), null);
  assert.equal(itemOf(docs[0], undefined), null);
  assert.ok(!("item" in decodeRoute("#assumptions", funnel)));
});

test("every drawer the Overview can open round-trips, with a deal beside it", () => {
  for (const doc of docs) {
    const ids = new Set([...overviewHtml(doc).matchAll(/data-ov="([^"]+)"/g)].map((m) => m[1]));
    assert.ok(ids.size > 30);
    for (const ov of ids) for (const from of ["#overview", "#overview-deal-006sy0000003244"]) {
      const state = { ...decodeRoute(from, funnel), ov };
      const hash = encodeRoute(state, funnel);
      assert.match(hash, /^[a-z0-9.~_+-]+$/, "a plain address");
      assert.deepEqual(decodeRoute(`#${hash}`, funnel), state, hash);
    }
  }
});

test("a drawer belongs to its page: the Overview's never reaches another page's address, nor a tab the Overview's", () => {
  const s = { ...decodeRoute("#overview", funnel), ov: "wf:booked", segment: "SMB" };
  assert.equal(encodeRoute({ ...s, view: "assumptions" }, funnel), "assumptions-tab-smb");
  assert.equal(encodeRoute({ ...s, view: "funnel" }, funnel), "funnel");
  assert.equal(encodeRoute({ ...s, ov: null }, funnel), "");
});

test("the screen keeps no drawer or tab outside the address, so Back and a shared link both reach them", () => {
  const src = readFileSync(new URL("./screen.js", import.meta.url), "utf8");
  assert.doesNotMatch(src, /ui\.(item|ov)\b/);
  const body = (name) => src.slice(src.indexOf(`\n  ${name}(el) {`), src.indexOf("\n  },", src.indexOf(`\n  ${name}(el) {`)));
  for (const name of ["ov", "item", "segment"]) assert.match(body(name), /\bgo\(\{/, name);
  assert.match(src, /href: \(view\) => `#\$\{encodeRoute\(\{ \.\.\.state, view, cell: null, deal: null, drill: null, item: null, ov: null \}/, "a page link closes what is open");
});

test("opening another figure's drawer puts an open assumption away, so the drawer asked for is the one on show", () => {
  const src = readFileSync(new URL("./screen.js", import.meta.url), "utf8");
  const body = (name) => src.slice(src.indexOf(`\n  ${name}(el) {`), src.indexOf("\n  },", src.indexOf(`\n  ${name}(el) {`)));
  for (const name of ["cell", "openlane", "flowdrill", "assump", "dealsegment"]) assert.match(body(name), /item: null/, name);
});

test("a filtered Overview opens no drawer: its drawers hold company figures", () => {
  assert.equal(decodeRoute("#overview-show-tile.booked-filter-segment-enterprise", funnel).ov ?? null, null);
  assert.equal(decodeRoute("#overview-show-tile.booked", funnel).ov, "tile:booked");
});

test("whatever opens a drawer puts away the deal over it, and another segment's tab closes the assumption", () => {
  const src = readFileSync(new URL("./screen.js", import.meta.url), "utf8");
  const body = (name) => src.slice(src.indexOf(`\n  ${name}(el) {`), src.indexOf("\n  },", src.indexOf(`\n  ${name}(el) {`)));
  for (const name of ["cell", "openlane", "flowdrill", "ov", "item", "segment"]) {
    assert.match(body(name), /leaveDeal\(\)/, name);
    assert.match(body(name), /deal: null/, name);
  }
  assert.match(body("segment"), /item: null/);
});
