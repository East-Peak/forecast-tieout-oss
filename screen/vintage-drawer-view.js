// The Forecast by vintage drawer, laid out. Every figure, label and tone comes from vintage-drawer-model.js.
import { esc, head, methodBlock } from "./drawer.js";
import { figuresHtml, sectionHtml } from "./overview-drawers-view.js";

/** A table of parts by segment: the header, a row per part, a bold Total row. A toned cell takes the tone's color. */
function tableHtml(t) {
  const tpl = `style="grid-template-columns:minmax(0,1.6fr) repeat(${t.columns.length}, minmax(0,1fr))"`;
  const th = `<div>Part</div>${t.columns.map((c) => `<div class="r">${esc(c.label)}</div>`).join("")}`;
  const cell = (c, bold) => `<div class="r${bold ? " amt" : ""}${c.tone && c.tone !== "neutral" ? ` ${c.tone}` : ""}">${esc(c.text)}</div>`;
  const row = (r, bold) => `<div class="deal" ${tpl}><div${bold ? ' class="amt"' : ""}>${r.color ? `<i class="od-sw" style="--c:${r.color}"></i>` : ""}${esc(r.label)}</div>${r.cells.map((c) => cell(c, bold)).join("")}</div>`;
  return `<div class="dtable fit od-table"><div class="deal h" ${tpl}>${th}</div>${t.rows.map((r) => row(r, false)).join("")}${row(t.total, true)}</div>`;
}

/** The drawer behind a vintage column: its forecast against plan, its composition by segment, its revision from the vintage before, its neighbors. */
export function vintageDrawerHtml(model) {
  const v = model.vintage;
  const chips = v.neighbors.map((n) => `<button type="button" class="chip link${n.earlier ? " prev" : ""}" data-action="ov" data-ov="${esc(n.id)}" data-key="odv:${esc(n.id)}">${esc(n.label)}</button>`).join("");
  return `<aside class="drawer od" role="dialog" aria-modal="false" aria-labelledby="dtitle">${head(model.title, model.subtitle)}
    ${figuresHtml(model.boxes)}${model.notes.map((n) => `<p class="ov-note">${esc(n)}</p>`).join("")}
    ${sectionHtml(v.composition.title, "", tableHtml(v.composition))}
    ${v.revision ? sectionHtml(v.revision.title, "", tableHtml(v.revision)) : ""}
    ${sectionHtml("Adjacent vintages", "", `<div class="dchips">${chips}</div>`)}
    ${methodBlock(model.method.map((n) => `<p class="ov-note">${esc(n)}</p>`).join(""))}</aside>`;
}
