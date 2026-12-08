// The Created deals card: every deal created in the selected week, or in the whole shown range, whatever became of it,
// as a deals table (the Pipeline tables' machinery) with the figures of the rows the filters leave. Pure: no DOM, no I/O.
import { makeTable, amountCell, fmtDate, BAND_FIELD } from "./model.js";
import { bandOf, filterRows, normalizeFilters, emptyFilters, slug } from "./deals-model.js";
import { registryIndex } from "./registry-model.js";
import { createdPeriods, filterPeriods, shownPeriods, GRAINS, money } from "./pipeline-build-model.js";

const STATUS = { open: "Open", won: "Closed won", lost: "Closed lost", deleted: "Deleted" };
const STATUS_ORDER = Object.values(STATUS);
const TONE = { "Closed won": "ahead", "Closed lost": "behind" };
const sum = (xs) => xs.reduce((a, b) => a + b, 0);
const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;
const titled = (s) => `${String(s).charAt(0).toUpperCase()}${String(s).slice(1)}`;

const COLUMNS = [
  { key: "id", label: "Opportunity", deal: true },
  { key: "created", label: "Created" },
  { key: "segment", label: "Segment" },
  { key: "source", label: "Source" },
  { key: "amount", label: "Amount at creation", align: "r", sum: true },
  { key: "today", label: "Amount today", align: "r", sum: true },
  { key: "status", label: "Status today" },
];

/** The deals created in the selected week (its compact start date) or month (YYYYMM), else in the periods the chart shows; the filters only shape the figures. */
export function createdDeals(doc, { basis = "created", grain = "week", week = null, month = null, filters = emptyFilters(), selection = {} } = {}) {
  const reached = basis === "evaluation";
  const { byId, deal } = registryIndex(doc);
  const g = GRAINS[grain];
  const { done: complete, trailing, shown: range } = shownPeriods(filterPeriods(createdPeriods(doc, grain, basis), selection), grain);
  const done = complete.slice(-g.shown);
  const key = grain === "month" ? month : week;
  const picked = range.find((w) => g.key(w) === key) ?? null;
  const weeks = picked ? [picked] : range;

  const rows = weeks.flatMap((w) =>
    w.items.map((item) => {
      const reg = byId.get(slug(item.id));
      const d = reg ? deal(reg) : null;
      const created = amountCell(item.cents);
      const today = amountCell(d?.amount_cents ?? null);
      const status = d ? (STATUS[d.status] ?? titled(d.status)) : "Unknown";
      const stage = d?.status === "open" ? `${status} · ${d.stage}` : status;
      return {
        id: item.id,
        cents: created.cents,
        cells: {
          id: { kind: "value", text: item.id },
          created: { kind: "value", text: fmtDate(d?.created ?? w.start, true) },
          segment: { kind: "value", text: item.segment },
          source: { kind: "value", text: item.source },
          amount: created.cell,
          today: today.cell,
          status: { kind: "value", text: stage, tone: TONE[status] ?? "" },
        },
        sort: { id: item.id, created: d?.created ?? w.start, segment: item.segment, source: item.source, amount: created.cents, today: today.cents, status },
        tags: { segment: item.segment, source: item.source, status, band: bandOf(created.cents) },
      };
    }),
  );

  const table = makeTable({
    columns: COLUMNS.map((c) => (reached && c.key === "amount" ? { ...c, label: "Amount at Evaluation" } : c)),
    rows,
    defaultSort: { key: "amount", dir: "desc" },
    filterField: "status",
    noun: ["deal", "deals"],
    breakdown: (rows) => statusParts(rows).join(" · "),
    fields: [{ id: "status", label: "Status", order: STATUS_ORDER }, BAND_FIELD], // segment and source are the page filter's
  });
  const partial = range.filter((w) => !w.complete).length;
  const plural = (n) => (n === 1 ? "week" : `${n} weeks`);
  const heading = picked
    ? `${g.head(picked)}${picked.complete ? "" : ` (${picked.days} days)`} · every outcome`
    : `Last ${done.length} ${g.noun}s${trailing.length ? ` and ${trailing.length === 1 ? `a partial ${g.noun}` : `two partial ${g.noun}s`}` : ""} · every outcome`;
  const figures = figuresOf(filterRows(rows, normalizeFilters(table, filters)), reached);
  return { title: reached ? "Deals reaching Evaluation" : "Created deals", heading, table, figures, grain, noun: g.noun, week: picked && grain === "week" ? g.key(picked) : null, month: picked && grain === "month" ? g.key(picked) : null };
}

/** How the rows stand today, in the tile's words: open, won, lost, and deleted only when there are some. */
function statusParts(rows) {
  const count = (s) => rows.filter((r) => r.tags.status === s).length;
  const deleted = count("Deleted");
  return [`${count("Open")} open`, `${count("Closed won")} won`, `${count("Closed lost")} lost`, ...(deleted ? [`${deleted} deleted`] : [])];
}

/**
 * Created, Largest deal, Top three and Status today, over the rows the filters leave. Each figure that has an exact destination in
 * the table carries `act`: the largest deal's drawer, the amount sort that puts the top three first, the Status filter on Open.
 */
function figuresOf(rows, reached) {
  const priced = rows.map((r) => ({ id: r.id, cents: r.cents ?? 0 })).sort((a, b) => b.cents - a.cents); // a stable sort: of equals, the table's own order
  const cents = priced.map((r) => r.cents);
  const total = sum(cents);
  const [largest, top3] = [cents[0] ?? 0, sum(cents.slice(0, 3))];
  const share = (c) => `${total ? Math.round((c / total) * 100) : 0}% of dollars ${reached ? "at Evaluation" : "created"}`;
  const [open, ...rest] = statusParts(rows);
  const opens = rows.filter((r) => r.tags.status === "Open").length;
  return [
    { label: reached ? "Reached Evaluation" : "Created", value: plural(rows.length, "deal", "deals"), note: `${money(total)} at ${reached ? "Evaluation" : "creation"}`, cents: total },
    { label: "Largest deal", value: money(largest), note: share(largest), cents: largest, ...(largest > 0 ? { act: { action: "deal", id: priced[0].id } } : {}) },
    { label: "Top three", value: money(top3), note: share(top3), cents: top3, ...(top3 > 0 ? { act: { action: "topdeals" } } : {}) },
    { label: "Status today", value: open, note: rest.join(" · "), opens, ...(opens > 0 ? { act: { action: "opendeals" } } : {}) },
  ];
}
