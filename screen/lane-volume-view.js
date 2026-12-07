// The markup of the lane drawer's comparison and deals, and of the volume drawer's rows by source. The models are in lane-model.js and source-volume-model.js.
import { esc, figureBox, laneButton, ui } from "./drawer.js";

const pc = (n) => `${Number(n.toFixed(2))}%`;

/** The lane's three figures, in the drawer's own boxes; a second line under a figure is its own block. */
export const laneFiguresHtml = (lane) =>
  `<div class="rates">${lane.figures.map((f) => figureBox({ label: esc(f.label), value: esc(f.text), note: f.subs.map((s, i) => (i ? `<span class="sub2">${esc(s)}</span>` : esc(s))).join("") })).join("")}</div>`;

/** The axis under a set of rows: ticks once, aligned with the dots above; `lead` is the width of the columns before the track. */
const axisHtml = (axis, lead = 1) => {
  const ticks = axis.ticks.map((t) => `<span class="atick" style="left:${pc(t.at)}">${esc(t.text)}</span>`).join("");
  return `<div class="aaxis">${"<span></span>".repeat(lead)}<span class="ascale">${ticks}</span><span></span></div>`;
};

/**
 * The lane against its parent groups: a dot on one axis that starts at 0%, a percent at the right, ticks once under the
 * rows. The lane's own row is emphasized; each group is a button to that group's win rate drawer, where it has one.
 */
export function laneRatesHtml(lane) {
  const rows = lane.rates
    .map((r) => {
      const inner = `<span class="aname">${esc(r.name)}</span><span class="atrack"><i class="adot" style="left:${pc(r.at)}"></i></span><span class="apct">${esc(r.text)}</span>`;
      if (r.key === "lane") return `<div class="arow me">${inner}</div>`;
      return r.target ? laneButton(r.target, "win_rate", "arow", inner) : `<div class="arow">${inner}</div>`;
    })
    .join("");
  return `<div class="lvsec"><div class="lvhead"><h3>Win rate: lane and parent groups</h3></div>
    <div class="laneaxis">${rows}${axisHtml(lane.axis)}</div></div>`;
}

/**
 * MQL to opportunity by source: each source's MQLs, opportunities and their ratio as a dot on the lane drawer's axis
 * (no dot where there are no MQLs). Each row is a button to that source's cell.
 */
export function conversionHtml(v, stageId) {
  const rows = v.rows
    .map((r) => {
      const dot = r.at === null ? "" : `<i class="adot" style="left:${pc(r.at)}"></i>`;
      const inner = `<span class="aname">${esc(r.name)}</span><span class="anum">${esc(r.mqlsText)}</span><span class="anum">${esc(r.opportunitiesText)}</span><span class="atrack">${dot}</span><span class="apct">${esc(r.text)}</span>`;
      return r.target ? laneButton(r.target, stageId, "arow", inner) : `<div class="arow">${inner}</div>`;
    })
    .join("");
  const head = `<div class="ahead"><span>${esc(v.headers[0])}</span><span>${esc(v.headers[1])}</span><span>${esc(v.headers[2])}</span><span>${esc(v.headers[3])}</span><span></span></div>`;
  return `<div class="lvsec"><div class="lvhead"><h3>${esc(v.title)}</h3><span class="small">${esc(v.caption)}</span></div>
    <div class="laneaxis conv">${head}${rows}${v.axis ? axisHtml(v.axis, 3) : ""}</div></div>`;
}

const TABS = [["open", "Open"], ["won", "Won"], ["lost", "Lost"]];
const grid = (cols) => `style="grid-template-columns:${cols}"`;

export const dealRow = (r, cols, cells) =>
  `<div class="deal" data-deal-row="${esc(r.id)}" ${grid(cols)}><div class="id"><button type="button" class="idlink" data-action="deal" data-deal-id="${esc(r.id)}" data-key="deal:${esc(r.id)}">${esc(r.id)}</button></div>${cells}</div>`;

const OPEN_COLS = "104px minmax(0,1fr) 44px 72px 92px 76px";
const CLOSED_COLS = "104px minmax(0,1fr) minmax(0,1fr) 80px";

function dealsTable(tab, rows) {
  if (!rows.length) return `<div class="small">None</div>`;
  if (tab === "open") {
    const head = ["Opportunity", "Stage", "Age", "Amount", "Win chance", "Expected"].map((h, i) => `<div${i === 2 || i === 3 || i === 5 ? ' class="r"' : ""}>${h}</div>`).join("");
    const body = rows
      .map((r) =>
        dealRow(r, OPEN_COLS, `<div class="small">${esc(r.stage)}</div><div class="r small">${esc(r.age)}</div><div class="r small">${esc(r.amount)}</div><div class="chance"><i class="ctrack"><i style="width:${r.chanceAt ?? 0}%"></i></i><span>${esc(r.chance)}</span></div><div class="r amt">${esc(r.expected)}</div>`),
      )
      .join("");
    return `<div class="dtable fit"><div class="deal h" ${grid(OPEN_COLS)}>${head}</div>${body}</div>`;
  }
  const head = ["Opportunity", "Created", "Closed", "Amount"].map((h, i) => `<div${i === 3 ? ' class="r"' : ""}>${h}</div>`).join("");
  const body = rows.map((r) => dealRow(r, CLOSED_COLS, `<div class="small">${esc(r.created)}</div><div class="small">${esc(r.closed)}</div><div class="r small">${esc(r.amount)}</div>`)).join("");
  return `<div class="dtable fit"><div class="deal h" ${grid(CLOSED_COLS)}>${head}</div>${body}</div>`;
}

/** The lane's deals of the last twelve months, one tab at a time; the tab is the drawer's own state. */
export function laneDealsHtml(lane) {
  const tab = TABS.some(([id]) => id === ui.laneDeals) ? ui.laneDeals : "open";
  const toggle = TABS.map(([id, label]) => `<button type="button" data-action="lanedeals" data-value="${id}" data-key="lanedeals:${id}" aria-pressed="${tab === id}">${label} ${lane.deals.counts[id]}</button>`).join("");
  return `<div class="lvsec"><div class="lvhead"><h3>Deals</h3><span class="small">${esc(lane.deals.caption)}</span></div>
    <div class="lvtabs"><span class="seg" role="group" aria-label="Deals">${toggle}</span></div>${dealsTable(tab, lane.deals.rows[tab])}</div>`;
}

const CYCLE_COLS = "104px minmax(0,1fr) minmax(0,1fr) 72px 80px";

/** A lane's won deals, longest cycle first, in the closed deals' own markup with the cycle added. */
export function cycleDealsHtml(v) {
  const body = v.rows.length
    ? (() => {
        const head = ["Opportunity", "Created", "Closed", "Cycle days", "Bookings"].map((h, i) => `<div${i > 2 ? ' class="r"' : ""}>${h}</div>`).join("");
        const rows = v.rows.map((r) => dealRow(r, CYCLE_COLS, `<div class="small">${esc(r.created)}</div><div class="small">${esc(r.closed)}</div><div class="r small">${esc(r.cycleText)}</div><div class="r small">${esc(r.amount)}</div>`)).join("");
        return `<div class="dtable fit"><div class="deal h" ${grid(CYCLE_COLS)}>${head}</div>${rows}</div>`;
      })()
    : `<div class="small">No won deals</div>`;
  return `<div class="lvsec"><div class="lvhead"><h3>${esc(v.title)}</h3>${v.rows.length ? `<span class="small">${esc(v.caption)}</span>` : ""}</div>${body}</div>`;
}

/**
 * One row a source: its bar on the scale shared by all rows (solid actual, hatched remaining forecast, clipped as one
 * rounded shape, a tick at its plan), then the two columns. A row is a button to that source's cell where it has one.
 */
export function sourceVolumeHtml(v, stageId) {
  const rows = v.rows
    .map((r) => {
      const fill = r.bar.solid + r.bar.hatch;
      const solid = fill > 0 ? (r.bar.solid / fill) * 100 : 0;
      const inner = `<span class="vname">${esc(r.name)}</span><span class="vbar"><i class="vfill" style="width:${pc(fill)}"><i class="vsolid" style="width:${pc(solid)}"></i></i>${r.bar.plan === null ? "" : `<i class="vplan" style="left:${pc(r.bar.plan)}"></i>`}</span><span class="vnum">${esc(r.text)}</span><span class="vpct">${esc(r.vsPlan)}</span>`;
      return r.target ? laneButton(r.target, stageId, `vrow ${r.tone}`, inner) : `<div class="vrow ${r.tone}">${inner}</div>`;
    })
    .join("");
  const legend = `<div class="vlegend"><span><i class="sw vkey solid"></i>actual</span><span><i class="sw vkey hatch"></i>remaining forecast</span><span><i class="sw vkey behind"></i>5% or more below plan</span><span><i class="vkey plan"></i>${v.implied ? "implied plan" : "plan"}</span></div>`;
  return `<div class="lvsec srcvol"><div class="lvhead"><h3>${esc(v.title)}</h3></div>
    <div class="vhead"><span></span><span></span><span>${esc(v.headers[0])}</span><span>${esc(v.headers[1])}</span></div>${rows}${legend}</div>`;
}
