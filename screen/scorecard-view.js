// The accuracy page laid out as HTML. Every figure comes from the view model; this file only lays it out.

const ROW_PX = 9; // one company's row in a strip

const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

export function topbar() {
  return `<header class="topbar"><div class="planpill">Forecast accuracy</div></header>`;
}

const meter = (m) =>
  `<span class="meter"><i class="band" style="left:${m.low}%;width:${m.high - m.low}%"></i><i class="at${m.off ? " off" : ""}" style="left:${m.at}%"></i></span>`;

function figure(value, tone, title, sub = "", mark = "") {
  return `<div class="sfig"${title ? ` title="${esc(title)}"` : ""}>
    <div class="value${tone === "bad" ? " bad" : ""}">${esc(value)}</div>${mark}
    <div class="sub">${esc(sub)}</div>
  </div>`;
}

function bars(list) {
  return `<div class="cmp">${list
    .map(
      (b) => `<div class="cmprow" title="${esc(b.title)}"><span class="cname${b.own ? " own" : ""}">${esc(b.name)}</span>
        <span class="track"><i class="${b.own ? "mine" : "theirs"}" style="width:${b.width}%"></i></span>
        <span class="cval${b.own ? " own" : ""}">${esc(b.text)}</span></div>`,
    )
    .join("")}</div>`;
}

function strip(marks, axis, aim) {
  const grid = axis.ticks.map((t) => `<i class="gl${t.value === 0 ? " zero" : ""}" style="left:${t.left}%"></i>`).join("");
  const rows = marks
    .map(
      (m, i) => `<div class="mrow" style="top:${i * ROW_PX}px" title="${esc(m.title)}">
        <i class="rng${m.inside ? "" : " off"}" style="left:${m.low}%;width:${Math.max(m.high - m.low, 0.3)}%"></i>
        <i class="dotm" style="left:${m.left}%"></i></div>`,
    )
    .join("");
  const labels = axis.ticks.map((t) => `<span class="tl${t.value === 0 ? " zero" : ""}" style="left:${t.left}%">${esc(t.text)}</span>`).join("");
  const band = `<i class="aim" style="left:${aim.low}%;width:${aim.high - aim.low}%"></i><i class="avg${aim.off ? " off" : ""}" style="left:${aim.mean}%"></i>`;
  return `<div class="strip" style="height:${marks.length * ROW_PX + 2}px">${band}${grid}${rows}</div><div class="ticks">${labels}</div>`;
}

function measureLabels(measures) {
  return `<div class="sfigs mlabels">${measures.map((m) => `<span title="${esc(m.title)}">${esc(m.label)}</span>`).join("")}</div>`;
}

function cellHtml(c, axis) {
  if (!c) return `<div class="scell"></div>`;
  return `<div class="scell">
    <div class="cellhead">${esc(c.heading)}</div>
    <div class="sfigs">
      ${figure(c.lean.text, c.lean.tone, "")}
      ${figure(c.miss.text, "", "")}
      ${figure(c.range.text, c.range.tone, c.range.width, c.range.width, meter(c.range.meter))}
    </div>
    ${bars(c.bars)}
    ${strip(c.strip, axis, c.aim)}
  </div>`;
}

function segmentTable(seg) {
  const head = `<div class="trow thead"><div>Segment</div>${seg.columns.map((n) => `<div class="r">${esc(n)}</div>`).join("")}</div>`;
  const groups = seg.groups
    .map(
      (g) => `<div class="trow group"><div>${esc(g.name)}</div></div>${g.rows
        .map(
          (r) => `<div class="trow"><div>${esc(r.name)}</div>${r.cells
            .map((c) => `<div class="r"><b>${esc(c.dollars)}</b> <span class="share">${esc(c.share)}</span></div>`)
            .join("")}</div>`,
        )
        .join("")}`,
    )
    .join("");
  return `<section class="sect">
    <h2 title="How far the forecast ran high or low per company, in dollars and as a share of segment bookings. Positive means the forecast was high.">High / low by segment</h2>
    <div class="stable">${head}${groups}</div>
  </section>`;
}

function legend(v) {
  return `<div class="legend">
    <span><i class="key-bar own"></i>forecast, average miss</span>
    <span><i class="key-bar other"></i>plan, run rate, weighted pipeline</span>
    <span title="Each row is one company. The dot is the forecast error and the bar is its range. Zero is the actual annual bookings."><i class="key-dot" style="background:var(--peak)"></i>each company: error and range</span>
    <span><i class="key-aim"></i>aim</span>
    <span><i class="key-avg"></i>average</span>
    ${v.misses.map((m) => `<span><i class="${m.mark === "range" ? "key-range" : "key-dot"}" style="background:var(--behind-text)"></i>${esc(m.text)}</span>`).join("")}
  </div>`;
}

export function pageHtml(v) {
  const head = `<div class="row head"><span></span>${v.columns.map((n) => `<span class="colhead"><b>${esc(n)}</b>${measureLabels(v.measures)}</span>`).join("")}</div>`;
  const rows = v.rows
    .map((r) => `<div class="row"><div class="lane">${esc(r.name)}</div>${r.cells.map((c) => cellHtml(c, v.axis)).join("")}</div>`)
    .join("");
  const limits = v.limits
    ? `<section class="sect"><details><summary>Test limits</summary><ul class="plainlist">${v.limits.map((l) => `<li>${esc(l)}</li>`).join("")}</ul></details></section>`
    : "";
  return `${topbar()}<main class="page">
    <h1>${esc(v.headline)}</h1>
    <p class="subline" title="${esc(v.subline.title)}">${esc(v.subline.text)}</p>
    <div class="gridbox"><div class="sgrid">${head}${rows}</div></div>
    ${legend(v)}
    ${v.segments ? segmentTable(v.segments) : ""}
    ${limits}
  </main>`;
}

