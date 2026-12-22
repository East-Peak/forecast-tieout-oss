// The drawer's content: one renderer per kind of cell. Models come from model.js and funnel-model.js; this lays them out.
import { itemDrawer, arrangeTable } from "./model.js";
import { seriesDrawer } from "./series-drawer.js";
import { figuresDrawer } from "./funnel-model.js";
import { nextSort } from "./deals-model.js";
import { filterChips } from "./filter-model.js";
import { rateView } from "./rate-grid-model.js";
import { laneView } from "./lane-model.js";
import { laneFiguresHtml, laneRatesHtml, laneDealsHtml, sourceVolumeHtml, conversionHtml, cycleDealsHtml } from "./lane-volume-view.js";
import { conversionBySource, conversionAssumption } from "./conversion-model.js";
import { cycleDeals } from "./cycle-deals-model.js";
import { outcomeDeals, evidenceLanes } from "./outcome-deals-model.js";
import { outcomeCounts, outcomeTable, outcomeSection } from "./outcome-deals-view.js";

const CAP = 100; // rows painted before "show all"

/**
 * What the open drawer remembers between renders: its table's sort and filters, the what-if, the open "how".
 * `page` and `chart` mirror the URL hash (screen.js sets them before each render); `menu` is the open filter menu.
 */
export const ui = { table: {}, how: false, support: false, active: null, overall: null, small: false, unused: false, segment: null, page: null, chart: "monthly", records: null, month: null, menu: null, ovOpener: null, from: null, dealOpener: null, flowOpener: null, laneDeals: null, outcome: null, outcomeAll: false, outcomeSource: null };
/** What a drawer holds of its own (its list, its picks, its disclosures), at rest: each drawer opens on this, by a click or by Back. */
export const freshDrawer = () => ({ table: {}, records: null, laneDeals: null, month: null, outcome: null, outcomeAll: false, outcomeSource: null, how: false, support: false });

export const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
export const pctStyle = (left, width) => `left:${left}%;width:${width}%`;

/** A figure, or a quiet "not available" with its reason on hover. */
export function show(cell) {
  if (cell.kind === "na") return `<span class="na" title="${esc(cell.reason)}">${esc(cell.text)}</span>`;
  if (cell.kind === "substituted") return `<span title="${esc(cell.reason)}">${esc(cell.text)}*</span>`;
  return esc(cell.text);
}

const COL_WIDTH = { id: "106px", segment: "92px", source: "minmax(0,1.3fr)", stage: "minmax(0,1fr)", created: "74px", closed: "74px", cycle: "48px", days: "48px", age: "40px", amount: "74px", prob: "54px", expected: "88px" };
Object.assign(COL_WIDTH, {
  month: "72px", ramped: "64px", open: "64px", load: "44px", admissions: "72px", exits: "64px", used: "60px",
  start: "92px", months: "74px", tenured: "86px", opps: "56px", sourced: "70px", employment: "88px", assignment: "100px",
  today: "96px", status: "132px", opportunities: "88px", role: "44px", segment: "minmax(0,1fr)", planned: "88px", slip: "84px", employed: "64px", short: "88px",
});
// the deal table in the drawer has 420px, not a page: these widths leave the amount in view
// on the Deals page the segment is a short label, not the column that takes the slack
const PAGE_WIDTH = { segment: "104px", prob: "80px" };
const FIT_WIDTH = { id: "110px", source: "minmax(0,1.2fr)", stage: "minmax(0,1fr)", closed: "82px", created: "82px", status: "62px", cycle: "40px", amount: "62px", expected: "72px" };

/** A purely visual layer behind an open drawer (CSS gives it a light blur); it never takes a click, and there is none when no drawer is open. */
export const withBackdrop = (drawerHtml) => (drawerHtml ? `<div class="drawer-backdrop" aria-hidden="true"></div>${drawerHtml}` : "");

export const closeButton = `<button type="button" class="close" data-action="close" aria-label="Close"><svg aria-hidden="true" width="14" height="14" viewBox="0 0 14 14" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><path d="M2 2l10 10M12 2L2 12"/></svg></button>`;

export function head(title, subtitle) {
  return `<div class="dhead"><div class="grow"><div class="small">${esc(subtitle)}</div><h2 id="dtitle">${esc(title)}</h2></div>${closeButton}</div>`;
}

/** The "Monthly | Cumulative" switch, styled like the page's period control. */
function chartSwitch() {
  const b = (value, label) => `<button type="button" data-action="chart" data-value="${value}" data-key="chart:${value}" aria-pressed="${ui.chart === value}">${label}</button>`;
  return `<div class="period mc-mode" role="group" aria-label="Chart">${b("monthly", "Monthly")}${b("cumulative", "Cumulative")}</div>`;
}

/** One month's column: a button, so a click chooses that month as the period (a second click goes back to the full year). */
function column(m, inner) {
  return `<button type="button" class="mc-col ${m.closed ? "shut" : "ahead"}${m.inPeriod ? "" : " out"}" data-action="month" data-value="${m.month.replace("-", "")}" data-key="mc:${m.month}" title="${esc(m.title)}">
    ${inner}<span class="mc-l">${esc(m.label)}${m.fyTag ? `<b>${esc(m.fyTag)}</b>` : ""}</span></button>`;
}

/** The running view: actual so far (solid), forecast so far (dashed), plan so far, one point per month column. */
function renderBurnUp(sv) {
  const c = sv.cumulative;
  const n = c.months.length;
  const X = (i) => (((i + 0.5) / n) * 100).toFixed(2);
  const Y = (pct) => (100 - pct).toFixed(2);
  const line = (key) => c.months.map((m, i) => (m.pct[key] === null ? null : `${X(i)},${Y(m.pct[key])}`)).filter(Boolean);
  const closed = line("closed");
  const area = closed.length ? `<polygon class="area" points="${X(0)},100 ${closed.join(" ")} ${closed.at(-1).split(",")[0]},100"/>` : "";
  const poly = (cls, pts) => (pts.length > 1 ? `<polyline class="${cls}" points="${pts.join(" ")}"/>` : "");
  const svg = `<svg class="mc-cum" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">${area}${poly("ln-target", line("target"))}${poly("ln-forecast", line("forecast"))}${poly("ln-closed", closed)}</svg>`;
  const dot = (cls, pct) => (pct === null ? "" : `<i class="pt ${cls}" style="bottom:${pct}%"></i>`);
  const cols = c.months.map((m) => column(m, `<span class="mc-bars">${dot("t", m.pct.target)}${m.closed ? dot("a", m.pct.closed) : dot("f", m.pct.forecast)}</span>`)).join("");
  const key = [
    `<span><i class="ks ks-line s-closed"></i>actual so far</span>`,
    c.hasForecast ? `<span><i class="ks ks-line s-forecast"></i>forecast so far</span>` : "",
    `<span><i class="ks ks-line s-target"></i>plan so far</span>`,
  ].join("");
  return `<div class="chart"><div class="mc-head"><span class="mc-top">${esc(c.scale.text)}</span>${chartSwitch()}</div>
    <div class="mchart cum">${svg}${cols}</div>
    <div class="key mc-key">${key}</div></div>`;
}

/** The monthly bars, or the running view where the cell adds up and the switch says so. */
function renderMonths(sv) {
  if (sv.cumulative && ui.chart === "cumulative") return renderBurnUp(sv);
  const bar = (b) => (b.kind === "na" ? `<i class="b na"></i>` : `<i class="b ${b.role}" style="height:${b.pct}%"></i>`);
  const tick = (t) => (t.kind === "na" ? `<i class="tk na"></i>` : `<i class="tk" style="bottom:${t.pct}%"></i>`);
  const cols = sv.months.map((m) => column(m, `<span class="mc-bars">${m.bars.map(bar).join("")}${tick(m.tick)}</span>`)).join("");
  const legend = sv.key.map((k) => `<span><i class="ks ks-${k.shape} ${k.role}"></i>${esc(k.text)}</span>`).join("");
  const top = sv.cumulative
    ? `<div class="mc-head"><span class="mc-top">${esc(sv.scale.text)}</span>${chartSwitch()}</div>`
    : `<div class="mc-top">${esc(sv.scale.text)}</div>`;
  return `<div class="chart">${top}<div class="mchart">${cols}</div><div class="key mc-key">${legend}</div></div>`;
}

const CARET = `<svg aria-hidden="true" width="10" height="10" viewBox="0 0 10 10" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"><path d="M2 3.5l3 3 3-3"/></svg>`;

/** One small labeled button per filter; its menu is a group of checkboxes, so Tab, Space and Escape do what they should. */
function renderControl(c, scope) {
  const id = `fm-${scope}-${c.id}`;
  const open = ui.menu === `${scope}:${c.id}`;
  const where = `data-scope="${scope}" data-field="${c.id}"`;
  const options = c.options
    .map(
      (o) => `<label class="fopt"><input type="checkbox" ${where} data-action="ftoggle" data-value="${esc(o.value)}" data-key="fopt:${scope}:${c.id}:${esc(o.value)}"${o.selected ? " checked" : ""}><span>${esc(o.label)}</span><span class="n">${o.count}</span></label>`,
    )
    .join("");
  const menu = open
    ? `<div class="fmenu" id="${id}" role="group" aria-label="${esc(c.label)}">${options}${c.selected ? `<button type="button" class="fclear" ${where} data-action="fclear" data-key="fclear:${scope}:${c.id}">Clear ${esc(c.label.toLowerCase())}</button>` : ""}</div>`
    : "";
  return `<div class="fwrap"><button type="button" class="fbtn${c.selected ? " on" : ""}" ${where} data-action="fmenu" data-key="fbtn:${scope}:${c.id}" aria-expanded="${open}" aria-controls="${id}">${esc(c.label)}${c.selected ? `<b>${c.selected}</b>` : ""}${CARET}</button>${menu}</div>`;
}

/** The bar over a deals table: the filters, a search, the summary at right; below it one removable chip per active filter. */
function renderFilterBar(a, scope, compact) {
  const controls = a.bar.controls.map((c) => renderControl(c, scope)).join("");
  const search = compact
    ? ""
    : `<input type="search" class="fsearch" data-scope="${scope}" data-key="fq:${scope}" value="${esc(a.bar.query)}" placeholder="Search ID" aria-label="Search by opportunity ID" autocomplete="off" spellcheck="false">`;
  const chips = a.bar.chips
    .map(
      (c) => `<span class="chip has-x">${esc(c.label)}<button type="button" class="x" data-action="fclear" data-scope="${scope}" data-field="${c.field}" data-key="chip:${scope}:${c.field}" aria-label="Remove ${esc(c.label)}">&times;</button></span>`,
    )
    .join("");
  const row = a.bar.active
    ? `<div class="fchips"><span class="label">Filters</span>${chips}<button type="button" class="tool" data-action="fclearall" data-scope="${scope}" data-key="fclearall:${scope}">Clear all</button></div>`
    : "";
  return `<div class="fbar"><div class="fcontrols">${controls}${search}</div><span class="small tline" aria-live="polite">${esc(a.total.line)}</span></div>${row}`;
}

/**
 * A table of deals or of evidence rows. Deal tables (they have filter fields) take their filters and sort from the
 * hash on the page and from `ui.table` in the drawer; the evidence tables keep their one row of filter buttons.
 */
export function renderTable(table, scope = "drawer") {
  const page = scope === "page";
  const t = page ? { sort: ui.page.sort, filters: ui.page.filters, all: ui.table.all } : ui.table;
  const a = arrangeTable(table, { sortKey: t.sort?.key, dir: t.sort?.dir, filter: t.filter, filters: table.fields ? (t.filters ?? {}) : undefined, limit: t.all ? 0 : CAP });
  const deals = !!table.fields;
  const fit = deals && !page;
  const columns = fit ? a.columns.filter((c) => !c.wide) : a.columns;
  const widths = fit ? { ...COL_WIDTH, ...FIT_WIDTH } : deals ? { ...COL_WIDTH, ...PAGE_WIDTH } : COL_WIDTH;
  const tpl = `style="grid-template-columns:${columns.map((c) => widths[c.key]).join(" ")}"`;
  const th = columns
    .map((c) => {
      const on = a.sortKey === c.key;
      const next = nextSort({ key: a.sortKey, dir: a.dir }, c.key);
      return `<button type="button" class="th${c.align ? " r" : ""}" data-action="sort" data-scope="${scope}" data-key="${c.key}" data-dir="${next.dir}" aria-sort="${on ? (a.dir === "asc" ? "ascending" : "descending") : "none"}"${c.hint ? ` title="${esc(c.hint)}"` : ""}>${esc(c.label)}${on ? (a.dir === "asc" ? " ↑" : " ↓") : ""}</button>`;
    })
    .join("");
  const opens = columns[0]?.deal === true; // a deal's row opens the deal
  const rows = a.rows
    .map(
      (r) => `<div class="deal${table.pick && ui.month === r.id ? " sel" : ""}"${opens ? ` data-deal-row="${esc(r.id)}"` : ""}${table.pick ? ` data-month-row="${esc(r.id)}"` : ""} ${tpl}>${columns
        .map((c) => {
          const cell = r.cells[c.key];
          if (opens && c.key === "id") return `<div class="id"><button type="button" class="idlink" data-action="deal" data-deal-id="${esc(r.id)}" data-key="deal:${esc(r.id)}">${esc(cell.text)}</button></div>`;
          const cls = `${c.align ? "r " : ""}${c.key === "id" ? "id" : c.key === "amount" || c.key === "expected" ? "amt" : "small"}${cell.tone ? ` ${cell.tone}` : ""}`;
          if (c.key === "expected") {
            const mark = cell.imputed ? `<span title="${esc(cell.reason)}">*</span>` : "";
            return `<div class="${cls} exp"${cell.detail ? ` title="${esc(cell.detail)}"` : ""}><i class="ebar" style="width:${r.bar ?? 0}%"></i><span>${esc(cell.text)}${mark}</span></div>`;
          }
          return `<div class="${cls}"${cell.detail ? ` title="${esc(cell.detail)}"` : ""}>${cell.kind === "na" ? show(cell) : esc(cell.text)}${cell.mark ? '<i class="qdot" aria-hidden="true"></i>' : ""}</div>`;
        })
        .join("")}</div>`,
    )
    .join("");
  // the total row: the first column says how many, each money column its sum, the status column how they stand
  const foot = page && a.foot
    ? `<div class="deal total" ${tpl}>${columns
        .map((c, i) => `<div class="${c.align ? "r" : "small"}">${esc(i === 0 ? a.foot.label : c.sum ? a.foot.text[c.key] : c.key === "status" ? (a.foot.status ?? "") : "")}</div>`)
        .join("")}</div>`
    : "";
  const filters = deals
    ? renderFilterBar(a, scope, !page)
    : a.filterOptions.length > 1
      ? `<div class="dealtools"><span class="seg filters" role="group" aria-label="Filter">${a.filterOptions
          .map((o) => `<button type="button" data-action="filter" data-value="${esc(o.value ?? "")}" aria-pressed="${a.filter === o.value}">${esc(o.label)} ${o.count}${o.expected ? ` <span class="fx">${esc(o.expected.text)}</span>` : ""}</button>`)
          .join("")}</span><span class="grow"></span><span class="small tline">${esc(a.total.line)}</span></div>`
      : `<div class="dealtools"><span class="grow"></span><span class="small tline">${esc(a.total.line)}</span></div>`;
  const empty = a.matching
    ? ""
    : `<div class="fempty">No matching ${table.noun[1]} <button type="button" class="tool" data-action="fclearall" data-scope="${scope}" data-key="fclearall-empty:${scope}">Clear all</button></div>`;
  return `<div class="dealbox">${filters}
    <div class="dtable${fit ? " fit" : ""}">
    ${a.note ? `<div class="small">${esc(a.note)}</div>` : ""}
    <div class="deal h" ${tpl}>${th}</div>${rows}${foot}
    ${a.hidden ? `<button type="button" class="link more" data-action="showall">Show all ${a.matching}</button>` : ""}
    </div>${empty}</div>`;
}

function renderComposition(c) {
  const fill = ["c-closed", "c-open", "c-reopen", "c-future"];
  const bar = c.parts.map((p, i) => (p.cents > 0 ? `<i class="${fill[i]}" style="${pctStyle(p.left, p.width)}"></i>` : "")).join("");
  const legend = c.parts
    .map(
      (p, i) => `<div class="cpart"${p.detail ? ` title="${esc(p.detail)}"` : ""}><i class="sw ${fill[i]}"></i><span class="small">${esc(p.label)}</span><b class="num">${esc(p.text)}</b></div>`,
    )
    .join("");
  const hint = c.parts[1].hint ? `<span class="hint" title="${esc(c.parts[1].hint)}">Open deal scope</span>` : "";
  return `<div class="comp"><div class="cbar">${bar}</div><div class="cparts">${legend}</div>${hint}</div>`;
}

function renderToggle(t) {
  const pos = t.positions
    .map((p) => {
      const pressed = p.key === "plan" ? t.on : !t.on;
      const text = p.kind === "na" ? show(p) : esc(p.text);
      return `<button type="button" data-action="scenario" data-value="${p.key}" data-id="${esc(t.id)}" aria-pressed="${pressed}">${esc(p.label)} ${text}</button>`;
    })
    .join("");
  const words = [`${t.sentence}.`, t.elsewhere ? "Selecting this scenario replaces the active scenario." : "", t.baseline ?? ""].filter(Boolean);
  return `<div class="toggle${t.on ? " on" : ""}">
    <span class="small">Scenario</span>
    <div class="tgl"><span class="seg" role="group" aria-label="Scenario">${pos}</span>
      <button type="button" class="btn reset${ui.active ? "" : " idle"}" data-action="reset">Reset</button>
      <details class="info"><summary aria-label="Scenario details">i</summary><div class="pop">${words.map((w) => `<p>${esc(w)}</p>`).join("")}</div></details></div>
    <span class="small addback">${t.on ? `${esc(t.addBack.text)} to the forecast.` : ""}</span>
  </div>`;
}

function renderFirmness(f) {
  if (!f || f.kind === "not_run") return "";
  if (f.kind === "absent" || f.kind === "mismatch") return `<div class="small firm">${esc(f.text)}</div>`;
  if (f.kind === "not_varied") return `<div class="small firm">${esc(f.reason.charAt(0).toUpperCase() + f.reason.slice(1))}.</div>`;
  const pc = (n) => `${Number((n * 100).toFixed(2))}%`;
  const d = f.dots;
  // One row per run: name, a shared dollar track with the run's dot, value. Nothing joins the dots.
  const zero = d.zero === null ? "" : `<i class="dzero" style="left:${pc(d.zero)}"></i>`;
  const rows = d.dots
    .map((x) => `<span class="dl">${esc(x.label)}</span><span class="dtrack">${zero}<i class="dot ${x.filled ? "filled" : "hollow"}" style="left:${pc(x.pos)}"></i></span><b class="dv">${esc(x.text)}</b>`)
    .join("");
  const zeroCap = d.zero === null ? "" : `<span></span><span class="dtrack dcap"><span class="dzl" style="left:${pc(d.zero)}">$0</span></span><span></span>`;
  const missing = d.missing.map((r) => `<div class="small"><span class="na"${r.reason ? ` title="${esc(r.reason)}"` : ""}>${esc(r.label)}: ${esc(r.text)}</span></div>`).join("");
  const cover = f.coverage ? `<div class="small">${esc(f.coverage)}</div>` : "";
  return `<div class="firm"><div class="small fhead"><span>${esc(f.sentence)}</span></div><div class="dots" role="img" aria-label="${esc(d.dots.map((x) => `${x.label} ${x.text}`).join(", "))}" >${rows}${zeroCap}</div>${missing}${cover}</div>`;
}

/** The reading of the three dots, for the closed disclosure at the bottom of the drawer. */
const firmnessHow = (f) => (f?.kind === "varied" ? `<p class="small">${esc(f.how)}</p>` : "");

function lanesHtml(lanes) {
  return lanes
    .map((l) => `<dd>${esc(l.name)}: ${l.reason ? `<span class="na" title="${esc(l.reason)}">${esc(l.text)}</span>` : `${esc(l.text)}, weight ${esc(l.weight)}`}</dd>`)
    .join("");
}

/**
 * One figure of a comparison row, always in four rows: label, basis, value, note. A box with no basis or no
 * note still holds the row, so values sit on one line across the boxes and across the metrics.
 */
export const figureBox = ({ tone = "", label, labelCls = "", labelAttrs = "", basis = "", basisAttrs = "", value, valueCls = "", valueAttrs = "", note = "" }) =>
  `<div class="box${tone && tone !== "neutral" ? ` ${tone}` : ""}"><span class="label${labelCls}"${labelAttrs}>${label}</span><span class="nl"${basisAttrs}>${basis}</span><span class="big${valueCls}"${valueAttrs}>${value}</span><span class="small note">${note}</span></div>`;

function boxHtml(b, i, d) {
  const unlike = i === 1 ? d.notLikeForLike : null;
  return figureBox({
    tone: b.tone,
    label: esc(b.label),
    labelAttrs: b.labelHint ? ` title="${esc(b.labelHint)}"` : "",
    basis: unlike ? esc(unlike.text) : "",
    basisAttrs: unlike ? ` title="${esc(unlike.reason)}"` : "",
    value: esc(b.text),
    valueCls: b.na ? " na" : b.wide ? " wide" : "",
    valueAttrs: b.na ? ` title="${esc(b.reason)}"` : b.hint ? ` title="${esc(b.hint)}"` : "",
    note: esc(b.sub),
  });
}

// ---- the charts of the input drawers ------------------------------------------------------------

/** The picked month's own figures, one quiet row under the legend. */
function readoutHtml(r) {
  const fig = (label, value) => `<span><span>${esc(label)}</span> <b>${esc(String(value))}</b></span>`;
  return `<div class="mc-readout"><b>${esc(r.label)}</b>${fig("MQLs", r.mqls.toLocaleString("en-US"))}${fig("Opportunities created", r.opps.toLocaleString("en-US"))}${fig("Conversion", r.conversion)}${r.outside ? `<span class="chip">outside window</span>` : ""}</div>`;
}

function renderSeries(chart, title = "") {
  const bar = (b) =>
    b.na ? `<i class="b na" title="${esc(b.reason)}"></i>` : `<i class="b s-${b.cls}${b.overlay ? " ov" : ""}" style="height:${b.pct}%"></i>`;
  const cols = chart.months
    .map((m) => {
      const inner = `<div class="mc-bars">${m.bars.map(bar).join("")}${m.tick ? `<i class="tk" style="bottom:${m.tick.pct}%"></i>` : ""}</div>
        <div class="mc-l">${esc(m.label)}${m.tag ? `<b>${esc(m.tag)}</b>` : ""}</div>`;
      return chart.pick
        ? `<button type="button" class="mc-col${m.faded ? " faded" : ""}" data-action="pickmonth" data-month="${esc(m.month)}" data-key="pm:${esc(m.month)}" aria-pressed="${ui.month === m.month}" title="${esc(m.title)}">${inner}</button>`
        : `<div class="mc-col${m.faded ? " faded" : ""}" title="${esc(m.title)}">${inner}</div>`;
    })
    .join("");
  const lines = chart.lines.length
    ? `<div class="mc-lines">${chart.lines.map((l) => `<i class="ln s-${l.key}${l.dashed ? " dashed" : ""}${l.dotted ? " dotted" : ""}" style="bottom:${l.pct}%"><span>${esc(l.text)}</span></i>`).join("")}</div>`
    : "";
  const key = chart.key
    .map((k) => (k.shape ? `<span><i class="ks ks-${k.shape} s-${k.cls}"></i>${esc(k.text)}</span>` : `<span>${esc(k.text)}</span>`))
    .join("");
  const picked = chart.months.find((m) => m.readout && m.month === ui.month);
  const read = picked ? readoutHtml(picked.readout) : "";
  return `<div class="chart">${title ? `<div class="key"><h3>${esc(title)}</h3></div>` : ""}<div class="mc-top">${esc(chart.scale.text)}</div>
    <div class="mchart">${cols}${lines}</div><div class="key mc-key">${key}</div>${read}</div>`;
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
  const open = ui.support
    ? renderRows(p.support.columns, rows, (r) => [esc(r.name), esc(r.numeratorText), esc(r.denominatorText), esc(r.rate)])
    : "";
  return `<button type="button" class="link" data-action="support" aria-expanded="${ui.support}" title="${esc(p.hint)}">${esc(p.title)}</button>${open}`;
}

function renderInputBody(d) {
  const lines = (list) => list.map((l) => `<div class="small">${esc(l.text)}</div>`).join("");
  switch (d.rowsKind) {
    case "monthly_flow": {
      const src = renderRows(["Source", "MQLs", "Opportunities", "Rate"], d.bySource.rows, (r) => [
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
      return `${renderRamp(d.ramp)}${renderTable(d.table)}`;
    case "requisitions":
      return `${renderStrip(d.strip)}${renderTable(d.table)}`;
    default:
      return `${renderSeries(d.chart)}${renderTable(d.table)}`;
  }
}

function renderInputDrawer(d) {
  const how = `<dl class="mdl">${d.how.entries.map((e) => `<dt>${esc(e.label)}</dt><dd>${esc(e.text)}</dd>`).join("")}${d.how.lanes.length ? `<dt>Group estimates</dt>${lanesHtml(d.how.lanes)}` : ""}</dl>`;
  return `${head(d.title, d.subtitle)}<div class="rates">${d.boxes.map((b, i) => boxHtml(b, i, d)).join("")}</div>
    <div class="small">${esc(d.window)}</div>
    ${d.toggle ? renderToggle(d.toggle) : ""}${renderFirmness(d.firmness)}${renderInputBody(d)}${methodBlock(firmnessHow(d.firmness) + how)}`;
}

function renderItemDrawer(d) {
  if (d.rowsKind) return renderInputDrawer(d);
  const boxes = d.hasEvidence
    ? d.boxes.map((b, i) => boxHtml(b, i, d)).join("")
    : figureBox({ label: "Plan", value: esc(d.planText), note: esc(d.owner) }) +
      figureBox({ label: "Evidence", value: d.observed.kind === "na" ? show(d.observed) : esc(d.observed.text) });
  let body = "";
  if (d.hasEvidence) {
    const e = d;
    const lanes = lanesHtml(e.estimatorLanes);
    const how = `${e.estimator ? `<p class="small">${esc(e.estimator)}</p>` : ""}<dl class="mdl">${Object.entries(e.definitions)
      .map(([k, t]) => `<dt>${esc(k.replace(/_/g, " "))}</dt><dd>${esc(t)}</dd>`)
      .join("")}${lanes ? `<dt>Source estimates</dt>${lanes}` : ""}</dl>`;
    const n = e.quarters.length;
    const cols = `style="grid-template-columns:repeat(${n}, minmax(0, 1fr))"`;
    const h = (x) => `${x}%`;
    const key = e.hasLost
      ? `<span><i class="sw won"></i>won</span><span><i class="sw lost"></i>lost</span><span><i class="sw open"></i>unresolved</span>`
      : `<span><i class="sw won"></i>won</span>`;
    body = `${d.outcomes ? "" : `<div class="small">${esc(e.window)}</div>`}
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
          (s) => {
            const inner = `<div>${esc(s.name)}</div>
            <div class="sb"><i class="won" style="width:${h(s.widthPct.won)}"></i><i class="lost" style="width:${h(s.widthPct.lost)}"></i><i class="open" style="width:${h(s.widthPct.unresolved)}"></i></div>
            <div class="t"><b>${s.won} won</b>${e.hasLost ? ` · ${s.lost} lost · ${s.unresolved} unresolved` : ""}</div>`;
            return d.outcomes
              ? `<button type="button" class="srcrow" data-action="source" data-lane="${esc(s.lane)}" data-key="source:${esc(s.lane)}" aria-pressed="${s.lane === ui.outcomeSource}" aria-label="Deals of ${esc(s.name)}: ${s.won} won, ${s.lost} lost, ${s.unresolved} unresolved">${inner}</button>`
              : `<div class="srcrow">${inner}</div>`;
          },
        )
        .join("")}</div>
      ${d.outcomes ? outcomeSection(d.outcomes) : renderTable(e.table)}${methodBlock(firmnessHow(d.firmness) + how)}`;
  } else {
    body = `${d.toggle ? renderToggle(d.toggle) : ""}${renderFirmness(d.firmness)}<div class="small">${esc(d.noRows)}.</div>${methodBlock(firmnessHow(d.firmness))}`;
  }
  return `${head(d.title, d.subtitle)}<div class="rates${d.hasEvidence ? "" : " two"}">${boxes}</div>${body}`;
}

/** The figures at the top of a cell drawer; one with a scope carries a dotted underline and its note on hover. */
const boxesHtml = (boxes) =>
  boxes
    .map((b) => figureBox({ label: esc(b.label), labelCls: b.note ? " scoped" : "", labelAttrs: b.note ? ` title="${esc(b.note)}"` : "", value: esc(b.text), valueCls: b.absent ? " na" : "" }))
    .join("");

const scopeLine = (notes) => (notes?.length ? `<div class="small scopeline">${notes.map(esc).join(" ")}</div>` : "");

/** The filters the page is under, as fixed chips: the drawer's own filters are separate, and Clear there leaves these alone. */
const pageFilters = (labels) => (labels?.length ? `<div class="fchips pagefilters"><span class="label">Page filters</span>${labels.map((l) => `<span class="chip fixed" title="Page-level filter">${esc(l)}</span>`).join("")}</div>` : "");

/**
 * The one disclosure a drawer keeps for its method, closed and last. Its open state is remembered in `ui.how`, so
 * a re-render (a sort, a filter) does not close it. `inner` is markup; none, no disclosure.
 */
export const methodBlock = (inner) => (inner ? `<details class="method"${ui.how ? " open" : ""}><summary>Method</summary>${inner}</details>` : "");

const sentences = (list) => list.map((n) => `<div class="small">${esc(n.charAt(0).toUpperCase() + n.slice(1))}.</div>`).join("");

/** A single lane's win rate: its own figures, the groups it sits in, and its deals, in place of the estimate and the one-row source table. */
function renderLane(d) {
  return `${head(d.title, `${d.crumb} · ${d.period.name}`)}${pageFilters(d.pageFilters)}${laneFiguresHtml(d.lane)}
    ${d.rate?.resolution ? resolutionBar(d.rate.resolution, d.lane.caption, d.outcomes) : ""}${laneRatesHtml(d.lane)}${laneDealsHtml(d.lane)}${methodBlock(sentences(d.method))}`;
}

function renderFigures(d) {
  if (d.lane) return renderLane(d);
  const boxes = boxesHtml(d.boxes);
  return `${head(d.title, `${d.crumb} · ${d.period.name}`)}${pageFilters(d.pageFilters)}<div class="rates${d.boxes.length === 2 ? " two" : ""}">${boxes}</div>${scopeLine(d.scopeNotes)}${d.rate?.extremes ? extremesHtml(d.rate) : ""}
    ${d.rate?.resolution ? resolutionBar(d.rate.resolution, "", d.outcomes) : ""}${d.rate?.grid ? rateGridHtml(d.rate) : ""}${sentences(d.notes)}${d.lanes && !d.rate?.grid ? laneList(d.lanes) : ""}
    ${d.noDeals ? `<div class="small">No deals in window</div>` : ""}${d.conversion ? conversionHtml(d.conversion, "mql_to_opportunity") : ""}${assumptionLink(d.assumptionId)}${d.cycleDeals ? cycleDealsHtml(d.cycleDeals) : ""}${methodBlock(sentences(d.method))}`;
}

/** How the deals of the scope resolved: one bar of won, lost and unresolved (hatched), the counts under it. With `outcomes`, each count is a control that lists the deals it counted. */
const resolutionBar = (r, caption = "", outcomes = null) => `<div class="resolve"><div class="lvhead"><h3>Deal outcomes</h3>${outcomes?.window || caption ? `<span class="small">${esc(outcomes?.window ?? caption)}</span>` : ""}</div>
  <div class="rbar" role="img" aria-label="${esc(r.parts.map((p) => `${p.label} ${p.count}`).join(", "))}">${r.parts.map((p) => `<i class="part ${p.key}" style="width:${p.share}%"></i>`).join("")}</div>
  ${outcomes ? outcomeCounts(outcomes) : `<div class="counts">${r.parts.map((p) => `<span><i class="swatch ${p.key}"></i>${esc(p.label)} <b>${p.count.toLocaleString("en-US")}</b></span>`).join("")}</div>`}</div>${outcomes ? outcomeTable(outcomes) : ""}`;

/** The sources a figure was added up from: each with its deals and its own value. */
const laneList = (l) => `<div class="lanelist" role="table" aria-label="${esc(l.title)}"><div class="lh" role="row">${l.head.map((h, i) => `<span role="columnheader"${i ? ` class="r"` : ""}>${esc(h)}</span>`).join("")}</div>${l.rows.map((r) => `<div role="row">${r.map((c, i) => `<span role="cell"${i ? ` class="r"` : ""}>${esc(c)}</span>`).join("")}</div>`).join("")}</div>`;

/** The link to an assumption's drawer, or nothing where there is none. */
const assumptionLink = (id) => (id ? `<button type="button" class="link" data-action="item" data-item-id="${esc(id)}" data-key="item:${esc(id)}">Plan assumption</button>` : "");

/** The drawer behind a volume or money cell: the figures for the period, the chart, then the records. */
function renderSeriesDrawer(d) {
  const boxes = boxesHtml(d.boxes);
  const tabs = d.records?.options.length
    ? `<div class="period rec-tabs" role="group" aria-label="Records">${d.records.options.map((o) => `<button type="button" data-action="records" data-value="${o.id}" data-key="rec:${o.id}" aria-pressed="${d.records.current === o.id}">${esc(o.label)}</button>`).join("")}</div>`
    : "";
  const link = assumptionLink(d.evidenceId);
  return `${head(d.title, `${d.subtitle ? `${d.subtitle} · ` : ""}${d.period.name}`)}${pageFilters(d.pageFilters)}
    <div class="rates${d.boxes.length === 2 ? " two" : ""}">${boxes}</div>${scopeLine(d.scopeNotes)}
    ${d.composition ? renderComposition(d.composition) : ""}
    ${d.chart ? renderMonths(d.chart) : ""}
    ${d.bySource ? sourceVolumeHtml(d.bySource, d.stageId) : ""}
    ${sentences(d.notes)}${link}
    ${tabs}${d.records ? renderTable(d.records.table, "drawer") : ""}${methodBlock(sentences(d.method))}`;
}

const outcomesOf = (doc, lanes, counts, scope = null) => outcomeDeals(doc, lanes, { selected: ui.outcome, all: ui.outcomeAll, counts, scope });

/** A win-rate evidence drawer's outcome counts open the registry's deals of the model lanes its evidence adds up. */
function withOutcomes(doc, model) {
  const ev = model?.hasEvidence && model.metric === "win_rate" && model.hasLost ? doc.evidence_by_item?.[model.evidenceId] : null;
  if (!ev) return model;
  const source = model.sources.find((s) => s.lane === ui.outcomeSource); // a pressed By source row narrows the counts and the deals to that source
  return { ...model, outcomes: source ? outcomesOf(doc, [source.lane], { won: source.won, lost: source.lost, unresolved: source.unresolved }, source.name) : outcomesOf(doc, evidenceLanes(ev), model.counts) };
}

/** The view model behind the open drawer, or null when the document has nothing for it. */
export function drawerModel(doc, funnel, drawer, { row, stage, period, filters = {} }) {
  if (drawer.kind === "item") return withOutcomes(doc, itemDrawer(doc, drawer.id, { active: ui.active }));
  if (drawer.kind === "series") {
    const known = { evidence: new Set([...Object.keys(doc.evidence_by_item ?? {}), ...Object.keys(doc.scenario_by_item ?? {})]) };
    return seriesDrawer(doc, funnel, row, stage, period, { mode: ui.chart, records: ui.records, filters }, known);
  }
  const rate = rateView(doc.funnel, row, stage, filters);
  const lane = stage.id === "win_rate" ? laneView(doc, funnel, row) : null;
  const rates = stage.id === "mql_to_opportunity";
  return {
    ...figuresDrawer(funnel, row, stage, period, { counts: !rate?.resolution, filters }),
    rate,
    lane,
    noDeals: stage.id === "win_rate" && !lane && row.cells.win_rate.aggregate?.single === true && row.cells.win_rate.aggregate.deals === 0,
    conversion: rates ? conversionBySource(doc.funnel, row, stage, period, filters) : null,
    assumptionId: rates ? conversionAssumption(doc, row, filters) : null,
    cycleDeals: stage.id === "sales_cycle_median" ? cycleDeals(doc, doc.funnel, row, filters) : null,
    pageFilters: filterChips(filters).map((c) => c.label),
    outcomes: rate?.resolution ? outcomesOf(doc, rate.resolution.lanes, rate.resolution) : null,
  };
}

export function drawerHtml(drawer, model) {
  const inner = drawer.kind === "item" ? renderItemDrawer(model) : drawer.kind === "series" ? renderSeriesDrawer(model) : renderFigures(model);
  return `<aside class="drawer" role="dialog" aria-modal="false" aria-labelledby="dtitle">${inner}</aside>`;
}

// ---- the segment by source grid of a rate ----------------------------------------------------------------------------

const GOOD_WORDS = { win_rate: ["above the overall rate", "below"], sales_cycle_median: ["under the overall cycle", "over"] };

/** A button that opens the drawer of a lane, a source or a segment: the same rate, one row of the funnel. */
export const laneButton = (target, stage, cls, inner, title = "") =>
  `<button type="button" class="${cls}" data-action="openlane" data-row="${esc(target.row)}" data-hierarchy="${esc(target.hierarchy)}" data-stage="${esc(stage)}" data-key="lane:${esc(target.hierarchy)}:${esc(target.row)}:${esc(stage)}"${title ? ` title="${esc(title)}"` : ""}>${inner}</button>`;

function rateCell(c, tick, r) {
  if (!c) return `<td class="none">no deals</td>`;
  if (c.none) return `<td class="none">no deals</td>`;
  const inner = `<span class="lbar"><i style="width:${c.share}%"></i>${tick === null ? "" : `<b class="tick" style="left:${tick}%"></b>`}</span><span class="lv">${esc(c.text)}</span><span class="ls">${esc(c.sub)}</span>`;
  return `<td>${laneButton(c.target, r.stage, `lc ${c.tone}${c.thin ? " thin" : ""}`, inner, `${c.segment}, ${c.source}: ${c.sub}${r.stage === "win_rate" ? " resolved" : ""}`)}</td>`;
}

/** Rows are sources, columns segments; each cell the lane's own figure on a shared scale, the dashed tick the scope's overall figure. A single column is a list. */
function rateGridHtml(r) {
  const g = r.grid;
  const [above, below] = GOOD_WORDS[r.stage];
  const wide = g.columns.length > 1;
  const name = wide ? "by segment and source" : "by source";
  const head = wide ? `<thead><tr><th scope="col">Source</th>${g.columns.map((seg, i) => `<th scope="col">${laneButton(g.columnTargets[i], r.stage, "name", esc(seg))}</th>`).join("")}</tr></thead>` : "";
  const body = g.rows.map((row) => `<tr><th scope="row">${laneButton(row.target, r.stage, "name", esc(row.source))}</th>${row.cells.map((c) => rateCell(c, g.tick, r)).join("")}</tr>`).join("");
  return `<div class="rategrid"><h3>${esc(r.title)} ${name}</h3>
    <div class="legend"><span><i class="sw good"></i>${above}</span><span><i class="sw bad"></i>${below}</span><span><i class="sw thin"></i>fewer than 20 resolved</span><span><i class="sw dash"></i>overall</span></div>
    <table>${head}<tbody>${body}</tbody></table></div>`;
}

/** The best and the worst lane, as figures in the drawer's own style; each is a button to that lane's drawer. */
function extremesHtml(r) {
  const box = (label, e) => figureBox({ label, value: laneButton(e.target, r.stage, "lanefig", esc(e.name)), note: esc(e.sub) });
  return `<div class="rates two">${box("Strongest lane", r.extremes.strongest)}${box("Weakest lane", r.extremes.weakest)}</div>`;
}
