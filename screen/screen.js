// Rendering and events. Every figure comes from the view model; this file only lays it out.
import { buildView, segmentDetail, evidenceView, PART_COLORS } from "./model.js";

const DATA = "data/demand_limited_1.json";

const state = {
  doc: null,
  expanded: null, // the segment whose row is open
  drawer: false,
  scenario: "observed", // "observed" or "plan": the only two points the engine computed
  dealFilter: "won",
  how: false,
  small: false,
  unused: false,
  checks: false,
};

const $app = document.getElementById("app");
const $drawer = document.getElementById("drawer");

const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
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
    ? `<span class="whatif"><span>What if: 1 change</span><button type="button" data-action="reset">Reset</button></span>`
    : "";
  return `<header class="bar">
    <span class="brand">${esc(h.name)}</span>
    <span class="dim">${esc(h.period)}</span>
    <span class="fill"></span>
    ${whatIf}
    <span class="plan">${esc(h.plan)}</span>
    <span>${esc(h.asOf)}</span>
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
  const holding = v.scenario?.on ? v.scenario.holding : "";
  return `<section class="top">
    <h1>${esc(v.title)}</h1>
    <div class="figures">
      ${figure("Target", hd.target)}
      ${figure("The plan’s own inputs imply", hd.planImplied)}
      ${figure(hd.forecastLabel, hd.forecast, { was: hd.forecastWas, title: rangeWhy, sub: holding })}
      ${figure(hd.gapLabel, hd.gap, { tone: hd.gap.tone === "neutral" ? "" : hd.gap.tone, was: hd.gapWas })}
    </div>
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
  return `<div class="${cls}">
    <div class="name"><i class="dot ${r.tone}"></i><span>${r.isTotal ? "All segments" : esc(r.name)}</span></div>
    <div class="cell"><div class="num">${esc(r.target.text)}</div><div class="line3">${esc(r.targetShare)}</div></div>
    <div class="cell ${tint(r.plan.tone)}"><div class="num">${esc(r.plan.text)}</div>
      <div class="line2"><b class="${ink(r.plan.tone)}">${esc(r.planPct)}</b> of target</div>
      <div class="line3">${esc(r.planDelta)}</div></div>
    <div class="cell"><div class="num">${esc(r.closed.text)}</div><div class="line3"${sub}>${esc(r.open.text)}</div></div>
    <div class="cell ${tint(r.forecast.tone)}" ${rangeWhy ? `title="${esc(rangeWhy)}"` : ""}>
      <div class="num">${esc(r.forecast.text)}${was(r.forecastWas)}</div>
      <div class="line2"><b class="${ink(r.forecast.tone)}">${esc(r.forecastPct)}</b> of target</div>
      <div class="fbar"><i class="c" style="${pctStyle(r.fbar.closed.left, r.fbar.closed.width)}"></i><i class="t" style="${pctStyle(r.fbar.rest.left, r.fbar.rest.width)}"></i><i class="tick" style="left:${r.fbar.tick}%"></i></div></div>
    <button type="button" class="cell" data-action="expand" data-segment="${esc(r.name)}" aria-expanded="${open}">
      <div class="num ${r.gap.tone === "neutral" ? "" : r.gap.tone}">${esc(r.gap.text)}${was(r.gapWas)}</div>
      <div class="line3">${esc(r.gapNote)}</div></button>
    <button type="button" class="cell why" data-action="expand" data-segment="${esc(r.name)}" aria-expanded="${open}" aria-label="Where the gap comes from, ${esc(r.name)}">
      <div class="dbar"><i class="zero" style="left:${v.barZero}%"></i>${segs}</div>
      <div class="line3">${esc(r.why)}</div></button>
  </div>${open ? renderExpansion(v, r) : ""}`;
}

function renderItem(v, it, d, extra = "") {
  const live = it.hasEvidence && v.scenario?.on;
  const rg = it.range;
  const bar =
    rg.kind === "na"
      ? ""
      : `<span class="ibar"><i class="zero"></i><i class="rg ${rg.tone}" style="${pctStyle(rg.left, rg.width)}"></i></span>`;
  const rangeText =
    live && rg.kind !== "na"
      ? `<span class="rangetext good">${esc(v.scenario.addBack.text)} to the forecast</span>`
      : `<span class="rangetext ${rg.tone === "neutral" ? "" : rg.tone}">${rg.kind === "na" ? show(rg) : esc(rg.text)}</span>`;
  const count = it.count ? ` <span class="lane">${esc(it.count)}</span>` : "";
  const evNote = it.evidence.note ? ` title="${esc(it.evidence.note)}"` : "";
  const body = `<span><span style="font-weight:${live ? 600 : 500}">${esc(it.name)}</span> <span class="lane">${esc(it.lane)}</span></span>
    <span class="r plan">${esc(it.plan.text)}</span>
    <span class="r"><b style="font-weight:600"${evNote}>${it.evidence.kind === "na" ? show(it.evidence) : esc(it.evidence.text)}</b>${count}</span>
    <span class="rangecell">${bar}${rangeText}</span>`;
  const cls = `item cols${live ? " live" : ""}${extra}`;
  return it.hasEvidence
    ? `<button type="button" class="${cls}" data-action="evidence" data-evidence-trigger aria-label="Evidence behind ${esc(it.name)}, ${esc(it.lane)}">${body}</button>`
    : `<div class="${cls}">${body}</div>`;
}

function renderExpansion(v, r) {
  const d = segmentDetail(state.doc, r.name, { scenario: state.scenario });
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
  const checks = `<button type="button" class="link" data-action="checks" aria-expanded="${state.checks}">${esc(c.text)}</button>
    ${
      state.checks
        ? `<ul class="plainlist">${c.items
            .map(
              (i) =>
                `<li class="${i.ok ? "" : "fail"}" ${i.basis ? `title="${esc(i.basis)}"` : ""}>${esc(i.name)}: ${i.ok ? "ok" : `differs by ${esc(i.difference)} ${esc(i.unit)}`}${i.kind === "independent" ? " (independent)" : ""}</li>`,
            )
            .join("")}</ul>`
        : ""
    }`;
  return `<footer class="foot">${unused}${checks}</footer>`;
}

function renderPage() {
  const v = buildView(state.doc, { scenario: state.scenario });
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

// ---- the drawer -------------------------------------------------------------------------------

function renderDrawer(v) {
  const e = state.drawer ? evidenceView(state.doc) : null;
  if (!e) {
    $drawer.innerHTML = "";
    return;
  }
  const keep = $drawer.querySelector(".drawer")?.scrollTop ?? 0;
  const sc = v.scenario;
  const on = sc?.on;
  const toggle = sc
    ? `<div class="toggle${on ? " on" : ""}">
        <span class="small">What if it ran</span>
        <span class="seg" role="group" aria-label="What if">${sc.positions
          .map((p) => `<button type="button" data-action="scenario" data-value="${p.key === "plan" ? "plan" : "observed"}" aria-pressed="${(p.key === "plan") === !!on}">${esc(p.label)} ${esc(p.text)}</button>`)
          .join("")}</span>
        <button type="button" class="btn" data-action="reset"${on ? "" : " disabled"}>Reset</button>
        <span class="small" style="flex-basis:100%">${on ? `${esc(sc.addBack.text)} to the forecast, ` : ""}${esc(sc.holding)}.</span>
      </div>`
    : "";
  const deals = e.deals.filter((d) => d.outcome === state.dealFilter);
  const lanes = e.estimatorLanes
    .map((l) => `<dd>${esc(l.name)}: ${l.reason ? `<span class="na" title="${esc(l.reason)}">${esc(l.text)}</span>` : `${esc(l.text)}, weight ${esc(l.weight)}`}</dd>`)
    .join("");
  const how = state.how
    ? `<div class="how" id="how">${esc(e.estimator ?? "")}<dl>${Object.entries(e.definitions)
        .map(([k, d]) => `<dt>${esc(k.replace(/_/g, " "))}</dt><dd>${esc(d)}</dd>`)
        .join("")}${lanes ? `<dt>modeled rate by source</dt>${lanes}` : ""}</dl></div>`
    : "";
  const n = e.quarters.length;
  const cols = `style="grid-template-columns:repeat(${n}, minmax(0, 1fr))"`;
  const h = (x) => `${x}%`;
  $drawer.innerHTML = `<div class="scrim" data-action="close"></div>
  <aside class="drawer" role="dialog" aria-modal="true" aria-labelledby="dtitle">
    <div class="dhead"><div class="grow"><div class="small">${esc(e.subtitle)}</div><h2 id="dtitle">${esc(e.title)}</h2></div>
      <button type="button" class="close" data-action="close" aria-label="Close"><svg aria-hidden="true" width="14" height="14" viewBox="0 0 14 14" fill="none" stroke="#1f2328" stroke-width="1.6" stroke-linecap="round"><path d="M2 2l10 10M12 2L2 12"/></svg></button></div>
    <div class="rates">
      <div><span class="label">The plan assumed</span><span class="big">${esc(e.plan.text)}</span><span class="small">${esc(e.plan.source)}</span></div>
      <div class="low"><span class="label">Running at, ${esc(e.raw.label)}</span><span class="big">${esc(e.raw.text)}</span><span class="small">${esc(e.raw.detail)}</span></div>
      <div class="low" title="${esc(e.estimator ?? "")}"><span class="label">Running at, ${esc(e.modeled.label)}</span><span class="big">${esc(e.modeled.text)}</span>
        <span class="small">${esc(e.counts.text)}</span></div>
    </div>
    <div class="small">${esc(e.window)} <button type="button" class="link" data-action="how" aria-expanded="${state.how}">How this is counted</button></div>
    ${how}
    ${toggle}
    <div class="chart">
      <div class="key"><h3>By quarter created</h3><span><i class="sw won"></i>won</span><span><i class="sw lost"></i>lost</span><span><i class="sw open"></i>unresolved</span></div>
      <div class="quarters" ${cols}>${e.quarters
        .map((q) => `<div class="q"><i class="open" style="height:${h(q.heightPct.unresolved)}"></i><i class="lost" style="height:${h(q.heightPct.lost)}"></i><i class="won" style="height:${h(q.heightPct.won)}"></i></div>`)
        .join("")}</div>
      <div class="qlabels" ${cols}>${e.quarters.map((q) => `<div>${esc(q.label)}<b>${esc(q.sub)}</b></div>`).join("")}</div>
    </div>
    <div><h3 style="padding-bottom:6px">By source</h3>${e.sources
      .map(
        (s) => `<div class="srcrow"><div>${esc(s.name)}</div>
          <div class="sb"><i class="won" style="width:${h(s.widthPct.won)}"></i><i class="lost" style="width:${h(s.widthPct.lost)}"></i><i class="open" style="width:${h(s.widthPct.unresolved)}"></i></div>
          <div class="t"><b>${s.won} won</b> · ${s.lost} lost · ${s.unresolved} unresolved</div></div>`,
      )
      .join("")}</div>
    <div>
      <div class="dealtools">
        <span class="seg" role="group" aria-label="Deals">
          <button type="button" data-action="filter" data-value="won" aria-pressed="${state.dealFilter === "won"}">Won ${e.counts.won ?? ""}</button>
          <button type="button" data-action="filter" data-value="lost" aria-pressed="${state.dealFilter === "lost"}">Lost ${e.counts.lost ?? ""}</button>
        </span><span class="grow"></span>
        <span class="small">${esc(e.totals[state.dealFilter].text)} ${state.dealFilter === "won" ? "booked" : "in lost deals"}</span></div>
      <div class="deal h"><div>Opportunity</div><div>Source</div><div>Created</div><div>Closed</div><div class="r">Open</div><div class="r">${state.dealFilter === "won" ? "Booked" : "Amount"}</div></div>
      ${deals
        .map(
          (d) => `<div class="deal"><div class="id">${esc(d.id)}</div><div>${esc(d.source)}</div><div class="small">${esc(d.created)}</div><div class="small">${esc(d.closed)}</div>
            <div class="r small">${esc(d.days)}</div><div class="r amt">${show(d.amount)}</div></div>`,
        )
        .join("")}
    </div>
  </aside>`;
  const panel = $drawer.querySelector(".drawer");
  if (panel) panel.scrollTop = keep;
}

// ---- events -----------------------------------------------------------------------------------

function closeDrawer() {
  if (!state.drawer) return;
  state.drawer = false;
  renderPage();
  document.querySelector("[data-evidence-trigger]")?.focus();
}

const actions = {
  expand(el) {
    const seg = el.dataset.segment;
    state.expanded = state.expanded === seg ? null : seg;
    state.small = false;
    renderPage();
    document.querySelector(`[data-action="expand"][data-segment="${CSS.escape(seg)}"]`)?.focus();
  },
  evidence() {
    state.drawer = true;
    renderPage();
    $drawer.querySelector(".close")?.focus();
  },
  close: closeDrawer,
  scenario(el) {
    state.scenario = el.dataset.value;
    renderPage();
    $drawer.querySelector('[aria-pressed="true"][data-action="scenario"]')?.focus();
  },
  reset() {
    state.scenario = "observed";
    renderPage();
  },
  filter(el) {
    state.dealFilter = el.dataset.value;
    renderDrawer(buildView(state.doc, { scenario: state.scenario }));
  },
  how() {
    state.how = !state.how;
    renderDrawer(buildView(state.doc, { scenario: state.scenario }));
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
