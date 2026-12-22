// Which page an address opens. The Overview is the empty address; the Funnel's own word keeps it reachable at rest,
// and every older Funnel link (which had no page word) still opens the Funnel.
import { decodeHash, encodeHash } from "./funnel-model.js";
import { slug } from "./deals-model.js";
import { dimensionValues, filterWords, normalizeFilters } from "./filter-model.js";

// What a page has open comes right after its word: "assumptions-tab-smb-item-winratesegmentsmb", "overview-show-month.2025~08".
const OPEN = /^(overview|funnel|deals|assumptions|checks)(?:-tab-([a-z0-9]+))?(?:-item-([a-z0-9]+))?(?:-show-([\w.~]+))?(?=-|$)/;
const drawerWord = (id) => id.replaceAll("-", "~").replaceAll(":", ".");
const drawerId = (word) => word.replaceAll("~", "-").replaceAll(".", ":");

const tabAtRest = (filters) => (filters?.segment?.length === 1 ? filters.segment[0] : "Total");
/** The tab of Plan assumptions on show: the one chosen, else the one segment the page filter names, else Overall. */
export const tabOf = (state) => state.segment ?? tabAtRest(state.filters);

/** The assumption an address names, or null where this company has none by that word. */
export function itemOf(doc, word) {
  const wanted = slug(word);
  if (!wanted) return null;
  return [...Object.keys(doc.evidence_by_item ?? {}), ...Object.keys(doc.scenario_by_item ?? {})].find((id) => slug(id) === wanted) ?? null;
}

export function decodeRoute(hash, funnel) {
  const text = hash.replace(/^#/, "");
  const [, page, tab, item, show] = text.match(OPEN) ?? [];
  const state = decodeHash(text.replace(OPEN, page ?? ""), funnel);
  const words = text.split("-").filter(Boolean);
  if (!words.length || words.includes("overview")) state.view = "overview";
  if (tab && state.view === "assumptions") {
    const segment = tab === "overall" ? "Total" : dimensionValues(funnel, "segment").find((s) => slug(s) === tab);
    if (segment) state.segment = segment;
  }
  if (item) state.item = item;
  const filtered = Object.values(state.filters ?? {}).some((v) => v.length);
  if (show && state.view === "overview" && !filtered) state.ov = drawerId(show); // the drawers hold company figures
  return state;
}

export function encodeRoute(state, funnel) {
  const { view } = state;
  const tab = view === "assumptions" ? tabOf(state) : null;
  const open = [
    ...(tab && tab !== tabAtRest(state.filters) ? ["tab", tab === "Total" ? "overall" : slug(tab)] : []),
    ...(state.item ? ["item", slug(state.item)] : []),
    ...(state.ov && view === "overview" ? ["show", drawerWord(state.ov)] : []),
  ];
  const rest = view === "overview" ? [...filterWords(normalizeFilters(funnel, state.filters ?? {})), ...(state.deal ? ["deal", state.deal] : [])].join("-") : encodeHash(state, funnel);
  if (view === "funnel") return open.length ? ["funnel", ...open, rest].filter(Boolean).join("-") : rest || "funnel";
  if (view === "overview") return open.length || rest ? ["overview", ...open, rest].filter(Boolean).join("-") : "";
  return [view, ...open].join("-") + rest.slice(view.length);
}

/** Whether going from one state to the next leaves the page the reader is on: only then does the view start at the top. */
export const changesView = (prev, next) => Boolean(prev) && prev.view !== next.view;

// What narrows a table on its page. On the Build tab it is the chart's week or month (the Created deals card);
// on Open and Closed won it is a filter the address already carries, as the Funnel's stage links do.
const picked = (s) => (s.view !== "deals" ? null : s.deals.tab === "build" ? s.deals.week || s.deals.month || null : Object.values(s.deals.filters).some((v) => v.length) ? "filters" : null);
const cardOf = (s) => (s.deals.tab === "build" ? "created-deals" : "deals-table");

/**
 * The card to pull the reader to, or null. A click on a chart element that picks a new week or month narrows its table
 * below, out of sight, so the reader lands on that table. A link or a first draw that already carries a selection lands
 * there too. Clearing it, or the table's own sort, filters and search, stay where they are.
 */
export function pullsTo(prev, next) {
  if (!picked(next)) return null;
  if (!prev || prev.view !== next.view) return cardOf(next);
  return next.deals.tab === "build" && prev.deals.tab === "build" && picked(next) !== picked(prev) ? cardOf(next) : null;
}
