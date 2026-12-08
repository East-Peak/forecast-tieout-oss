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
