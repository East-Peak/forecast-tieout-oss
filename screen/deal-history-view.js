// The deal drawer's "Recorded history" section, laid out. Every figure and word comes from deal-history-model.js.
import { esc } from "./drawer.js";

const pc = (n) => Number((n * 100).toFixed(2));

/** The amount as a step line: the polyline is stretched over the plot, the marks are boxes placed by --x and --y so they stay round. */
function chartHtml(c) {
  const points = c.path.map((p) => `${pc(p.x)},${pc(1 - p.y)}`).join(" ");
  const at = (p) => `style="--x:${pc(p.x)}%;--y:${pc(p.y)}%"`;
  const marks = c.marks.map((m) => `<i class="hmark ${m.kind}" ${at(m)} title="${esc(m.title)}"></i>`).join("");
  const labels = c.labels.map((l) => `<span class="hamt${l.x > 0.5 ? " end" : ""}" ${at(l)}>${esc(l.text)}</span>`).join("");
  const key = c.key.map((k) => `<span><i class="ks hk-${k.shape}"></i>${esc(k.text)}</span>`).join("");
  return `<div class="hplot"><div class="hinner"><svg class="hchart" viewBox="0 0 100 100" preserveAspectRatio="none" role="img" aria-label="${esc(c.label)}"><polyline points="${points}"/></svg>${marks}${labels}</div></div>
    <div class="hx"><span>${esc(c.start)}</span><span>${esc(c.end)}</span></div><div class="key hkey">${key}</div>`;
}

const eventsHtml = (h) =>
  h.events.length || h.afterClose
    ? `<div class="hblock"><h4>Events</h4><div class="hevents">${h.events.map((e) => `<span class="hevent">${esc(e.text)}</span>`).join("")}${h.afterClose ? `<span class="dflag"><i></i>${esc(h.afterClose.text)}</span>` : ""}</div></div>`
    : "";

const change = (c) => (c.from === null ? "Other change" : `${esc(c.field)} <i>${esc(c.from)}</i> → <b>${esc(c.to)}</b>`);

const changesHtml = (h) =>
  `<div class="hblock"><h4>Changes</h4><div class="hrows">${h.rows
    .map((r) => `<div class="hrow${r.afterClose ? " late" : ""}"><span class="hdate">${esc(r.date)}</span><span class="hwhat">${r.created ? "<b>Created · sales accepted</b>" : r.changes.map((c) => `<span>${change(c)}</span>`).join("")}</span></div>`)
    .join("")}</div></div>`;

/** The section, in the deal drawer's own section frame: the count at the right of the heading. */
export const historySection = (h) =>
  `<section class="dsec dhist"><div class="key"><h3>Recorded history</h3><span class="cap">${esc(h.countText)}</span></div>${h.chart ? chartHtml(h.chart) : ""}${eventsHtml(h)}${changesHtml(h)}</section>`;
