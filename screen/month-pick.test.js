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
  for (const o of items.filter((x) => !byMonth.has(x.model.rowsKind) && x.model.rowsKind !== "monthly_flow")) assert.ok(!o.html.includes("pickmonth") && !o.html.includes("data-month-row"), o.id);
});

test("monthly_flow drawers: one pressed-state button a month column, no month rows (its table is by source)", () => {
  const flows = items.filter((d) => d.model.rowsKind === "monthly_flow");
  assert.ok(flows.length >= 1);
  for (const d of flows) {
    assert.equal(d.model.chart.pick, true, d.id);
    const n = d.model.chart.months.length;
    assert.equal(count(d.html, /<button type="button" class="mc-col[^"]*" data-action="pickmonth"/g), n, d.id);
    assert.ok(!d.html.includes("data-month-row") && count(d.html, /data-action="pickmonth"[^>]*aria-pressed="true"/g) === 0, `${d.id}: nothing chosen yet`);
    const month = d.model.chart.months[1].month;
    ui.month = month;
    try {
      const h = html(d.id).html;
      assert.match(h, new RegExp(`data-action="pickmonth" data-month="${month}" data-key="pm:${month}" aria-pressed="true"`));
      assert.equal(count(h, /data-action="pickmonth"[^>]*aria-pressed="true"/g), 1);
      assert.ok(!h.includes("data-month-row") && !h.includes('class="deal sel"'), d.id);
    } finally {
      ui.month = null;
    }
  }
});

test("monthly_flow: each month's readout is its column's own figures", () => {
  for (const d of items.filter((x) => x.model.rowsKind === "monthly_flow")) {
    for (const m of d.model.chart.months) {
      const r = m.readout;
      assert.equal(r.label, m.title.split(":")[0], d.id);
      assert.equal(r.mqls, m.bars[0].value, d.id);
      assert.equal(r.opps, m.bars[1].value, d.id);
      assert.equal(r.outside, m.faded, d.id);
      assert.equal(r.conversion, r.mqls === 0 ? "\u2013" : `${((100 * r.opps) / r.mqls).toFixed(1)}%`, d.id);
      assert.ok(m.title.includes(`${r.mqls.toLocaleString("en-US")} MQLs`), d.id);
    }
  }
});

test("monthly_flow: the readout shows under the legend only for a picked month", () => {
  const d = items.find((x) => x.model.rowsKind === "monthly_flow");
  assert.ok(!d.html.includes('class="mc-readout"'));
  const m = d.model.chart.months.find((x) => x.faded) ?? d.model.chart.months[1];
  ui.month = m.month;
  try {
    const h = html(d.id).html;
    assert.equal(count(h, /class="mc-readout"/g), 1);
    const r = h.slice(h.indexOf('class="mc-readout"'));
    assert.ok(h.indexOf('class="mc-readout"') > h.indexOf('class="key mc-key"'));
    assert.match(r, new RegExp(`<b>${m.readout.label}</b>`));
    assert.match(r, />MQLs<\/span> <b>/);
    assert.ok(r.includes("Opportunities created") && r.includes("Conversion") && r.includes(m.readout.conversion));
    assert.equal(r.slice(0, r.indexOf("</div>")).includes("outside window"), m.faded);
  } finally {
    ui.month = null;
  }
});

test("the pick action is in the click table", () => {
  const src = readFileSync(new URL("./screen.js", import.meta.url), "utf8");
  assert.match(src, /^  pickmonth\(el\) \{/m);
});
