// The filter bar as markup: one bar for the Funnel and the Overview, so a filter reads the same on both.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { filterBarHtml } from "./filter-bar-view.js";

const funnel = JSON.parse(readFileSync(new URL("./data/demand_limited_1.json", import.meta.url))).funnel;
const bar = (filters = {}, ui = {}) => filterBarHtml({ funnel, filters, menu: ui.menu ?? null, search: ui.search ?? "" });

test("no filter: the label and the Add filter button, and nothing to clear", () => {
  const html = bar();
  assert.ok(html.startsWith('<div class="pfilter"><span class="label">Filter</span>'));
  assert.match(html, /<button type="button" class="addsplit" data-action="addfiltermenu" data-key="fbtn:addfilter" aria-haspopup="menu" aria-expanded="false">/);
  assert.ok(!html.includes("fchip") && !html.includes("clearfilters") && !html.includes("fmenu"));
});

test("a filter is a removable chip whose label opens its checklist, and Clear filters appears", () => {
  const html = bar({ segment: ["Enterprise"], source: ["Unknown"] }, { menu: "fv:segment" });
  assert.ok(html.includes(">Segment: Enterprise</button>") && html.includes(">Source: No source recorded</button>"));
  assert.equal([...html.matchAll(/class="chip has-x fchip"/g)].length, 2);
  assert.match(html, /data-action="fremove" data-dim="segment"/);
  assert.match(html, /data-action="clearfilters"[^>]*>Clear filters</);
  assert.match(html, /<input type="checkbox" data-action="fvtoggle" data-dim="segment" data-value="Enterprise"[^>]* checked>/);
  assert.ok(html.includes('data-value="SMB" data-key="fopt:segment:SMB">'), "unchecked values stay unchecked");
});

test("the Add filter menu names the three dimensions; picking one shows its values, with a search past eight values", () => {
  const menu = bar({}, { menu: "addfilter" });
  for (const name of ["Segment", "Source group", "Source"]) assert.ok(menu.includes(`<b>${name}</b>`), name);
  assert.ok(menu.includes("<span>3 values</span>") && menu.includes("<span>8 values</span>"));
  const sources = bar({}, { menu: "fv:source" });
  assert.ok(sources.includes("No source recorded") && sources.includes("Checked values only"));
  assert.ok(!sources.includes("fsearch"), "eight values need no search");
  const many = structuredClone(funnel);
  many.rows.push(...["A", "B"].map((x) => ({ ...many.rows.find((r) => r.level === "source"), id: `x${x}`, label: `Extra ${x}`, parent: many.rows.find((r) => r.level === "source").parent })));
  assert.ok(filterBarHtml({ funnel: many, filters: {}, menu: "fv:source", search: "" }).includes('class="fsearch"'), "more than eight do");
  assert.ok(!bar({}, { menu: "fv:source", search: "pa" }).includes('data-value="Events"'), "the search narrows the list");
});
