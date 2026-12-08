// The Opportunity flow card: every opportunity created in the history window, entering by source and leaving each stage as
// moved on, still open, lost or deleted. Pure: no DOM, no I/O. Money is integer cents; a deal's amount is the one on its first image.
import { registryIndex } from "./registry-model.js";
import { valueLabel, laneKept, dimensionValues, normalizeFilters, selectionCells } from "./filter-model.js";
import { money } from "./pipeline-build-model.js";
import { fmtDate } from "./model.js";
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

/** The window's deals, each with its lane, the stage it left from (step), its status and its amount at creation; and the open deals created before the window, which the flow leaves out. */
function cohort(doc, basis = "created") {
  const { columns, byId, lanes } = registryIndex(doc);
  const at = Object.fromEntries(columns.map((c, i) => [c, i]));
  const { start, as_of: end } = doc.history.window;
  const deals = [];
  const earlier = [];
  for (const row of byId.values()) {
    const created = row[at.created];
    if (created > end) continue;
    const images = row[at.images] ?? [];
    const lane = row[at.lane_at_creation] === null || row[at.lane_at_creation] === undefined ? null : lanes[row[at.lane_at_creation]];
    if (basis === "closed") {
      // the deals whose close fell in the window (a deleted or open deal has no close date), whatever their creation date
      const on = row[at.closed_on];
      if ((row[at.status] === "won" || row[at.status] === "lost") && on >= start && on <= end) deals.push({ id: row[0], lane, step: leftFrom(row[at.status], row[at.stage], images), status: row[at.status], cents: images[0]?.[3] ?? 0 });
      continue;
    }
    if (created < start) {
      if (row[at.status] === "open") earlier.push({ lane, step: leftFrom("open", row[at.stage], images) });
      continue;
    }
    deals.push({ id: row[0], lane, step: leftFrom(row[at.status], row[at.stage], images), status: row[at.status], cents: images[0]?.[3] ?? 0 });
  }
  return { deals, earlier };
}


/** The window's counts: the sources in, each stage's split, and the outcomes, narrowed by the page's filters. */
function tally(doc, filters, basis) {
  const { deals: all, earlier } = cohort(doc, basis);
  const deals = all.filter((d) => laneKept(d.lane, filters));
  const stages = STAGES.map((id) => ({ id, reached: zero(), moved: zero(), open: zero(), lost: zero(), deleted: zero(), earlier: 0 }));
  for (const d of earlier) if (laneKept(d.lane, filters)) stages[d.step].earlier += 1;
  const out = { created: zero(), won: zero(), lost: zero(), open: zero(), deleted: zero() };
  const bySource = new Map();
  for (const d of deals) {
    add(out.created, d);
    const label = d.lane ? valueLabel("source", d.lane.source) : NO_SOURCE;
    const group = d.lane && label !== NO_SOURCE ? d.lane.source_group : null;
    const key = group === "Marketing" ? "Marketing" : label;
    if (!bySource.has(key)) bySource.set(key, { label: key, group: key === "Marketing" ? "Marketing" : group, mql: key === "Marketing", ...zero() });
    add(bySource.get(key), d);
    const last = Math.min(d.step, STAGES.length - 1);
    for (let i = 0; i <= last; i++) add(stages[i].reached, d);
    const stage = stages[last];
    if (d.status === "won") {
      for (const s of stages) add(s.moved, d);
      add(out.won, d);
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
function ribbon(id, from, to, tone, tip) {
  const mid = (from.x + to.x) / 2;
  const d = `M${from.x},${r2(from.y0)} C${mid},${r2(from.y0)} ${mid},${r2(to.y0)} ${to.x},${r2(to.y0)} L${to.x},${r2(to.y1)} C${mid},${r2(to.y1)} ${mid},${r2(from.y1)} ${from.x},${r2(from.y1)} Z`;
  return { id, from, to, d, tone, tip };
}

/** Labels in one column, each a block of lines, never nearer than MIN_APART: a block that would crowd the one above moves down. */
function place(blocks) {
  const out = [];
  let last = -Infinity;
  for (const block of blocks.sort((a, b) => a.y - b.y)) {
    const first = Math.max(block.y, last + MIN_APART);
    block.lines.forEach((line, i) => out.push({ ...line, column: block.column, x: block.x, y: r2(first + i * PITCH) }));
    last = first + (block.lines.length - 1) * PITCH;
  }
  return out;
}

/** The flow of the opportunities created in the history window, narrowed by the page's filters, laid out for one measure. */
export function opportunityFlow(doc, { measure = "count", basis = "created", filters = {} } = {}) {
  const funnel = doc.funnel;
  const have = funnel ? normalizeFilters(funnel, filters) : filters;
  const flow = tally(doc, have, basis);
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
  const mqls = marketing && funnel && dimensionValues(funnel, "source_group").includes("Marketing")
    ? selectionCells(funnel, normalizeFilters(funnel, { ...have, source_group: ["Marketing"] })).mqls?.actual
    : null;
  const mql = !closed && marketing && typeof mqls === "number" && mqls > 0
    ? { total: mqls, opportunities: marketing.count, percent: pct(marketing.count, mqls) }
    : null;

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
    nodes.push({ id, kind: s.mql ? "mql" : "source", x: 0, y: r2(y), w: NODE, h: r2(h), tone, tip, href: null });
    ribbons.push(ribbon(`ribbon:${id}`, { x: NODE, y0: y, y1: y + h }, { x: COLUMNS[0], y0: into, y1: into + h }, tone, tip));
    const lines = s.mql
      ? mql
        ? [line("MQLs", "name"), line(`${int(mql.opportunities)} opportunities`), line(`${mql.percent}% of ${int(mql.total)} in period`)]
        : closed ? [line("Marketing", "name"), line(`${int(s.count)} closed deals`)]
        : [line(`MQLs · ${show(s)} ${dollars ? "" : "opportunities"}`.trim(), "name")]
      : [line(`${name} · ${show(s)}`)];
    const centre = y + h / 2;
    blocks.push({ column: 0, x: 20, y: centre + 4 - ((lines.length - 1) * PITCH) / 2, lines });
    if (s.mql && mql && mql.total > mql.opportunities) {
      nodes.push({ id: "stub:mqls", kind: "stub", x: 0, y: STUB.y, w: NODE, h: STUB.h, tone: "mkt", tip: "", href: null });
      blocks.push({ column: 0, x: 20, y: 42, lines: [line(`${int(mql.total)} MQLs in period`, "muted"), line("not drawn to scale", "muted")] });
    }
    y += h + SOURCE_GAP;
    into += h;
  }
  const sourceBottom = y - SOURCE_GAP;

  // stages, left to right: each node splits into moved on, open, lost and deleted
  const heads = [];
  const stack = (stage, x, column, heading) => {
    const at = stage.reached;
    let top = TOP;
    const parts = [
      ["moved", stage.moved, "peak", null, null],
      ...(closed ? [] : [["open", stage.open, "open", `Open in ${stage.id}`, `deals-stage-${slug(stage.id)}`]]),
      ["lost", stage.lost, "lost", `Lost in ${stage.id}`, null],
      ["deleted", stage.deleted, "deleted", `Deleted in ${stage.id}`, null],
    ];
    for (const [part, cell, tone, text, route] of parts) {
      if (!value(cell)) continue;
      const h = value(cell) * scale;
      const inset = h > 2 && top > TOP ? SEGMENT_GAP : 0;
      const title = part === "moved" ? `Moved on from ${stage.id}` : text;
      const pipeline = part === "open" && stage.earlier ? `\nPipeline also lists ${int(stage.earlier)} created earlier` : "";
      nodes.push({ id: `stage:${stage.id}:${part}`, kind: "segment", part, x, y: r2(top + inset), w: NODE, h: r2(h - inset), tone, tip: tipOf(title, cell, { ...at, name: `${int(at.count)} reached ${stage.id}` }) + pipeline, href: route ? encodeRoute({ view: "deals", period: "full", lanes: [], deals: { ...emptyDeals(), tab: "open", filters: { ...emptyFilters(), stage: [slug(stage.id)] } }, filters: have }, funnel) : null });
      if (text) blocks.push({ column, x: x + 20, y: top + h / 2 + 4, lines: [line(`${text} · ${show(cell)}`, part === "open" ? "detail" : "muted")] });
      top += h;
    }
    heads.push({ column, x, y: 38, text: heading, tone: "name" }, { column, x, y: 54, text: tally1(at), tone: "detail" });
  };
  const names = [closed ? "Closed deals" : "Opportunities created", ...flow.stages.slice(1).map((s) => s.id)];
  flow.stages.forEach((stage, i) => {
    stack(stage, COLUMNS[i], i + 1, names[i]);
    const next = COLUMNS[i + 1];
    const last = i === flow.stages.length - 1;
    const from = { x: COLUMNS[i] + NODE, y0: TOP, y1: TOP + value(stage.moved) * scale };
    const nextName = last ? "Closed won" : flow.stages[i + 1].id;
    ribbons.push(ribbon(`ribbon:${stage.id}`, from, { x: next, y0: TOP, y1: from.y1 }, last ? "won" : "peak", tipOf(`${stage.id} to ${nextName}`, stage.moved, { ...stage.reached, name: `${int(stage.reached.count)} reached ${stage.id}` })));
  });

  // closed won
  const wonShare = `${pct(value(flow.won), total)}%`;
  nodes.push({ id: "won", kind: "won", x: COLUMNS[4], y: TOP, w: NODE, h: r2(value(flow.won) * scale), tone: "won", tip: tipOf("Closed won", flow.won, created), href: encodeRoute({ view: "deals", period: "full", lanes: [], deals: { ...emptyDeals(), tab: "closed" }, filters: have }, funnel) });
  heads.push({ column: 5, x: COLUMNS[4], y: 38, text: "Closed won", tone: "name" }, { column: 5, x: COLUMNS[4], y: 54, text: `${tally1(flow.won)} · ${wonShare}`, tone: "won" });

  const labels = [...heads, ...place(blocks)];
  const height = Math.ceil(Math.max(TOP + FULL, sourceBottom, ...labels.map((l) => l.y)) + 26);

  // the words and figures
  const tile = (id, label, cell, delta, tone) => ({ id, label, value: show(cell), delta, tone, note: dollars ? `${int(cell.count)} ${cell.count === 1 ? "deal" : "deals"}` : `${money(cell.cents)} at creation` });
  const rate = flow.created.count ? `${((flow.won.count / flow.created.count) * 100).toFixed(1)}%` : "";
  const tiles = [
    tile(closed ? "closed" : "created", closed ? "Closed" : "Created", flow.created, "", "neutral"),
    tile("won", "Closed won", flow.won, `${pct(value(flow.won), total)}%`, "ahead"),
    tile("lost", "Closed lost", flow.lost, `${pct(value(flow.lost), total)}%`, "neutral"),
    closed ? { id: "winrate", label: "Closed-deal win rate", value: rate, delta: "", tone: "neutral", note: `${dollars ? "by deal count" : "won over closed"} · grid rate is modeled` } : tile("open", "Still open", flow.open, `${pct(value(flow.open), total)}%`, "neutral"),
  ];

  const worst = flow.stages.reduce((a, s) => (value(s.lost) > value(a.lost) ? s : a), flow.stages[0]);
  const i = flow.stages.indexOf(worst);
  const lead = value(worst.lost) ? `Largest loss: ${worst.id}.` : null;
  const rest = lead && closed ? `${show(worst.lost)} of ${show(flow.created)} closed deals lost there (${pct(value(worst.lost), total)}%).` : lead && `${show(worst.lost)} of ${show(worst.reached)} lost before ${i === flow.stages.length - 1 ? "Closed won" : flow.stages[i + 1].id} (${pct(value(worst.lost), value(worst.reached))}%).`;
  const takeaway = lead && `${lead} ${rest}`;
  const wins = funnel ? selectionCells(funnel, have).won_deals?.actual : null;
  const winsNote = closed ? (wins === flow.won.count ? `Wins tie to Won deals in the grid (${int(wins)}).` : null) : typeof wins === "number" ? `The ${int(flow.won.count)} wins are this cohort only. Won deals this year (${int(wins)}) also count deals created earlier.` : null;
  const { start, as_of: end } = doc.history.window;
  const range = `${fmtDate(start)} to ${fmtDate(end, true)}`;
  const method = [
    closed ? `Deals closed in the window, whatever their creation date. A deal sits at the stage it left from: its last stage before closing if lost. It counts as having moved on from every stage before that. Amounts are those on each deal's first record.` : `Every opportunity created ${range}, from the deal registry. A deal sits at the stage it left from: its stage today if open, its last stage before closing if lost. It counts as having moved on from every stage before that. Amounts are those on each deal's first record.`,
    ...(closed ? [] : [`The MQL figure is the period's count and is not linked to opportunities lead by lead. The percent is a period ratio: marketing-sourced opportunities created over MQLs in the same window.`]),
    ...(flow.deleted.count ? [`${int(flow.deleted.count)} deleted ${flow.deleted.count === 1 ? "deal is" : "deals are"} shown as their own exit at the stage reached.`] : []),
    "The page filters narrow the cohort before anything is counted.",
  ];
  const reach = flow.stages.slice(1).map((s) => `${int(s.reached.count)} reached ${s.id}`).join(", ");
  const aria = closed ? `Opportunity flow of ${int(flow.created.count)} deals closed ${range}: ${reach}, ${int(flow.won.count)} closed won; ${int(flow.lost.count)} lost` : `Opportunity flow of ${int(flow.created.count)} opportunities created ${range}: ${reach}, ${int(flow.won.count)} closed won; ${int(flow.lost.count)} lost, ${int(flow.open.count)} still open${flow.deleted.count ? `, ${int(flow.deleted.count)} deleted` : ""}`;

  return {
    ...flow, measure, basis, key, scale, mql, nodes, ribbons, labels, tiles, takeaway, takeLead: lead, takeRest: rest, winsNote, method, aria,
    title: "Opportunity flow",
    sub: `${closed ? `Deals closed ${range}, by the stage they left from` : `Opportunities created ${range}, by where they are today`}${dollars ? " · amounts at creation" : ""}`,
    width: WIDTH, height,
    empty: flow.created.count === 0,
    legend: [
      { label: "Moved to next stage", tone: "peak" }, ...(closed ? [] : [{ label: "Still open", tone: "open" }]), { label: "Lost", tone: "lost" },
      ...(flow.deleted.count ? [{ label: "Deleted", tone: "deleted" }] : []), { label: "Won", tone: "won" },
      ...[["mkt", "Marketing"], ["sales", "Sales"], ["partner", "Partner"], ["none", NO_SOURCE]].filter(([tone]) => nodes.some((n) => n.tone === tone && n.id.startsWith("source:"))).map(([tone, label]) => ({ label, tone })),
    ],
  };
}
