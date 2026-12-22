// The Opportunity flow card, laid out: figures, the Deals | Dollars switch, one Sankey picture, the takeaway and the method.
// Every figure, label, tip and shape comes from flow-model.js; this file only writes it down.
import { opportunityFlow } from "./flow-model.js";
import { segmented } from "./pipeline-build-view.js";
import { esc, methodBlock } from "./drawer.js";

const HATCH = `<defs><pattern id="fl-hatch" width="5" height="5" patternUnits="userSpaceOnUse" patternTransform="rotate(70)"><rect class="fl-hatch-bg" width="5" height="5"/><rect class="fl-hatch-line" width="2" height="5"/></pattern></defs>`;
const SEEN = 1.5; // the shortest a part is drawn, so a lone deleted deal still shows

function nodeHtml(n) {
  const h = Math.max(n.h, SEEN);
  if (n.kind === "stub") return `<rect class="fl-stub" x="${n.x}" y="${n.y}" width="${n.w}" height="${n.h}" rx="2"/>`;
  const rect = `<rect class="fl-n fl-${n.tone}" x="${n.x}" y="${n.y}" width="${n.w}" height="${h}"${n.tone === "open" ? "" : ' rx="2"'} data-tip="${esc(n.tip)}"/>`;
  return n.drill ? `<g class="fl-link" role="button" tabindex="0" data-action="flowdrill" data-drill="${esc(n.id)}" data-key="flow:${esc(n.id)}" aria-label="${esc(n.tip.replaceAll("\n", ". "))}">${rect}</g>` : rect;
}

/** A figure, as a button: it opens the deals it counts. */
const tileHtml = (t) => `<button type="button" class="ov-tile" data-action="flowdrill" data-drill="tile:${esc(t.id)}" data-key="flow:tile:${esc(t.id)}" aria-label="${esc(`${t.label}: ${t.value}${t.delta ? `, ${t.delta}` : ""}. ${t.note}`)}"><span class="ov-tlabel">${esc(t.label)}</span>
  <span class="ov-tvalue"><b>${esc(t.value)}</b>${t.delta ? `<span class="ov-delta ${t.tone ?? "neutral"}">${esc(t.delta)}</span>` : ""}</span>
  <span class="ov-tnote">${esc(t.note)}</span></button>`;

/** A ribbon or label that stands for deals opens the same drawer as its node. Out of the tab order where a node or a tile is the stop; a figure neither stands for (a stage's reached deals) is a stop itself; Enter and Space press it through the shared handler. */
const openHtml = (drill, key, name, inner, stop = false) => `<g class="fl-link" role="button" tabindex="${stop ? 0 : -1}" data-action="flowdrill" data-drill="${esc(drill)}" data-key="${esc(key)}" aria-label="${esc(name)}">${inner}</g>`;

/** A label's spoken name: a stage's reached figure says its stage, which the picture shows by place. */
const nameOf = (l) => {
  const stage = /^stage:(.+):reached$/.exec(l.drill)?.[1];
  return stage && !l.text.includes(stage) ? `Reached ${stage}: ${l.text}` : stage ? `Reached ${stage}` : l.text;
};

const labelHtml = (l, i, stop) => {
  const text = `<text class="fl-t fl-t-${l.tone}" x="${l.x}" y="${l.y}">${esc(l.text)}</text>`;
  return l.drill ? openHtml(l.drill, `flow:label:${i}`, nameOf(l), text, stop) : text;
};

const ribbonHtml = (r) => openHtml(r.drill, `flow:ribbon:${r.id}`, r.tip.replaceAll("\n", ". "), `<path class="fl-rb fl-${r.tone}" d="${r.d}" data-tip="${esc(r.tip)}"/>`);

function picture(f) {
  const hatch = f.basis === "closed" ? "" : HATCH;
  const ribbons = f.ribbons.map(ribbonHtml).join("");
  const stops = new Set([...f.nodes.filter((n) => n.drill).map((n) => n.id), ...f.tiles.map((t) => `tile:${t.id}`)]);
  // the last label of such a figure is the one with its count
  const own = new Map(f.labels.map((l, i) => [l.drill, i]).filter(([drill]) => drill && !stops.has(drill)));
  return `<div class="fl-scroll"><div class="fl-plot"><svg viewBox="-2 0 ${f.width} ${f.height}" role="img" aria-label="${esc(f.aria)}">${hatch}${f.nodes.filter((n) => n.kind === "stub").map(nodeHtml).join("")}${ribbons}${f.nodes.filter((n) => n.kind !== "stub").map(nodeHtml).join("")}${f.labels.map((l, i) => labelHtml(l, i, own.get(l.drill) === i)).join("")}</svg></div></div>`;
}

/** The card for the window's opportunities (or, in the closed basis, its closed deals), in `measure` (count or dollars), narrowed by the page's filters. */
export function flowHtml(doc, { measure = "count", basis = "created", period = "full", filters = {} } = {}) {
  const f = opportunityFlow(doc, { measure, basis, period, filters });
  const key = f.legend.map((l) => `<span><i class="ov-sw fl-${l.tone}"></i>${esc(l.label)}</span>`).join("");
  const figure = f.takeaway ? `<button type="button" class="link figlink" data-action="flowdrill" data-drill="${esc(f.takeDrill)}" data-key="flow:take" aria-label="${esc(f.takeTitle)}">${esc(f.takeFigure)}</button>` : "";
  const read = f.takeaway ? `<span><b>${esc(f.takeLead)}</b> ${figure}${esc(f.takeTail)}</span>` : "";
  const wins = f.winsNote ? `<span class="fl-muted">${esc(f.winsNote)}</span>` : "";
  const body = f.empty
    ? `<div class="ov-sub">${esc(f.emptyText ?? `No ${f.basis === "closed" ? "deals closed" : "opportunities created"} for this selection.`)}</div>`
    : `<span class="ov-key pb-key">${key}</span>${picture(f)}<div class="fl-take">${read}${wins}</div>`;
  return `<div class="pb fl"><section class="ov-card pb-card fl-card"><div class="ov-head"><h2>${esc(f.title)}</h2><span class="ov-sub">${esc(f.sub)}</span><span class="fl-measure">${segmented("Basis", "flowbasis", basis, [["created", "Created in period"], ["closed", "Closed in period"]])}${segmented("Measure", "flowmeasure", measure, [["count", "Deals"], ["dollars", "Dollars"]])}</span></div>
    <div class="ov-tiles">${f.tiles.map(tileHtml).join("")}</div>${body}${methodBlock(f.method.map((n) => `<p class="ov-note">${esc(n)}</p>`).join(""))}</section></div>`;
}
