// The total row under the page's deal tables: the count and the sum of each additive money column, over the rows the table's
// own filters leave (all of them, not just the ones painted). Pure, then as markup.
import { test } from "node:test";
import assert from "node:assert/strict";
import { docs } from "./drawer-sweep.js";
import { ui, renderTable } from "./drawer.js";
import { arrangeTable, cellDrawer, fmtDollars } from "./model.js";
import { createdDeals } from "./created-deals-model.js";
import { pipelineBuild } from "./pipeline-build-model.js";
import { universe } from "./filter-model.js";
import { emptyDeals, emptyFilters } from "./deals-model.js";

const sum = (xs) => xs.reduce((a, b) => a + b, 0);
const arrange = (table, filters = emptyFilters(), limit = 0) => arrangeTable(table, { filters, limit });

for (const { label, doc } of docs) {
  const u = universe(doc.funnel);
  const page = { segment: [u.values.segment[0]] };
  const week = pipelineBuild(doc, {}).columns.find((c) => c.count > 2)?.week;
  const tables = {
    "Created deals, the whole range": createdDeals(doc, {}).table,
    "Created deals, one week": createdDeals(doc, { week }).table,
    "Created deals, under a page filter": createdDeals(doc, { selection: page }).table,
    "Created deals, month grain": createdDeals(doc, { grain: "month" }).table,
    "Open": cellDrawer(doc, "Total", "forecast", { segmentColumn: true, filters: {} }).table,
    "Open, under a page filter": cellDrawer(doc, "Total", "forecast", { segmentColumn: true, filters: page }).table,
    "Closed won": cellDrawer(doc, "Total", "closed", { segmentColumn: true, filters: {} }).table,
    "Closed won, under a page filter": cellDrawer(doc, "Total", "closed", { segmentColumn: true, filters: page }).table,
  };

  for (const [name, table] of Object.entries(tables)) {
    const money = table.columns.filter((c) => c.sum).map((c) => c.key);
    const own = table.fields.map((f) => ({ ...emptyFilters(), [f.id]: [f.values[0]?.value] })); // each of the table's own filters, one at a time

    test(`${label}: ${name}: the count is the toolbar's, and each money column sums the rendered rows`, () => {
      assert.ok(money.length >= 1, "an additive column");
      for (const filters of [emptyFilters(), ...own]) {
        const a = arrange(table, filters);
        if (!a.rows.length) continue;
        assert.equal(a.foot.label, `${a.rows.length} ${a.rows.length === 1 ? table.noun[0] : table.noun[1]}`);
        assert.ok(a.total.line.startsWith(a.foot.label), a.total.line);
        for (const key of money) {
          const cents = sum(a.rows.map((r) => r.sort[key] ?? 0));
          assert.equal(a.foot.sums[key], cents, key);
          assert.equal(a.foot.text[key], fmtDollars(cents));
        }
        for (const c of table.columns.filter((x) => !x.sum)) assert.equal(a.foot.text[c.key], undefined, `${c.key} is not additive`);
      }
    });

    test(`${label}: ${name}: a cut-off table totals all its matching rows, and an empty one has no total`, () => {
      const all = arrange(table);
      const cut = arrange(table, emptyFilters(), 3);
      assert.deepEqual(cut.foot, all.foot);
      const none = arrange(table, { ...emptyFilters(), q: "no such deal" });
      assert.equal(none.foot, null);
    });
  }

  test(`${label}: the amount columns of each table`, () => {
    assert.deepEqual(tables["Created deals, one week"].columns.filter((c) => c.sum).map((c) => c.key), ["amount", "today"]);
    assert.deepEqual(tables.Open.columns.filter((c) => c.sum).map((c) => c.key), ["amount", "expected"]);
    assert.deepEqual(tables["Closed won"].columns.filter((c) => c.sum).map((c) => c.key), ["amount"]);
  });

  test(`${label}: Created deals' status column gets the tile's breakdown, over the same rows`, () => {
    const c = createdDeals(doc, { week });
    for (const filters of [emptyFilters(), { ...emptyFilters(), status: ["closed-lost"] }]) {
      const a = arrange(c.table, filters);
      const n = (s) => a.rows.filter((r) => r.tags.status === s).length;
      const deleted = n("Deleted");
      assert.equal(a.foot.status, `${n("Open")} open · ${n("Closed won")} won · ${n("Closed lost")} lost${deleted ? ` · ${deleted} deleted` : ""}`);
    }
    const tile = createdDeals(doc, { week }).figures[3];
    const whole = arrange(c.table).foot.status;
    assert.equal(whole, `${tile.value} · ${tile.note}`, "the tile's wording");
    assert.equal(arrange(tables.Open).foot.status, undefined);
  });

  test(`${label}: on the page the total row closes the table, after the rows and before Show all; a drawer's table has none`, () => {
    for (const scope of ["page", "drawer"]) {
      Object.assign(ui, { page: emptyDeals(), filters: {}, menu: null, fsearch: "", table: {} });
      const html = renderTable(tables["Created deals, the whole range"], scope);
      const feet = html.split('class="deal total"').length - 1;
      if (scope === "drawer") assert.equal(feet, 0);
      else {
        assert.equal(feet, 1);
        const a = arrange(tables["Created deals, the whole range"]);
        assert.ok(html.includes(`>${a.foot.label}<`));
        assert.ok(html.includes(`>${a.foot.text.amount}<`) && html.includes(`>${a.foot.text.today}<`));
        assert.ok(html.indexOf('class="deal total"') > html.lastIndexOf("data-deal-row"));
        assert.ok(html.indexOf('class="deal total"') < html.indexOf('data-action="showall"'), "the total is above the Show all link");
      }
    }
  });
}

test("the total row has its own class: the page's generic .foot (margins, a flex column) would knock its sums out of the columns", async () => {
  const { readFileSync } = await import("node:fs");
  const js = readFileSync(new URL("./drawer.js", import.meta.url), "utf8");
  const css = readFileSync(new URL("./detail.css", import.meta.url), "utf8");
  assert.match(js, /class="deal total"/);
  assert.doesNotMatch(js, /class="deal foot"/);
  assert.match(css, /\.deal\.total \{/);
});
