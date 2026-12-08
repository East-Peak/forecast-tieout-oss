// The drawer behind a figure of the Opportunity flow, laid out: the figures, then the deals in the shared deal grid.
// Every title, figure and row comes from flowDrawer in flow-model.js; this file only writes it down.
import { esc, head, figureBox } from "./drawer.js";
import { sectionHtml, dealGrid } from "./overview-drawers-view.js";

/** Rows painted before "Show all". */
export const FLOW_CAP = 100;
const WIDTHS = "112px minmax(0,1fr) 56px 88px 84px";
const amount = (r) => `<div class="r amt">${esc(r.amount)}</div>`;

/** The drawer for one figure; `all` lifts the cap on its list. */
export function flowDrawerHtml(m, { all = false } = {}) {
  const shown = all ? m.rows : m.rows.slice(0, FLOW_CAP);
  const more = shown.length < m.rows.length ? `<button type="button" class="link more" data-action="showall" data-key="showall">Show all ${m.countText}</button>` : "";
  const list = m.rows.length
    ? sectionHtml("Deals", `${shown.length.toLocaleString("en-US")} of ${m.countText}, largest first`, dealGrid(m.columns, WIDTHS, shown, { amount }) + more)
    : `<p class="ov-note">No deals.</p>`;
  const link = m.href ? `<p class="small"><a class="link" href="#${esc(m.href)}">Open in Pipeline</a></p>` : "";
  const boxes = `<div class="rates two">${figureBox({ label: m.count === 1 ? "Deal" : "Deals", value: esc(m.countText) })}${figureBox({ label: "At creation", value: esc(m.centsText) })}</div>`;
  return `<aside class="drawer od" role="dialog" aria-modal="false" aria-labelledby="dtitle">${head(m.title, m.sub)}${boxes}${link}${list}</aside>`;
}
