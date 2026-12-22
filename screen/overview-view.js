// The Overview page and its drawer, laid out. Every figure, label and tip comes from overview-model.js.
import { headline, tiles, burnUp, forecastWalk, walks } from "./overview-model.js";
import { esc, head, renderTable, methodBlock } from "./drawer.js";
import { vintageHtml } from "./vintage-view.js";
import { vintageDrawerHtml } from "./vintage-drawer-view.js";
import { createdSummary } from "./pipeline-created-model.js";
import { tile } from "./pipeline-build-view.js";
import { filterBarHtml } from "./filter-bar-view.js";
import { filteredOverview, heldTitles, cardId, bridgeNarrower, forecastScope, vintageDoc, HELD_TITLE, HELD_SUB } from "./overview-filter-model.js";
import { monthDrawerHtml, forecastDrawerHtml, partDrawerHtml, gapDrawerHtml } from "./overview-drawers-view.js";

/** A mark: a button that shows its tip on hover and focus, and opens its drawer. `data-key` brings focus back on close. */
const mark = (id, tip, label, cls, style, inner = "", key = id) =>
  `<button type="button" class="${cls}" style="${style}" data-action="ov" data-ov="${esc(id)}" data-key="ov:${esc(key)}" data-tip="${esc(tip)}" aria-label="${esc(label)}">${inner}</button>`;

const pct = (n) => `${Number(n.toFixed(2))}%`;

function tilesHtml(doc) {
  return `<div class="ov-tiles">${tiles(doc)
    .map(
      (t) => `<button type="button" class="ov-tile" data-action="ov" data-ov="tile:${t.id}" data-key="ov:tile:${t.id}" data-tip="${esc(t.tip)}" aria-label="${esc(`${t.label}: ${t.value}, ${t.delta}. ${t.note}`)}">
      <span class="ov-tlabel">${esc(t.label)}</span>
      <span class="ov-tvalue"><b>${esc(t.value)}</b><span class="ov-delta ${t.tone}">${esc(t.delta)}</span></span>
      <span class="ov-tnote">${esc(t.note)}</span></button>`,
    )
    .join("")}</div>`;
}

function burnUpHtml(doc, accuracyHref) {
  const c = burnUp(doc);
  const xy = (pts) => pts.map((p) => `${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(" ");
  const round = `stroke-linejoin="round" stroke-linecap="round"`;
  const poly = (cls, pts, extra = "") => (pts.length > 1 ? `<polyline class="${cls}" ${round}${extra} points="${xy(pts)}"/>` : "");
  const act = c.lines.actual;
  /* a fade under the actual line only, down to the axis: the same straight segments, closed along the zero line */
  const fade = act.length > 1
    ? `<defs><linearGradient id="ov-area" x1="0" y1="0" x2="0" y2="1"><stop offset="0" style="stop-color:var(--peak);stop-opacity:.16"/><stop offset="1" style="stop-color:var(--peak);stop-opacity:0"/></linearGradient></defs><polygon class="ov-area" fill="url(#ov-area)" points="${xy(act)} ${act.at(-1)[0].toFixed(1)},${c.zero.toFixed(1)} ${act[0][0].toFixed(1)},${c.zero.toFixed(1)}"/>`
    : "";
  const svg = `<svg viewBox="0 0 ${c.width} ${c.height}" role="img" aria-label="${esc(c.aria)}">
    ${c.ticks.map((t) => `<line class="ov-grid" x1="${c.left}" x2="${c.right}" y1="${t.y.toFixed(1)}" y2="${t.y.toFixed(1)}"/><text class="ov-axis" x="${c.left - 6}" y="${(t.y + 4).toFixed(1)}" text-anchor="end">${esc(t.label)}</text>`).join("")}
    ${c.monthLabels.map((m) => `<text class="ov-axis" x="${m.x.toFixed(1)}" y="${c.height - 8}" text-anchor="middle">${esc(m.text)}</text>`).join("")}
    <line class="ov-asof" x1="${c.asOf.x.toFixed(1)}" x2="${c.asOf.x.toFixed(1)}" y1="${c.top}" y2="${c.zero}"/><text class="ov-axis" x="${c.asOf.x.toFixed(1)}" y="12" text-anchor="middle">${esc(c.asOf.label)}</text>
    ${fade}${poly("ov-plan", c.lines.plan)}${poly("ov-fc", c.lines.forecast, ` stroke-dasharray="1 7"`)}${poly("ov-act", act)}
    ${c.endLabels.map((l) => `<text class="ov-end ${l.key}" x="${l.x.toFixed(1)}" y="${l.y.toFixed(1)}" text-anchor="${l.anchor}">${esc(l.text)}</text>`).join("")}
  </svg>`;
  const step = c.marks.length > 1 ? c.marks[1].x - c.marks[0].x : c.right - c.left;
  const marks = c.marks.map((m, i) => mark(m.id, m.tip, m.label, `ov-band ${c.months[i].closed ? "shut" : "ahead"}`, `left:${pct(((m.x - step / 2) / c.width) * 100)};width:${pct((step / c.width) * 100)};--y:${pct((m.y / c.height) * 100)}`)).join("");
  /* the end labels that lead somewhere: a transparent link or button laid over the label, in the drawing's own proportions */
  const over = c.endLabels
    .filter((l) => l.href || l.ov)
    .map((l) => {
      const at = `left:${pct(((l.x - 2) / c.width) * 100)};top:${pct(((l.y - 14) / c.height) * 100)};width:${pct(((l.text.length * 7 + 4) / c.width) * 100)};height:${pct((18 / c.height) * 100)}`;
      return l.href
        ? `<a class="ov-endlink ${l.key}" style="${at}" href="${esc(l.href)}" aria-label="${esc(`${l.text}, open Plan assumptions`)}"></a>`
        : `<button type="button" class="ov-endlink ${l.key}" style="${at}" data-action="ov" data-ov="${esc(l.ov)}" data-key="ov:${esc(l.ov)}:end" data-tip="${esc(`Full-year forecast ${l.text}: open the forecast`)}" aria-label="${esc(`Forecast ${l.text}, open the forecast`)}"></button>`;
    })
    .join("");
  return `<section class="ov-card" id="${cardId("Bookings burn-up")}"><div class="ov-head"><h2 tabindex="-1">Bookings burn-up</h2><span class="ov-sub">Cumulative, fiscal year, by month</span>
    <span class="ov-key"><span><i class="ov-ln"></i> Actual</span><span><i class="ov-ln dash"></i> Forecast</span><span><i class="ov-ln thin"></i> Plan</span></span></div>
    <div class="ov-plot" style="aspect-ratio:${c.width}/${c.height};--t:${pct((c.top / c.height) * 100)};--b:${pct(((c.height - c.zero) / c.height) * 100)}">${svg}${marks}${over}</div>
    <div class="ov-sub">No forecast range shown · Past misses: <a href="${esc(accuracyHref)}">Forecast accuracy</a></div></section>`;
}

/** A segment's gap step: it goes to that segment's tab on Plan assumptions, where its inputs are. */
const segmentStep = (c, body) =>
  `<button type="button" class="ov-col" data-action="assump" data-value="${esc(c.segment)}" data-key="wfgap:${esc(c.segment)}" data-tip="${esc(c.tip)}" aria-label="${esc(c.aria)}">${body}</button>`;

/** A column that is a figure, not a button: under a filter the drawers behind the company's columns are the company's. */
const still = (tip, style, inner) => `<div class="ov-col static" style="${style}" data-tip="${esc(tip)}">${inner}</div>`;

/** A column waterfall: bars floating between running levels, each a button (a figure when `scoped`); a column's connector runs to the next. */
function walkColumns(w, height, idOf, cls = "", scoped = false) {
  const cols = w.columns
    .map((c) => {
      const bar = `<i class="ov-bar${c.bottom > 0 ? "" : " base"}" style="bottom:${pct(c.bottom)};height:${pct(c.height)};background:${c.color};${c.outline ? `box-shadow:inset 0 0 0 1px ${c.outline}` : ""}"></i>
        <i class="ov-conn" style="bottom:${pct(c.conn)};opacity:${c.connOn}"></i><span class="ov-val${c.weight >= 600 ? " strong" : ""}${c.kind === "gap" && c.tone !== "neutral" ? ` ${c.tone}` : ""}" style="bottom:${pct(c.labelBottom)}">${esc(c.text)}</span>`;
      const body = `<span class="ov-box" style="height:${height}px">${w.zero ? `<i class="ov-zero" style="bottom:${pct(w.zero)}"></i>` : ""}${bar}</span><span class="ov-cl${c.weight >= 600 ? " strong" : ""}">${esc(c.label)}</span><span class="ov-cs">${esc(c.sub)}</span>`;
      return c.segment ? segmentStep(c, body) : scoped ? still(c.tip, "", body) : mark(idOf(c), c.tip, c.aria, "ov-col", "", body, c.again ? `${idOf(c)}:again` : idOf(c));
    })
    .join("");
  return `<div class="ov-cols ${cls}" style="--n:${w.columns.length}">${cols}</div>`;
}

function forecastWalkHtml(doc, scope) {
  const w = forecastWalk(doc, scope);
  return `<section class="ov-card" id="${cardId("Forecast composition")}"><div class="ov-head"><h2 tabindex="-1">Forecast composition</h2><span class="ov-sub">Full year</span></div>
    <div class="ov-ends">${w.walks.map((x) => `<div><h3>${esc(x.title)}</h3><div role="group" aria-label="Forecast composition, ${esc(x.title.toLowerCase())}">${walkColumns({ ...x, zero: w.zero }, 170, (c) => `wf:${c.id}`, "long", Boolean(scope))}</div></div>`).join("")}</div>${w.note ? `<div class="ov-sub warn">${esc(w.note)}</div>` : ""}</section>`;
}

/** Pipeline created: the Build tab's first two figures, a plain column per shown week (partial weeks hatched), and the way to the Build tab. */
function createdHtml(doc, filters) {
  const c = createdSummary(doc, filters);
  if (!c) return "";
  const bars = c.bars.map((x) => `<a class="ov-spark-bar${x.partial ? " cut" : ""}" href="#${esc(x.href)}" title="${esc(x.tip)}" aria-label="${esc(x.tip)}"><i style="height:${pct(x.height)}"></i></a>`).join("");
  return `<section class="ov-card ov-created"><div class="ov-head"><h2>${esc(c.title)}</h2><span class="ov-sub">${esc(c.sub)}</span><a class="tool" href="#${esc(c.href)}">Pipeline build</a></div>
    <div class="ov-created-body"><div class="ov-tiles">${c.tiles.map((t) => tile(t, c.href)).join("")}</div>
    <div class="ov-spark-wrap"><div class="ov-spark" role="group" aria-label="${esc(c.aria)}">${bars}</div><div class="ov-spark-ends"><span>${esc(c.first)}</span><span>${esc(c.last)}</span></div></div></div></section>`;
}

function walksHtml(doc, narrow = null) {
  return `<div class="ov-pair">${walks(doc, narrow)
    .map(
      (w) => `<section class="ov-card"><h2>${esc(w.title)}</h2><div class="ov-sub">${esc(w.sub)}</div>
      <div role="group" aria-label="${esc(w.title)}, from opening to closing balance">${walkColumns(w, 160, (c) => c.drawerId, "", Boolean(narrow))}</div>
      <div class="ov-notes">${w.foot.map((f) => `<div class="ov-sub">${esc(f)}</div>`).join("")}${w.ties ? "" : `<div class="ov-sub warn">Closing balance unreconciled</div>`}</div></section>`,
    )
    .join("")}</div>`;
}

/** The filter bar, in a card of its own: the dotted ground carries no controls. */
const filterCard = (doc, { filters, menu, search }) => `<section class="ov-card ov-filter">${filterBarHtml({ funnel: doc.funnel, filters, menu, search })}</section>`;

/** What a filter leaves out, in one card: the cards' names and the way back. */
const heldCard = (titles) => `<section class="ov-card ov-held-card"><div class="ov-head"><h2>${esc(HELD_TITLE)}</h2><span class="ov-sub">${esc(HELD_SUB)}</span><button type="button" class="tool" data-action="clearfilters" data-key="ovclear:held">Clear filter</button></div><ul class="ov-held">${titles.map((x) => `<li><button type="button" class="ov-held-link" data-action="clearto" data-target="${cardId(x)}" data-key="ovheld:${cardId(x)}" aria-label="Clear filters and show ${esc(x)}">${esc(x)}</button></li>`).join("")}</ul></section>`;

/** The cards of a selection that can honor it, then the one card that names those that cannot, then the quarter walks. */
function scopedCards(doc, filters) {
  const scope = forecastScope(doc, filters);
  const vintages = vintageDoc(doc, filters);
  return `${scope ? forecastWalkHtml(doc, scope) : ""}${vintages ? vintageHtml(vintages, { scoped: true }) : ""}${createdHtml(doc, filters)}${heldCard(heldTitles(doc, filters))}${walksHtml(doc, bridgeNarrower(doc, filters))}`;
}

/** The tiles of a selection: figures, not buttons (the drawers behind the company's tiles are company figures). */
function filteredTilesHtml(o) {
  if (!o.tiles.length) return "";
  return `<div class="ov-tiles">${o.tiles
    .map(
      (t) => `<div class="ov-tile static" data-tip="${esc(t.tip)}"><span class="ov-tlabel">${esc(t.label)}</span>
      <span class="ov-tvalue"><b>${esc(t.value)}</b><span class="ov-delta ${t.tone}">${esc(t.delta)}</span></span>
      <span class="ov-tnote">${esc(t.note)}</span></div>`,
    )
    .join("")}</div>`;
}

function filteredOverviewHtml(doc, o, options) {
  return `<main class="page overview"><h1>${esc(o.headline.text)}</h1>${o.headline.explanation ? `<p class="ov-why">${esc(o.headline.explanation)}</p>` : ""}
    ${filterCard(doc, options)}${filteredTilesHtml(o)}${o.figures ? scopedCards(doc, options.filters) : heldCard(heldTitles(doc, {}))}</main>`;
}

/** The page: the company's, or (with a filter) the selection's headline and tiles and the cards that cannot honor it. */
export function overviewHtml(doc, { accuracyHref = "scorecard.html", filters = {}, menu = null, search = "" } = {}) {
  const options = { filters, menu, search };
  const filtered = filteredOverview(doc, filters);
  if (filtered) return filteredOverviewHtml(doc, filtered, options);
  const h = headline(doc);
  return `<main class="page overview"><h1>${esc(h.text)}</h1>${h.explanation ? `<p class="ov-why">${esc(h.explanation)}</p>` : ""}
    ${filterCard(doc, options)}${tilesHtml(doc)}${burnUpHtml(doc, accuracyHref)}${forecastWalkHtml(doc)}${vintageHtml(doc)}${createdHtml(doc, {})}${walksHtml(doc)}</main>`;
}

/** One list of deals: its title, a line only where the table needs one (a mismatch, deals with no amount), then the table (or None). */
const listHtml = (l) =>
  `<h3 class="ov-lh">${esc(l.title)}</h3>${l.line ? `<p class="ov-note${l.warn ? " warn" : ""}">${esc(l.line)}</p>` : ""}${l.table.rows.length ? renderTable(l.table, "drawer") : `<p class="ov-note">None.</p>`}`;

/** The drawer behind a mark: its figures, a few short lines, the deals; the document's words are in the disclosure below. */
export function overviewDrawerHtml(m) {
  if (m.kind === "month") return monthDrawerHtml(m);
  if (m.kind === "part") return partDrawerHtml(m);
  if (m.kind === "gap") return gapDrawerHtml(m);
  if (m.kind === "vintage") return vintageDrawerHtml(m);
  if (m.kind === "forecast") return forecastDrawerHtml(m, renderTable(m.table.table, "drawer"));
  const list = m.list
    ? `<div><h3>${esc(m.list.title)}</h3><ol class="ov-order">${m.list.items.map((i) => `<li${i.cause === m.list.current ? ' class="ov-here" aria-current="true"' : ""}>${esc(i.label)}</li>`).join("")}</ol></div>`
    : "";
  return `<aside class="drawer" role="dialog" aria-modal="false" aria-labelledby="dtitle">${head(m.title, m.subtitle)}
    <dl class="ov-facts">${m.boxes.map((b) => `<div><dt>${esc(b.label)}</dt><dd>${esc(b.text)}</dd></div>`).join("")}</dl>
    ${m.notes.map((n) => `<p class="ov-note">${esc(n)}</p>`).join("")}${m.warnings.map((n) => `<p class="ov-note warn">${esc(n)}</p>`).join("")}
    ${m.table ? renderTable(m.table.table, "drawer") : ""}${m.lists.map(listHtml).join("")}${methodBlock(m.method.map((n) => `<p class="ov-note">${esc(n)}</p>`).join("") + list)}</aside>`;
}
