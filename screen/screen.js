// Rendering and events. Every figure comes from the view models; this file only lays them out.
import { buildView, checksView, fmtDate, toggleScenario } from "./model.js";
import { toggleValue, clearField, setQuery, emptyFilters, switchTab } from "./deals-model.js";
import { ui, esc, drawerModel, drawerHtml } from "./drawer.js";
import { installTips } from "./tip.js";
import { dealsHtml, assumptionsHtml, checksHtml } from "./views.js";
import { forecastUses, cellFigures, cellTitle, drawerFor, visibleStages, funnelRows, toggleLane, splitNext, drillChips, encodeHash, decodeHash, headline, displayLabel } from "./funnel-model.js";

installTips();

const DATA = "data/demand_limited_1.json";

const ICONS = {
  funnel: `<rect x="2" y="3" width="12" height="10" rx="1.5"></rect><path d="M2 6.5h12M2 10h12M6 3v10"></path>`,
  deals: `<path d="M3 4h10M3 8h10M3 12h6"></path>`,
  assumptions: `<path d="M3 5h6M12 5h1M3 11h1M7 11h6"></path><circle cx="10.5" cy="5" r="1.5"></circle><circle cx="5.5" cy="11" r="1.5"></circle>`,
  checks: `<path d="M3 8.5l3 3 7-7"></path>`,
  accuracy: `<circle cx="8" cy="8" r="5.5"></circle><circle cx="8" cy="8" r="2"></circle>`,
};
const icon = (name) => `<svg aria-hidden="true" width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4">${ICONS[name]}</svg>`;

const $app = document.getElementById("app");
let doc = null;
let funnel = null;
let state = null; // what the hash says: { lanes, cell, period, all, view, deals, chart }

// ---- the page -----------------------------------------------------------------------------------

function renderSidebar() {
  const checks = checksView(doc);
  const href = (view) => `#${encodeHash({ ...state, view, cell: null }, funnel)}`;
  const link = (view, label, extra = "") =>
    `<a class="nav" href="${href(view)}"${state.view === view ? ' aria-current="page"' : ""} data-key="nav:${view}">${icon(view)}${label}${extra}</a>`;
  return `<nav class="side" aria-label="Views">
    <div class="wordmark"><img src="ep-icon.svg" alt="">Forecast Tieout</div>
    ${link("funnel", "Funnel")}${link("deals", "Deals")}${link("assumptions", "Plan assumptions")}
    <div class="group">Trust</div>
    <a class="nav" href="scorecard.html" data-key="nav:accuracy">${icon("accuracy")}Forecast accuracy</a>
    ${link("checks", "Checks", `<span class="count">${checks.passing} of ${checks.total}</span>`)}
    <span class="grow"></span>
    <div class="note">${doc.meta.synthetic ? "Synthetic company" : ""}</div>
  </nav>`;
}

function renderTopbar() {
  const m = doc.meta;
  const period = (id, label) => `<button type="button" data-action="period" data-value="${id}" data-key="period:${id}" aria-pressed="${state.period === id}">${label}</button>`;
  return `<header class="topbar">
    <div class="planpill">${esc(`FY${String(m.fiscal_year).slice(-2)} plan ${m.plan_version.split("-").pop()}`)} <span>frozen ${esc(fmtDate(m.freeze_date, false))}</span></div>
    <span class="asof">As of ${esc(fmtDate(funnel.window.as_of, true))}</span>
    <span class="grow"></span>
    <div class="period" role="group" aria-label="Period">${period("todate", "To date")}${period("full", "Full year")}</div>
  </header>`;
}

function renderPath() {
  const chips = drillChips(funnel, state.lanes);
  const html = chips
    .map((c, i) => {
      const x = c.id ? `<button type="button" class="x" data-action="lane" data-id="${esc(c.id)}" data-key="chip:${esc(c.id)}" aria-label="Remove ${esc(c.label)}">&times;</button>` : "";
      return `${i ? '<span class="sep" aria-hidden="true">&rsaquo;</span>' : ""}<span class="chip${c.last ? " last" : ""}${c.id ? " has-x" : ""}">${esc(c.label)}${x}</span>`;
    })
    .join("");
  const stages = visibleStages(funnel, state.all);
  return `<div class="path"><span class="label">Rows</span>${html}
    <button type="button" class="tool dashed" data-action="split" data-key="split">+ Split by</button>
    <span class="grow"></span>
    <button type="button" class="tool" data-action="columns" data-key="columns" aria-pressed="${state.all}">Columns: ${stages.length} of ${funnel.stages.length}</button></div>`;
}

function renderCell(row, stage, byId) {
  const cell = row.cells[stage.id];
  const f = cellFigures(cell, stage, state.period, row.level);
  const open = state.cell?.row === row.id && state.cell.stage === stage.id;
  const lines = cellTitle(funnel, row, stage, state.period);
  const bar = f.bar
    ? `<span class="bar on"><i class="hatch" style="width:${f.bar.hatch}%"></i><i class="solid" style="width:${f.bar.solid}%"></i></span>`
    : `<span class="bar"></span>`;
  return `<button type="button" class="cell ${f.verdict}" data-action="cell" data-row="${esc(row.id)}" data-stage="${stage.id}" data-key="cell:${esc(row.id)}:${stage.id}"
      aria-expanded="${open}" aria-label="${esc(lines.join(". "))}" title="${esc(lines.join("\n"))}">
    <span class="figline"><span class="fig">${esc(f.text)}</span><span class="pct">${esc(f.pct)}</span></span>
    ${bar}
    <span class="subs"><span>${esc(f.left)}</span><span${f.why ? ` title="${esc(f.why)}"` : ""}>${esc(f.right)}</span></span>
  </button>`;
}

function renderRow(row, stages) {
  const name = row.level === "total" ? "All segments" : displayLabel(row);
  const cls = `lane${row.level === "source_group" || row.level === "source" ? " sub" : ""}`;
  const chev = `<svg class="chev" aria-hidden="true" width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"><path d="M6 3.5L10.5 8 6 12.5"></path></svg>`;
  const lane = row.expandable
    ? `<button type="button" class="${cls}" style="--indent:${row.indent}" data-action="lane" data-id="${esc(row.id)}" data-key="lane:${esc(row.id)}" aria-expanded="${row.open}" title="${esc(row.tip)}">${chev}${esc(name)}</button>`
    : `<div class="${cls}" style="--indent:${row.indent}"><span class="chev"></span>${esc(name)}</div>`;
  return `<div class="row${row.level === "total" ? " total" : ""}">${lane}${stages.map((s) => renderCell(row, s)).join("")}</div>`;
}

function renderGrid() {
  const stages = visibleStages(funnel, state.all);
  const rows = funnelRows(funnel, state.lanes);
  return `<div class="gridbox" id="gridbox"><div class="gridinner" style="--n:${stages.length}">
    <div class="row head"><span></span>${stages.map((s) => `<span>${esc(s.label)}</span>`).join("")}</div>
    ${rows.map((r) => renderRow(r, stages)).join("")}
  </div></div>`;
}

function renderLegend() {
  return `<div class="legend">
    <span><i class="key-bar"></i>actual to date</span>
    <span><i class="key-bar hatch"></i>forecast for the year</span>
    <span><i class="key-bar track"></i>the full bar is the plan</span>
    <span><i class="key-dot" style="background:var(--ahead)"></i>ahead of plan</span>
    <span><i class="key-dot" style="background:var(--behind)"></i>5% or more behind</span>
    <details class="info"><summary aria-label="How to read the grid">i</summary><div class="pop">
      <p>Volumes and money: the percent is the forecast for the year against plan; to date, the actual against the plan to date.</p>
      <p>Rates and days: the percent is what the CRM shows against the plan's stated value. Fewer days is better.</p>
      <p>A cell with no plan shows why where the plan would be.</p></div></details>
  </div>`;
}

function renderAlert() {
  const failing = buildView(doc).alert;
  if (!failing) return "";
  const list = failing.failing.map((f) => `<li>${esc(f.label)}: differs by ${esc(f.difference)} ${esc(f.unit)}</li>`).join("");
  return `<div class="alert" role="alert">${esc(failing.text)}<ul>${list}</ul></div>`;
}

function renderPage() {
  if (state.view === "deals") return dealsHtml(doc);
  if (state.view === "assumptions") return assumptionsHtml(doc);
  if (state.view === "checks") return checksHtml(doc);
  return `<main class="page"><h1>${esc(headline(funnel, state.period))}</h1>${renderPath()}${renderGrid()}${renderLegend()}</main>`;
}

/** The open drawer and what it needs: from the open cell in the hash, or an assumption opened in the bridge view. */
function currentDrawer() {
  if (ui.item) {
    const drawer = { kind: "item", id: ui.item };
    return { drawer, model: drawerModel(doc, funnel, drawer, {}), ctx: {} };
  }
  if (!state.cell || state.view !== "funnel") return null;
  const row = funnel.rows.find((r) => r.id === state.cell.row);
  const stage = funnel.stages.find((s) => s.id === state.cell.stage);
  const known = { evidence: new Set([...Object.keys(doc.evidence_by_item ?? {}), ...Object.keys(doc.scenario_by_item ?? {})]), grid: new Set(Object.keys(doc.grid)) };
  const ctx = { row, stage, period: state.period };
  let drawer = drawerFor(row, stage.id, known, funnel);
  let model = drawer.kind === "figures" ? null : drawerModel(doc, funnel, drawer, ctx);
  if (!model) {
    drawer = { kind: "figures" };
    model = drawerModel(doc, funnel, drawer, ctx);
  }
  return { drawer, model, ctx, lead: forecastUses(row.cells[stage.id], stage) };
}

/** With the drawer over the grid's right side, make room to scroll the open cell clear of it. */
function revealCell() {
  const box = document.getElementById("gridbox");
  const cell = box?.querySelector('.cell[aria-expanded="true"]');
  const drawer = $app.querySelector(".drawer");
  if (!cell || !drawer || window.innerWidth < 776) return;
  const room = () => cell.getBoundingClientRect().right + 16 - drawer.getBoundingClientRect().left;
  if (room() <= 0) return;
  // the room to scroll makes the grid keep its basis width, so measure the columns again, then
  // scroll by whole columns: the next one sits flush against the lane names
  const basis = parseFloat(getComputedStyle(box.firstElementChild).flexBasis);
  box.style.setProperty("--room", `${box.clientWidth}px`);
  const target = Math.ceil((box.scrollLeft + room()) / cell.offsetWidth) * cell.offsetWidth;
  box.style.setProperty("--room", `${Math.max(0, target + box.clientWidth - basis)}px`);
  box.scrollLeft = target;
}

function render() {
  ui.page = state.deals;
  ui.chart = state.chart;
  const focus = document.activeElement?.dataset?.key;
  const old = document.getElementById("gridbox");
  const keep = { grid: old?.scrollLeft ?? 0, room: old?.style.getPropertyValue("--room") ?? "", drawer: $app.querySelector(".drawer")?.scrollTop ?? 0 };
  const open = currentDrawer();
  $app.innerHTML = `<div class="shell">${renderSidebar()}<div class="main">${renderTopbar()}${renderAlert()}
    ${renderPage()}</div>
    ${open ? drawerHtml(open.drawer, open.model, open.lead) : ""}</div>`;
  const box = document.getElementById("gridbox");
  if (box) {
    if (keep.room && $app.querySelector(".drawer")) box.style.setProperty("--room", keep.room);
    box.scrollLeft = keep.grid;
  }
  const panel = $app.querySelector(".drawer");
  if (panel) panel.scrollTop = keep.drawer;
  revealCell();
  if (focus) {
    const back = $app.querySelector(`[data-key="${CSS.escape(focus)}"]`);
    back?.focus();
    if (back?.matches("input[type=search]")) back.setSelectionRange(back.value.length, back.value.length);
  }
}

// ---- events -------------------------------------------------------------------------------------

/** Change the state, write it to the hash (a new history entry unless `replace`), and draw. An open filter menu closes unless `keepMenu`. */
function go(change, { replace = false, keepMenu = false } = {}) {
  state = { ...state, ...change };
  if (!keepMenu) ui.menu = null;
  const hash = encodeHash(state, funnel);
  history[replace ? "replaceState" : "pushState"](null, "", hash ? `#${hash}` : location.pathname + location.search);
  render();
}

function closeDrawer() {
  if (ui.item) {
    const key = `item:${ui.item}`;
    ui.item = null;
    ui.table = {};
    render();
    $app.querySelector(`[data-key="${CSS.escape(key)}"]`)?.focus();
    return;
  }
  if (!state.cell) return;
  const key = `cell:${state.cell.row}:${state.cell.stage}`;
  ui.table = {};
  go({ cell: null });
  $app.querySelector(`[data-key="${CSS.escape(key)}"]`)?.focus();
}

const redraw = () => render();

const tableFilters = (scope) => (scope === "page" ? state.deals.filters : (ui.table.filters ?? emptyFilters()));

/** The sort and filters of a deals table: on the Deals page they are in the hash, in a drawer they are the drawer's. */
function setTable(scope, change, options = {}) {
  ui.table = { ...ui.table, all: false };
  if (scope === "page") return go({ deals: { ...state.deals, ...change } }, options);
  ui.table = { ...ui.table, ...change };
  if (!options.keepMenu) ui.menu = null;
  render();
}

const actions = {
  lane: (el) => go({ lanes: toggleLane(funnel, state.lanes, el.dataset.id) }),
  split: () => go({ lanes: splitNext(funnel, state.lanes) }),
  columns: () => go({ all: !state.all }),
  period: (el) => go({ period: el.dataset.value }),
  cell(el) {
    const { row, stage } = el.dataset;
    const same = state.cell?.row === row && state.cell.stage === stage;
    ui.table = {};
    ui.how = false;
    ui.support = false;
    go({ cell: same ? null : { row, stage } });
    if (!same) $app.querySelector(".close")?.focus();
  },
  close: closeDrawer,
  item(el) {
    ui.item = el.dataset.itemId;
    ui.table = {};
    ui.how = false;
    ui.support = false;
    render();
    $app.querySelector(".close")?.focus();
  },
  deals(el) {
    ui.table = {};
    go({ deals: switchTab(state.deals, el.dataset.value) });
  },
  chart: (el) => go({ chart: el.dataset.value }),
  segment(el) {
    ui.segment = el.dataset.value;
    render();
  },
  small() {
    ui.small = !ui.small;
    render();
  },
  unused() {
    ui.unused = !ui.unused;
    render();
  },
  scenario(el) {
    ui.active = toggleScenario(ui.active, el.dataset.id, el.dataset.value);
    render();
    $app.querySelector(`[data-action="scenario"][data-value="${el.dataset.value}"]`)?.focus();
  },
  reset() {
    ui.active = null;
    render();
  },
  sort: (el) => setTable(el.dataset.scope, { sort: { key: el.dataset.key, dir: el.dataset.dir } }),
  filter(el) {
    ui.table = { ...ui.table, filter: el.dataset.value === "" ? null : el.dataset.value, all: false };
    redraw();
  },
  fmenu(el) {
    const id = `${el.dataset.scope}:${el.dataset.field}`;
    ui.menu = ui.menu === id ? null : id;
    render();
  },
  ftoggle: (el) => setTable(el.dataset.scope, { filters: toggleValue(tableFilters(el.dataset.scope), el.dataset.field, el.dataset.value) }, { keepMenu: true }),
  fclear: (el) => setTable(el.dataset.scope, { filters: clearField(tableFilters(el.dataset.scope), el.dataset.field) }),
  fclearall: (el) => setTable(el.dataset.scope, { filters: emptyFilters() }),
  showall() {
    ui.table = { ...ui.table, all: true };
    redraw();
  },
  how() {
    ui.how = !ui.how;
    redraw();
  },
  support() {
    ui.support = !ui.support;
    redraw();
  },
};

document.addEventListener("click", (event) => {
  const el = event.target.closest("[data-action]");
  // a click outside the open filter menu closes it, whatever else the click does
  const outside = ui.menu && !event.target.closest(".fwrap");
  if (outside) ui.menu = null;
  if (el) actions[el.dataset.action]?.(el);
  else if (outside) render();
});

// the search box: each pause in typing replaces the hash entry (it does not add one per letter)
let typing = 0;
document.addEventListener("input", (event) => {
  const box = event.target.closest("input[type=search]");
  if (!box) return;
  clearTimeout(typing);
  typing = setTimeout(() => setTable(box.dataset.scope, { filters: setQuery(tableFilters(box.dataset.scope), box.value) }, { replace: true, keepMenu: true }), 200);
});

document.addEventListener("keydown", (event) => {
  if (event.key !== "Escape") return;
  // Escape closes an open filter menu first, and puts focus back on its button
  if (ui.menu) {
    const key = `fbtn:${ui.menu}`;
    ui.menu = null;
    render();
    $app.querySelector(`[data-key="${CSS.escape(key)}"]`)?.focus();
    return;
  }
  closeDrawer();
});

window.addEventListener("popstate", () => {
  state = decodeHash(location.hash, funnel);
  ui.item = null;
  ui.menu = null;
  render();
});

// ---- start --------------------------------------------------------------------------------------

try {
  const res = await fetch(DATA);
  if (!res.ok) throw new Error(`${res.status}`);
  doc = await res.json();
  funnel = doc.funnel;
  if (!funnel) throw new Error("the document has no funnel block");
  state = decodeHash(location.hash, funnel);
  render();
} catch (err) {
  $app.innerHTML = `<p class="failure">The data did not load (${esc(err.message)}). Serve this folder over http; see README.md.</p>`;
}
