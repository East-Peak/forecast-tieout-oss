// The drawer of one lane (a segment and a source): its raw win rate, how it sits among its parent groups, and its deals. Pure: no DOM, no I/O.
import { rowScope, displayLabel, show } from "./funnel-model.js";
import { fmtMillions, fmtDollars, fmtDate } from "./model.js";
import { segmentTarget, sourceTarget } from "./rate-grid-model.js";

const sum = (list, f) => list.reduce((n, x) => n + f(x), 0);
/** Won over resolved across lanes, on the counts alone (a modeled rate is not a share of anything). */
const rawRate = (lanes) => {
  const won = sum(lanes, (l) => l.won);
  const resolved = won + sum(lanes, (l) => l.lost);
  return resolved > 0 ? won / resolved : null;
};

/** A modeled rate this far from the raw one (in points of a rate) is named beside it. */
const MODELED_APART = 0.005;
const pct = (rate) => show(rate, "ratio");

/**
 * The axis the four rates share: it starts at 0% and ends at the next multiple of ten above the largest rate, with a
 * labeled tick every 10%. `at` is a position in percent of the axis.
 */
export function axisFor(rates) {
  const max = (Math.floor((Math.max(...rates) * 100) / 10) + 1) * 10;
  const ticks = Array.from({ length: max / 10 + 1 }, (_, i) => ({ value: i * 10, text: `${i * 10}%`, at: ((i * 10) / max) * 100 }));
  return { max, ticks };
}

const isLane = (funnel, row) => {
  const scope = rowScope(funnel, row);
  return (row.level === "source" || row.level === "segment") && scope.segment !== "Total" && scope.sources?.length === 1 ? scope : null;
};

function dealsOf(doc, segment, source) {
  const lane = `segment=${segment};source=${source}`;
  const records = doc.funnel.records.opportunities.filter((o) => o.segment === segment && o.source === source);
  const live = new Map(doc.deals.open.map((d) => [d.id, d]));
  const money = (cents) => (typeof cents === "number" ? fmtDollars(cents) : "–");
  const open = records
    .filter((o) => o.status === "open")
    .map((o) => {
      const d = live.get(o.id);
      const p = d ? Math.round(d.win_probability_fiscal_year * 100) : null;
      return {
        id: o.id,
        stage: d?.stage ?? o.stage,
        age: d ? `${d.age_days} d` : "–",
        amount: money(d?.amount_cents ?? o.amount_cents),
        chance: p === null ? "–" : `${p}%`,
        chanceAt: p,
        expected: d ? fmtDollars(d.expected_cents_fiscal_year) : "–",
        sortExpected: d?.expected_cents_fiscal_year ?? -1,
      };
    })
    .sort((a, b) => b.sortExpected - a.sortExpected);
  const closed = (status) =>
    records
      .filter((o) => o.status === status)
      .map((o) => ({ id: o.id, created: fmtDate(o.created, true), closed: o.closed ? fmtDate(o.closed, true) : "–", amount: money(o.amount_cents), sortClosed: o.closed ?? "" }))
      .sort((a, b) => (a.sortClosed < b.sortClosed ? 1 : a.sortClosed > b.sortClosed ? -1 : 0));
  const rows = { open, won: closed("won"), lost: closed("lost") };
  const mine = doc.deals.open.filter((d) => d.source_lane === lane);
  return { rows, counts: { open: open.length, won: rows.won.length, lost: rows.lost.length }, today: mine };
}

/**
 * What the drawer of a lane's win rate shows: three figures on the lane's own counts, the lane against its segment, its
 * source and all deals (all four on won over won plus lost, over every lane), and its deals.
 * Null for any row that is not one segment and one source, and for a lane with no modeled rate or no resolved deal.
 */
export function laneView(doc, grid, row) {
  const funnel = doc.funnel;
  const scope = isLane(grid, row);
  if (!scope) return null;
  const segment = scope.segment;
  const source = scope.sources[0];
  const lane = funnel.lanes.find((l) => l.segment === segment && l.source === source);
  if (!lane || lane.win === null || lane.win === undefined || lane.won + lane.lost === 0) return null;
  const mine = rawRate([lane]);
  const modeled = Math.abs(lane.win - mine) >= MODELED_APART;
  const deals = dealsOf(doc, segment, source);
  const expected = sum(deals.today, (d) => d.expected_cents_fiscal_year);
  const total = funnel.rows.find((r) => r.level === "total" && (r.hierarchy ?? "segment") === "segment");
  const shown = displayLabel({ label: source, level: "source" });
  const groups = [
    { key: "lane", name: `${segment} ${shown}`, rate: mine, target: null },
    { key: "segment", name: `All ${segment}`, rate: rawRate(funnel.lanes.filter((l) => l.segment === segment)), target: segmentTarget(funnel, segment) },
    { key: "source", name: `All ${shown}`, rate: rawRate(funnel.lanes.filter((l) => l.source === source)), target: sourceTarget(funnel, source) },
    { key: "all", name: "All deals", rate: rawRate(funnel.lanes), target: total ? { hierarchy: "segment", row: total.id } : null },
  ];
  const axis = axisFor(groups.map((g) => g.rate));
  const months = grid.rows.find((r) => r.id === row.id)?.cells.win_rate.aggregate?.window?.recency_months;
  return {
    figures: [
      { label: "Win rate", text: pct(mine), subs: [`observed: ${lane.won} of ${lane.won + lane.lost} resolved`, ...(modeled ? [`modeled ${pct(lane.win)}`] : [])] },
      { label: "Modeled cycle", text: lane.cycle === null || lane.cycle === undefined ? "–" : show(lane.cycle, "days"), subs: [] },
      { label: "Open today", text: String(deals.today.length), subs: [`${fmtMillions(expected)} expected this year`] },
    ],
    caption: `${lane.deals} deals${months ? `, ${months} months` : ""}`,
    rates: groups.map((g) => ({ ...g, text: pct(g.rate), at: ((g.rate * 100) / axis.max) * 100 })),
    axis,
    deals: { rows: deals.rows, counts: deals.counts, caption: `created ${fmtDate(funnel.window.fiscal_year_start)} to ${fmtDate(funnel.window.as_of)}` },
  };
}
