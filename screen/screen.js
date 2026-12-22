// Rendering and events. Every figure comes from the view models; this file only lays them out.
import { buildView, checksView, fmtDate, toggleScenario, toggleOverall } from "./model.js";
import { toggleValue, clearField, setQuery, emptyFilters, switchTab, slug } from "./deals-model.js";
import { pickPaceMonth } from "./creation-pace-model.js";
import { dealView } from "./deal-model.js";
import { dealDrawerHtml } from "./deal-view.js";
import { ui, freshDrawer, esc, drawerModel, drawerHtml, withBackdrop } from "./drawer.js";
import { openingTable } from "./series-drawer.js";
import { openTarget } from "./rate-grid-model.js";
import { dimensionName, moveDimension, nudge, orderText, removeDim, dropSpot, addDim, addChoices, expandAll, expandLabel, expandedChips } from "./pivot-model.js";
import { applyOrder, moveSibling, nudgeSibling, moveText, siblingsOf, promoteOf, normalizeOrder } from "./lane-order.js";
import { installTips } from "./tip.js";
import { decodeRoute, encodeRoute, changesView, pullsTo, tabOf, itemOf } from "./route.js";
import { overviewHtml, overviewDrawerHtml } from "./overview-view.js";
import { drawerFor } from "./overview-model.js";
import { closesDrawer, opensDealRow, menuFocusKey, dealEntries, focusAfter, INTERACTIVE } from "./dismiss.js";
import { sidebarHtml, installSkip } from "./shell.js";
import { loadCompany, companyHref, pickerHtml } from "./company.js";
import { dealsHtml, assumptionsHtml, checksHtml } from "./views.js";
import { headCellHtml, legendInfoHtml } from "./funnel-grid-view.js";
import { forecastUses, cellFigures, cellTitle, drawerFor as funnelDrawerFor, visibleStages, funnelRows, toggleLane, headline, displayLabel, totalLabel, legendLabels, gridLevel, columnScope, hintFor } from "./funnel-model.js";
import { resolvePeriod, hierarchyView } from "./period-model.js";
import { DEFAULT_DIMS } from "./orders.js";
import { filteredView, shownRows, normalizeFilters, toggleFilter, clearFilter, selectionText } from "./filter-model.js";
import { controlCardHtml, CARET, periodKey, nudgeHtml, columnsToggleLabel } from "./control-card-view.js";
import { flowHtml } from "./flow-view.js";
import { flowDrawer } from "./flow-model.js";
import { flowDrawerHtml } from "./flow-drawer-view.js";

installTips();
installSkip();

const $app = document.getElementById("app");
let doc = null;
let manifest = null; // the companies, or null when the manifest did not load (then there is one company and no picker)
let company = null; // the manifest entry on show
let funnel = null;
let base = null; // the funnel in the hierarchy the hash asks for, rows as the data has them
let grid = null; // the same with the siblings in the order the hash asks for
let period = null; // the period the hash asks for, resolved
let state = null; // what the hash says: { lanes, cell, period, all, view, deals, chart, dims, hierarchy, order }

// ---- the page -----------------------------------------------------------------------------------

/** Forecast accuracy keeps the company, so its sidebar count reads the same document. */
const accuracyHref = () => (manifest ? companyHref(manifest, company, { page: "scorecard.html" }) : "scorecard.html");

function renderSidebar() {
  const checks = checksView(doc);
  return sidebarHtml({
    current: state.view,
    href: (view) => `#${encodeRoute({ ...state, view, cell: null, deal: null, drill: null, item: null, ov: null }, funnel)}`,
    checks: `${checks.passing} of ${checks.total}`,
    checksNote: checks.notCompared ? `${checks.notCompared} not compared` : "",
    accuracyHref: accuracyHref(),
    note: company ? [company.label.replace(/\.$/, ""), doc.meta.synthetic ? "Synthetic company" : ""].filter(Boolean).join(". ") : doc.meta.synthetic ? "Demo company" : "",
  });
}

/** The company chooser, left of the plan chip; without a manifest there is nothing to choose. */
const companyPicker = () => (manifest ? pickerHtml(manifest, company, { page: "index.html", hash: location.hash, open: ui.menu === "company", caret: CARET }) : "");

function renderTopbar() {
  const m = doc.meta;
  return `<header class="topbar">
    ${companyPicker()}
    <div class="planpill">${esc(`FY${String(m.fiscal_year).slice(-2)} plan ${m.plan_version.split("-").pop()}`)} <span>frozen ${esc(fmtDate(m.freeze_date, false))}</span></div>
    <span class="asof">As of ${esc(fmtDate(funnel.window.as_of, true))}</span>
    <span class="grow"></span>
  </header>`;
}

const GRIP = `<svg class="grip" aria-hidden="true" width="8" height="14" viewBox="0 0 8 14" fill="currentColor"><circle cx="2" cy="3" r="1.1"/><circle cx="6" cy="3" r="1.1"/><circle cx="2" cy="7" r="1.1"/><circle cx="6" cy="7" r="1.1"/><circle cx="2" cy="11" r="1.1"/><circle cx="6" cy="11" r="1.1"/></svg>`;

/** The control card: the period and filters, then the pivot: the row dimensions as chips that drag to reorder (and take away, and add back), then one chip per expanded row, then the expand controls. */
function renderPath() {
  const dimsInUse = state.dims;
  const only = dimsInUse.length === 1;
  const dims = dimsInUse
    .map((d, i) => `${i ? '<span class="sep" aria-hidden="true">&rsaquo;</span>' : ""}<button type="button" class="dim" data-dim="${d}" data-key="dim:${d}" aria-label="${dimensionName(d)}, row split ${i + 1} of ${dimsInUse.length}. Alt plus left or right arrow moves it.${only ? "" : " Delete removes it."}">${GRIP}${dimensionName(d)}${nudgeHtml(i, dimsInUse.length)}${only ? "" : `<i class="rm" data-remove title="Remove ${dimensionName(d)}" aria-hidden="true">&times;</i>`}</button>`)
    .join("");
  const chips = expandedChips(grid, state.lanes)
    .map((c, i) => `<span class="chip has-x${c.last ? " last" : ""}${i === 0 ? " first" : ""}">${esc(c.label)}<button type="button" class="x" data-action="lane" data-id="${esc(c.id)}" data-key="chip:${esc(c.id)}" aria-label="Remove ${esc(c.label)}">&times;</button></span>`)
    .join("");
  const expand = expandLabel(grid);
  const columnsLabel = columnsToggleLabel({ all: state.all, fewer: visibleStages(funnel, false).length, total: funnel.stages.length });
  const splits = `<div class="psplit"><span class="label">Row splits</span><div class="dims" id="dims">${dims}${addSplit()}</div>${chips}
    <span class="note" id="pivot-note">${esc(ui.note ?? "")}</span><span class="sr" aria-live="polite">${esc(ui.live ?? "")}</span></div>`;
  const tools = `<span class="pathtools">${expand ? `<button type="button" class="textbtn" data-action="expandall" data-key="expandall">${esc(expand)}</button>
    <button type="button" class="textbtn" data-action="collapse" data-key="collapse">Collapse all</button>` : ""}
    <button type="button" class="tool" data-action="columns" data-key="columns">${esc(columnsLabel)}</button></span>`;
  return controlCardHtml({ funnel, period, filters: state.filters, menu: ui.menu, search: ui.fsearch, splits, tools });
}

const NO_SPLIT_LEFT = "All three splits are in use. Remove one to add it back in another position.";

/** The dimensions not in use come back through this menu, at the end of the chip row; with none left it stays, and says why. */
function addSplit() {
  const choices = addChoices(state.dims);
  const open = ui.menu === "addsplit";
  if (!choices.length) {
    return `<div class="fwrap addwrap"><button type="button" class="addsplit" aria-disabled="true" aria-describedby="addsplit-why" data-action="addmenu" data-key="fbtn:addsplit"${open ? "" : ` title="${esc(NO_SPLIT_LEFT)}"`}><span aria-hidden="true">+</span> Add split</button><span class="why${open ? " on" : ""}" id="addsplit-why" role="tooltip">${esc(NO_SPLIT_LEFT)}</span></div>`;
  }
  const items = choices.map((c) => `<button type="button" class="pitem" role="menuitem" data-action="adddim" data-dim="${c.dim}" data-key="pitem:${c.dim}"><b>${esc(c.name)}</b>${c.hint ? `<span>${esc(c.hint)}</span>` : ""}</button>`).join("");
  return `<div class="fwrap addwrap"><button type="button" class="addsplit" data-action="addmenu" data-key="fbtn:addsplit" aria-haspopup="menu" aria-expanded="${open}"><span aria-hidden="true">+</span> Add split</button>${open ? `<div class="pmenu addmenu" role="menu" aria-label="Add split">${items}</div>` : ""}</div>`;
}


/** A figure whose exclusion differs from its column's (or a missing forecast) carries a faint dot, and its note on hover. */
const dot = (note) => (note ? ` class="sd" title="${esc(note)}"` : "");

function renderCell(row, stage, col) {
  const cell = row.cells[stage.id];
  const f = cellFigures(cell, stage, period, gridLevel(row), row.cells, hintFor(row, stage.id, state.dims));
  const planSum = row.planNotes?.[stage.id];
  const open = state.cell?.row === row.id && state.cell.stage === stage.id;
  const lines = cellTitle(grid, row, stage, period, state.filters);
  const bar = f.bar
    ? `<span class="bar on"><i class="hatch" style="width:${f.bar.hatch}%"></i><i class="solid" style="width:${f.bar.solid}%"></i></span>`
    : `<span class="bar"></span>`;
  return `<button type="button" class="cell ${f.verdict}" data-action="cell" data-row="${esc(row.id)}" data-stage="${stage.id}" data-key="cell:${esc(row.id)}:${stage.id}"
      aria-expanded="${open}" aria-label="${esc(lines.join(". "))}" title="${esc(lines.join("\n"))}">
    <span class="figline"><span class="fig">${esc(f.text)}${f.fy && f.text !== "–" ? `<span class="fytag" title="This is a full-year figure; it is not available by month.">FY</span>` : ""}</span><span class="pct">${esc(f.pct)}</span></span>
    ${bar}
    <span class="subs${f.left ? "" : " solo"}">${f.left ? `<span${f.text === "–" ? ` class="whereis"` : dot(f.noForecastNote ?? (f.forecastSig !== col?.forecast?.sig ? f.forecastNote : null))}>${esc(f.left)}</span>` : ""}<span${planSum ? dot([planSum, f.planNote && f.planSig !== col?.plan?.sig ? f.planNote : ""].filter(Boolean).join(" ")) : f.planNote && f.planSig !== col?.plan?.sig ? dot(f.planNote) : f.why ? ` title="${esc(f.why)}"` : ""}>${esc(f.right)}</span></span>
  </button>`;
}

const LANE_GRIP = `<span class="lgrip" aria-hidden="true">${GRIP}</span>`;

function renderRow(row, stages, cols) {
  const total = row.level === "total";
  const name = total ? totalLabel(row) : displayLabel(row);
  const cls = `lane${row.indent > 0 ? " sub" : ""}`;
  const chev = `<svg class="chev" aria-hidden="true" width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"><path d="M6 3.5L10.5 8 6 12.5"></path></svg>`;
  const move = `data-lane="${esc(row.id)}" data-key="lane:${esc(row.id)}" aria-keyshortcuts="Alt+ArrowUp Alt+ArrowDown"`;
  const lane = total
    ? `<div class="${cls}" style="--indent:${row.indent}"><span class="chev"></span>${esc(name)}</div>`
    : row.expandable
      ? `<button type="button" class="${cls}" style="--indent:${row.indent}" data-action="lane" data-id="${esc(row.id)}" ${move} aria-expanded="${row.open}" title="${esc(row.tip)}">${chev}${esc(name)}${LANE_GRIP}</button>`
      : `<div class="${cls}" style="--indent:${row.indent}" tabindex="0" ${move}><span class="chev"></span>${esc(name)}${LANE_GRIP}</div>`;
  return `<div class="row${total ? " total" : ""}" data-rid="${esc(row.id)}">${lane}${stages.map((s) => renderCell(row, s, cols[s.id])).join("")}</div>`;
}

function renderGrid() {
  const stages = visibleStages(funnel, state.all);
  const rows = funnelRows(grid, state.lanes);
  const cols = Object.fromEntries(stages.map((s) => [s.id, columnScope(rows, s)]));
  // an exclusion most rows of a column share is said once, by a faint dot beside the column's name
  const head = (s) => {
    const note = [cols[s.id].forecast?.text, cols[s.id].plan?.text].filter(Boolean).join(" ");
    return headCellHtml(s, note);
  };
  return `<div class="gridbox" id="gridbox"><div class="gridinner" style="--n:${stages.length}">
    <div class="row head"><span></span>${stages.map(head).join("")}</div>
    ${rows.map((r) => renderRow(r, stages, cols)).join("")}
  </div></div>`;
}

function renderLegend() {
  const names = legendLabels(period);
  const item = (cls, text) => (text ? `<span><i class="key-bar ${cls}"></i>${esc(text)}</span>` : "");
  return `<div class="legend">
    ${names.period ? `<b class="lper">${esc(names.period)}</b>` : ""}${item("", names.actual)}${item("hatch", names.forecast)}${item("track", names.plan)}
    <span><i class="key-dot" style="background:var(--ahead)"></i>On track</span>
    <span><i class="key-dot" style="background:var(--behind)"></i>Behind ≥5%</span>
    ${legendInfoHtml()}
  </div>`;
}

function renderAlert() {
  const failing = buildView(doc).alert;
  if (!failing) return "";
  const list = failing.failing.map((f) => `<li>${esc(f.label)}: differs by ${esc(f.difference)} ${esc(f.unit)}</li>`).join("");
  return `<div class="alert" role="alert">${esc(failing.text)}<ul>${list}</ul></div>`;
}

function renderPage() {
  if (state.view === "overview") return overviewHtml(doc, { accuracyHref: accuracyHref(), filters: state.filters, menu: ui.menu, search: ui.fsearch });
  if (state.view === "deals") return dealsHtml(doc);
  if (state.view === "assumptions") return assumptionsHtml(doc);
  if (state.view === "checks") return checksHtml(doc);
  return `<main class="page funnel-page"><h1>${esc(headline(grid, period, selectionText(state.filters), state.filters))}</h1>${renderPath()}${flowHtml(doc, { measure: state.flow ?? "count", basis: state.basis ?? "created", period, filters: state.filters })}${renderGrid()}${renderLegend()}</main>`;
}

/** The open drawer and what it needs, all of it from the address. */
function currentDrawer() {
  if (state.deal) return { drawer: { kind: "deal" }, model: dealView(doc, state.deal), ctx: {} };
  const item = itemOf(doc, state.item);
  if (item) {
    const drawer = { kind: "item", id: item };
    return { drawer, model: drawerModel(doc, grid, drawer, {}), ctx: {} };
  }
  if (state.view === "overview") {
    const model = state.ov ? drawerFor(doc, state.ov) : null;
    return model ? { drawer: { kind: "overview" }, model, ctx: {} } : null;
  }
  const flow = state.drill && state.view === "funnel" ? flowDrawer(doc, { id: state.drill, basis: state.basis ?? "created", period: state.period, filters: state.filters }) : null;
  if (flow) return { drawer: { kind: "flow" }, model: flow, ctx: {} };
  if (!state.cell || state.view !== "funnel") return null;
  const row = grid.rows.find((r) => r.id === state.cell.row);
  const stage = funnel.stages.find((s) => s.id === state.cell.stage);
  const known = { evidence: new Set([...Object.keys(doc.evidence_by_item ?? {}), ...Object.keys(doc.scenario_by_item ?? {})]), grid: new Set(Object.keys(doc.grid)) };
  const ctx = { row, stage, period, filters: state.filters };
  let drawer = funnelDrawerFor(row, stage.id, known, grid);
  let model = drawer.kind === "figures" ? null : drawerModel(doc, grid, drawer, ctx);
  if (!model) {
    drawer = { kind: "figures" };
    model = drawerModel(doc, grid, drawer, ctx);
  }
  return { drawer, model, ctx };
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

let failed = null; // the sentence shown in place of the page when the company did not load

/** The page that could not be drawn: the picker stays, so the reader can switch to a company that loads. */
function renderFailure() {
  const bar = manifest ? `<header class="topbar">${companyPicker()}</header>` : "";
  $app.innerHTML = `${bar}<p class="failure">${esc(failed)}</p>`;
  if (ui.menu) $app.querySelector('[aria-checked="true"][data-key^="coitem:"]')?.focus();
}

/** The open drawer as markup: the deal and overview drawers have their own layouts. */
const drawerMarkup = ({ drawer, model }) => (drawer.kind === "deal" ? dealDrawerHtml(model, ui.from) : drawer.kind === "overview" ? overviewDrawerHtml(model) : drawer.kind === "flow" ? flowDrawerHtml(model, { all: ui.table.all }) : drawerHtml(drawer, model));

function render() {
  if (failed) return renderFailure();
  base = filteredView(funnel, state.hierarchy, state.dims.length, state.filters);
  grid = applyOrder(base, state.order);
  period = resolvePeriod(funnel.window, state.period);
  ui.page = state.deals;
  ui.filters = state.filters;
  ui.chart = state.chart;
  ui.segment = tabOf(state);
  const focus = document.activeElement?.dataset?.key;
  const old = document.getElementById("gridbox");
  const keep = { grid: old?.scrollLeft ?? 0, room: old?.style.getPropertyValue("--room") ?? "", drawer: $app.querySelector(".drawer")?.scrollTop ?? 0 };
  const open = currentDrawer();
  $app.innerHTML = `<div class="shell">${renderSidebar()}<div class="main">${renderTopbar()}${renderAlert()}
    ${renderPage()}</div>
    ${open ? withBackdrop(drawerMarkup(open)) : ""}</div>`;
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
    if (back?.matches("input[type=search], input[data-fsearch]")) back.setSelectionRange(back.value.length, back.value.length);
  }
}

// ---- events -------------------------------------------------------------------------------------

/** Change the state, write it to the hash (a new history entry unless `replace`), and draw. An open filter menu closes unless `keepMenu`. */
function go(change, { replace = false, keepMenu = false, entry = null, opener = null } = {}) {
  const left = state;
  state = { ...state, ...change };
  if (!keepMenu) ui.menu = null;
  if (opener || focusAfter(left, state)) ui.opener = opener; // the mark that opened the drawer now on show
  const hash = encodeRoute(state, funnel);
  history[replace ? "replaceState" : "pushState"]({ ...entry, opener: ui.opener }, "", hash ? `#${hash}` : location.pathname + location.search);
  render();
  return land(left);
}

/** Scroll a section of the page into view and focus it. */
function landOn(id, { focus = true } = {}) {
  const target = document.getElementById(id);
  if (!target) return;
  target.scrollIntoView({ block: "start", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  if (target.tagName === "DETAILS") target.open = true; // a closed list opens where it is jumped to
  if (focus) (target.querySelector?.(":scope > summary") ?? target).focus({ preventScroll: true });
}

/** After a draw: pull the reader to the table their click narrowed, else to the top of a new page. True where pulled. */
function land(left) {
  const card = document.getElementById(pullsTo(left, state));
  if (card) pull(card);
  else if (changesView(left, state)) window.scrollTo(0, 0);
  return !!card;
}

/** Bring a card to the top of the view and put focus on its heading. */
function pull(card) {
  card.scrollIntoView({ block: "start", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  (card.querySelector("h2") ?? card).focus({ preventScroll: true });
}

/** The page's usual mark for the drawer a state shows: where focus returns when the one that opened it is not known (a shared link). */
function markOf(s) {
  const like = (attr, word) => [...$app.querySelectorAll(`[data-${attr}]`)].find((el) => el.tabIndex === 0 && slug(el.getAttribute(`data-${attr}`)) === word)?.dataset.key;
  if (s.deal) return like("deal-id", s.deal);
  if (s.item) return `item:${itemOf(doc, s.item)}`;
  if (s.ov) return `ov:${s.ov}`;
  if (s.drill) return like("drill", s.drill);
  return s.cell && `cell:${s.cell.row}:${s.cell.stage}`;
}

/** Focus the first of these marks that is on the page. */
function focusMark(...keys) {
  const mark = keys.filter(Boolean).map((key) => $app.querySelector(`[data-key="${CSS.escape(key)}"]`)).find(Boolean);
  mark?.focus();
  return !!mark;
}

function closeDrawer() {
  const left = state;
  const opener = ui.opener;
  if (!focusAfter(null, state)) return;
  ui.table = {};
  ui.month = null;
  if (state.deal) {
    ui.from = null;
    go({ deal: null, cell: null, drill: null, item: null, ov: null });
  } else if (state.item) go({ item: null });
  else if (state.ov) go({ ov: null });
  else if (state.drill) go({ drill: null });
  else go({ cell: null });
  focusMark(opener, markOf(left));
}

const redraw = () => render();

/**
 * Open a deal in the drawer. It is a new history entry, so Back returns to what was open; a deal opened over a deal
 * is a new entry too. The entry holds the one thing the address does not say: the drawer the deal was opened from.
 */
function openDeal(id, opener = `deal:${id}`) {
  const switching = !!state.deal;
  const title = $app.querySelector(".drawer #dtitle")?.textContent;
  const plan = dealEntries({ switching, title, from: ui.from });
  history.replaceState({ ...history.state, ...plan.leaving }, "");
  ui.from = plan.from;
  go({ deal: slug(id) }, { replace: plan.replace, entry: { from: ui.from }, opener });
  const drawer = $app.querySelector(".drawer");
  if (drawer) drawer.scrollTop = 0;
  $app.querySelector(".close")?.focus();
}

const tableFilters = (scope) => (scope === "page" ? state.deals.filters : (ui.table.filters ?? emptyFilters()));

/** The sort and filters of a deals table: on the Deals page they are in the hash, in a drawer they are the drawer's. */
function setTable(scope, change, options = {}) {
  ui.table = { ...ui.table, all: false };
  if (scope === "page") return go({ deals: { ...state.deals, ...change } }, options);
  ui.table = { ...ui.table, ...change };
  if (!options.keepMenu) ui.menu = null;
  render();
}

/** New filters: the grid follows; open lanes, the open cell and a sibling order stay where their rows still are, and go quietly where not. */
function setFilters(filters, options = {}) {
  const next = normalizeFilters(funnel, filters);
  const rows = shownRows(funnel, state.hierarchy, state.dims.length, next);
  const here = new Set(rows.map((r) => r.id));
  go({
    ov: null, // a drawer behind the page holds company figures
    filters: next,
    lanes: state.lanes.filter((id) => here.has(id) && rows.some((r) => r.parent === id)),
    cell: state.cell && here.has(state.cell.row) ? state.cell : null,
    order: normalizeOrder({ rows }, state.order.filter((id) => here.has(id))),
  }, options);
}

/** A new period: the grid and the open drawer follow it, and the drawer's list starts on its months again. */
function choosePeriod(id) {
  ui.table = state.cell ? openingTable(state.cell.stage, resolvePeriod(funnel.window, id)) : {};
  go({ period: id });
}

/** Leave the open Overview drawer for the Funnel, open on one row's cell for a stage over a period. Its address keeps the drawer, so Back brings it back. */
function openFunnelCell(row, stage, periodId) {
  const period = resolvePeriod(funnel.window, periodId);
  ui.from = null;
  ui.table = openingTable(stage, period);
  ui.records = null;
  ui.how = false;
  ui.support = false;
  go({ view: "funnel", hierarchy: "segment", dims: [...DEFAULT_DIMS], lanes: [], order: [], filters: {}, deal: null, drill: null, item: null, ov: null, period: period.id, cell: { row, stage } });
  $app.querySelector(".close")?.focus();
}

/** Leave the open deal drawer for the Funnel: the entry left remembers what the deal was opened from, so Back brings it back. */
function leaveDeal() {
  history.replaceState({ ...history.state, from: ui.from }, "");
  ui.from = null;
}

/** A click on a Build column (again, or Clear, lists the whole range): select its week or month, and keep the focus on it. */
function pickPeriod(el, field) {
  const was = state.deals[field];
  const value = el.dataset.value && el.dataset.value !== was ? el.dataset.value : null;
  ui.table = { ...ui.table, all: false };
  if (!go({ deals: { ...state.deals, [field]: value } })) $app.querySelector(`[data-key="build${field}:${value ?? was}"]`)?.focus();
}

const actions = {
  lane: (el) => go({ lanes: toggleLane(grid, state.lanes, el.dataset.id) }),
  expandall: () => go({ lanes: expandAll(grid) }),
  collapse: () => go({ lanes: [] }),
  columns: () => go({ all: !state.all }),
  addmenu() {
    ui.menu = ui.menu === "addsplit" ? null : "addsplit";
    render();
    if (ui.menu) $app.querySelector(".addmenu .pitem")?.focus();
  },
  addfiltermenu() {
    ui.menu = ui.menu === "addfilter" ? null : "addfilter";
    ui.fsearch = "";
    render();
    if (ui.menu) $app.querySelector(".addmenu .pitem")?.focus();
  },
  pickdim(el) {
    ui.menu = `fv:${el.dataset.dim}`;
    ui.fsearch = "";
    render();
    $app.querySelector(".fvmenu .fsearch, .fvmenu input")?.focus();
  },
  fvmenu(el) {
    const id = `fv:${el.dataset.dim}`;
    ui.menu = ui.menu === id ? null : id;
    ui.fsearch = "";
    render();
    if (ui.menu) $app.querySelector(".fvmenu .fsearch, .fvmenu input")?.focus();
  },
  fvtoggle: (el) => setFilters(toggleFilter(funnel, state.filters, el.dataset.dim, el.dataset.value), { keepMenu: true }),
  fvclear: (el) => setFilters(clearFilter(state.filters, el.dataset.dim)),
  fremove(el) {
    setFilters(clearFilter(state.filters, el.dataset.dim));
    $app.querySelector('[data-key="fbtn:addfilter"]')?.focus();
  },
  /** A held chip: clears the filters, then lands on the card it names. */
  clearto(el) {
    const target = el.dataset.target;
    setFilters({});
    landOn(target);
    document.getElementById(target)?.querySelector("h2")?.focus({ preventScroll: true });
  },
  clearfilters() {
    setFilters({});
    $app.querySelector('[data-key="fbtn:addfilter"]')?.focus();
  },
  adddim(el) {
    ui.menu = null;
    applyPivot(addDim(state.dims, el.dataset.dim), el.dataset.dim);
  },
  period(el) {
    ui.menu = null;
    choosePeriod(el.dataset.value);
    $app.querySelector(`[data-key="${periodKey(resolvePeriod(funnel.window, el.dataset.value))}"]`)?.focus();
  },
  month: (el) => choosePeriod(state.period === el.dataset.value ? "full" : el.dataset.value),
  records(el) {
    ui.records = el.dataset.value;
    ui.table = {};
    render();
  },
  comenu() {
    ui.menu = ui.menu === "company" ? null : "company";
    render();
    if (ui.menu) $app.querySelector('[aria-checked="true"][data-key^="coitem:"]')?.focus();
  },
  pmenu(el) {
    const id = `period:${el.dataset.menu}`;
    ui.menu = ui.menu === id ? null : id;
    render();
    if (ui.menu) $app.querySelector('.pwrap [aria-checked="true"], .pwrap .pitem')?.focus();
  },
  cell(el) {
    const { row, stage } = el.dataset;
    if (state.deal) leaveDeal();
    const same = !state.item && !state.deal && state.cell?.row === row && state.cell.stage === stage; // under an open assumption, the cell comes back
    Object.assign(ui, freshDrawer(), { table: openingTable(stage, period) });
    go({ cell: same ? null : { row, stage }, deal: null, drill: null, item: null });
    if (!same) $app.querySelector(".close")?.focus();
  },
  // a lane, source or segment of a rate's grid: the same rate's drawer for that row (its row order and splits open with it)
  openlane(el) {
    if (state.deal) leaveDeal();
    const { row, hierarchy, stage } = el.dataset;
    Object.assign(ui, freshDrawer(), { table: openingTable(stage, period) });
    go({ ...openTarget(state, funnel, { row, hierarchy }, stage), deal: null, drill: null, item: null, ov: null });
    const panel = $app.querySelector(".drawer");
    if (panel) panel.scrollTop = 0;
    $app.querySelector(".close")?.focus();
  },
  /** A deal's segment: the Funnel with that segment's row open. Back returns to the deal. */
  dealsegment(el) {
    leaveDeal();
    ui.table = {};
    go({ view: "funnel", hierarchy: "segment", dims: [...DEFAULT_DIMS], lanes: toggleLane(funnel, [], el.dataset.row), order: [], filters: {}, deal: null, drill: null, item: null, ov: null, cell: null });
  },
  close: closeDrawer,
  deal: (el) => openDeal(el.dataset.dealId, el.dataset.key),
  dealback: () => history.back(),
  ov(el) {
    const opener = el.closest(".drawer") ? ui.opener : el.dataset.key; // where focus returns: a chart can draw one figure twice
    if (state.deal) leaveDeal();
    Object.assign(ui, freshDrawer(), { table: openingSort(el.dataset.ov) });
    go({ ov: el.dataset.ov, deal: null }, { opener });
    $app.querySelector(".close")?.focus();
  },
  /** A segment's row in the month drawer: the Funnel, open on that segment's bookings for the month. Back returns to the drawer. */
  segmonth: (el) => openFunnelCell(el.dataset.row, "bookings", el.dataset.period),
  /** An input of a forecast part: the Funnel, full year, open on that row's cell for the stage. Back returns to the drawer. */
  funnelcell: (el) => openFunnelCell(el.dataset.row, el.dataset.stage, "full"),
  /** A segment's row in the forecast drawer: Plan assumptions, on that segment's tab. Back returns to the drawer. */
  assump(el) {
    ui.from = null;
    ui.table = {};
    go({ view: "assumptions", segment: el.dataset.value, cell: null, deal: null, item: null, ov: null });
  },
  /** A month's column in an assumption drawer: marks that month and its table row; again, clears it. */
  pickmonth(el) {
    const month = el.dataset.month;
    ui.month = ui.month === month ? null : month;
    render();
    if (ui.month && !$app.querySelector("[data-month-row].sel")) {
      ui.table = { ...ui.table, all: true };
      render();
    }
    $app.querySelector(`[data-key="pm:${CSS.escape(month)}"]`)?.focus();
    $app.querySelector("[data-month-row].sel")?.scrollIntoView({ block: "nearest" });
  },
  item(el) {
    if (state.deal) leaveDeal();
    Object.assign(ui, freshDrawer());
    // from All segments: the owning segment's tab, where the input is edited
    go({ item: slug(el.dataset.itemId), deal: null, ...(el.dataset.segment ? { segment: el.dataset.segment } : {}) });
    $app.querySelector(".close")?.focus();
  },
  deals(el) {
    ui.table = {};
    go({ deals: switchTab(state.deals, el.dataset.value) });
  },
  chart: (el) => go({ chart: el.dataset.value }),
  // the Build tab: what the chart plots, what it stacks by, and the week whose deals the table below lists (again, or Clear week, lists the whole range)
  buildmeasure: (el) => go({ deals: { ...state.deals, measure: el.dataset.value } }),
  buildstack: (el) => go({ deals: { ...state.deals, stack: el.dataset.value } }),
  buildbasis: (el) => go({ deals: { ...state.deals, basis: el.dataset.value, week: null, month: null } }),
  buildgrain: (el) => go({ deals: { ...state.deals, grain: el.dataset.value, week: null, month: null } }), // another grain's columns are not the selected one's
  flowbasis: (el) => go({ basis: el.dataset.value, drill: null }), // the flow's basis: created or closed in the period; a drawer of one basis's figure is not the other's
  /** A tile, source or segment of the Opportunity flow: the drawer of the deals it counts (again, closes it). It is in the address, as a cell's drawer is. */
  flowdrill(el) {
    const word = slug(el.dataset.drill);
    if (state.deal) leaveDeal();
    const same = state.drill === word && !state.deal;
    Object.assign(ui, freshDrawer());
    const opener = el.closest(".drawer") ? ui.opener : el.dataset.key;
    go({ drill: same ? null : word, cell: null, deal: null, item: null }, { opener });
    if (!same) $app.querySelector(".close")?.focus();
  },
  flowmeasure: (el) => go({ flow: el.dataset.value }), // the Funnel's Opportunity flow: deals or dollars
  /** A month of the Creation pace card: Month grain, Created basis, that month selected (again, clears it). The Created deals table lists the deals the row counts. */
  pacemonth(el) {
    ui.table = { ...ui.table, all: false };
    if (!go({ deals: pickPaceMonth(state.deals, el.dataset.value) })) $app.querySelector(`[data-key="pacemonth:${CSS.escape(el.dataset.value)}"]`)?.focus();
  },
  /** The Created deals card's Top three: its table sorted by amount, high to low, so the three are the first rows. */
  topdeals() {
    setTable("page", { sort: { key: "amount", dir: "desc" } });
    pull(document.getElementById("created-deals"));
  },
  /** The Created deals card's Status today: its table narrowed to the open deals the figure counts. */
  opendeals() {
    setTable("page", { filters: { ...state.deals.filters, status: ["open"] } });
    pull(document.getElementById("created-deals"));
  },
  buildweek: (el) => pickPeriod(el, "week"),
  buildmonth: (el) => pickPeriod(el, "month"),
  // the lane drawer's deals: Open, Won or Lost, held by the drawer and not the hash
  lanedeals(el) {
    ui.laneDeals = el.dataset.value;
    render();
    $app.querySelector(`[data-action="lanedeals"][data-value="${el.dataset.value}"]`)?.focus();
  },
  // the win-rate drawers' outcome counts: the chosen one's deals show below them; again, clears it
  outcome(el) {
    ui.outcome = ui.outcome === el.dataset.value ? null : el.dataset.value;
    ui.outcomeAll = false;
    render();
    $app.querySelector(`[data-action="outcome"][data-value="${el.dataset.value}"]`)?.focus();
  },
  // a By source row of an assumption drawer: narrows the outcome counts and their deals to that source; again, clears it
  source(el) {
    ui.outcomeSource = ui.outcomeSource === el.dataset.lane ? null : el.dataset.lane;
    ui.outcomeAll = false;
    if (ui.outcomeSource && !ui.outcome) ui.outcome = "won";
    render();
    $app.querySelector(`[data-key="source:${CSS.escape(el.dataset.lane)}"]`)?.focus();
  },
  showoutcome() {
    ui.outcomeAll = true;
    render();
  },
  segment(el) {
    ui.overall = null; // the filter belongs to the tab it was set on
    if (el.dataset.value === tabOf(state)) return render();
    if (state.deal) leaveDeal();
    Object.assign(ui, freshDrawer());
    go({ segment: el.dataset.value, item: null, deal: null }); // the open assumption is the other tab's
  },
  /** An overall row: filters the lanes beneath to its items; again, clears it. */
  overall(el) {
    ui.overall = toggleOverall(ui.overall, el.dataset.value);
    render();
    $app.querySelector(`[data-key="overall:${CSS.escape(el.dataset.value)}"]`)?.focus({ preventScroll: true }); // focus stays on the pressed row; the lanes it filters scroll into view
    landOn("by-lane", { focus: false });
  },
  /** A bridge row of Plan assumptions: scroll to the section it summarizes and focus it. */
  jump(el) {
    landOn(el.dataset.target);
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
  support() {
    ui.support = !ui.support;
    redraw();
  },
};

// a lane that was just dragged does not also open or close
let dragClick = false;
document.addEventListener("click", (event) => {
  if (!dragClick) return;
  event.stopImmediatePropagation();
  event.preventDefault();
}, true);

// a click off the drawer, on nothing that does something, puts it away. A drag that selected text inside the drawer and ended outside does not.
document.addEventListener("click", (event) => {
  const drawer = $app.querySelector(".drawer");
  if (!drawer || !event.target.closest) return;
  const selection = getSelection();
  const selecting = !!selection && !selection.isCollapsed && drawer.contains(selection.anchorNode);
  if (closesDrawer({ inDrawer: !!event.target.closest(".drawer"), interactive: !!event.target.closest(INTERACTIVE), selecting })) closeDrawer();
}, true);

/** What inside a deal row does its own job. */
const CONTROLS = "a[href], button, input, select, textarea, label, summary, [data-action]";

// a click on a deal's row opens the deal (its id button does the same); a drag that selects text in the row does not
document.addEventListener("click", (event) => {
  const row = event.target.closest?.("[data-deal-row]");
  if (!row) return;
  const selection = getSelection();
  const selecting = !!selection && !selection.isCollapsed && row.contains(selection.anchorNode);
  if (opensDealRow({ selecting, onControl: !!event.target.closest(CONTROLS) })) openDeal(row.dataset.dealRow);
});

document.addEventListener("click", (event) => {
  // the drawer's method disclosure opens by itself; this only remembers it for the next render
  const method = event.target.closest("details.method > summary");
  if (method) ui.how = !method.parentElement.open;
  const el = event.target.closest("[data-action]");
  // a click outside the open filter menu closes it, whatever else the click does
  const outside = ui.menu && !event.target.closest(".fwrap");
  if (outside) ui.menu = null;
  if (el) actions[el.dataset.action]?.(el);
  else if (outside) render();
});

// the filter list's search box narrows the list as it is typed; it is not part of the address
document.addEventListener("input", (event) => {
  const box = event.target.closest("input[data-fsearch]");
  if (!box) return;
  ui.fsearch = box.value;
  render();
});

// the search box: each pause in typing replaces the hash entry (it does not add one per letter)
let typing = 0;
document.addEventListener("input", (event) => {
  const box = event.target.closest("input[type=search]");
  if (!box) return;
  clearTimeout(typing);
  typing = setTimeout(() => setTable(box.dataset.scope, { filters: setQuery(tableFilters(box.dataset.scope), box.value) }, { replace: true, keepMenu: true }), 200);
});

// ---- the pivot: drag a dimension chip, or Alt plus an arrow, to reorder the rows -------------------------------

/**
 * Apply a change to the chips: a new hierarchy is a new set of rows (collapsed to its top level); the same hierarchy
 * (a chip added or taken off the end) keeps what is open and still there. Source group after its source drops out, with a note.
 */
function applyPivot(result, focus) {
  ui.note = result.note;
  ui.live = `${orderText(result.dims)}${result.note ? `. ${result.note}` : ""}`;
  clearTimeout(applyPivot.timer);
  if (result.note) applyPivot.timer = setTimeout(() => { ui.note = null; render(); }, 3500);
  if (result.dims.join() !== state.dims.join()) {
    if (result.hierarchy !== state.hierarchy) go({ dims: result.dims, hierarchy: result.hierarchy, lanes: [], cell: null, order: [] });
    else {
      const rows = shownRows(funnel, result.hierarchy, result.dims.length, state.filters);
      const here = new Set(rows.map((r) => r.id));
      go({ dims: result.dims, lanes: state.lanes.filter((id) => rows.some((r) => r.parent === id)), cell: state.cell && here.has(state.cell.row) ? state.cell : null, order: normalizeOrder({ rows }, state.order.filter((id) => here.has(id))) });
    }
  } else render();
  ($app.querySelector(`[data-key="dim:${focus}"]`) ?? $app.querySelector("#dims .dim"))?.focus();
}

let drag = null;
const chipsOf = () => [...document.querySelectorAll("#dims .dim")];

document.addEventListener("pointerdown", (event) => {
  const chip = event.target.closest(".dim");
  if (!chip || event.button) return;
  if (event.target.closest("[data-nudge], [data-remove]")) return;
  drag = { dim: chip.dataset.dim, x: event.clientX, on: false, chip, id: event.pointerId, to: null };
  try { chip.setPointerCapture(event.pointerId); } catch { /* a synthetic pointer has nothing to capture */ }
});

document.addEventListener("pointermove", (event) => {
  if (!drag) return;
  if (!drag.on && Math.abs(event.clientX - drag.x) < 5) return;
  if (!drag.on) {
    drag.on = true;
    drag.chip.classList.add("dragging");
    document.getElementById("dims").classList.add("moving");
  }
  const strip = document.getElementById("dims");
  const box = strip.getBoundingClientRect();
  const spot = dropSpot(chipsOf().filter((c) => c !== drag.chip).map((c) => c.getBoundingClientRect()), { x: event.clientX, y: event.clientY });
  if (!spot) return;
  drag.to = spot.to;
  strip.style.setProperty("--drop", `${spot.edge - box.left}px`);
  strip.style.setProperty("--drop-top", `${spot.top - box.top}px`);
  strip.style.setProperty("--drop-height", `${spot.bottom - spot.top}px`);
});

function endDrag(event, apply) {
  if (!drag) return;
  const done = drag;
  drag = null;
  done.chip.classList.remove("dragging");
  document.getElementById("dims")?.classList.remove("moving");
  if (done.on) {
    done.chip.dataset.dragged = "1";
    setTimeout(() => delete done.chip.dataset.dragged, 0);
    if (apply) applyPivot(moveDimension(state.dims, done.dim, done.to), done.dim);
  }
}
document.addEventListener("pointerup", (e) => endDrag(e, true));
document.addEventListener("pointercancel", (e) => endDrag(e, false));

// the small move buttons shown on a focused chip, and Alt plus an arrow on it
document.addEventListener("click", (event) => {
  const step = event.target.closest("[data-nudge]");
  if (step) {
    const dim = step.closest(".dim").dataset.dim;
    applyPivot(nudge(state.dims, dim, Number(step.dataset.nudge)), dim);
    return;
  }
  const gone = event.target.closest("[data-remove]");
  if (gone) applyPivot(removeDim(state.dims, gone.closest(".dim").dataset.dim), null);
});

document.addEventListener("keydown", (event) => {
  const chip = event.target.closest?.(".dim");
  if (!chip) return;
  if (["Delete", "Backspace"].includes(event.key) && !event.altKey) {
    event.preventDefault();
    applyPivot(removeDim(state.dims, chip.dataset.dim), null);
    return;
  }
  if (!event.altKey || !["ArrowLeft", "ArrowRight"].includes(event.key)) return;
  event.preventDefault();
  applyPivot(nudge(state.dims, chip.dataset.dim, event.key === "ArrowLeft" ? -1 : 1), chip.dataset.dim);
});

// ---- the lanes: drag a row label to reorder it among its siblings, or a second-level one to the top band -----

const rowEls = () => [...document.querySelectorAll("#gridbox .row[data-rid]")];
const rowOf = (id) => grid.rows.find((r) => r.id === id);
const within = (id, ancestor) => {
  for (let r = rowOf(id); r; r = rowOf(r.parent)) if (r.id === ancestor) return true;
  return false;
};
/** A lane's rows on screen: itself and, while it is open, everything beneath it. */
const blockOf = (id) => {
  const els = rowEls().filter((e) => within(e.dataset.rid, id));
  return { els, top: els[0].getBoundingClientRect().top, bottom: els.at(-1).getBoundingClientRect().bottom };
};

let ldrag = null;

document.addEventListener("pointerdown", (event) => {
  const lane = event.target.closest("[data-lane]");
  if (!lane || event.button) return;
  // a finger drags by the grip, so the rest of the label still scrolls the page
  if (event.pointerType === "touch" && !event.target.closest(".lgrip")) return;
  ldrag = { id: lane.dataset.lane, x: event.clientX, y: event.clientY, on: false, lane, promo: promoteOf(rowOf(lane.dataset.lane), grid), target: null };
  try { lane.setPointerCapture(event.pointerId); } catch { /* a synthetic pointer has nothing to capture */ }
});

function startLaneDrag() {
  const inner = document.querySelector("#gridbox .gridinner");
  ldrag.on = true;
  ldrag.inner = inner;
  blockOf(ldrag.id).els.forEach((e) => e.classList.add("dragging"));
  inner.classList.add("moving");
  inner.insertAdjacentHTML("beforeend", `<div class="dropline" hidden></div>`);
  if (ldrag.promo) {
    const total = inner.querySelector(".row.total").getBoundingClientRect();
    const box = inner.getBoundingClientRect();
    inner.insertAdjacentHTML("beforeend", `<div class="promote" style="top:${total.top - box.top}px;height:${total.height}px"><span>${esc(ldrag.promo.label)}</span></div>`);
  }
}

/** Where the pointer would drop the lane: the top band (promote), a place among its siblings, or nowhere. */
function laneTarget(y) {
  const { id, promo } = ldrag;
  const others = siblingsOf(grid, id).filter((s) => s !== id).map(blockOf);
  const to = others.filter((b) => (b.top + b.bottom) / 2 < y).length;
  if (promo) {
    const own = blockOf(id);
    const top = Math.min(own.top, ...others.map((b) => b.top));
    const bottom = Math.max(own.bottom, ...others.map((b) => b.bottom));
    if (y < top || y > bottom) {
      const total = rowEls().find((e) => rowOf(e.dataset.rid).level === "total").getBoundingClientRect();
      const band = rowEls().some((e) => {
        const r = e.getBoundingClientRect();
        const row = rowOf(e.dataset.rid);
        return y >= r.top && y < r.bottom && (row.level === "total" || rowOf(row.parent)?.level === "total");
      });
      return y < total.bottom || band ? { kind: "promote" } : { kind: "none" };
    }
  }
  return others.length ? { kind: "move", to, edge: to === 0 ? others[0].top : others[to - 1].bottom } : { kind: "none" };
}

document.addEventListener("pointermove", (event) => {
  if (!ldrag) return;
  if (!ldrag.on && Math.hypot(event.clientX - ldrag.x, event.clientY - ldrag.y) < 5) return;
  if (!ldrag.on) startLaneDrag();
  const target = (ldrag.target = laneTarget(event.clientY));
  const line = ldrag.inner.querySelector(".dropline");
  line.hidden = target.kind !== "move";
  if (!line.hidden) line.style.top = `${target.edge - ldrag.inner.getBoundingClientRect().top - 1}px`;
  ldrag.inner.querySelector(".promote")?.classList.toggle("on", target.kind === "promote");
});

function endLaneDrag(apply) {
  if (!ldrag) return;
  const done = ldrag;
  ldrag = null;
  if (!done.on) return;
  done.inner.classList.remove("moving");
  done.inner.querySelectorAll(".dropline, .promote").forEach((e) => e.remove());
  document.querySelectorAll("#gridbox .row.dragging").forEach((e) => e.classList.remove("dragging"));
  dragClick = true;
  setTimeout(() => { dragClick = false; }, 0);
  if (!apply) return;
  if (done.target?.kind === "promote") applyPivot(moveDimension(state.dims, done.promo.dim, 0), done.promo.dim);
  else if (done.target?.kind === "move") moveLane(moveSibling(base, state.order, done.id, done.target.to), done.id);
}
document.addEventListener("pointerup", () => endLaneDrag(true));
document.addEventListener("pointercancel", () => endLaneDrag(false));

/** A new order for the lanes: said aloud, kept in the hash, the moved lane keeps focus. */
function moveLane(order, id) {
  if (order.join() === state.order.join()) return;
  ui.live = moveText(base, order, id);
  go({ order });
}

document.addEventListener("keydown", (event) => {
  const lane = event.target.closest?.("[data-lane]");
  if (!lane || !event.altKey || !["ArrowUp", "ArrowDown"].includes(event.key)) return;
  event.preventDefault();
  const id = lane.dataset.lane;
  const delta = event.key === "ArrowUp" ? -1 : 1;
  const order = nudgeSibling(base, state.order, id, delta);
  if (order.join() !== state.order.join()) return moveLane(order, id);
  ui.live = `${displayLabel(rowOf(id))} is already ${delta < 0 ? "first" : "last"}`;
  render();
});

// a picture's segment is a button in all but element: Enter and Space press it
document.addEventListener("keydown", (event) => {
  const el = event.target.closest?.('[role="button"][data-action]');
  if (!el || (event.key !== "Enter" && event.key !== " ")) return;
  event.preventDefault();
  actions[el.dataset.action]?.(el);
});

document.addEventListener("keydown", (event) => {
  if (event.key !== "Escape" || (failed && !ui.menu)) return;
  // Escape closes an open filter menu first, and puts focus back on its button
  if (ui.menu) {
    const { key, fallback } = menuFocusKey(ui.menu);
    ui.menu = null;
    render();
    // focus goes back to the button that opened the menu (the Add filter button where the filter has no chip any more)
    ($app.querySelector(`[data-key="${CSS.escape(key)}"]`) ?? (fallback && $app.querySelector(`[data-key="${CSS.escape(fallback)}"]`)))?.focus({ preventScroll: true });
    return;
  }
  closeDrawer();
});

const openingSort = (ov) => ({ sort: drawerFor(doc, ov)?.table?.sort });

/** A drawer that opens from the address (a reload, the back button) starts its list as a click would. */
function startTable() {
  ui.table = state.ov ? openingSort(state.ov) : state.cell ? openingTable(state.cell.stage, resolvePeriod(funnel.window, state.period)) : {};
}

/** Back, Forward, a link and a reload leave focus where a click would: in the drawer that opened, or on the mark (`opener`) of the one that closed. */
function settleFocus(left, opener = null) {
  const to = focusAfter(left, state);
  if (!to || (to === "opener" && focusMark(opener, markOf(left)))) return;
  $app.querySelector(".close")?.focus({ preventScroll: true });
}

window.addEventListener("popstate", (event) => {
  if (failed) return;
  const drawerOf = (s) => JSON.stringify([s.cell, s.item, s.ov, s.drill]); // a deal opened over a drawer leaves that drawer's picks alone
  const left = state;
  state = decodeRoute(location.hash, funnel);
  if (drawerOf(state) !== drawerOf(left)) {
    Object.assign(ui, freshDrawer()); // the same drawer keeps its sort, filters and picks
    startTable();
  }
  if (tabOf(state) !== tabOf(left)) ui.overall = null; // the filter belongs to the tab it was set on
  const opener = ui.opener;
  ui.opener = event.state?.opener ?? null;
  ui.from = event.state?.from ?? null;
  ui.menu = null;
  ui.fsearch = "";
  render();
  land(left); // a link to another page, or Back to one, starts at its top, or at the table it narrows
  settleFocus(left, opener);
});

// ---- start --------------------------------------------------------------------------------------

const loaded = await loadCompany(fetch, location.search);
manifest = loaded.manifest;
company = loaded.company;
try {
  if (loaded.error) throw new Error(loaded.error);
  doc = loaded.doc;
  funnel = doc.funnel;
  if (!funnel) throw new Error("The data has no funnel block");
  state = decodeRoute(location.hash, funnel);
  ui.opener = history.state?.opener ?? null; // a reload keeps the entry
  startTable();
  render();
  land(null); // an address that carries a selection opens on its table
  settleFocus(null);
} catch (err) {
  failed = loaded.error ?? "Data unavailable. Reload to try again.";
  renderFailure();
}
