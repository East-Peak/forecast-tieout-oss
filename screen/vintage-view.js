// The Forecast by vintage card, laid out. Every figure, label and tip comes from vintage-model.js. A column is a button: it
// shows its tip on hover and focus, and opens its vintage's drawer.
import { vintageSeries } from "./vintage-model.js";
import { esc, methodBlock } from "./drawer.js";
import { cardId } from "./overview-filter-model.js";

const pct = (n) => `${Number(n.toFixed(2))}%`;

function columnHtml(c, i, plan, scoped) {
  const parts = c.parts.map((p) => `<i class="vt-part" style="bottom:${pct(p.bottom)};height:${pct(p.height)};background:${p.color}"></i>`).join("");
  const rev = i === 0 ? "&nbsp;" : c.revision ? esc(c.revision.text) : "Not compared";
  const revCls = c.revision ? c.revision.tone : "none";
  const open = scoped ? `<div class="vt-col static${c.muted ? " muted" : ""}" style="grid-column:${i + 2};--top:${pct(c.top)}" data-tip="${esc(c.tip)}">` : `<button type="button" class="vt-col${c.muted ? " muted" : ""}" style="grid-column:${i + 2};--top:${pct(c.top)}" data-action="ov" data-ov="${esc(c.id)}" data-key="ov:${esc(c.id)}" data-tip="${esc(c.tip)}" aria-label="${esc(c.aria)}">`;
  return `${open}
    <span class="vt-box"><span class="vt-stack">${parts}</span><i class="vt-plan" style="bottom:${pct(plan.bottom)}"></i><span class="vt-total">${esc(c.text)}</span></span>
    <span class="vt-asof">${esc(c.label)}</span><span class="vt-rev ${revCls}">${rev}</span>${scoped ? "</div>" : "</button>"}`;
}

/** The card: a stacked column per vintage against the plan, the Revision row beneath, one quiet footer line, the basis behind Method. `scoped` (a document cut to a selection) makes each column a figure: the drawers are the company's. */
export function vintageHtml(doc, { scoped = false } = {}) {
  const v = vintageSeries(doc);
  if (!v) return "";
  const key = v.legend.map((l) => `<span><i class="ov-sw" style="background:${l.color}"></i>${esc(l.label)}</span>`).join("");
  return `<section class="ov-card vt-card" id="${cardId("Forecast by vintage")}"><div class="ov-head"><h2 tabindex="-1">Forecast by vintage</h2><span class="ov-sub">Full year, each month end re-run with today's model</span>
    <span class="ov-key">${key}<span><i class="ov-ln plan"></i>${esc(v.plan.text)}</span></span></div>
    <div role="group" aria-label="Forecast by vintage, full year, by part">
    <div class="vt-cols" style="--n:${v.columns.length}">${v.columns.map((c, i) => columnHtml(c, i, v.plan, scoped)).join("")}<span class="vt-rlabel">Revision</span></div></div>
    ${v.footer ? `<div class="ov-sub">${esc(v.footer)}</div>` : ""}${methodBlock(v.method.map((n) => `<p class="ov-note">${esc(n)}</p>`).join(""))}</section>`;
}
