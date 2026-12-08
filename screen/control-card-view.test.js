// The Funnel's one control card: period pills and the filter bar on one row, the row splits and the table tools on the next.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { controlCardHtml } from "./control-card-view.js";
import { resolvePeriod, periodList } from "./period-model.js";
import { decodeRoute, encodeRoute } from "./route.js";

const funnel = JSON.parse(readFileSync(new URL("./data/demand_limited_1.json", import.meta.url))).funnel;
const card = (id, menu = null, filters = {}) => controlCardHtml({ funnel, period: resolvePeriod(funnel.window, id), filters, menu, search: "", splits: "<i>SPLITS</i>", tools: "<i>TOOLS</i>" });
const pills = (html) => [...html.matchAll(/<button type="button"[^>]*data-key="(?:pill|fbtn:period)[^>]*aria-pressed="(true|false)"[^>]*>([^<]*)/g)].map((m) => [m[2].trim(), m[1]]);

test("one card in the filter card's look, two rows with the splits and tools in the second", () => {
  const html = card("full");
  assert.ok(html.startsWith('<section class="ov-card ov-filter ctl">'));
  assert.equal([...html.matchAll(/class="ctl-row/g)].length, 2);
  const [one, two] = html.split(/(?=<div class="ctl-row)/).slice(1);
  assert.ok(one.includes('<span class="label">Period</span>') && one.includes('<span class="label">Filter</span>') && one.includes("Add filter"));
  assert.ok(two.includes("<i>SPLITS</i>") && two.includes("<i>TOOLS</i>"));
  assert.ok(!html.includes("As of"), "no As of control");
});

test("four pills in order; the selected one has aria-pressed, per kind of period", () => {
  const names = (id) => pills(card(id));
  assert.deepEqual(names("todate"), [["Year to date", "true"], ["Full year", "false"], ["Quarter", "false"], ["Month", "false"]]);
  assert.deepEqual(names("full"), [["Year to date", "false"], ["Full year", "true"], ["Quarter", "false"], ["Month", "false"]]);
  assert.deepEqual(names("q2"), [["Year to date", "false"], ["Full year", "false"], ["Q2", "true"], ["Month", "false"]]);
  const month = periodList(funnel.window).find((p) => p.kind === "month");
  assert.deepEqual(names(month.id), [["Year to date", "false"], ["Full year", "false"], ["Quarter", "false"], [month.name, "true"]]);
});

test("the first two pills choose directly; the other two open menus", () => {
  const html = card("full");
  assert.match(html, /<button type="button" data-action="period" data-value="todate" data-key="pill:todate" aria-pressed="false">Year to date<\/button>/);
  assert.match(html, /data-action="period" data-value="full" data-key="pill:full" aria-pressed="true">Full year</);
  for (const kind of ["quarter", "month"]) assert.match(html, new RegExp(`data-action="pmenu" data-menu="${kind}" data-key="fbtn:period:${kind}" aria-haspopup="menu" aria-expanded="false"`));
  assert.ok(!html.includes('role="menu"'), "no menu while closed");
});

test("the quarter menu lists Q1 to Q4, the month menu the twelve fiscal months, with the labels the old menu had", () => {
  const q = card("q2", "period:quarter");
  assert.match(q, /aria-expanded="true"/);
  const qs = [...q.matchAll(/data-action="period" data-value="(q\d)"[^>]*aria-checked="(true|false)"|aria-checked="(true|false)" data-action="period" data-value="(q\d)"/g)];
  assert.equal(qs.length, 4);
  const all = periodList(funnel.window);
  const q2 = all.find((p) => p.id === "q2");
  assert.ok(q.includes(`<b>Q2</b><span>${q2.dates}${q2.flag ? ", " + q2.flag : ""}</span>`));
  assert.match(q, /role="menuitemradio" aria-checked="true" data-action="period" data-value="q2"/);
  assert.ok(q.includes('aria-label="Fiscal quarter"') && !q.includes('data-value="q5"'));
  const m = card("full", "period:month");
  const months = all.filter((p) => p.kind === "month");
  assert.equal(months.length, 12);
  for (const p of months) assert.ok(m.includes(`data-action="period" data-value="${p.id}"`) && m.includes(`<b>${p.name}</b><span>${p.hasAhead ? "forecast" : ""}</span>`), p.id);
  assert.ok(!m.includes('data-value="q1"'), "only one menu at a time");
});

test("the period's dates stay as muted text after the pills", () => {
  const p = resolvePeriod(funnel.window, "full");
  assert.ok(card("full").includes(`<span class="ov-sub pnote">${p.dates}, ${p.flag}</span>`));
  const m = periodList(funnel.window).find((x) => x.kind === "month" && x.hasAhead);
  assert.ok(card(m.id).includes('<span class="ov-sub pnote">forecast</span>'));
});

test("the top bar no longer carries the period menu, and no other page ever showed it", () => {
  const src = readFileSync(new URL("./screen.js", import.meta.url), "utf8");
  const bar = src.slice(src.indexOf("function renderTopbar"), src.indexOf("const GRIP"));
  assert.ok(!bar.includes("periodControl") && !bar.includes("pbtn"));
  assert.ok(src.includes("controlCardHtml("));
});

test("the hash still decodes to the same period and encodes back the same", () => {
  for (const [hash, id] of [["#todate", "todate"], ["#period-q2", "q2"], ["#period-202504", "202504"], ["", "full"]]) {
    const s = decodeRoute(hash, funnel);
    assert.equal(s.period, id, hash);
    assert.equal(`#${encodeRoute(s, funnel)}`.replace(/^#$/, ""), hash, hash);
  }
});

test("a row split's move arrows: none for a lone chip, no left on the first, no right on the last", async () => {
  const { nudgeHtml } = await import("./control-card-view.js");
  const left = 'data-nudge="-1"';
  const right = 'data-nudge="1"';
  assert.equal(nudgeHtml(0, 1), "", "one chip has nowhere to go");
  const first = nudgeHtml(0, 3);
  assert.ok(!first.includes(left) && first.includes(right));
  const mid = nudgeHtml(1, 3);
  assert.ok(mid.includes(left) && mid.includes(right));
  const end = nudgeHtml(2, 3);
  assert.ok(end.includes(left) && !end.includes(right));
  assert.ok(mid.startsWith('<span class="nudge" aria-hidden="true">'));
});

test("the columns toggle says what a click does, as a label", async () => {
  const { columnsToggleLabel } = await import("./control-card-view.js");
  assert.equal(columnsToggleLabel({ all: false, fewer: 6, total: 8 }), "Show all 8 columns");
  assert.equal(columnsToggleLabel({ all: true, fewer: 6, total: 8 }), "Show 6 columns");
});
