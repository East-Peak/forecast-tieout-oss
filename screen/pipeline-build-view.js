// The Pipeline page's Build tab, laid out: the Pipeline created card (figures, controls, legend, a button per week) and the
// Created deals card beneath it. Every figure, label and tip comes from pipeline-build-model.js and created-deals-model.js.
import { pipelineBuild } from "./pipeline-build-model.js";
import { createdDeals } from "./created-deals-model.js";
import { esc, ui, renderTable, methodBlock } from "./drawer.js";

const pct = (n) => `${Number(n.toFixed(2))}%`;

/** A figure: the Overview's tile, as plain text (nothing here opens a drawer). The value stays plain ink; the delta beside it carries the gain or shortfall tone. */
const tile = (t) => `<div class="ov-tile"><span class="ov-tlabel">${esc(t.label)}</span>
  <span class="ov-tvalue"><b>${esc(t.value)}</b>${t.delta ? `<span class="ov-delta ${t.tone ?? "neutral"}">${esc(t.delta)}</span>` : ""}</span>
  <span class="ov-tnote">${esc(t.note)}</span></div>`;

/** A segmented control in the page's own markup (the chart switch of the monthly drawers). */
const segmented = (name, action, current, options) =>
  `<span class="ov-sub">${name}</span><div class="period mc-mode" role="group" aria-label="${name}">${options
    .map(([value, text]) => `<button type="button" data-action="${action}" data-value="${value}" data-key="${action}:${value}" aria-pressed="${current === value}">${text}</button>`)
    .join("")}</div>`;

function columnHtml(c, i) {
  const parts = c.parts.filter((p) => p.height > 0).map((p) => `<i class="vt-part" style="bottom:${pct(p.bottom)};height:${pct(p.height)};background:${p.color}"></i>`).join("");
  const avg = c.avg ? `<i class="vt-plan" style="bottom:${pct(c.avg.bottom)}"></i>` : "";
  return `<button type="button" class="vt-col${c.partial ? " muted" : ""}" style="grid-column:${i + 2};--top:${pct(c.top)}" data-action="buildweek" data-value="${c.week}" data-key="buildweek:${c.week}" aria-pressed="${c.selected}" data-tip="${esc(c.tip)}" aria-label="${esc(c.aria)}">
    <span class="vt-box"><span class="vt-stack">${parts}</span>${avg}<span class="vt-total">${esc(c.text)}</span></span>
    <span class="vt-asof">${esc(c.label)}</span><span class="vt-rev none">${esc(c.sub)}</span></button>`;
}

function chartCard(b) {
  const swatches = b.legend.map((l) => `<span><i class="ov-sw" style="background:${l.color}"></i>${esc(l.label)}</span>`).join("");
  const partial = b.columns.some((c) => c.partial) ? `<span><i class="ov-sw cut"></i>Partial week</span>` : "";
  const key = `<span class="ov-key pb-key">${swatches}<span><i class="ov-ln plan"></i>${esc(b.average)}</span>${partial}</span>`;
  const controls = `<div class="pb-controls">${segmented("Measure", "buildmeasure", b.measure, [["dollars", "Dollars"], ["count", "Deals"]])}${segmented("Stack", "buildstack", b.stack, [["sourcegroup", "Source group"], ["segment", "Segment"], ["source", "Source"]])}</div>`;
  return `<section class="ov-card vt-card pb-card"><div class="ov-head"><h2>${esc(b.title)}</h2><span class="ov-sub">${esc(b.sub)}</span></div>
    <div class="ov-tiles">${b.tiles.map(tile).join("")}</div>${controls}${key}
    <div role="group" aria-label="${esc(b.aria)}"><div class="vt-cols" style="--n:${b.columns.length}">${b.columns.map(columnHtml).join("")}<span class="vt-rlabel">${esc(b.rowLabel)}</span></div></div>
    <div class="ov-sub">${esc(b.noPlan)}</div>${methodBlock(b.method.map((n) => `<p class="ov-note">${esc(n)}</p>`).join(""))}</section>`;
}

function dealsCard(c) {
  const clear = c.week ? `<button type="button" class="tool dashed" data-action="buildweek" data-value="" data-key="buildweek:clear">Clear week</button>` : "";
  return `<section class="ov-card pb-card"><div class="ov-head"><h2>Created deals</h2><span class="ov-sub">${esc(c.heading)}</span>${clear}</div>
    <div class="ov-tiles">${c.figures.map(tile).join("")}</div>${renderTable(c.table, "page")}</section>`;
}

/** The Build tab's two cards, for the state in `ui.page`. */
export function pipelineBuildHtml(doc) {
  const { measure, stack, week, filters } = ui.page;
  const chart = pipelineBuild(doc, { measure, stack, week });
  const deals = createdDeals(doc, { week: chart.selected?.week ?? null, filters });
  return `<div class="pb">${chartCard(chart)}${dealsCard(deals)}</div>`;
}
