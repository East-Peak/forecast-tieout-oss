// The Funnel grid's column headers and its key (the (i) beside the legend), as markup.
import { esc } from "./drawer.js";

export const SALES_ACCEPTANCE_NOTE = "Opportunities are created at sales acceptance. Win rate and sales cycle run from that date.";

/** What a column's name means, on its hover: where an opportunity starts and what the rates are counted from. */
export const STAGE_TIPS = {
  opportunities_created: "Created when sales accepts the lead and an AE takes it.",
  win_rate: "Modeled: won share of resolved opportunities, from sales acceptance, adjusted for deals still open.",
  sales_cycle_median: "Time from sales acceptance to a win.",
};

/** A column header: its name (with its definition on hover) and, where most rows share an exclusion, a faint dot with its note. */
export function headCellHtml(stage, note) {
  const tip = STAGE_TIPS[stage.id];
  return `<span${tip ? ` title="${esc(tip)}"` : ""}>${esc(stage.label)}${note ? `<i class="sd cmark" tabindex="0" title="${esc(note)}"></i>` : ""}</span>`;
}

/** The grid key opened by the (i). */
export const legendInfoHtml = () => `<details class="info"><summary aria-label="Grid key">i</summary><div class="pop">
      <p>Counts and bookings: the percent compares actuals to date plus forecast for months ahead with the plan.</p>
      <p>Rates and days compare the model estimate with the stated plan, and have one figure for the year (FY). Fewer days is better. On track means less than 5% worse than plan, or better.</p>
      <p>${esc(SALES_ACCEPTANCE_NOTE)}</p>
</div></details>`;
