// Plan assumptions drawers that chart a month a column over a table of months: a column marks its month, and the table row with it.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { ui, drawerModel, drawerHtml } from "./drawer.js";

const doc = JSON.parse(readFileSync(new URL("./data/demand_limited_1.json", import.meta.url)));
const html = (id) => {
  const drawer = { kind: "item", id };
  const model = drawerModel(doc, doc.funnel, drawer, {});
  return { model, html: model ? drawerHtml(drawer, model) : "" };
};
const byMonth = new Set(["team_month", "month"]);
const items = Object.keys(doc.evidence_by_item).map((id) => ({ id, ...html(id) })).filter((d) => d.model?.rowsKind);
const count = (h, re) => [...h.matchAll(re)].length;

test("team_month and month drawers: one pressed-state button a month column and one row a month", () => {
  const picks = items.filter((d) => byMonth.has(d.model.rowsKind));
  assert.ok(picks.length >= 2, "both kinds are in the data");
  for (const d of picks) {
    const n = d.model.chart.months.length;
    assert.equal(count(d.html, /<button type="button" class="mc-col[^"]*" data-action="pickmonth"/g), n, d.id);
    assert.equal(count(d.html, /data-month-row="/g), d.model.table.rows.length, d.id);
    assert.ok(!d.html.includes('class="deal sel"') && !d.html.includes('aria-pressed="true" title'), `${d.id}: nothing chosen yet`);
  }
});

test("a chosen month presses its column and marks its row; the other kinds have neither", () => {
  const d = items.find((x) => byMonth.has(x.model.rowsKind));
  const month = d.model.chart.months[1].month;
  ui.month = month;
  try {
    const h = html(d.id).html;
    assert.match(h, new RegExp(`data-action="pickmonth" data-month="${month}" data-key="pm:${month}" aria-pressed="true"`));
    assert.equal(count(h, /data-action="pickmonth"[^>]*aria-pressed="true"/g), 1);
    assert.equal(count(h, /class="deal sel"/g), 1);
    assert.match(h, new RegExp(`class="deal sel" data-month-row="${month}"`));
  } finally {
    ui.month = null;
  }
  for (const o of items.filter((x) => !byMonth.has(x.model.rowsKind))) assert.ok(!o.html.includes("pickmonth") && !o.html.includes("data-month-row"), o.id);
});

test("the pick action is in the click table", () => {
  const src = readFileSync(new URL("./screen.js", import.meta.url), "utf8");
  assert.match(src, /^  pickmonth\(el\) \{/m);
});
