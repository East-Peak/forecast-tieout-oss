// The Overview's Pipeline created card: the Build tab's first two figures and a plain sparkline of the weeks it shows. Pure: no DOM, no I/O.
import { pipelineBuild, SHOWN_WEEKS } from "./pipeline-build-model.js";
import { registryIndex } from "./registry-model.js";
import { subjectOf } from "./overview-filter-model.js";
import { emptyDeals } from "./deals-model.js";
import { encodeRoute } from "./route.js";

/** The card for a selection, read from the Build tab's own model so the two cannot differ; null with no deal registry or no weeks. */
export function createdSummary(doc, filters = {}) {
  if (!registryIndex(doc).byId.size || !doc.history?.weeks?.length) return null;
  const b = pipelineBuild(doc, { filters });
  const to = (deals) => encodeRoute({ view: "deals", period: "full", lanes: [], deals, filters }, doc.funnel);
  const top = Math.max(1, ...b.columns.map((c) => c.cents));
  return {
    title: b.title,
    sub: [`Amount at creation, last ${SHOWN_WEEKS} weeks`, subjectOf(filters)].filter(Boolean).join(" · "),
    tiles: b.tiles.slice(0, 2),
    bars: b.columns.map((c) => ({ cents: c.cents, height: Number(((c.cents / top) * 100).toFixed(2)), partial: c.partial, tip: c.aria, week: c.week, href: to({ ...emptyDeals(), week: c.week }) })),
    first: b.columns[0].label,
    last: b.columns.at(-1).label,
    href: to(emptyDeals()),
    aria: `${b.title}, ${b.columns.length} weeks, ${b.columns[0].label} to ${b.columns.at(-1).label}`,
  };
}
