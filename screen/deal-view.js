// The deal drawer, laid out. Every figure and sentence comes from deal-model.js.
import { esc, figureBox, closeButton, methodBlock } from "./drawer.js";

/** The segment goes to the Funnel on its row; the source and the win chance to the lane's win rate. */
const toLane = (t, key) => `data-action="openlane" data-row="${esc(t.row)}" data-hierarchy="${esc(t.hierarchy)}" data-stage="win_rate" data-key="dchip:${key}"`;

function chip(c, link) {
  if (!link) return `<span class="chip fixed">${esc(c)}</span>`;
  const to = link.kind === "segment" ? `data-action="dealsegment" data-row="${esc(link.target.row)}" data-key="dchip:segment"` : toLane(link.target, "source");
  return `<button type="button" class="chip fixed link" ${to}>${esc(c)}</button>`;
}

const chips = (list, links) => `<div class="fchips dchips">${list.map((c, i) => chip(c, links[i])).join("")}</div>`;

const figures = (boxes) =>
  `<div class="rates${boxes.length < 3 ? " two" : ""}">${boxes
    .map((b) => figureBox({ label: esc(b.label), value: b.lane ? `<button type="button" class="lanefig" ${toLane(b.lane, "win")}>${esc(b.text)}</button>` : esc(b.text), valueCls: b.na ? " na" : "", note: esc(b.note) }))
    .join("")}</div>`;

/** One bar a month, its value above it; the tallest is the dark one. Each column names itself for a screen reader. */
function chart(f) {
  const cols = f.months
    .map(
      (m) => `<div class="mc-col" role="img" aria-label="${esc(m.title)}" title="${esc(m.title)}">
        <div class="mc-bars"><span class="dbar${m.top ? " top" : ""}" style="height:${m.pct.toFixed(1)}%"><em>${esc(m.text)}</em><i></i></span></div>
        <div class="mc-l">${esc(m.label)}</div></div>`,
    )
    .join("");
  return `<div class="chart dchart"><div class="key"><h3>When the forecast expects it</h3></div>
    <div class="mchart" role="group" aria-label="Expected bookings by month, this fiscal year">${cols}</div>
    ${f.afterLine ? `<div class="small">${esc(f.afterLine)}</div>` : ""}</div>`;
}

const facts = (list) => `<dl class="dfacts">${list.map((f) => `<div><dt>${esc(f.label)}</dt><dd${f.muted ? ' class="muted"' : ""}>${esc(f.text)}</dd></div>`).join("")}</dl>`;

/** `from` is the drawer this one was opened from ({ title }), or null: it gets a link back. */
export function dealDrawerHtml(v, from = null) {
  const back = from ? `<button type="button" class="link back" data-action="dealback" data-key="dealback">← ${esc(from.title)}</button>` : "";
  const head = `<div class="dhead"><div class="grow">${back}<h2 id="dtitle" class="mono">${esc(v.id)}</h2>${v.missing ? "" : chips(v.chips, v.chipLinks)}</div>${closeButton}</div>`;
  const body = v.missing
    ? `<div class="small">${esc(v.missing)}</div>`
    : `${figures(v.boxes)}${v.forecast ? chart(v.forecast) : ""}${v.fact ? `<div class="small dwarn">${esc(v.fact)}</div>` : ""}${facts(v.facts)}${methodBlock(v.method.map((t) => `<div class="small">${esc(t)}</div>`).join(""))}`;
  return `<aside class="drawer" role="dialog" aria-modal="false" aria-labelledby="dtitle">${head}${body}</aside>`;
}
