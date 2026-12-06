// The drawers the quiet-drawer and prose-budget sweeps walk: every Overview, funnel and assumption drawer, rendered to HTML.
import { readFileSync } from "node:fs";
import { overviewHtml, overviewDrawerHtml } from "./overview-view.js";
import { drawerFor } from "./overview-model.js";
import { ui, drawerModel, drawerHtml } from "./drawer.js";
import { drawerFor as funnelDrawerFor } from "./funnel-model.js";
import { resolvePeriod, hierarchyView } from "./period-model.js";

const at = (f) => new URL(`./data/${f}`, import.meta.url);
export const companies = JSON.parse(readFileSync(at("companies.json")));
export const docs = companies.map((c) => ({ label: c.label, doc: JSON.parse(readFileSync(at(c.file))) }));

export const unescape = (s) => s.replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&amp;/g, "&");
/** The text blocks a reader sees without opening anything: tags dropped, closed disclosures removed. */
export const visibleBlocks = (html) =>
  html
    .replace(/<details[\s\S]*?<\/details>/g, "")
    .split(/<[^>]*>/)
    .map((t) => unescape(t).trim())
    .filter(Boolean);

export function* overviewDrawers(doc) {
  const page = overviewHtml(doc);
  for (const m of page.matchAll(/data-ov="([^"]+)"/g)) {
    const model = drawerFor(doc, unescape(m[1]));
    if (model) yield { id: unescape(m[1]), model, html: overviewDrawerHtml(model) };
  }
}

export function* funnelDrawers(doc) {
  const funnel = doc.funnel;
  const known = { evidence: new Set([...Object.keys(doc.evidence_by_item ?? {}), ...Object.keys(doc.scenario_by_item ?? {})]), grid: new Set(Object.keys(doc.grid ?? {})) };
  for (const period of ["full", "todate"].map((p) => resolvePeriod(funnel.window, p))) {
    const grid = hierarchyView(funnel, "segment");
    for (const row of grid.rows) {
      for (const stage of funnel.stages) {
        const drawer = funnelDrawerFor(row, stage.id, known, grid);
        const model = drawerModel(doc, grid, drawer, { row, stage, period, filters: {} });
        if (!model) continue;
        for (const how of [false, true]) {
          ui.how = how;
          yield { id: `${row.id}/${stage.id}/${period.id}/${drawer.kind}/how=${how}`, kind: drawer.kind, model, html: drawerHtml(drawer, model) };
        }
      }
    }
  }
  ui.how = false;
}

/** The drawer behind every assumption the document has evidence or a what-if for, closed and open. */
export function* itemDrawers(doc) {
  for (const id of new Set([...Object.keys(doc.evidence_by_item ?? {}), ...Object.keys(doc.scenario_by_item ?? {})])) {
    const drawer = { kind: "item", id };
    const model = drawerModel(doc, null, drawer, {});
    if (!model) continue;
    for (const how of [false, true]) {
      ui.how = how;
      yield { id: `item ${id} how=${how}`, model, html: drawerHtml(drawer, model) };
    }
  }
  ui.how = false;
}

