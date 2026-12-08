// The Pipeline page's Build tab, laid out: the Pipeline created card (figures, controls, legend, a button per week) and the
// Created deals card beneath it. Every figure, label and tip comes from pipeline-build-model.js and created-deals-model.js.
import { pipelineBuild } from "./pipeline-build-model.js";
import { createdDeals } from "./created-deals-model.js";
import { creationPace } from "./creation-pace-model.js";
import { trackHtml } from "./overview-drawers-view.js";
import { filterBarHtml } from "./filter-bar-view.js";
import { esc, ui, renderTable, methodBlock } from "./drawer.js";

const pct = (n) => `${Number(n.toFixed(2))}%`;

/** A figure: the Overview's tile, as plain text (nothing here opens a drawer). The value stays plain ink; the delta beside it carries the gain or shortfall tone. */
export const tile = (t, href = "") => `<${href ? `a class="ov-tile" href="#${esc(href)}"` : 'div class="ov-tile"'}><span class="ov-tlabel">${esc(t.label)}</span>
  <span class="ov-tvalue"><b>${esc(t.value)}</b>${t.delta ? `<span class="ov-delta ${t.tone ?? "neutral"}">${esc(t.delta)}</span>` : ""}</span>
  <span class="ov-tnote">${esc(t.note)}</span></${href ? "a" : "div"}>`;

/** Where a figure with an `act` goes: its action's attributes and the words an assistive reader hears for it. */
const GOES = {
  deal: (a) => [`data-action="deal" data-deal-id="${esc(a.id)}" data-key="deal:${esc(a.id)}"`, `Opens deal ${a.id}`],
  topdeals: () => [`data-action="topdeals" data-key="tile:topdeals"`, "Sorts the Created deals table by amount"],
  opendeals: () => [`data-action="opendeals" data-key="tile:opendeals"`, "Narrows the Created deals table to open deals"],
};

/** A figure that goes somewhere is the same tile as a button; one that does not is plain text. The tile's own markup is reused, only its outer tag changes. */
const figure = (t) => {
  const go = t.act && GOES[t.act.action]?.(t.act);
  if (!go) return tile(t);
  const label = `${t.label}: ${[t.value, t.delta].filter(Boolean).join(", ")}${t.note ? `. ${t.note}` : ""}. ${go[1]}`;
  return tile(t).replace(/^<div class="ov-tile">/, `<button type="button" class="ov-tile" ${go[0]} aria-label="${esc(label)}">`).replace(/<\/div>$/, "</button>");
};

/** A segmented control in the page's own markup (the chart switch of the monthly drawers). */
export const segmented = (name, action, current, options) =>
  `<span class="ov-sub">${name}</span><div class="period mc-mode" role="group" aria-label="${name}">${options
    .map(([value, text]) => `<button type="button" data-action="${action}" data-value="${value}" data-key="${action}:${value}" aria-pressed="${current === value}">${text}</button>`)
    .join("")}</div>`;

function columnHtml(c, i) {
  const parts = c.parts.filter((p) => p.height > 0).map((p) => `<i class="vt-part" style="bottom:${pct(p.bottom)};height:${pct(p.height)};background:${p.color}"></i>`).join("");
  const avg = c.avg ? `<i class="vt-plan" style="bottom:${pct(c.avg.bottom)}"></i>` : "";
  return `<button type="button" class="vt-col${c.partial ? " muted" : ""}" style="grid-column:${i + 2};--top:${pct(c.top)}" data-action="${c.action}" data-value="${c.key}" data-key="${c.action}:${c.key}" aria-pressed="${c.selected}" data-tip="${esc(c.tip)}" aria-label="${esc(c.aria)}">
    <span class="vt-box"><span class="vt-stack">${parts}</span>${avg}<span class="vt-total">${esc(c.text)}</span></span>
    <span class="vt-asof">${esc(c.label)}</span><span class="vt-rev none">${esc(c.sub)}</span></button>`;
}

function chartCard(b) {
  const swatches = b.legend.map((l) => `<span><i class="ov-sw" style="background:${l.color}"></i>${esc(l.label)}</span>`).join("");
  const partial = b.columns.some((c) => c.partial) ? `<span><i class="ov-sw cut"></i>Partial ${b.noun}</span>` : "";
  const key = `<span class="ov-key pb-key">${swatches}<span><i class="ov-ln plan"></i>${esc(b.average)}</span>${partial}</span>`;
  const controls = `<div class="pb-controls">${segmented("Measure", "buildmeasure", b.measure, [["dollars", "Dollars"], ["count", "Deals"]])}${segmented("Stack", "buildstack", b.stack, [["sourcegroup", "Source group"], ["segment", "Segment"], ["source", "Source"]])}${segmented("Grain", "buildgrain", b.grain, [["week", "Week"], ["month", "Month"]])}${segmented("Basis", "buildbasis", b.basis, [["created", "Created"], ["evaluation", "Reached Evaluation"]])}</div>`;
  return `<section class="ov-card vt-card pb-card"><div class="ov-head"><h2>${esc(b.title)}</h2><span class="ov-sub">${esc(b.sub)}</span></div>
    <div class="ov-tiles">${b.tiles.map(figure).join("")}</div>${controls}${key}
    <div role="group" aria-label="${esc(b.aria)}"><div class="vt-cols" style="--n:${b.columns.length}">${b.columns.map(columnHtml).join("")}<span class="vt-rlabel">${esc(b.rowLabel)}</span></div></div>
    <div class="ov-sub">${esc(b.noPlan)}</div>${methodBlock(b.method.map((n) => `<p class="ov-note">${esc(n)}</p>`).join(""))}</section>`;
}

const tone = (t) => (t === "behind" || t === "ahead" ? t : "");

/** Creation pace: a row per month, created against its modeled creation (the tick), and the complete months in one line. */
function paceCard(p) {
  if (p.none) return `<section class="ov-card pb-card"><div class="ov-head"><h2>${esc(p.title)}</h2><span class="ov-sub">${esc(p.sub)}</span></div><div class="ov-sub">${esc(p.none)}</div></section>`;
  const diff = (r) => `<span class="od-diff ${tone(r.tone)}">${esc([r.diffText, r.modeledText].filter(Boolean).join(" · "))}</span>`;
  // a month's row is a button: it picks the month in the Created deals table below (Month grain, Created basis), whose rows are the deals it counts
  const on = (r) => ui.page.grain === "month" && ui.page.basis === "created" && ui.page.month === r.key;
  const row = (r) => `<button type="button" class="od-row cp${r.partial ? " muted" : ""}" data-action="pacemonth" data-value="${r.key}" data-key="pacemonth:${r.key}" aria-pressed="${on(r)}" aria-label="${esc(r.aria)}" data-tip="${esc(r.tip)}"><span class="od-name">${esc(r.label)}</span>${trackHtml(r.pct, r.planPct, r.partial ? "fc" : "peak")}<b class="od-val">${r.created}</b>${diff(r)}</button>`;
  const total = `<div class="od-row cp total" role="group" aria-label="${esc(`${p.total.label}: ${p.total.created} created, ${p.total.modeledText}`)}"><span class="od-name">${esc(p.total.label)}</span><span></span><b class="od-val">${p.total.created}</b>${diff(p.total)}</div>`;
  const partial = p.rows.some((r) => r.partial) ? `<span><i class="ov-sw cut"></i>Partial month</span>` : "";
  const key = `<span class="ov-key pb-key"><span><i class="ov-sw" style="background:var(--peak)"></i>${esc(p.createdLabel)}</span><span><i class="ov-ln plan"></i>${esc(p.modeledLabel)}</span>${partial}</span>`;
  return `<section class="ov-card pb-card"><div class="ov-head"><h2>${esc(p.title)}</h2><span class="ov-sub">${esc(p.sub)}</span></div>${key}
    <div class="od-rows" role="group" aria-label="${esc(p.aria)}">${p.rows.map(row).join("")}${total}</div>
    <div class="ov-sub">${esc(p.note)}</div></section>`;
}

function dealsCard(c) {
  const action = `build${c.noun}`;
  const clear = c.week || c.month ? `<button type="button" class="tool dashed" data-action="${action}" data-value="" data-key="${action}:clear">Clear ${c.noun}</button>` : "";
  return `<section id="created-deals" class="ov-card pb-card"><div class="ov-head"><h2 tabindex="-1">${esc(c.title)}</h2><span class="ov-sub">${esc(c.heading)}</span>${clear}</div>
    <div class="ov-tiles">${c.figures.map(figure).join("")}</div>${renderTable(c.table, "page")}</section>`;
}

/** The page filter, in a card of its own (the Overview's bar, the same words): what every card below is computed from. */
export const filterCard = (doc) => !doc.funnel ? "" : `<section class="ov-card ov-filter">${filterBarHtml({ funnel: doc.funnel, filters: ui.filters ?? {}, menu: ui.menu, search: ui.fsearch })}</section>`;

/** The Build tab's cards (Pipeline created, Creation pace, Created deals), for the state in `ui.page` and the filter in `ui.filters`. */
export function pipelineBuildHtml(doc) {
  const { measure, stack, basis, grain, week, month, filters } = ui.page;
  const selection = ui.filters ?? {};
  const chart = pipelineBuild(doc, { measure, stack, basis, grain, week, month, filters: selection });
  const deals = createdDeals(doc, { basis, grain, week, month, filters, selection });
  const pace = creationPace(doc, selection);
  return `${chartCard(chart)}${pace ? paceCard(pace) : ""}${dealsCard(deals)}`;
}
