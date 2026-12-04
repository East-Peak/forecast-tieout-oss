// Rendering for the accuracy scorecard. Every figure comes from the view model; this file only lays it out.
import { installTips } from "./tip.js";
import { buildScorecard } from "./scorecard-model.js";

installTips();

const DATA = "data/scorecard.json";
const ROW_PX = 8; // one company's row in a strip

const $app = document.getElementById("app");

const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

function header() {
  return `<header class="bar">
    <span class="brand">Forecast Tieout</span>
    <span class="dim">Accuracy scorecard</span>
    <span class="fill"></span>
    <a class="barlink" href="index.html">Plan against model</a>
    <span class="synthetic">Synthetic companies</span>
  </header>`;
}

function figure(label, value, { tone = "", title = "", sub = "" } = {}) {
  const name = title ? `<span class="hint" title="${esc(title)}">${esc(label)}</span>` : esc(label);
  return `<div class="figure">
    <div class="label">${name}</div>
    <div class="value ${tone === "bad" ? "bad" : ""}">${esc(value)}</div>
    <div class="sub">${esc(sub) || "&nbsp;"}</div>
  </div>`;
}

function bars(list) {
  return `<div class="cmp">${list
    .map(
      (b) => `<div class="cmprow"><span class="cname${b.own ? " own" : ""}">${esc(b.name)}</span>
        <span class="track"><i class="${b.own ? "mine" : "theirs"}" style="width:calc((100% - 48px) * ${b.width / 100})"></i>
          <span class="cval${b.own ? " own" : ""}" style="left:calc((100% - 48px) * ${b.width / 100} + 6px)">${esc(b.text)}</span></span></div>`,
    )
    .join("")}</div>`;
}

function strip(marks, axis) {
  const grid = axis.ticks
    .map((t) => `<i class="gl${t.value === 0 ? " zero" : ""}" style="left:${t.left}%"></i>`)
    .join("");
  const rows = marks
    .map(
      (m, i) => `<div class="mrow" style="top:${i * ROW_PX}px" title="${esc(m.title)}">
        <i class="rng ${m.inside ? "" : "off"}" style="left:${m.low}%;width:${Math.max(m.high - m.low, 0.3)}%"></i>
        <i class="dotm" style="left:${m.left}%"></i></div>`,
    )
    .join("");
  const labels = axis.ticks
    .map((t) => `<span class="tl${t.value === 0 ? " zero" : ""}" style="left:${t.left}%">${esc(t.text)}</span>`)
    .join("");
  return `<div class="strip" style="height:${marks.length * ROW_PX + 4}px">${grid}${rows}</div>
    <div class="ticks">${labels}</div>`;
}

function cellHtml(c, axis) {
  if (!c) return `<div class="scell"></div>`;
  return `<div class="scell">
    <div class="cellhead">${esc(c.heading)}</div>
    <div class="figs">
      ${figure("Lean", c.lean.text, { tone: c.lean.tone, title: c.lean.title })}
      ${figure("Typical miss", c.miss.text, { title: "On average, how far the forecast is from the year’s bookings, as a share of those bookings, whichever way it misses." })}
      ${figure("Range", c.range.text, { tone: c.range.tone, title: c.range.title, sub: c.range.width })}
    </div>
    <div class="small sublabel">Typical miss, against three simple ways to forecast</div>
    ${bars(c.bars)}
    <div class="small sublabel">Each company: error of the forecast (dot) and its range (bar). Zero is the year’s bookings.</div>
    ${strip(c.strip, axis)}
  </div>`;
}

function segmentTable(seg) {
  const head = `<div class="trow thead"><div>Segment</div>${seg.columns.map((n) => `<div class="r">${esc(n)}</div>`).join("")}</div>`;
  const groups = seg.groups
    .map(
      (g) => `<div class="trow group"><div>${esc(g.name)}</div></div>${g.rows
        .map(
          (r) => `<div class="trow"><div>${esc(r.name)}</div>${r.cells
            .map((c) => `<div class="r"><b>${esc(c.dollars)}</b> <span class="small">${esc(c.share)}</span></div>`)
            .join("")}</div>`,
        )
        .join("")}`,
    )
    .join("");
  return `<section class="sect">
    <h2>By segment</h2>
    <p class="small note">Lean by segment: the forecast’s average error per company, in dollars and as a share of that segment’s bookings. Plus means high.</p>
    <div class="stable">${head}${groups}</div>
  </section>`;
}

function page(v) {
  const rows = v.rows
    .map(
      (r) => `<div class="srow"><div class="rname">${esc(r.name)}</div>${r.cells.map((c) => cellHtml(c, v.axis)).join("")}</div>`,
    )
    .join("");
  const limits = v.limits
    ? `<section class="sect"><h2>What this does and does not show</h2><ul class="plainlist">${v.limits.map((l) => `<li>${esc(l)}</li>`).join("")}</ul></section>`
    : "";
  return `${header()}
    <section class="top"><h1>${esc(v.headline)}</h1><p class="subline">${esc(v.subline)}</p></section>
    <section class="sheet scsheet">
      <div class="srow shead"><div></div>${v.columns.map((n) => `<div class="colname">${esc(n)}</div>`).join("")}</div>
      ${rows}
      ${v.segments ? segmentTable(v.segments) : ""}
      ${limits}
    </section>
    <footer class="foot"></footer>`;
}

async function main() {
  let doc = null;
  try {
    const res = await fetch(DATA);
    if (res.ok) doc = await res.json();
  } catch {
    doc = null;
  }
  if (!doc) {
    $app.innerHTML = `${header()}<p class="failure">The accuracy scorecard has not been generated.</p>`;
    return;
  }
  $app.innerHTML = page(buildScorecard(doc));
}

main();
