// The Forecast by vintage card, laid out. Every figure, label and tip comes from vintage-model.js. A column only shows its
// tip: nothing on this card opens anything, because the vintages have no drawer of their own.
import { vintageSeries } from "./vintage-model.js";
import { esc, methodBlock } from "./drawer.js";

const pct = (n) => `${Number(n.toFixed(2))}%`;

function columnHtml(c, i, plan) {
  const parts = c.parts.map((p) => `<i class="vt-part" style="bottom:${pct(p.bottom)};height:${pct(p.height)};background:${p.color}"></i>`).join("");
  const rev = i === 0 ? "&nbsp;" : c.revision ? esc(c.revision.text) : "Not compared";
  const revCls = c.revision ? c.revision.tone : "none";
  return `<div class="vt-col${c.muted ? " muted" : ""}" style="grid-column:${i + 2};--top:${pct(c.top)}" data-tip="${esc(c.tip)}" aria-label="${esc(c.aria)}" role="img">
    <span class="vt-box"><span class="vt-stack">${parts}</span><i class="vt-plan" style="bottom:${pct(plan.bottom)}"></i><span class="vt-total">${esc(c.text)}</span></span>
    <span class="vt-asof">${esc(c.label)}</span><span class="vt-rev ${revCls}">${rev}</span></div>`;
}

/** The card: a stacked column per vintage against the plan, the Revision row beneath, one quiet footer line, the basis behind Method. */
export function vintageHtml(doc) {
  const v = vintageSeries(doc);
  if (!v) return "";
  const key = v.legend.map((l) => `<span><i class="ov-sw" style="background:${l.color}"></i>${esc(l.label)}</span>`).join("");
  return `<section class="ov-card vt-card"><div class="ov-head"><h2>Forecast by vintage</h2><span class="ov-sub">Full year, as run at each month end</span>
    <span class="ov-key">${key}<span><i class="ov-ln plan"></i>${esc(v.plan.text)}</span></span></div>
    <div role="group" aria-label="Forecast by vintage, full year, by part">
    <div class="vt-cols" style="--n:${v.columns.length}">${v.columns.map((c, i) => columnHtml(c, i, v.plan)).join("")}<span class="vt-rlabel">Revision</span></div></div>
    ${v.footer ? `<div class="ov-sub">${esc(v.footer)}</div>` : ""}${methodBlock(v.method.map((n) => `<p class="ov-note">${esc(n)}</p>`).join(""))}</section>`;
}
