// The Funnel grid's column headers and its key: where the page says what "created" and the rates run from.
import { test } from "node:test";
import assert from "node:assert/strict";
import { headCellHtml, legendInfoHtml, STAGE_TIPS, SALES_ACCEPTANCE_NOTE } from "./funnel-grid-view.js";

const WIN_TIP = "Modeled: won share of resolved opportunities, from sales acceptance, adjusted for deals still open.";

test("the Opportunities created header says when an opportunity is created, on its hover", () => {
  const h = headCellHtml({ id: "opportunities_created", label: "Opportunities created" }, "");
  assert.equal(h, `<span title="Created when sales accepts the lead and an AE takes it.">Opportunities created</span>`);
});

test("the Win rate and Sales cycle headers carry their definitions on hover", () => {
  assert.match(headCellHtml({ id: "win_rate", label: "Win rate" }, ""), new RegExp(`^<span title="${WIN_TIP.replace(/\./g, "\\.")}">Win rate</span>$`));
  assert.equal(headCellHtml({ id: "sales_cycle_median", label: "Sales cycle" }, ""), `<span title="Time from sales acceptance to a win.">Sales cycle</span>`);
});

test("a header with no definition keeps its plain markup, and a column note still shows its mark", () => {
  assert.equal(headCellHtml({ id: "bookings", label: "Bookings" }, ""), "<span>Bookings</span>");
  assert.equal(headCellHtml({ id: "bookings", label: "Bookings" }, "No plan."), `<span>Bookings<i class="sd cmark" tabindex="0" title="No plan."></i></span>`);
  assert.deepEqual(Object.keys(STAGE_TIPS).sort(), ["opportunities_created", "sales_cycle_median", "win_rate"]);
});

test("the grid key defines when opportunities are created and where the rates start", () => {
  const h = legendInfoHtml();
  assert.ok(h.includes(`<p>${SALES_ACCEPTANCE_NOTE}</p>`));
  assert.equal(SALES_ACCEPTANCE_NOTE, "Opportunities are created at sales acceptance. Win rate and sales cycle run from that date.");
  assert.match(h, /^<details class="info"><summary aria-label="Grid key">i<\/summary><div class="pop">/);
  assert.ok(h.includes("Counts and bookings: the percent compares"));
  assert.ok(h.includes("Rates and days compare the model estimate"));
});
