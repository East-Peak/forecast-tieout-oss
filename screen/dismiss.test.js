// Putting a drawer or a menu away, and where focus and history go next. Pure rules; screen.js applies them.
import { test } from "node:test";
import assert from "node:assert/strict";
import { menuFocusKey, dealEntries } from "./dismiss.js";

test("Escape on a table's menu puts focus on that table's own button, never on a button of another menu", () => {
  assert.deepEqual(menuFocusKey("page:status"), { key: "fbtn:page:status", fallback: null });
  assert.deepEqual(menuFocusKey("page:amount"), { key: "fbtn:page:amount", fallback: null });
  assert.deepEqual(menuFocusKey("drawer:month"), { key: "fbtn:drawer:month", fallback: null });
});

test("the page filter's menus: the chip's button, else the Add filter button; Add split and the pickers have their own", () => {
  assert.deepEqual(menuFocusKey("fv:segment"), { key: "fbtn:fv:segment", fallback: "fbtn:addfilter" });
  assert.deepEqual(menuFocusKey("addfilter"), { key: "fbtn:addfilter", fallback: null });
  assert.deepEqual(menuFocusKey("addsplit"), { key: "fbtn:addsplit", fallback: null });
  assert.deepEqual(menuFocusKey("company"), { key: "fbtn:company", fallback: null });
  assert.deepEqual(menuFocusKey("period:year"), { key: "fbtn:period:year", fallback: null });
});

test("a deal opened from a deal is a new history entry: Back returns to the first deal, which the link back names", () => {
  const first = dealEntries({ switching: true, title: "OPP-0001", from: { title: "Forecast, Total" } });
  assert.equal(first.replace, false);
  assert.deepEqual(first.leaving, { from: { title: "Forecast, Total" } }, "the deal left keeps what it was opened from");
  assert.deepEqual(first.from, { title: "OPP-0001" });
});

test("a deal opened from a page table or a drawer: the entry left remembers no deal; the drawer's title is the link back", () => {
  assert.deepEqual(dealEntries({ switching: false, title: "Forecast, Total", from: null }), { replace: false, leaving: { from: null }, from: { title: "Forecast, Total" } });
  assert.deepEqual(dealEntries({ switching: false, title: undefined, from: null }), { replace: false, leaving: { from: null }, from: null });
});
