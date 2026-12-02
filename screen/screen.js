// Rendering and events. Every figure comes from the view model; this file only lays it out.
import { buildView, segmentDetail, cellDrawer, itemDrawer, arrangeTable, toggleScenario, PART_COLORS } from "./model.js";

const DATA = "data/demand_limited_1.json";

const CAP = 100; // rows painted before "show all"

const state = {
  doc: null,
  expanded: null, // the segment whose row is open
  drawer: null, // { kind: "cell", segment, cell } or { kind: "item", id }
  opener: null, // selector of what opened the drawer, to give focus back
  back: null, // the drawer this one was opened from, one level: { drawer, opener }
  active: null, // the one what-if that is on: a scenario id, or null
  table: {}, // the open drawer's table: { sortKey, dir, filter, all }
  how: false,
  support: false,
  small: false,
  unused: false,
  checks: false,
};

const $app = document.getElementById("app");
const $drawer = document.getElementById("drawer");

const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const CHEVRON = `<svg class="chev" aria-hidden="true" width="10" height="10" viewBox="0 0 10 10" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M3.5 1.5L7 5L3.5 8.5"/></svg>`;
const pctStyle = (left, width) => `left:${left}%;width:${width}%`;

/** A figure, or a quiet "not available" with its reason on hover. */
function show(cell) {
  if (cell.kind === "na") return `<span class="na" title="${esc(cell.reason)}">${esc(cell.text)}</span>`;
  if (cell.kind === "substituted") return `<span title="${esc(cell.reason)}">${esc(cell.text)}*</span>`;
  return esc(cell.text);
}

// ---- the page ---------------------------------------------------------------------------------

function renderHeader(v) {
  const h = v.header;
  const whatIf = v.scenario?.on
    ? `<span class="whatif"><span class="chip" title="${esc(`${v.scenario.chip}. ${v.scenario.hint}`)}">${esc(v.scenario.chip)}</span><button type="button" data-action="reset">Reset</button></span>`
    : "";
  return `<header class="bar">
    <span class="brand">${esc(h.name)}</span>
    <span class="dim">${esc(h.period)}</span>
    <span class="fill"></span>
    ${whatIf}
    <span class="plan">${esc(h.plan)}</span>
    <span class="asof">${esc(h.asOf)}</span>
    <span class="synthetic">${esc(h.synthetic)}</span>
  </header>`;
}

function renderAlert(v) {
  if (!v.alert) return "";
  const list = v.alert.failing
    .map((f) => `<li>${esc(f.label)}: differs by ${esc(f.difference)} ${esc(f.unit)}</li>`)
    .join("");
  return `<div class="alert" role="alert">${esc(v.alert.text)}<ul>${list}</ul></div>`;
}

function figure(label, value, { tone = "", was = null, title = "", sub = "" } = {}) {
  const old = was ? ` <span class="strike">${esc(was.text)}</span>` : "";
  return `<div class="figure"${title ? ` title="${esc(title)}"` : ""}>
    <div class="label">${esc(label)}</div>
    <div class="value ${tone}">${esc(value.text)}${old}</div>
    ${sub ? `<div class="sub">${esc(sub)}</div>` : ""}
  </div>`;
}

function renderTop(v) {
  const hd = v.headline;
  const rangeWhy = hd.forecastRange.kind === "na" ? `No range: ${hd.forecastRange.reason}` : "";
  const why = hd.forecastWhy;
  return `<section class="top">
    <h1>${esc(v.title)}</h1>
    <div class="figures">
      ${figure("Target", hd.target)}
      ${figure("The plan’s own inputs imply", hd.planImplied)}
      ${figure(hd.forecastLabel, hd.forecast, { was: hd.forecastWas, title: why || rangeWhy })}
      ${figure(hd.gapLabel, hd.gap, { tone: hd.gap.tone === "neutral" ? "" : hd.gap.tone, was: hd.gapWas })}
    </div>
    <p class="hintline">Every underlined number opens what is behind it.</p>
  </section>`;
}

function legend(v) {
  const sw = (key, text) => `<span><i class="sw" style="background:${PART_COLORS[key]}"></i>${text}</span>`;
  const before = v.scenario?.on ? ", before the change" : "";
  return `<div class="legend"><b>Where the gap comes from${before}</b>
    ${sw("plan_never_tied", "never tied")}${sw("state_against_phasing", "behind on deals")}
    ${sw("assumptions_not_holding", "assumptions")}${sw("evidence_refresh_of_unstated_inputs", "model refresh")}</div>`;
}

function renderRow(v, r) {
  const open = state.expanded === r.name;
  const tint = (t) => (t === "bad" ? "tint-bad" : t === "good" ? "tint-good" : "");
  const ink = (t) => (t === "bad" ? "b-bad" : t === "good" ? "b-good" : "");
  const was = (c) => (c ? ` <span class="strike">${esc(c.text)}</span>` : "");
  const segs = r.bar
    .filter((s) => s.width > 0)
    .map((s) => `<i style="${pctStyle(s.left, s.width)};background:${s.color}"></i>`)
    .join("");
  const rangeWhy = r.forecastRange.kind === "na" ? `No range: ${r.forecastRange.reason}` : "";
  const sub = r.open.amount.kind === "na" ? ` title="${esc(r.open.amount.reason)}"` : "";
  const cls = `grid row${r.isTotal ? " total" : ""}${r.focus ? " focus" : ""}`;
  const cellBtn = (kind, extra, inner, title = "") => {
    const on = state.drawer?.kind === "cell" && state.drawer.segment === r.name && state.drawer.cell === kind;
    return `<button type="button" class="cell ${extra}" data-action="cell" data-cell="${kind}" data-segment="${esc(r.name)}" aria-expanded="${on}"${title ? ` title="${esc(title)}"` : ""}>${CHEVRON}${inner}</button>`;
  };
  return `<div class="${cls}">
    <div class="name"><i class="dot ${r.tone}"></i><span>${r.isTotal ? "All segments" : esc(r.name)}</span></div>
    ${cellBtn("target", "", `<div class="num">${esc(r.target.text)}</div><div class="line3">${esc(r.targetShare)}</div>`)}
    ${cellBtn("plan", tint(r.plan.tone), `<div class="num">${esc(r.plan.text)}</div>
      <div class="line2"><b class="${ink(r.plan.tone)}">${esc(r.planPct)}</b> of target</div>
      <div class="line3">${esc(r.planDelta)}</div>`)}
    ${cellBtn("closed", "", `<div class="num">${esc(r.closed.text)}</div><div class="line3 opensub"${sub}>${esc(r.open.count)} open${r.open.amount.kind === "na" ? "" : `<span class="listed"> · ${esc(r.open.amount.text)} listed</span>`} · ${esc(r.open.expected)}</div>`)}
    ${cellBtn("forecast", tint(r.forecast.tone), `<div class="num">${esc(r.forecast.text)}${was(r.forecastWas)}</div>
      <div class="line2"><b class="${ink(r.forecast.tone)}">${esc(r.forecastPct)}</b> of target</div>
      <div class="fbar"><i class="c" style="${pctStyle(r.fbar.closed.left, r.fbar.closed.width)}"></i><i class="t" style="${pctStyle(r.fbar.rest.left, r.fbar.rest.width)}"></i><i class="tick" style="left:${r.fbar.tick}%"></i></div>`, rangeWhy)}
    <button type="button" class="cell" data-action="expand" data-segment="${esc(r.name)}" aria-expanded="${open}">${CHEVRON}
      <div class="num ${r.gap.tone === "neutral" ? "" : r.gap.tone}">${esc(r.gap.text)}${was(r.gapWas)}</div>
      <div class="line3">${esc(r.gapNote)}</div></button>
    <button type="button" class="cell why" data-action="expand" data-segment="${esc(r.name)}" aria-expanded="${open}" aria-label="Where the gap comes from, ${esc(r.name)}">${CHEVRON}
      <div class="dbar"><i class="zero" style="left:${v.barZero}%"></i>${segs}</div>
      <div class="line3">${esc(r.why)}</div></button>
  </div>${open ? renderExpansion(v, r) : ""}`;
}

function renderItem(v, it, d, extra = "") {
  const live = it.live;
  const rg = it.range;
  const bar =
    rg.kind === "na"
      ? ""
      : `<span class="ibar"><i class="zero"></i><i class="rg ${rg.tone}" style="${pctStyle(rg.left, rg.width)}"></i></span>`;
  const ring = it.soft ? `<i class="soft" role="img" aria-label="soft" title="This input's dollars move a lot with how much the model leans on the wider company."></i>` : "";
  const rangeText =
    live && rg.kind !== "na"
      ? `<span class="rangetext good">${ring}${esc(v.scenario.addBack.text)} to the forecast</span>`
      : `<span class="rangetext ${rg.tone === "neutral" ? "" : rg.tone}">${ring}${rg.kind === "na" ? show(rg) : esc(rg.text)}</span>`;
  const count = it.count ? ` <span class="lane">${esc(it.count)}</span>` : "";
  const evNote = it.evidence.note ? ` title="${esc(it.evidence.note)}"` : "";
  const unlike = it.notLikeForLike ? `<span class="nl" title="${esc(it.notLikeForLike.reason)}">${esc(it.notLikeForLike.text)}</span>` : "";
  const body = `<span><span class="${it.hasDrawer ? "opens" : ""}" style="font-weight:${live ? 600 : 500}">${esc(it.name)}</span> <span class="lane">${esc(it.lane)}</span>${unlike}</span>
    <span class="r plan">${esc(it.plan.text)}</span>
    <span class="r"><b style="font-weight:600"${evNote}>${it.evidence.kind === "na" ? show(it.evidence) : esc(it.evidence.text)}</b>${count}</span>
    <span class="rangecell">${bar}${rangeText}</span>`;
  const cls = `item cols${live ? " live" : ""}${extra}`;
  const label = it.hasEvidence ? "Evidence behind" : "What if, for";
  return it.hasDrawer
    ? `<button type="button" class="${cls}" data-action="item" data-item-id="${esc(it.itemId)}" aria-label="${label} ${esc(it.name)}, ${esc(it.lane)}">${body}</button>`
    : `<div class="${cls}">${body}</div>`;
}

function renderExpansion(v, r) {
  const d = segmentDetail(state.doc, r.name, { active: state.active });
  const parts = d.parts
    .map(
      (p) => `<div class="part"><i class="sw" style="background:${p.color}"></i>
        <span><span class="t">${esc(p.title)}</span><br><span class="n">${esc(p.note)}</span></span>
        <span class="v ${p.tone === "neutral" ? "" : p.tone}"${p.reason ? ` title="${esc(p.reason)}"` : ""}>${esc(p.text)}${p.substituted ? "*" : ""}</span></div>`,
    )
    .join("");
  const reconcile = d.reconciles
    ? "the four parts add up exactly"
    : `the four parts differ from the gap by ${esc(d.difference)} cents`;
  const items = d.items.map((it) => renderItem(v, it, d)).join("");
  const smaller = d.smaller.count
    ? `<button type="button" class="smaller" data-action="small" aria-expanded="${state.small}"><span>${esc(d.smaller.text)}</span><span>${show(d.smaller.range)}</span></button>
       ${state.small ? `<div class="smalllist">${d.smaller.items.map((it) => renderItem(v, it, d)).join("")}</div>` : ""}`
    : "";
  return `<div class="expand">
    <div>
      <div class="xhead"><h3>${esc(d.heading)}</h3><span class="small">${reconcile}</span></div>
      ${parts}
      <div class="part sum"><span></span><span>Gap to target</span><span class="v">${esc(d.total.text)}</span></div>
    </div>
    <div class="items">
      <div class="cols thead"><h3>Plan assumptions against evidence</h3><span class="r">Plan</span><span class="r">Running at</span>
        <span class="rng"><span>shrinks</span><span>worth, this year</span><span>adds</span></span></div>
      ${items}${smaller}
    </div>
  </div>`;
}

function renderFooter(v) {
  const u = v.unused;
  const unused = `<button type="button" class="link" data-action="unused" aria-expanded="${state.unused}">${esc(u.text)}</button>
    ${
      state.unused
        ? `<ul class="plainlist">${u.notes.map((n) => `<li>${esc(n)}</li>`).join("")}${u.items
            .map((i) => `<li>${esc(i.metric)}${i.lane ? `, ${esc(i.lane)}` : ""} (${esc(i.when)}): ${esc(i.reason)}</li>`)
            .join("")}</ul>`
        : ""
    }`;
  const c = v.checks;
  const row = (i) => {
    const what = i.status === "failed" ? `differs by ${esc(i.difference)} ${esc(i.unit)}` : i.status === "skipped" ? `skipped${i.reason ? `, ${esc(i.reason)}` : ""}` : "ok";
    return `<li class="${i.status === "failed" ? "fail" : i.status === "skipped" ? "skip" : ""}"${i.basis ? ` title="${esc(i.basis)}"` : ""}>${esc(i.name)}: ${what}${i.kind === "independent" ? " (independent)" : ""}</li>`;
  };
  const checks = `<button type="button" class="link" data-action="checks" aria-expanded="${state.checks}" title="${c.independent} of them compare two separately computed sources">${esc(c.text)}</button>
    ${state.checks ? `<ul class="plainlist">${c.items.map(row).join("")}</ul>` : ""}`;
  const firm = v.firmnessLine ? `<span>${esc(v.firmnessLine)}</span>` : "";
  const accuracy = `<a class="link" href="scorecard.html">How accurate is the forecast</a>`;
  return `<footer class="foot">${unused}${checks}${firm}${accuracy}</footer>`;
}

function renderPage() {
  const v = buildView(state.doc, { active: state.active });
  $app.innerHTML = `${renderAlert(v)}${renderHeader(v)}${renderTop(v)}
    <section class="sheet"><div class="sheet-inner">
      <div class="grid head"><div>Segment</div><div class="r">Target</div><div class="r">Plan’s own inputs imply</div>
        <div class="r">Closed to date</div><div class="r">Forecast</div><div class="r">Gap to target</div><div>${legend(v)}</div></div>
      ${v.rows.map((r) => renderRow(v, r)).join("")}
      <div class="grid axis"><div></div><div></div><div></div><div></div><div></div><div></div><div><span>shrinks the gap</span><span>adds to the gap</span></div></div>
    </div></section>
    ${renderFooter(v)}`;
  renderDrawer(v);
}

// ---- the drawers ------------------------------------------------------------------------------

const COL_WIDTH = { id: "106px", source: "minmax(0,1.3fr)", stage: "minmax(0,1fr)", created: "74px", closed: "74px", cycle: "48px", days: "48px", age: "40px", amount: "74px", prob: "54px", expected: "88px" };
Object.assign(COL_WIDTH, {
  month: "72px", ramped: "64px", open: "64px", load: "44px", admissions: "72px", exits: "64px", used: "60px",
  start: "92px", months: "74px", tenured: "86px", opps: "56px", sourced: "70px", employment: "88px", assignment: "100px",
  opportunities: "88px", role: "44px", segment: "minmax(0,1fr)", planned: "88px", slip: "84px", employed: "64px", short: "88px",
});
const SORT_FIRST = { id: "asc", source: "asc", stage: "asc", month: "asc", start: "asc", planned: "asc", employment: "asc", assignment: "asc", role: "asc", segment: "asc" };

function head(title, subtitle) {
  const back = state.back ? `<button type="button" class="link back" data-action="back">Back</button>` : "";
  return `<div class="dhead"><div class="grow">${back}<div class="small">${esc(subtitle)}</div><h2 id="dtitle">${esc(title)}</h2></div>
    <button type="button" class="close" data-action="close" aria-label="Close"><svg aria-hidden="true" width="14" height="14" viewBox="0 0 14 14" fill="none" stroke="#1f2328" stroke-width="1.6" stroke-linecap="round"><path d="M2 2l10 10M12 2L2 12"/></svg></button></div>`;
}

function renderChart(chart, key) {
  const bar = (b) =>
    b.kind === "na"
      ? `<i class="b na" title="${esc(b.reason)}"></i>`
      : `<i class="b ${b.role}" style="height:${b.pct}%"></i>`;
  const tick = (t) => (t.kind === "na" ? `<i class="tk na" title="${esc(t.reason)}"></i>` : `<i class="tk" style="bottom:${t.pct}%"></i>`);
  const cols = chart.months
    .map(
      (m) => `<div class="mc-col ${m.closed ? "shut" : "ahead"}" title="${esc(m.title)}">
        <div class="mc-bars">${m.bars.map(bar).join("")}${tick(m.tick)}</div>
        <div class="mc-l">${esc(m.label)}${m.fyTag ? `<b>${esc(m.fyTag)}</b>` : ""}</div></div>`,
    )
    .join("");
  const legend = key
    .map((k) => `<span><i class="ks ks-${k.shape} ${k.role}"></i>${esc(k.text)}</span>`)
    .join("");
  return `<div class="chart"><div class="mc-top">${esc(chart.scale.text)}</div>
    <div class="mchart mode-${chart.mode}">${cols}</div>
    <div class="key mc-key">${legend}${chart.mode === "target" ? "<span>light months are open</span>" : ""}</div></div>`;
}

function renderTable(table) {
  const t = state.table;
  const a = arrangeTable(table, { sortKey: t.sortKey, dir: t.dir, filter: t.filter, limit: t.all ? 0 : CAP });
  const tpl = `style="grid-template-columns:${a.columns.map((c) => COL_WIDTH[c.key]).join(" ")}"`;
  const th = a.columns
    .map((c) => {
      const on = a.sortKey === c.key;
      return `<button type="button" class="th${c.align ? " r" : ""}" data-action="sort" data-key="${c.key}" aria-sort="${on ? (a.dir === "asc" ? "ascending" : "descending") : "none"}"${c.hint ? ` title="${esc(c.hint)}"` : ""}>${esc(c.label)}${on ? (a.dir === "asc" ? " ↑" : " ↓") : ""}</button>`;
    })
    .join("");
  const rows = a.rows
    .map(
      (r) => `<div class="deal" ${tpl}>${a.columns
        .map((c) => {
          const cell = r.cells[c.key];
          const cls = `${c.align ? "r " : ""}${c.key === "id" ? "id" : c.key === "amount" || c.key === "expected" ? "amt" : "small"}`;
          if (c.key === "expected") {
            const mark = cell.imputed ? `<span title="${esc(cell.reason)}">*</span>` : "";
            return `<div class="${cls} exp"${cell.detail ? ` title="${esc(cell.detail)}"` : ""}><i class="ebar" style="width:${r.bar ?? 0}%"></i><span>${esc(cell.text)}${mark}</span></div>`;
          }
          return `<div class="${cls}"${cell.detail ? ` title="${esc(cell.detail)}"` : ""}>${cell.kind === "na" ? show(cell) : esc(cell.text)}</div>`;
        })
        .join("")}</div>`,
    )
    .join("");
  const filters =
    a.filterOptions.length > 1
      ? `<span class="seg filters" role="group" aria-label="Filter">${a.filterOptions
          .map((o) => `<button type="button" data-action="filter" data-value="${esc(o.value ?? "")}" aria-pressed="${a.filter === o.value}">${esc(o.label)} ${o.count}${o.expected ? ` <span class="fx">${esc(o.expected.text)}</span>` : ""}</button>`)
          .join("")}</span>`
      : "";
  return `<div class="dtable">
    <div class="dealtools">${filters}<span class="grow"></span><span class="small tline">${esc(a.total.line)}</span></div>
    ${a.note ? `<div class="small">${esc(a.note)}</div>` : ""}
    <div class="deal h" ${tpl}>${th}</div>${rows}
    ${a.hidden ? `<button type="button" class="link more" data-action="showall">Show all ${a.matching}</button>` : ""}
  </div>`;
}

function renderComposition(c) {
  const fill = ["c-closed", "c-open", "c-reopen", "c-future"];
  const bar = c.parts.map((p, i) => (p.cents > 0 ? `<i class="${fill[i]}" style="${pctStyle(p.left, p.width)}"></i>` : "")).join("");
  const legend = c.parts
    .map(
      (p, i) => `<div class="cpart"${p.detail ? ` title="${esc(p.detail)}"` : ""}><i class="sw ${fill[i]}"></i><span class="small">${esc(p.label)}</span><b class="num">${esc(p.text)}</b></div>`,
    )
    .join("");
  const hint = c.parts[1].hint ? `<span class="hint" title="${esc(c.parts[1].hint)}">What open deals include</span>` : "";
  return `<div class="comp"><div class="cbar">${bar}</div><div class="cparts">${legend}</div>${hint}</div>`;
}

function renderCellDrawer(d) {
  const figs = d.totals
    .map((f) => `<div><span class="label">${esc(f.label)}</span><span class="big">${esc(f.text)}${f.was ? ` <span class="strike">${esc(f.was.text)}</span>` : ""}</span></div>`)
    .join("");
  const inputs = d.inputs
    ? `<div class="inputs"><h3 style="padding-bottom:6px">Plan’s stated inputs</h3>${d.inputs
        .map((i) =>
          i.hasDrawer
            ? `<button type="button" class="inrow" data-action="item" data-from-drawer data-item-id="${esc(i.itemId)}"><span class="opens">${esc(i.metric)}</span><span class="small">${esc(i.lane)}</span><b>${esc(i.plan)}</b></button>`
            : `<div class="inrow"><span>${esc(i.metric)}</span><span class="small">${esc(i.lane)}</span><b>${esc(i.plan)}</b></div>`,
        )
        .join("")}</div>`
    : "";
  const note = d.beforeWhatIf ? `<div class="small">The composition is before the what-if.</div>` : "";
  return `${head(d.title, d.subtitle)}
    <div class="rates two">${figs}</div>
    ${d.composition ? renderComposition(d.composition) : ""}${note}
    ${renderChart(d.chart, d.key)}
    ${d.table ? renderTable(d.table) : ""}${inputs}`;
}

function renderToggle(t) {
  const pos = t.positions
    .map((p) => {
      const pressed = p.key === "plan" ? t.on : !t.on;
      const text = p.kind === "na" ? show(p) : esc(p.text);
      return `<button type="button" data-action="scenario" data-value="${p.key}" data-id="${esc(t.id)}" aria-pressed="${pressed}">${esc(p.label)} ${text}</button>`;
    })
    .join("");
  return `<div class="toggle${t.on ? " on" : ""}">
    <span class="small">What if it ran</span>
    <span class="seg" role="group" aria-label="What if">${pos}</span>
    <button type="button" class="btn" data-action="reset"${state.active ? "" : " disabled"}>Reset</button>
    <span class="small" style="flex-basis:100%"${t.baseline ? ` title="${esc(t.baseline)}"` : ""}>${t.on ? `${esc(t.addBack.text)} to the forecast. ` : ""}${esc(t.sentence)}.${t.elsewhere ? " Turning this on replaces the other what-if." : ""}</span>
  </div>`;
}

function renderFirmness(f) {
  if (!f || f.kind === "not_run") return "";
  if (f.kind === "absent" || f.kind === "mismatch") return `<div class="small firm">${esc(f.text)}</div>`;
  if (f.kind === "not_varied") return `<div class="small firm">${esc(f.reason.charAt(0).toUpperCase() + f.reason.slice(1))}.</div>`;
  const rows = f.rows
    .map((r) => {
      const value = r.kind === "value" ? esc(r.text) : `<span class="na"${r.reason ? ` title="${esc(r.reason)}"` : ""}>${esc(r.text)}</span>`;
      return `<div class="frow"><span>${esc(r.label)}</span><b>${value}</b></div>`;
    })
    .join("");
  const cover = f.coverage ? `<div class="small">${esc(f.coverage)}</div>` : "";
  return `<div class="firm"><div class="small fhead"><span>${esc(f.sentence)}</span><span class="hint" title="${esc(f.how)}">How to read this</span></div>${rows}${cover}</div>`;
}

function lanesHtml(lanes) {
  return lanes
    .map((l) => `<dd>${esc(l.name)}: ${l.reason ? `<span class="na" title="${esc(l.reason)}">${esc(l.text)}</span>` : `${esc(l.text)}, weight ${esc(l.weight)}`}</dd>`)
    .join("");
}

function boxHtml(b, i, d) {
  const unlike = i === 1 && d.notLikeForLike ? `<span class="nl" title="${esc(d.notLikeForLike.reason)}">${esc(d.notLikeForLike.text)}</span>` : "";
  const big = b.na
    ? `<span class="big na" title="${esc(b.reason)}">${esc(b.text)}</span>`
    : `<span class="big${b.wide ? " wide" : ""}"${b.hint ? ` title="${esc(b.hint)}"` : ""}>${esc(b.text)}</span>`;
  return `<div${b.low ? ' class="low"' : ""}><span class="label"${b.labelHint ? ` title="${esc(b.labelHint)}"` : ""}>${esc(b.label)}</span>${unlike}${big}<span class="small">${esc(b.sub)}</span></div>`;
}

// ---- the charts of the input drawers ------------------------------------------------------------

function renderSeries(chart, title = "") {
  const bar = (b) =>
    b.na ? `<i class="b na" title="${esc(b.reason)}"></i>` : `<i class="b s-${b.cls}${b.overlay ? " ov" : ""}" style="height:${b.pct}%"></i>`;
  const cols = chart.months
    .map(
      (m) => `<div class="mc-col${m.faded ? " faded" : ""}" title="${esc(m.title)}">
        <div class="mc-bars">${m.bars.map(bar).join("")}${m.tick ? `<i class="tk" style="bottom:${m.tick.pct}%"></i>` : ""}</div>
        <div class="mc-l">${esc(m.label)}${m.tag ? `<b>${esc(m.tag)}</b>` : ""}</div></div>`,
    )
    .join("");
  const lines = chart.lines.length
    ? `<div class="mc-lines">${chart.lines.map((l) => `<i class="ln s-${l.key}${l.dashed ? " dashed" : ""}${l.dotted ? " dotted" : ""}" style="bottom:${l.pct}%"><span>${esc(l.text)}</span></i>`).join("")}</div>`
    : "";
  const key = chart.key
    .map((k) => (k.shape ? `<span><i class="ks ks-${k.shape} s-${k.cls}"></i>${esc(k.text)}</span>` : `<span>${esc(k.text)}</span>`))
    .join("");
  return `<div class="chart">${title ? `<div class="key"><h3>${esc(title)}</h3></div>` : ""}<div class="mc-top">${esc(chart.scale.text)}</div>
    <div class="mchart">${cols}${lines}</div><div class="key mc-key">${key}</div></div>`;
}

function renderRamp(r) {
  const W = 600;
  const H = 120;
  const pt = ([x, y]) => `${(x * W).toFixed(1)},${((1 - y) * H).toFixed(1)}`;
  const X = (x) => (x * W).toFixed(1);
  const Y = (y) => ((1 - y) * H).toFixed(1);
  const drops = ["plan", "fitted"]
    .filter((k) => r.crossingX[k] !== null)
    .map((k) => `<line class="drop s-${k}" x1="${X(r.crossingX[k])}" x2="${X(r.crossingX[k])}" y1="${Y(r.half)}" y2="${H}"/>`)
    .join("");
  const svg = `<svg class="ramp" viewBox="0 0 ${W} ${H}" role="img" aria-label="Ramp curve">
    <line class="half" x1="0" x2="${W}" y1="${Y(r.half)}" y2="${Y(r.half)}"/>
    <polyline class="curve s-plan" points="${r.plan.map(pt).join(" ")}"/>
    <polyline class="curve s-fitted" points="${r.fitted.map(pt).join(" ")}"/>
    ${drops}
    ${r.dots.map((d) => `<circle class="rawdot" cx="${X(d.x)}" cy="${Y(d.y)}" r="3.5"><title>${esc(d.title)}</title></circle>`).join("")}
  </svg>`;
  const labels = `<div class="ramp-x" style="grid-template-columns:repeat(${r.months}, minmax(0, 1fr))">${r.labels.map((m) => `<div>${m}</div>`).join("")}</div>`;
  const key = r.key.map((k) => `<span><i class="ks ks-${k.shape} s-${k.cls}"></i>${esc(k.text)}</span>`).join("");
  return `<div class="chart"><div class="mc-top">${esc(r.top)}</div>${svg}${labels}<div class="key mc-key">${key}</div></div>`;
}

function renderStrip(st) {
  const dots = st.dots.map((d) => `<i class="sdot" style="left:${d.x}%;bottom:${d.level * 9}px" title="${esc(d.title)}"></i>`).join("");
  const med = st.median ? `<i class="smed" style="left:${st.median.x}%" title="${esc(st.median.text)}"><span>${esc(st.median.text)}</span></i>` : "";
  return `<div class="chart"><div class="strip" style="height:${st.levels * 9 + 14}px">${dots}${med}</div>
    <div class="strip-x"><span>${esc(st.zeroText)}</span><span>${esc(st.reachText)}</span></div></div>`;
}

function renderRows(columns, rows, cells) {
  const tpl = `style="grid-template-columns:minmax(0,1fr) ${columns.slice(1).map(() => "104px").join(" ")}"`;
  return `<div class="dtable"><div class="deal h" ${tpl}>${columns.map((c, i) => `<div${i ? ' class="r"' : ""}>${esc(c)}</div>`).join("")}</div>${rows
    .map((r) => `<div class="deal" ${tpl}>${cells(r).map((c, i) => `<div class="${i ? "r " : ""}small">${c}</div>`).join("")}</div>`)
    .join("")}</div>`;
}

function renderPooling(p) {
  const rows = p.support.rows;
  const open = state.support
    ? renderRows(p.support.columns, rows, (r) => [esc(r.name), esc(r.numeratorText), esc(r.denominatorText), esc(r.rate)])
    : "";
  return `<button type="button" class="link" data-action="support" aria-expanded="${state.support}" title="${esc(p.hint)}">${esc(p.title)}</button>${open}`;
}

function renderInputBody(d) {
  const lines = (list) => list.map((l) => `<div class="small">${esc(l.text)}</div>`).join("");
  switch (d.rowsKind) {
    case "monthly_flow": {
      const src = renderRows(["Lane", "MQLs", "Opportunities", "Rate"], d.bySource.rows, (r) => [
        esc(r.name), esc(r.mqlsText), r.opportunities.kind === "na" ? show(r.opportunities) : esc(r.opportunities.text), r.reason ? show({ kind: "na", text: r.rate, reason: r.reason }) : esc(r.rate),
      ]);
      const cover = d.coverage ? `<div class="small"><span class="hint" title="${esc(d.coverage.hint)}">${esc(d.coverage.text)}</span></div>` : "";
      const pool = d.pooling ? `<div class="pool" title="${esc(d.pooling.hint)}">${lines(d.pooling.lines)}</div>` : "";
      const offer = d.offerRatio.lines.length ? `<div class="pool" title="${esc(d.offerRatio.hint)}">${lines(d.offerRatio.lines)}</div>` : "";
      return `${renderSeries(d.chart)}${src}${cover}${pool}${offer}${d.pooling ? renderPooling(d.pooling) : ""}`;
    }
    case "person_month":
      return `${d.charts.map((c) => renderSeries(c, c.title)).join("")}${renderTable(d.table)}
        ${d.pooling ? `<div class="pool small" title="${esc(d.pooling.hint)}">${esc(d.pooling.text)}</div>${renderPooling(d.pooling)}` : ""}`;
    case "team_month":
      return `${renderSeries(d.chart)}${d.rampLine ? `<div class="small" title="${esc(d.howTaken)}">${esc(d.rampLine)}</div>` : ""}${renderTable(d.table)}`;
    case "person_months":
      return `${renderRamp(d.ramp)}${renderTable(d.table)}<div class="small">${esc(d.rowsLine)}</div>`;
    case "requisitions":
      return `${renderStrip(d.strip)}${renderTable(d.table)}`;
    default:
      return `${renderSeries(d.chart)}${renderTable(d.table)}`;
  }
}

function renderInputDrawer(d) {
  const how = state.how
    ? `<div class="how"><dl>${d.how.entries.map((e) => `<dt>${esc(e.label)}</dt><dd>${esc(e.text)}</dd>`).join("")}${d.how.lanes.length ? `<dt>modeled by lane</dt>${lanesHtml(d.how.lanes)}` : ""}</dl></div>`
    : "";
  return `${head(d.title, d.subtitle)}<div class="rates">${d.boxes.map((b, i) => boxHtml(b, i, d)).join("")}</div>
    <div class="small">${esc(d.window)} <button type="button" class="link" data-action="how" aria-expanded="${state.how}">How this is counted</button></div>${how}
    ${d.toggle ? renderToggle(d.toggle) : ""}${renderFirmness(d.firmness)}${renderInputBody(d)}`;
}

function renderItemDrawer(d) {
  if (d.rowsKind) return renderInputDrawer(d);
  const boxes = d.hasEvidence
    ? d.boxes.map((b, i) => boxHtml(b, i, d)).join("")
    : `<div><span class="label">The plan assumed</span><span class="big">${esc(d.planText)}</span><span class="small">${esc(d.owner)}</span></div>
       <div><span class="label">Running at</span><span class="big">${d.observed.kind === "na" ? show(d.observed) : esc(d.observed.text)}</span></div>`;
  let body = "";
  if (d.hasEvidence) {
    const e = d;
    const lanes = lanesHtml(e.estimatorLanes);
    const how = state.how
      ? `<div class="how">${esc(e.estimator ?? "")}<dl>${Object.entries(e.definitions)
          .map(([k, t]) => `<dt>${esc(k.replace(/_/g, " "))}</dt><dd>${esc(t)}</dd>`)
          .join("")}${lanes ? `<dt>modeled by source</dt>${lanes}` : ""}</dl></div>`
      : "";
    const n = e.quarters.length;
    const cols = `style="grid-template-columns:repeat(${n}, minmax(0, 1fr))"`;
    const h = (x) => `${x}%`;
    const key = e.hasLost
      ? `<span><i class="sw won"></i>won</span><span><i class="sw lost"></i>lost</span><span><i class="sw open"></i>unresolved</span>`
      : `<span><i class="sw won"></i>won</span>`;
    body = `<div class="small">${esc(e.window)} <button type="button" class="link" data-action="how" aria-expanded="${state.how}">How this is counted</button></div>${how}
      ${d.toggle ? renderToggle(d.toggle) : ""}${renderFirmness(d.firmness)}
      <div class="chart">
        <div class="key"><h3>By quarter created</h3>${key}</div>
        <div class="quarters" ${cols}>${e.quarters
          .map((q) => `<div class="q"><i class="open" style="height:${h(q.heightPct.unresolved)}"></i><i class="lost" style="height:${h(q.heightPct.lost)}"></i><i class="won" style="height:${h(q.heightPct.won)}"></i></div>`)
          .join("")}</div>
        <div class="qlabels" ${cols}>${e.quarters.map((q) => `<div>${esc(q.label)}<b>${esc(q.sub)}</b></div>`).join("")}</div>
      </div>
      <div><h3 style="padding-bottom:6px">By source</h3>${e.sources
        .map(
          (s) => `<div class="srcrow"><div>${esc(s.name)}</div>
            <div class="sb"><i class="won" style="width:${h(s.widthPct.won)}"></i><i class="lost" style="width:${h(s.widthPct.lost)}"></i><i class="open" style="width:${h(s.widthPct.unresolved)}"></i></div>
            <div class="t"><b>${s.won} won</b>${e.hasLost ? ` · ${s.lost} lost · ${s.unresolved} unresolved` : ""}</div></div>`,
        )
        .join("")}</div>
      ${renderTable(e.table)}`;
  } else {
    body = `${d.toggle ? renderToggle(d.toggle) : ""}${renderFirmness(d.firmness)}<div class="small">${esc(d.noRows)}.</div>`;
  }
  return `${head(d.title, d.subtitle)}<div class="rates${d.hasEvidence ? "" : " two"}">${boxes}</div>${body}`;
}

function renderDrawer() {
  const dr = state.drawer;
  const model = !dr
    ? null
    : dr.kind === "cell"
      ? cellDrawer(state.doc, dr.segment, dr.cell, { active: state.active })
      : itemDrawer(state.doc, dr.id, { active: state.active });
  document.body.classList.toggle("drawer-open", !!model);
  if (!model) {
    $drawer.innerHTML = "";
    return;
  }
  const keep = $drawer.querySelector(".drawer")?.scrollTop ?? 0;
  $drawer.innerHTML = `<aside class="drawer" role="dialog" aria-modal="false" aria-labelledby="dtitle">${dr.kind === "cell" ? renderCellDrawer(model) : renderItemDrawer(model)}</aside>`;
  const panel = $drawer.querySelector(".drawer");
  if (panel) panel.scrollTop = keep;
}

// ---- events -----------------------------------------------------------------------------------

function openDrawer(drawer, opener, { fromDrawer = false } = {}) {
  const same = JSON.stringify(drawer) === JSON.stringify(state.drawer);
  if (!same) state.table = {};
  // one level of way back, only when the new view was opened from inside the old one
  state.back = fromDrawer && state.drawer && !same ? { drawer: state.drawer, opener: state.opener } : fromDrawer ? state.back : null;
  state.drawer = drawer;
  state.opener = fromDrawer && state.back ? state.back.opener : opener;
  state.how = false;
  state.support = false;
  renderPage();
  $drawer.querySelector(".close")?.focus();
}

function closeDrawer() {
  if (!state.drawer) return;
  const back = state.opener;
  state.drawer = null;
  state.back = null;
  renderPage();
  if (back) document.querySelector(back)?.focus();
}

function goBack() {
  if (!state.back) return;
  const { drawer, opener } = state.back;
  state.back = null;
  state.drawer = drawer;
  state.opener = opener;
  state.table = {};
  state.how = false;
  state.support = false;
  renderPage();
  $drawer.querySelector(".close")?.focus();
}

const redrawDrawer = () => renderDrawer();

const actions = {
  expand(el) {
    const seg = el.dataset.segment;
    state.expanded = state.expanded === seg ? null : seg;
    state.small = false;
    renderPage();
    document.querySelector(`[data-action="expand"][data-segment="${CSS.escape(seg)}"]`)?.focus();
  },
  cell(el) {
    const { cell, segment } = el.dataset;
    openDrawer({ kind: "cell", segment, cell }, `[data-action="cell"][data-cell="${cell}"][data-segment="${CSS.escape(segment)}"]`);
  },
  item(el) {
    const id = el.dataset.itemId;
    openDrawer({ kind: "item", id }, `[data-action="item"][data-item-id="${CSS.escape(id)}"]`, { fromDrawer: "fromDrawer" in el.dataset });
  },
  close: closeDrawer,
  back: goBack,
  scenario(el) {
    state.active = toggleScenario(state.active, el.dataset.id, el.dataset.value);
    renderPage();
    $drawer.querySelector(`[data-action="scenario"][data-value="${el.dataset.value}"]`)?.focus();
  },
  reset() {
    state.active = null;
    renderPage();
  },
  sort(el) {
    const key = el.dataset.key;
    const t = state.table;
    const cur = arrangeTableState(key);
    t.sortKey = key;
    t.dir = cur;
    redrawDrawer();
  },
  filter(el) {
    state.table.filter = el.dataset.value === "" ? null : el.dataset.value;
    state.table.all = false;
    redrawDrawer();
  },
  showall() {
    state.table.all = true;
    redrawDrawer();
  },
  how() {
    state.how = !state.how;
    redrawDrawer();
  },
  support() {
    state.support = !state.support;
    redrawDrawer();
  },
  small() {
    state.small = !state.small;
    renderPage();
  },
  unused() {
    state.unused = !state.unused;
    renderPage();
  },
  checks() {
    state.checks = !state.checks;
    renderPage();
  },
};

/** Clicking a header sorts by it; clicking the sorted header again reverses it. */
function arrangeTableState(key) {
  const t = state.table;
  const dr = state.drawer;
  const model = dr.kind === "cell" ? cellDrawer(state.doc, dr.segment, dr.cell) : itemDrawer(state.doc, dr.id);
  const current = arrangeTable(model.table, { sortKey: t.sortKey, dir: t.dir, limit: 1 });
  if (current.sortKey === key) return current.dir === "asc" ? "desc" : "asc";
  return SORT_FIRST[key] ?? "desc";
}

document.addEventListener("click", (event) => {
  const el = event.target.closest("[data-action]");
  if (el) actions[el.dataset.action]?.(el);
});

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") closeDrawer();
});

// ---- start ------------------------------------------------------------------------------------

try {
  const res = await fetch(DATA);
  if (!res.ok) throw new Error(`${res.status}`);
  state.doc = await res.json();
  renderPage();
} catch (err) {
  $app.innerHTML = `<p class="failure">The data did not load (${esc(err.message)}). Serve this folder over http; see README.md.</p>`;
}
