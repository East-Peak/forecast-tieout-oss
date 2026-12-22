// The Opportunity flow card: every opportunity created in the history window, entering by source and leaving each stage as
// moved on, still open, lost or deleted. Pure: no DOM, no I/O. Money is integer cents; a deal's amount is the one on its first image.
import { registryIndex } from "./registry-model.js";
import { valueLabel, laneKept, dimensionValues, normalizeFilters, selectionCells } from "./filter-model.js";
import { money } from "./pipeline-build-model.js";
import { fmtDate, fmtDollars, cellDrawer } from "./model.js";
import { subjectOf } from "./overview-filter-model.js";
import { resolvePeriod, periodRange, periodValues, gridCovers } from "./period-model.js";
import { emptyDeals, emptyFilters, slug } from "./deals-model.js";
import { encodeRoute } from "./route.js";

export const STAGES = ["Discovery", "Evaluation", "Proposal", "Negotiation"];
const NO_SOURCE = "No source recorded";

const zero = () => ({ count: 0, cents: 0 });
const add = (cell, deal) => {
  cell.count += 1;
  cell.cents += deal.cents;
};

/** The stage a deal left from: 4 (past Negotiation) if won, its stage today if open, else the last open stage in its time-ordered images (Discovery if none). */
function leftFrom(status, stage, images) {
  if (status === "won") return STAGES.length;
  if (status === "open") return Math.max(0, STAGES.indexOf(stage));
  const open = images.filter((i) => STAGES.includes(i[2])).sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0));
  return open.length ? STAGES.indexOf(open.at(-1)[2]) : 0;
}

const dealOf = (row, at, lane, images) => ({ id: row[0], lane, step: leftFrom(row[at.status], row[at.stage], images), status: row[at.status], cents: images[0]?.[3] ?? 0, created: row[at.created], closed: row[at.closed_on] });

/** The range's deals, each with its lane, the stage it left from (step), its status and its amount at creation; and the open deals created before the range, which the flow leaves out. A null range (a period not yet begun) has none. */
function cohort(doc, basis, range) {
  const deals = [];
  const earlier = [];
  if (!range) return { deals, earlier };
  const { columns, byId, lanes } = registryIndex(doc);
  const at = Object.fromEntries(columns.map((c, i) => [c, i]));
  const { start, end } = range;
  for (const row of byId.values()) {
    const created = row[at.created];
    if (created > end) continue;
    const images = row[at.images] ?? [];
    const lane = row[at.lane_at_creation] === null || row[at.lane_at_creation] === undefined ? null : lanes[row[at.lane_at_creation]];
    if (basis === "closed") {
      // the deals whose close fell in the window (a deleted or open deal has no close date), whatever their creation date
      const on = row[at.closed_on];
      if ((row[at.status] === "won" || row[at.status] === "lost") && on >= start && on <= end) deals.push(dealOf(row, at, lane, images));
      continue;
    }
    if (created < start) {
      if (row[at.status] === "open") earlier.push({ lane, step: leftFrom("open", row[at.stage], images) });
      continue;
    }
    deals.push(dealOf(row, at, lane, images));
  }
  return { deals, earlier };
}


/** A deal's source as the flow names it: its label, its group, and the node it enters by (every Marketing source is the one Marketing node). */
function sourceOf(d) {
  const label = d.lane ? valueLabel("source", d.lane.source) : NO_SOURCE;
  const group = d.lane && label !== NO_SOURCE ? d.lane.source_group : null;
  return { label, group, key: group === "Marketing" ? "Marketing" : label };
}

/** The booked amount of a cell's won deals, from the document's closed-won list; zero where none were won, null unless the list holds every one of them. */
function bookedCents(doc, won) {
  const amounts = new Map((doc.deals?.closed_won ?? []).map((d) => [d.id, d.amount_cents]));
  return won.ids.every((id) => typeof amounts.get(id) === "number") ? won.ids.reduce((n, id) => n + amounts.get(id), 0) : null;
}

/** The window's counts: the sources in, each stage's split, and the outcomes, narrowed by the page's filters. */
function tally(doc, filters, basis, range) {
  const { deals: all, earlier } = cohort(doc, basis, range);
  const deals = all.filter((d) => laneKept(d.lane, filters));
  const stages = STAGES.map((id) => ({ id, reached: zero(), moved: zero(), open: zero(), lost: zero(), deleted: zero(), earlier: 0 }));
  for (const d of earlier) if (laneKept(d.lane, filters)) stages[d.step].earlier += 1;
  const out = { created: zero(), won: { ...zero(), ids: [] }, lost: zero(), open: zero(), deleted: zero() };
  const bySource = new Map();
  for (const d of deals) {
    add(out.created, d);
    const { label, group, key } = sourceOf(d);
    if (!bySource.has(key)) bySource.set(key, { label: key, group: key === "Marketing" ? "Marketing" : group, mql: key === "Marketing", ...zero() });
    add(bySource.get(key), d);
    const last = Math.min(d.step, STAGES.length - 1);
    for (let i = 0; i <= last; i++) add(stages[i].reached, d);
    const stage = stages[last];
    if (d.status === "won") {
      for (const s of stages) add(s.moved, d);
      add(out.won, d);
      out.won.ids.push(d.id);
    } else {
      for (let i = 0; i < last; i++) add(stages[i].moved, d);
      const exit = d.status === "open" ? "open" : d.status === "lost" ? "lost" : "deleted";
      add(stage[exit], d);
      add(out[exit], d);
    }
  }
  const groupCount = new Map();
  for (const s of bySource.values()) groupCount.set(s.group, (groupCount.get(s.group) ?? 0) + s.count);
  // marketing first, no source last; between them the groups by size, a group's sources side by side
  const sources = [...bySource.values()].sort((a, b) => (b.mql - a.mql) || (a.label === NO_SOURCE) - (b.label === NO_SOURCE) || groupCount.get(b.group) - groupCount.get(a.group) || String(a.group).localeCompare(String(b.group)) || b.count - a.count || a.label.localeCompare(b.label));
  return { ...out, stages, sources };
}

// ---- the picture --------------------------------------------------------------------------------------------------
// One scale for both measures: the created node is always the same height, so the picture reads alike in deals and in dollars.

const TOP = 64; // the first node's top; the column heads sit above it
const FULL = 321.6; // the created node's height
const NODE = 12;
const COLUMNS = [250, 470, 690, 910, 1120]; // created, the stages after Discovery, closed won
const WIDTH = 1250;
const SOURCE_GAP = 16;
const SEGMENT_GAP = 1;
const PITCH = 15; // a label's lines
const MIN_APART = 15; // a column's labels (more than the 14 the tests ask)
const STUB = { y: 30, h: 30 };

const r2 = (n) => Math.round(n * 100) / 100;
const int = (n) => n.toLocaleString("en-US");
const pct = (n, of) => (of ? Math.round((n / of) * 100) : 0);
const TONES = { Marketing: "mkt", Sales: "sales", Partner: "partner" };

/** A ribbon from one node's side to the next's, as a filled path: the two edges are curves, the ends straight. */
function ribbon(id, from, to, tone, tip, drill, cell) {
  const mid = (from.x + to.x) / 2;
  const d = `M${from.x},${r2(from.y0)} C${mid},${r2(from.y0)} ${mid},${r2(to.y0)} ${to.x},${r2(to.y0)} L${to.x},${r2(to.y1)} C${mid},${r2(to.y1)} ${mid},${r2(from.y1)} ${from.x},${r2(from.y1)} Z`;
  return { id, from, to, d, tone, tip, drill, count: cell.count, cents: cell.cents };
}

/** Labels in one column, each a block of lines, never nearer than MIN_APART: a block that would crowd the one above moves down. */
function place(blocks) {
  const out = [];
  let last = -Infinity;
  for (const block of blocks.sort((a, b) => a.y - b.y)) {
    const first = Math.max(block.y, last + MIN_APART);
    block.lines.forEach((line, i) => out.push({ ...line, column: block.column, x: block.x, y: r2(first + i * PITCH), ...block.drill }));
    last = first + (block.lines.length - 1) * PITCH;
  }
  return out;
}

/** What a flow is over: the period and the days of it that have happened, whether it is narrower than the year, and the page's filters as the funnel keeps them. */
function frame(doc, period, filters) {
  const funnel = doc.funnel;
  const window = funnel?.window ?? { fiscal_year_start: doc.history.window.start, as_of: doc.history.window.as_of };
  const chosen = typeof period === "string" ? resolvePeriod(window, period) : period;
  const narrowed = chosen.kind === "quarter" || chosen.kind === "month"; // the Pipeline page lists more than a narrowed cohort
  return { funnel, chosen, range: periodRange(window, chosen), narrowed, have: funnel ? normalizeFilters(funnel, filters) : filters };
}

const counted = (n, one, many) => `${int(n)} ${n === 1 ? one : many}`;

/** The flow of the opportunities created (or the deals closed) in the page period's days so far, narrowed by the page's filters, laid out for one measure. `period` is a resolved period or its id; none is the full year. */
export function opportunityFlow(doc, { measure = "count", basis = "created", period = "full", filters = {} } = {}) {
  const { funnel, chosen, range, narrowed, have } = frame(doc, period, filters);
  const flow = tally(doc, have, basis, range);
  const closed = basis === "closed";
  const key = measure === "dollars" ? "cents" : "count";
  const dollars = key === "cents";
  const value = (cell) => cell[key];
  const show = (cell) => (dollars ? money(cell.cents) : int(cell.count));
  const tally1 = (cell) => (dollars ? money(cell.cents) : `${int(cell.count)} ${cell.count === 1 ? "deal" : "deals"}`);
  const both = (cell) => `${int(cell.count)} ${cell.count === 1 ? "deal" : "deals"} · ${money(cell.cents)}${dollars ? " at creation" : ""}`;
  const total = value(flow.created);
  const scale = total ? FULL / total : 0;
  const share = (cell, of) => `${pct(value(cell), value(of))}% of ${of.name}`;
  const tipOf = (title, cell, of) => [title, `${both(cell)} · ${share(cell, of)}`].join("\n");
  const created = { ...flow.created, name: closed ? `${int(flow.created.count)} closed` : `${int(flow.created.count)} created` };

  // the MQL figure: the period's, for what the filters leave of the Marketing group
  const marketing = flow.sources.find((s) => s.mql);
  const figure = (stageId, filter) => periodValues(selectionCells(funnel, filter), funnel.stages.find((s) => s.id === stageId), chosen).value;
  const covered = gridCovers(range, chosen); // a figure of completed months says nothing of a range cut mid-month
  const mqls = marketing && funnel && covered && dimensionValues(funnel, "source_group").includes("Marketing")
    ? figure("mqls", normalizeFilters(funnel, { ...have, source_group: ["Marketing"] }))
    : null;
  const mql = !closed && marketing && typeof mqls === "number" && mqls > 0
    ? { total: mqls, opportunities: marketing.count, percent: pct(marketing.count, mqls) }
    : null;

  const of = (drill, cell) => ({ drill, count: cell.count, cents: cell.cents }); // what a label or ribbon opens: its figure's deals
  const nodes = [];
  const ribbons = [];
  const blocks = [];
  const line = (text, tone = "detail") => ({ text, tone });

  // sources, entering from the left
  let y = TOP;
  let into = TOP;
  for (const s of flow.sources) {
    const h = value(s) * scale;
    const tone = s.mql ? "mkt" : (TONES[s.group] ?? "none");
    const name = s.mql ? "MQLs" : s.label;
    const id = `source:${s.label}`;
    const tip = tipOf(s.mql ? (closed ? "Marketing-sourced deals" : "Marketing-sourced opportunities") : name, s, created);
    nodes.push({ id, kind: s.mql ? "mql" : "source", x: 0, y: r2(y), w: NODE, h: r2(h), tone, tip, count: s.count, cents: s.cents, drill: true });
    ribbons.push(ribbon(`ribbon:${id}`, { x: NODE, y0: y, y1: y + h }, { x: COLUMNS[0], y0: into, y1: into + h }, tone, tip, id, s));
    const lines = s.mql
      ? mql
        ? [line("MQLs", "name"), line(counted(mql.opportunities, "opportunity", "opportunities")), line(`${mql.percent}% of ${int(mql.total)} in period`)]
        : closed ? [line("Marketing", "name"), line(counted(s.count, "closed deal", "closed deals"))]
        : [line(`MQLs · ${show(s)} ${dollars ? "" : s.count === 1 ? "opportunity" : "opportunities"}`.trim(), "name")]
      : [line(`${name} · ${show(s)}`)];
    const centre = y + h / 2;
    blocks.push({ column: 0, x: 20, y: centre + 4 - ((lines.length - 1) * PITCH) / 2, lines, drill: of(id, s) });
    if (s.mql && mql && mql.total > mql.opportunities) {
      nodes.push({ id: "stub:mqls", kind: "stub", x: 0, y: STUB.y, w: NODE, h: STUB.h, tone: "mkt", tip: "", drill: false });
      blocks.push({ column: 0, x: 20, y: 42, lines: [line(`${int(mql.total)} MQLs in period`, "muted"), line("not drawn to scale", "muted")] });
    }
    y += h + SOURCE_GAP;
    into += h;
  }
  const sourceBottom = y - SOURCE_GAP;

  // stages, left to right: each node splits into moved on, open, lost and deleted
  const heads = [];
  const stack = (stage, x, column, heading, headId) => {
    const at = stage.reached;
    let top = TOP;
    const parts = [
      ["moved", stage.moved, "peak", null],
      ...(closed ? [] : [["open", stage.open, "open", `Open in ${stage.id}`]]),
      ["lost", stage.lost, "lost", `Lost in ${stage.id}`],
      ["deleted", stage.deleted, "deleted", `Deleted in ${stage.id}`],
    ];
    for (const [part, cell, tone, text] of parts) {
      if (!value(cell)) continue;
      const h = value(cell) * scale;
      const inset = h > 2 && top > TOP ? SEGMENT_GAP : 0;
      const title = part === "moved" ? `Moved on from ${stage.id}` : text;
      const pipeline = part === "open" && stage.earlier && !narrowed ? `\nPipeline also lists ${int(stage.earlier)} created earlier` : "";
      nodes.push({ id: `stage:${stage.id}:${part}`, kind: "segment", part, x, y: r2(top + inset), w: NODE, h: r2(h - inset), tone, tip: tipOf(title, cell, { ...at, name: `${int(at.count)} reached ${stage.id}` }) + pipeline, count: cell.count, cents: cell.cents, drill: true });
      if (text) blocks.push({ column, x: x + 20, y: top + h / 2 + 4, lines: [line(`${text} · ${show(cell)}`, part === "open" ? "detail" : "muted")], drill: of(`stage:${stage.id}:${part}`, cell) });
      top += h;
    }
    const reach = of(headId, at);
    heads.push({ column, x, y: 38, text: heading, tone: "name", ...reach }, { column, x, y: 54, text: tally1(at), tone: "detail", ...reach });
  };
  const names = [closed ? "Closed deals" : "Opportunities created", ...flow.stages.slice(1).map((s) => s.id)];
  flow.stages.forEach((stage, i) => {
    stack(stage, COLUMNS[i], i + 1, names[i], i === 0 ? (closed ? "tile:closed" : "tile:created") : `stage:${stage.id}:reached`);
    const next = COLUMNS[i + 1];
    const last = i === flow.stages.length - 1;
    const from = { x: COLUMNS[i] + NODE, y0: TOP, y1: TOP + value(stage.moved) * scale };
    const nextName = last ? "Closed won" : flow.stages[i + 1].id;
    ribbons.push(ribbon(`ribbon:${stage.id}`, from, { x: next, y0: TOP, y1: from.y1 }, last ? "won" : "peak", tipOf(`${stage.id} to ${nextName}`, stage.moved, { ...stage.reached, name: `${int(stage.reached.count)} reached ${stage.id}` }), last ? "won" : `stage:${stage.id}:moved`, stage.moved));
  });

  // closed won
  const wonShare = `${pct(value(flow.won), total)}%`;
  nodes.push({ id: "won", kind: "won", x: COLUMNS[4], y: TOP, w: NODE, h: r2(value(flow.won) * scale), tone: "won", tip: tipOf("Closed won", flow.won, created), count: flow.won.count, cents: flow.won.cents, drill: true });
  heads.push({ column: 5, x: COLUMNS[4], y: 38, text: "Closed won", tone: "name", ...of("won", flow.won) }, { column: 5, x: COLUMNS[4], y: 54, text: `${tally1(flow.won)} · ${wonShare}`, tone: "won", ...of("won", flow.won) });

  const labels = [...heads, ...place(blocks)];
  const height = Math.ceil(Math.max(TOP + FULL, sourceBottom, ...labels.map((l) => l.y)) + 26);

  // the words and figures
  const tile = (id, label, cell, delta, tone) => ({ id, label, value: show(cell), count: cell.count, cents: cell.cents, drill: true, delta, tone, note: dollars ? `${int(cell.count)} ${cell.count === 1 ? "deal" : "deals"}` : `${money(cell.cents)} at creation` });
  // the same won deals carry two amounts: the one on their first record, which the flow draws, and the one they booked
  const booked = closed ? bookedCents(doc, flow.won) : null;
  const wonTile = tile("won", "Closed won", flow.won, `${pct(value(flow.won), total)}%`, "ahead");
  if (booked !== null) Object.assign(wonTile, { bookedCents: booked, note: dollars ? `at creation · ${money(booked)} booked · ${wonTile.note}` : `${wonTile.note} · ${money(booked)} booked` });
  const rate = flow.created.count ? `${((flow.won.count / flow.created.count) * 100).toFixed(1)}%` : "";
  const tiles = [
    tile(closed ? "closed" : "created", closed ? "Closed" : "Created", flow.created, "", "neutral"),
    wonTile,
    tile("lost", "Closed lost", flow.lost, `${pct(value(flow.lost), total)}%`, "neutral"),
    closed ? { id: "winrate", label: "Closed-deal win rate", value: rate, count: flow.created.count, cents: flow.created.cents, drill: true, delta: "", tone: "neutral", note: `${dollars ? "by deal count" : "won over closed"} · grid rate is modeled` } : tile("open", "Still open", flow.open, `${pct(value(flow.open), total)}%`, "neutral"),
  ];

  const worst = flow.stages.reduce((a, s) => (value(s.lost) > value(a.lost) ? s : a), flow.stages[0]);
  const i = flow.stages.indexOf(worst);
  const lead = value(worst.lost) ? `Largest loss: ${worst.id}.` : null;
  const rest = lead && closed ? `${show(worst.lost)} of ${show(flow.created)} closed ${!dollars && flow.created.count === 1 ? "deal" : "deals"} lost there (${pct(value(worst.lost), total)}%).` : lead && `${show(worst.lost)} of ${show(worst.reached)} lost before ${i === flow.stages.length - 1 ? "Closed won" : flow.stages[i + 1].id} (${pct(value(worst.lost), value(worst.reached))}%).`;
  const takeaway = lead && `${lead} ${rest}`;
  const takeFigure = lead && show(worst.lost); // the loss's own figure, which opens the deals lost there
  const takeTail = lead && rest.slice(takeFigure.length);
  const wins = funnel && covered ? figure("won_deals", have) : null;
  const wonIn = typeof wins === "number" ? (narrowed ? `Won deals in ${chosen.short} (${int(wins)})` : `Won deals this year (${int(wins)})`) : "";
  const winsNote = closed ? (wins === flow.won.count ? `Wins tie to Won deals in the grid (${int(wins)}).` : null) : typeof wins === "number" ? `The ${flow.won.count === 1 ? "1 win is" : `${int(flow.won.count)} wins are`} this cohort only. ${wonIn} ${narrowed ? "count by close date" : "also count deals created earlier"}.` : null;
  const dates = range ? `${fmtDate(range.start)} to ${fmtDate(range.end, true)}` : chosen.short;
  const method = [
    closed ? `Deals closed in the window, whatever their creation date. A deal sits at the stage it left from: its last stage before closing if lost. It counts as having moved on from every stage before that. Amounts are those on each deal's first record.` : `Every opportunity created ${dates}, from the deal registry. A deal sits at the stage it left from: its stage today if open, its last stage before closing if lost. It counts as having moved on from every stage before that. Amounts are those on each deal's first record.`,
    ...(closed ? [] : [`The MQL figure is the period's count and is not linked to opportunities lead by lead. The percent is a period ratio: marketing-sourced opportunities created over MQLs in the same window.`]),
    ...(flow.deleted.count ? [`${int(flow.deleted.count)} deleted ${flow.deleted.count === 1 ? "deal is" : "deals are"} shown as their own exit at the stage reached.`] : []),
    "The page filters narrow the cohort before anything is counted.",
  ];
  const reach = flow.stages.slice(1).map((s) => `${int(s.reached.count)} reached ${s.id}`).join(", ");
  const aria = closed ? `Opportunity flow of ${counted(flow.created.count, "deal", "deals")} closed ${dates}: ${reach}, ${int(flow.won.count)} closed won; ${int(flow.lost.count)} lost` : `Opportunity flow of ${counted(flow.created.count, "opportunity", "opportunities")} created ${dates}: ${reach}, ${int(flow.won.count)} closed won; ${int(flow.lost.count)} lost, ${int(flow.open.count)} still open${flow.deleted.count ? `, ${int(flow.deleted.count)} deleted` : ""}`;

  return {
    ...flow, measure, basis, key, scale, mql, nodes, ribbons, labels, tiles, takeaway, takeLead: lead, takeRest: rest, takeFigure, takeTail, takeDrill: lead && `stage:${worst.id}:lost`, takeTitle: lead && `Lost in ${worst.id}: ${takeFigure}`, takeCell: lead && worst.lost, winsNote, method, aria,
    title: "Opportunity flow",
    sub: `${closed ? `Deals closed ${dates}, by the stage they left from` : `Opportunities created ${dates}, by where they are today`}${dollars ? " · amounts at creation" : ""}`,
    width: WIDTH, height,
    empty: flow.created.count === 0,
    emptyText: range ? null : `No deals yet in ${chosen.short}.`,
    legend: [
      { label: "Moved to next stage", tone: "peak" }, ...(closed ? [] : [{ label: "Still open", tone: "open" }]), { label: "Lost", tone: "lost" },
      ...(flow.deleted.count ? [{ label: "Deleted", tone: "deleted" }] : []), { label: "Won", tone: "won" },
      ...[["mkt", "Marketing"], ["sales", "Sales"], ["partner", "Partner"], ["none", NO_SOURCE]].filter(([tone]) => nodes.some((n) => n.tone === tone && n.id.startsWith("source:"))).map(([tone, label]) => ({ label, tone })),
    ],
  };
}

// ---- the drawer behind a figure -----------------------------------------------------------------------------------

const last = (d) => Math.min(d.step, STAGES.length - 1);
const TILES = { created: ["Created", () => true], closed: ["Closed", () => true], won: ["Closed won", (d) => d.status === "won"], lost: ["Closed lost", (d) => d.status === "lost"], open: ["Still open", (d) => d.status === "open"], winrate: ["Closed won and lost", (d) => d.status === "won" || d.status === "lost"] };
const STAGE_PARTS = { reached: "Reached", moved: "Moved on from", open: "Open in", lost: "Lost in", deleted: "Deleted in" };

/** The title and the test of a figure's id ("tile:won", "source:Paid", "stage:Proposal:lost", "won"), or null for an id that is none. */
function figureOf(id) {
  const [kind, ...rest] = id.split(":");
  if (id === "won") return { title: "Closed won", has: (d) => d.status === "won" };
  if (kind === "tile" && TILES[rest[0]]) return { title: TILES[rest[0]][0], has: TILES[rest[0]][1] };
  if (kind === "source" && rest.length) return { title: rest.join(":"), has: (d) => sourceOf(d).key === rest.join(":") };
  const at = STAGES.indexOf(rest[0]);
  if (kind === "stage" && at >= 0 && STAGE_PARTS[rest[1]]) {
    const part = rest[1];
    return { title: `${STAGE_PARTS[part]} ${rest[0]}`, has: (d) => (part === "reached" ? last(d) >= at : part === "moved" ? d.status === "won" || at < last(d) : d.status === part && last(d) === at) };
  }
  return null;
}

/** The Pipeline page's own list of the same deals, as an address: only where its table, under the page filter, lists exactly these deals (closed won in the closed basis, an open stage, over the whole year). */
function pipelineRoute(doc, id, basis, narrowed, have, funnel, dealIds) {
  if (narrowed) return null;
  const view = (deals) => encodeRoute({ view: "deals", period: "full", lanes: [], deals, filters: have }, funnel);
  const same = (rows) => rows.length === dealIds.length && rows.every((r) => dealIds.includes(r.id));
  if (id === "won" || id === "tile:won") return basis === "closed" && same(cellDrawer(doc, "Total", "closed", { filters: have }).table.rows) ? view({ ...emptyDeals(), tab: "closed" }) : null;
  const [kind, stage, part] = id.split(":");
  if (kind !== "stage" || part !== "open") return null;
  const open = cellDrawer(doc, "Total", "forecast", { filters: have }).table.rows.filter((r) => r.tags.stage === stage);
  return same(open) ? view({ ...emptyDeals(), tab: "open", filters: { ...emptyFilters(), stage: [slug(stage)] } }) : null;
}

/**
 * The deals behind one figure of the flow, largest first: its title, the population in words, the count and dollars at
 * creation, one row per deal, and the Pipeline address where that page lists the same deals. `id` is the figure's id or
 * its word in the address. Null for an id the flow does not draw, or a period not yet begun.
 */
export function flowDrawer(doc, { id, basis = "created", period = "full", filters = {} } = {}) {
  const { funnel, chosen, range, narrowed, have } = frame(doc, period, filters);
  if (!range) return null;
  const flow = opportunityFlow(doc, { basis, period: chosen, filters });
  const known = [...flow.nodes.filter((n) => n.drill).map((n) => n.id), ...flow.tiles.map((t) => `tile:${t.id}`), ...flow.labels.filter((l) => l.drill).map((l) => l.drill)];
  const key = known.find((k) => k === id || slug(k) === id);
  const figure = key && figureOf(key);
  if (!figure) return null;
  const rows = cohort(doc, basis, range).deals
    .filter((d) => laneKept(d.lane, have) && figure.has(d))
    .sort((a, b) => b.cents - a.cents || (a.id < b.id ? -1 : 1))
    .map((d) => ({ id: d.id, source: sourceOf(d).label, status: d.status[0].toUpperCase() + d.status.slice(1), date: fmtDate(basis === "closed" ? d.closed : d.created, true), cents: d.cents, amount: fmtDollars(d.cents) }));
  const cents = rows.reduce((a, r) => a + r.cents, 0);
  const closed = basis === "closed";
  const when = `${fmtDate(range.start)} to ${fmtDate(range.end, true)}`;
  return {
    id: key,
    title: figure.title,
    sub: [`${closed ? "Deals closed" : "Opportunities created"} ${when}`, subjectOf(have)].filter(Boolean).join(" · "),
    count: rows.length,
    cents,
    countText: int(rows.length),
    centsText: money(cents),
    columns: [{ key: "id", label: "Opportunity" }, { key: "source", label: "Source" }, { key: "status", label: "Status" }, { key: "date", label: closed ? "Closed" : "Created" }, { key: "amount", label: "Amount", align: "r" }],
    rows,
    dealIds: rows.map((r) => r.id),
    href: pipelineRoute(doc, key, basis, narrowed, have, funnel, rows.map((r) => r.id)),
  };
}
