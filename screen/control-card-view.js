// The Funnel's control card as markup: the period pills and the filter bar on one row, the row splits and table tools on the next.
import { esc } from "./drawer.js";
import { periodList } from "./period-model.js";
import { filterBarHtml } from "./filter-bar-view.js";

export const CARET = `<svg aria-hidden="true" width="10" height="10" viewBox="0 0 10 10" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"><path d="M2 3.5l3 3 3-3"/></svg>`;

/** What a period says beside its name: its dates and flag, or for a month whether it is forecast. */
export const periodNote = (p) => (p.kind === "month" ? (p.hasAhead ? "forecast" : "") : [p.dates, p.flag].filter(Boolean).join(", "));

/** The data-key of the control that chose this period, so the focus can go back to it. */
export const periodKey = (p) => (p.kind === "quarter" || p.kind === "month" ? `fbtn:period:${p.kind}` : `pill:${p.kind}`);

const item = (current) => (p) => `<button type="button" class="pitem" role="menuitemradio" aria-checked="${p.id === current.id}" data-action="period" data-value="${p.id}" data-key="pitem:${p.id}"><b>${esc(p.name)}</b><span>${esc(periodNote(p))}</span></button>`;

/** A pill that opens the menu of one kind of period; when the period is of that kind it is the selected pill and names it. */
function menuPill({ kind, text, title, period, menu, all }) {
  const open = menu === `period:${kind}`;
  const on = period.kind === kind;
  const list = open ? `<div class="pmenu addmenu" role="menu" aria-label="${title}"><div class="pgroup ${kind}"><div class="ptitle">${title}</div>${all.filter((p) => p.kind === kind).map(item(period)).join("")}</div></div>` : "";
  return `<div class="fwrap pwrap"><button type="button" data-action="pmenu" data-menu="${kind}" data-key="fbtn:period:${kind}" aria-haspopup="menu" aria-expanded="${open}" aria-pressed="${on}">${esc(on ? period.name : text)}${CARET}</button>${list}</div>`;
}

/** The pills: Year to date and Full year choose at once, Quarter and Month open their lists. */
function periodPills({ funnel, period, menu }) {
  const all = periodList(funnel.window);
  const direct = [["todate", "Year to date"], ["full", "Full year"]].map(([id, text]) => `<button type="button" data-action="period" data-value="${id}" data-key="pill:${id}" aria-pressed="${period.id === id}">${text}</button>`).join("");
  return `<div class="period" role="group" aria-label="Period">${direct}${menuPill({ kind: "quarter", text: "Quarter", title: "Fiscal quarter", period, menu, all })}${menuPill({ kind: "month", text: "Month", title: "Month", period, menu, all })}</div>`;
}

/** The card: `splits` and `tools` are the row-split chips and the expand and column controls, already rendered. */
export function controlCardHtml({ funnel, period, filters, menu, search, splits, tools }) {
  const note = periodNote(period);
  return `<section class="ov-card ov-filter ctl"><div class="ctl-row"><span class="label">Period</span>${periodPills({ funnel, period, menu })}${note ? `<span class="ov-sub pnote">${esc(note)}</span>` : ""}<span class="vdiv" aria-hidden="true"></span>${filterBarHtml({ funnel, filters, menu, search })}</div>
    <div class="ctl-row path">${splits}${tools}</div></section>`;
}

/** The small move arrows on a row-split chip: only the directions that can move it (none for a lone chip). */
export function nudgeHtml(i, n) {
  const arrows = [i > 0 ? '<i data-nudge="-1" title="Move left">&lsaquo;</i>' : "", i < n - 1 ? '<i data-nudge="1" title="Move right">&rsaquo;</i>' : ""].join("");
  return arrows ? `<span class="nudge" aria-hidden="true">${arrows}</span>` : "";
}

/** The columns toggle names what a click does: all of them, or back to the default few. */
export const columnsToggleLabel = ({ all, fewer, total }) => (all ? `Show ${fewer} columns` : `Show all ${total} columns`);
