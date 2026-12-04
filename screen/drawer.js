// The drawer's content: one renderer per kind of cell. Models come from model.js and funnel-model.js; this lays them out.
import { cellDrawer, itemDrawer, arrangeTable } from "./model.js";
import { figuresDrawer } from "./funnel-model.js";

const CAP = 100; // rows painted before "show all"

/** What the open drawer remembers between renders: its table's sort and filter, the what-if, the open "how". */
export const ui = { table: {}, how: false, support: false, active: null, small: false, unused: false, item: null, deals: "closed", segment: null };

export const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
export const pctStyle = (left, width) => `left:${left}%;width:${width}%`;

/** A figure, or a quiet "not available" with its reason on hover. */
export function show(cell) {
  if (cell.kind === "na") return `<span class="na" title="${esc(cell.reason)}">${esc(cell.text)}</span>`;
  if (cell.kind === "substituted") return `<span title="${esc(cell.reason)}">${esc(cell.text)}*</span>`;
  return esc(cell.text);
}

const COL_WIDTH = { id: "106px", source: "minmax(0,1.3fr)", stage: "minmax(0,1fr)", created: "74px", closed: "74px", cycle: "48px", days: "48px", age: "40px", amount: "74px", prob: "54px", expected: "88px" };
Object.assign(COL_WIDTH, {
  month: "72px", ramped: "64px", open: "64px", load: "44px", admissions: "72px", exits: "64px", used: "60px",
  start: "92px", months: "74px", tenured: "86px", opps: "56px", sourced: "70px", employment: "88px", assignment: "100px",
  opportunities: "88px", role: "44px", segment: "minmax(0,1fr)", planned: "88px", slip: "84px", employed: "64px", short: "88px",
});
const SORT_FIRST = { id: "asc", source: "asc", stage: "asc", month: "asc", start: "asc", planned: "asc", employment: "asc", assignment: "asc", role: "asc", segment: "asc" };

function head(title, subtitle) {
  return `<div class="dhead"><div class="grow"><div class="small">${esc(subtitle)}</div><h2 id="dtitle">${esc(title)}</h2></div>
    <button type="button" class="close" data-action="close" aria-label="Close"><svg aria-hidden="true" width="14" height="14" viewBox="0 0 14 14" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><path d="M2 2l10 10M12 2L2 12"/></svg></button></div>`;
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

export function renderTable(table) {
  const t = ui.table;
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
  const note = d.beforeWhatIf ? `<div class="small">The composition is before the what-if.</div>` : "";
  return `${head(d.title, d.subtitle)}
    <div class="rates two">${figs}</div>
    ${d.composition ? renderComposition(d.composition) : ""}${note}
    ${renderChart(d.chart, d.key)}
    ${d.table ? renderTable(d.table) : ""}`;
}

function renderToggle(t) {
  const pos = t.positions
    .map((p) => {
      const pressed = p.key === "plan" ? t.on : !t.on;
      const text = p.kind === "na" ? show(p) : esc(p.text);
      return `<button type="button" data-action="scenario" data-value="${p.key}" data-id="${esc(t.id)}" aria-pressed="${pressed}">${esc(p.label)} ${text}</button>`;
    })
    .join("");
  const words = [`${t.sentence}.`, t.elsewhere ? "Turning this on replaces the other what-if." : "", t.baseline ?? ""].filter(Boolean);
  return `<div class="toggle${t.on ? " on" : ""}">
    <span class="small">What if it ran</span>
    <div class="tgl"><span class="seg" role="group" aria-label="What if">${pos}</span>
      ${ui.active ? `<button type="button" class="btn" data-action="reset">Reset</button>` : ""}
      <details class="info"><summary aria-label="What this what-if does">i</summary><div class="pop">${words.map((w) => `<p>${esc(w)}</p>`).join("")}</div></details></div>
    ${t.on ? `<span class="small">${esc(t.addBack.text)} to the forecast.</span>` : ""}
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
  return `<div${b.tone && b.tone !== "neutral" ? ` class="${b.tone}"` : ""}><span class="label"${b.labelHint ? ` title="${esc(b.labelHint)}"` : ""}>${esc(b.label)}</span>${unlike}${big}<span class="small">${esc(b.sub)}</span></div>`;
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
  const open = ui.support
    ? renderRows(p.support.columns, rows, (r) => [esc(r.name), esc(r.numeratorText), esc(r.denominatorText), esc(r.rate)])
    : "";
  return `<button type="button" class="link" data-action="support" aria-expanded="${ui.support}" title="${esc(p.hint)}">${esc(p.title)}</button>${open}`;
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
  const how = ui.how
    ? `<div class="how"><dl>${d.how.entries.map((e) => `<dt>${esc(e.label)}</dt><dd>${esc(e.text)}</dd>`).join("")}${d.how.lanes.length ? `<dt>modeled by lane</dt>${lanesHtml(d.how.lanes)}` : ""}</dl></div>`
    : "";
  return `${head(d.title, d.subtitle)}<div class="rates">${d.boxes.map((b, i) => boxHtml(b, i, d)).join("")}</div>
    <div class="small">${esc(d.window)} <button type="button" class="link" data-action="how" aria-expanded="${ui.how}">How this is counted</button></div>${how}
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
    const how = ui.how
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
    body = `<div class="small">${esc(e.window)} <button type="button" class="link" data-action="how" aria-expanded="${ui.how}">How this is counted</button></div>${how}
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

function renderFigures(d) {
  const boxes = d.boxes.map((b) => `<div><span class="label">${esc(b.label)}</span><span class="big">${esc(b.text)}</span></div>`).join("");
  return `${head(d.title, d.crumb)}<div class="rates${d.boxes.length === 2 ? " two" : ""}">${boxes}</div>
    ${d.notes.map((n) => `<div class="small">${esc(n)}.</div>`).join("")}<div class="small">${esc(d.line)}</div>`;
}

/** The view model behind the open drawer, or null when the document has nothing for it. */
export function drawerModel(doc, funnel, drawer, { row, stage, period }) {
  if (drawer.kind === "item") return itemDrawer(doc, drawer.id, { active: ui.active });
  if (drawer.kind === "cell") return cellDrawer(doc, drawer.segment, drawer.cell, { active: ui.active });
  return figuresDrawer(funnel, row, stage, period);
}

export function drawerHtml(drawer, model, lead = null) {
  let inner = drawer.kind === "item" ? renderItemDrawer(model) : drawer.kind === "cell" ? renderCellDrawer(model) : renderFigures(model);
  // a line under the heading, where the forecast leans on an estimate other than the figure shown
  if (lead) inner = inner.replace(/(<div class="dhead">[\s\S]*?<\/button><\/div>)/, `$1<div class="small lead">${esc(lead)}.</div>`);
  return `<aside class="drawer" role="dialog" aria-modal="false" aria-labelledby="dtitle">${inner}</aside>`;
}
