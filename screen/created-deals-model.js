// The Created deals card: every deal created in the selected week, or in the whole shown range, whatever became of it,
// as a deals table (the Pipeline tables' machinery) with the figures of the rows the filters leave. Pure: no DOM, no I/O.
import { makeTable, amountCell, fmtDate, BAND_FIELD } from "./model.js";
import { bandOf, filterRows, normalizeFilters, emptyFilters, slug } from "./deals-model.js";
import { registryIndex } from "./registry-model.js";
import { createdWeeks, money, shownWeeks } from "./pipeline-build-model.js";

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
  { key: "amount", label: "Amount at creation", align: "r" },
  { key: "today", label: "Amount today", align: "r" },
  { key: "status", label: "Status today" },
];

/** The deals created in the selected week (its compact start date), else in the weeks the chart shows; the filters only shape the figures. */
export function createdDeals(doc, { week = null, filters = emptyFilters() } = {}) {
  const { byId, deal } = registryIndex(doc);
  const all = createdWeeks(doc);
  const range = shownWeeks(all);
  const picked = range.find((w) => w.start.replaceAll("-", "") === week) ?? null;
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
    columns: COLUMNS,
    rows,
    defaultSort: { key: "amount", dir: "desc" },
    filterField: "status",
    noun: ["deal", "deals"],
    fields: [{ id: "segment", label: "Segment" }, { id: "source", label: "Source" }, { id: "status", label: "Status", order: STATUS_ORDER }, BAND_FIELD],
  });
  const partial = range.filter((w) => !w.complete).length;
  const plural = (n) => (n === 1 ? "week" : `${n} weeks`);
  const heading = picked
    ? `Week of ${fmtDate(picked.start)}${picked.complete ? "" : ` (${picked.days} days)`} · every outcome`
    : `Last ${plural(range.filter((w) => w.complete).length)}${partial ? ` and ${partial === 1 ? "a partial week" : "two partial weeks"}` : ""} · every outcome`;
  return { heading, table, figures: figuresOf(filterRows(rows, normalizeFilters(table, filters))), week: picked ? picked.start.replaceAll("-", "") : null };
}

/** Created, Largest deal, Top three and Status today, over the rows the filters leave. */
function figuresOf(rows) {
  const cents = rows.map((r) => r.cents ?? 0).sort((a, b) => b - a);
  const total = sum(cents);
  const [largest, top3] = [cents[0] ?? 0, sum(cents.slice(0, 3))];
  const share = (c) => `${total ? Math.round((c / total) * 100) : 0}% of dollars created`;
  const count = (s) => rows.filter((r) => r.tags.status === s).length;
  const deleted = count("Deleted");
  return [
    { label: "Created", value: plural(rows.length, "deal", "deals"), note: `${money(total)} at creation`, cents: total },
    { label: "Largest deal", value: money(largest), note: share(largest), cents: largest },
    { label: "Top three", value: money(top3), note: share(top3), cents: top3 },
    { label: "Status today", value: `${count("Open")} open`, note: [`${count("Closed won")} won`, `${count("Closed lost")} lost`, ...(deleted ? [`${deleted} deleted`] : [])].join(" · ") },
  ];
}
