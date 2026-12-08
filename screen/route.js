// Which page an address opens. The Overview is the empty address; the Funnel's own word keeps it reachable at rest,
// and every older Funnel link (which had no page word) still opens the Funnel.
import { decodeHash, encodeHash } from "./funnel-model.js";
import { filterWords, normalizeFilters } from "./filter-model.js";

export function decodeRoute(hash, funnel) {
  const state = decodeHash(hash, funnel);
  const words = hash.replace(/^#/, "").split("-").filter(Boolean);
  if (!words.length || words.includes("overview")) return { ...state, view: "overview" };
  return state;
}

export function encodeRoute(state, funnel) {
  if (state.view === "overview") {
    const parts = [...filterWords(normalizeFilters(funnel, state.filters ?? {})), ...(state.deal ? ["deal", state.deal] : [])];
    return parts.length ? ["overview", ...parts].join("-") : "";
  }
  const hash = encodeHash(state, funnel);
  return state.view === "funnel" && !hash ? "funnel" : hash;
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
