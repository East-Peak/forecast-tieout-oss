// Rendering for the accuracy page. Every figure comes from the view model; this file only lays it out.
import { installTips } from "./tip.js";
import { sidebarHtml } from "./shell.js";
import { buildScorecard } from "./scorecard-model.js";
import { checksView, SCHEMA_VERSION } from "./model.js";
import { loadManifest, resolveCompany, parseCompanyId, companyHref, companyFile } from "./company.js";

installTips();

const DATA = "data/scorecard.json";
const ROW_PX = 9; // one company's row in a strip

const $app = document.getElementById("app");

// The chosen company only decides the check count in the sidebar; the page itself is about the held-out companies.
const manifest = await loadManifest(fetch);
const company = manifest ? resolveCompany(manifest, parseCompanyId(location.search)) : null;
const toPage = (page, hash = "") => (manifest ? companyHref(manifest, company, { page, hash }) : `${page}${hash}`);

const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

const shell = (inner) => `<div class="shell">${sidebarHtml({
  current: "accuracy",
  href: (view) => toPage("index.html", view === "overview" ? "" : `#${view}`),
  accuracyHref: toPage("scorecard.html"),
  checksPending: true,
  note: "Synthetic companies",
})}<div class="main">${inner}</div></div>`;

function topbar() {
  return `<header class="topbar"><div class="planpill">Forecast accuracy</div></header>`;
}

function figure(value, tone, title, sub = "") {
  return `<div class="sfig"${title ? ` title="${esc(title)}"` : ""}>
    <div class="value${tone === "bad" ? " bad" : ""}">${esc(value)}</div>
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

function strip(marks, axis) {
  const grid = axis.ticks.map((t) => `<i class="gl${t.value === 0 ? " zero" : ""}" style="left:${t.left}%"></i>`).join("");
  const rows = marks
    .map(
      (m, i) => `<div class="mrow" style="top:${i * ROW_PX}px" title="${esc(m.title)}">
        <i class="rng${m.inside ? "" : " off"}" style="left:${m.low}%;width:${Math.max(m.high - m.low, 0.3)}%"></i>
        <i class="dotm" style="left:${m.left}%"></i></div>`,
    )
    .join("");
  const labels = axis.ticks.map((t) => `<span class="tl${t.value === 0 ? " zero" : ""}" style="left:${t.left}%">${esc(t.text)}</span>`).join("");
  return `<div class="strip" style="height:${marks.length * ROW_PX + 2}px">${grid}${rows}</div><div class="ticks">${labels}</div>`;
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
      ${figure(c.range.text, c.range.tone, c.range.width, c.range.width)}
    </div>
    ${bars(c.bars)}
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
    <span><i class="key-dot" style="background:var(--behind-text)"></i>${esc(v.rule)}</span>
  </div>`;
}

function page(v) {
  const head = `<div class="row head"><span></span>${v.columns.map((n) => `<span class="colhead"><b>${esc(n)}</b>${measureLabels(v.measures)}</span>`).join("")}</div>`;
  const rows = v.rows
    .map((r) => `<div class="row"><div class="lane">${esc(r.name)}</div>${r.cells.map((c) => cellHtml(c, v.axis)).join("")}</div>`)
    .join("");
  const limits = v.limits
    ? `<section class="sect"><h2>Test limits</h2><ul class="plainlist">${v.limits.map((l) => `<li>${esc(l)}</li>`).join("")}</ul></section>`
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

/** The check count lives in the main document; fetch it after the page has drawn and fill the reserved place in. */
async function fillChecks() {
  try {
    const res = await fetch(`data/${companyFile(company)}`);
    if (!res.ok) return;
    const data = await res.json();
    if (data.schema_version !== SCHEMA_VERSION) return; // a count from data this page cannot read would mislead
    const c = checksView(data);
    const slot = document.querySelector("[data-checks]");
    if (slot) slot.textContent = `${c.passing} of ${c.total}`;
    if (slot && c.notCompared) {
      slot.insertAdjacentHTML("afterend", `<span class="nc">${c.notCompared} not compared</span>`);
      slot.closest(".nav")?.classList.add("has-nc"); // the same wrapping the funnel page's sidebar gets
    }
  } catch {
    /* the count is a convenience; the link works without it */
  }
}

async function main() {
  let doc = null;
  try {
    const res = await fetch(DATA);
    if (res.ok) doc = await res.json();
  } catch {
    doc = null;
  }
  $app.innerHTML = shell(doc ? page(buildScorecard(doc)) : `${topbar()}<p class="failure">Forecast accuracy is unavailable.</p>`);
  fillChecks();
}

main();
