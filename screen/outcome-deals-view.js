// The outcome counts as controls, and the deals of the selected one. Every figure comes from outcome-deals-model.js.
import { esc } from "./drawer.js";
import { dealRow } from "./lane-volume-view.js";

const COLS = "104px minmax(0,1fr) minmax(0,1fr) 56px 80px";

/** The counts, each a button for its deals; the selected one is pressed. A group of buttons in the drawer's own filter style. */
export const outcomeCounts = (o) =>
  `<div class="counts seg filters" role="group" aria-label="Deal outcomes">${o.parts
    .map((p) => `<button type="button" data-action="outcome" data-value="${p.key}" data-key="outcome:${p.key}" aria-pressed="${p.selected}"><i class="swatch ${p.key}"></i>${esc(p.label)} <b>${p.count.toLocaleString("en-US")}</b></button>`)
    .join("")}</div>`;

/** The selected outcome's deals: the opportunity opens its drawer; capped, with "Show all" for the rest. */
export function outcomeTable(o) {
  const t = o.table;
  if (!t) return "";
  const head = t.columns.map((c) => `<div${c.align ? ` class="r"` : ""}>${esc(c.label)}</div>`).join("");
  const rows = t.rows.map((r) => dealRow(r, COLS, `<div class="small">${esc(r.created)}</div><div class="small">${esc(r.end)}</div><div class="r small">${esc(r.cycle)}</div><div class="r small amt">${esc(r.amount)}</div>`)).join("");
  const more = t.hidden ? `<button type="button" class="link more" data-action="showoutcome" data-key="showoutcome">Show all ${(t.rows.length + t.hidden).toLocaleString("en-US")}</button>` : "";
  return `<div class="lvsec"><div class="lvhead"><h3>${esc(t.title)}</h3><span class="small">${esc(t.caption)}</span></div>
    <div class="dtable fit"><div class="deal h" style="grid-template-columns:${COLS}">${head}</div>${rows}${more}</div></div>`;
}

/** The section of a drawer with no deal-outcome bar: its header with the cohort window, the counts, the table. */
export const outcomeSection = (o) =>
  `<div class="resolve"><div class="lvhead"><h3>Deal outcomes${o.scope ? ` · ${esc(o.scope)}` : ""}</h3>${o.window ? `<span class="small">${esc(o.window)}</span>` : ""}</div>${outcomeCounts(o)}</div>${outcomeTable(o)}`;
