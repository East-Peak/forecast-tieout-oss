// The deals behind a lane's outcome counts: the registry's cohort deals of the lanes, one outcome at a time. Pure: no DOM, no I/O.
import { fmtDate, fmtDollars } from "./model.js";
import { cohortIndex } from "./registry-model.js";

/** Rows painted before "Show all". */
export const OUTCOME_CAP = 10;
const PARTS = [["won", "won"], ["lost", "lost"], ["unresolved", "unresolved"]];
// the date and the duration of a deal's row: a won or lost deal ends on its day, an unresolved one is counted to the censor date
const ENDS = {
  won: { title: "Won", end: "Won", span: "Cycle" },
  lost: { title: "Lost", end: "Lost", span: "Cycle" },
  unresolved: { title: "Unresolved", end: "Open at", span: "Age" },
};
const MS_PER_DAY = 864e5;

/** The model lanes a win-rate evidence view adds up (the lanes the estimator names, and those its counts are listed by). */
export function evidenceLanes(ev) {
  const named = (ev.estimator?.by_model_lane ?? []).map((l) => l.lane);
  const listed = (ev.by_source_lane ?? []).map((l) => l.source_lane);
  return [...new Set([...named, ...listed])];
}

const dayAfter = (iso) => new Date(Date.parse(iso) + MS_PER_DAY).toISOString().slice(0, 10);

/** The estimation window in label form: the cohort is created after one day and through another. Null where the document has no cohort. */
export function cohortLabel(doc) {
  const c = doc.deal_registry?.cohort;
  return c ? `Created ${fmtDate(dayAfter(c.created_after), true)} to ${fmtDate(c.created_through, true)}` : null;
}

/**
 * The outcome controls and, for the selected outcome, its table. `lanes` are the model lanes the figure adds up. `counts`
 * are the figure's own counts, which label the controls; the table holds the registry's deals, so its length is the
 * registry's count (the two agree on every lane of every company). `all` lifts the cap. Null with no lanes or no registry.
 */
export function outcomeDeals(doc, lanes, { selected = null, all = false, counts = null, scope = null } = {}) {
  if (!doc.deal_registry || !lanes?.length) return null;
  const { by, at } = cohortIndex(doc);
  const lists = Object.fromEntries(PARTS.map(([key]) => [key, lanes.flatMap((l) => by.get(l)?.[key] ?? [])]));
  const total = (key) => counts?.[key] ?? lists[key].length;
  const parts = PARTS.map(([key, word]) => ({ key, count: total(key), label: ENDS[key].title, text: `${total(key)} ${word}`, selected: key === selected })).filter((p) => p.count > 0);
  const chosen = parts.some((p) => p.key === selected) ? selected : null;
  let table = null;
  if (chosen) {
    const rows = lists[chosen].sort((a, b) => (b[at.amount] ?? -1) - (a[at.amount] ?? -1) || (a[0] < b[0] ? -1 : 1));
    const shown = all ? rows : rows.slice(0, OUTCOME_CAP);
    const labels = ENDS[chosen];
    table = {
      title: `${labels.title} deals`,
      columns: [{ label: "Opportunity" }, { label: "Created" }, { label: labels.end }, { label: labels.span, align: "r" }, { label: "Amount", align: "r" }],
      caption: `${shown.length} of ${rows.length}, largest first`,
      hidden: rows.length - shown.length,
      rows: shown.map((r) => ({
        id: r[0],
        created: fmtDate(r[at.created], true),
        end: fmtDate(r[at.end], true),
        cycle: `${Math.round((Date.parse(r[at.end]) - Date.parse(r[at.created])) / MS_PER_DAY)} d`,
        amount: typeof r[at.amount] === "number" ? fmtDollars(r[at.amount]) : "–",
      })),
    };
  }
  return { window: cohortLabel(doc), scope, parts, selected: chosen, table };
}
