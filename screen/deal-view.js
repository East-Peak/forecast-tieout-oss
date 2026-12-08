// The deal drawer, laid out. Every figure and sentence comes from deal-model.js.
import { esc, figureBox, closeButton, methodBlock } from "./drawer.js";
import { historySection } from "./deal-history-view.js";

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
  return `<div class="chart dchart"><div class="key"><h3>Expected close timing</h3></div>
    <div class="mchart" role="group" aria-label="Expected bookings by month, this fiscal year">${cols}</div>
    ${f.afterLine ? `<div class="small">${esc(f.afterLine)}</div>` : ""}</div>`;
}

const section = (cls, title, caption, body) =>
  `<section class="dsec ${cls}"><div class="key"><h3>${title}</h3>${caption ? `<span class="cap">${esc(caption)}</span>` : ""}</div>${body}</section>`;

/** The line from created to the end of the span. Each mark is placed by the model's fraction of the line. */
function spanSection(sp) {
  const at = (x) => `style="--x:${x}"`;
  const mark = (p) => {
    const end = p.key === "created" ? "start" : "end";
    if (p.key === "crm") return `<span class="sp-tick" ${at(p.x)}></span><span class="sp-label above" ${at(p.x)}>${esc(p.text)}</span>`;
    const text = p.text ? esc(p.text) : `<span class="sp-cap">${esc(p.label)}</span>${esc(p.date)}`;
    return `<span class="sp-dot ${end}" ${at(p.x)}></span><span class="sp-label ${end}">${text}</span>`;
  };
  const behind = sp.behind ? `<span class="sp-behind" style="--from:${sp.behind.from};--to:${sp.behind.to}"></span>` : "";
  const middle = sp.middle ? `<span class="sp-label mid" ${at(0.5)}>${esc(sp.middle)}</span>` : "";
  return section("dspan", "Deal span", "", `<div class="spanline"><span class="sp-line"></span>${behind}${sp.points.map(mark).join("")}${middle}</div>`);
}

const dot = (strip, d) =>
  `<button type="button" class="ldot" data-action="deal" data-deal-id="${esc(d.id)}" data-key="peer:${strip.key}:${esc(d.id)}" title="${esc(d.title)}" aria-label="${esc(d.title)}" style="--x:${d.x};--row:${d.row}"></button>`;

/** A rounded track: one button per peer, this deal's dot emphasized, the median ticked, the ends named. */
function stripHtml(strip) {
  const own = strip.self;
  const label = (cls, t, x) => `<span class="${cls}"${x === undefined ? "" : ` style="--x:${Math.min(0.85, Math.max(0.15, x))}"`}>${esc(t)}</span>`;
  return `<div class="lstrip"><span class="ll">${esc(strip.label)}</span>
    <div class="ltrack" style="--rows:${strip.rows}"><span class="lmed" style="--x:${strip.median.x}"></span>${strip.dots.map((d) => dot(strip, d)).join("")}<span class="ldot self" title="${esc(own.title)}" aria-label="${esc(own.title)}" style="--x:${own.x};--row:${own.row}"></span></div>
    <div class="lscale">${label("lmin", strip.min.text)}${label("lmedl", strip.median.text, strip.median.x)}${label("lmax", strip.max.text)}</div></div>`;
}

const laneSection = (lc) => section("dlane", "Lane context", lc.caption, lc.strips.map(stripHtml).join(""));

/** One rounded bar scaled to the larger amount, clipped as one shape: the smaller solid, the difference hatched. */
const reconcileSection = (r) =>
  section("drecon", "Booked vs recorded", "", `<div class="rbar"><span class="rsolid" style="width:${r.solidPct.toFixed(2)}%"></span><span class="rdiff"></span></div>
    <div class="rcap"><span>Booked <b>${esc(r.bookedText)}</b></span><span><b>${esc(r.diffText)}</b> ${r.direction} recorded <b>${esc(r.recordedText)}</b></span></div>`);

const flags = (list) => `<div class="dflags">${list.map((f) => `<span class="dflag"><i></i>${esc(f)}</span>`).join("")}</div>`;

const facts = (list) => `<dl class="dfacts">${list.map((f) => `<div><dt>${esc(f.label)}</dt><dd${f.muted ? ' class="muted"' : ""}>${esc(f.text)}</dd></div>`).join("")}</dl>`;

/** The record's flags under their heading, above the fields; with no flags, the fields alone. */
const record = (v) => (v.flags.length ? section("drecord", "Record", "", `${flags(v.flags)}${facts(v.facts)}`) : facts(v.facts));

/** `from` is the drawer this one was opened from ({ title }), or null: it gets a link back. */
export function dealDrawerHtml(v, from = null) {
  const back = from ? `<button type="button" class="link back" data-action="dealback" data-key="dealback">← ${esc(from.title)}</button>` : "";
  const head = `<div class="dhead"><div class="grow">${back}<h2 id="dtitle" class="mono">${esc(v.id)}</h2>${v.missing ? "" : chips(v.chips, v.chipLinks)}</div>${closeButton}</div>`;
  const body = v.missing
    ? `<div class="small">${esc(v.missing)}</div>`
    : `${figures(v.boxes)}${v.span ? spanSection(v.span) : ""}${v.laneContext ? laneSection(v.laneContext) : ""}${v.reconcile ? reconcileSection(v.reconcile) : ""}${v.forecast ? chart(v.forecast) : ""}${v.fact ? `<div class="small dwarn">${esc(v.fact)}</div>` : ""}${record(v)}${v.history ? historySection(v.history) : ""}${methodBlock(v.method.map((t) => `<div class="small">${esc(t)}</div>`).join(""))}`;
  return `<aside class="drawer" role="dialog" aria-modal="false" aria-labelledby="dtitle">${head}${body}</aside>`;
}
