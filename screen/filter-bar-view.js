// The filter bar as markup, shared by the Funnel and the Overview: chips, the Add filter menu, and the checklists.
import { esc } from "./drawer.js";
import { FILTER_DIMS, filterChips, dimensionValues, filterDimensionName, valueLabel, isFiltered } from "./filter-model.js";

const SEARCH_ABOVE = 8; // a list of more values than this has a search box

/** The values of one dimension as a checklist: the checked ones are the filter, none checked shows everything. */
function valuesMenu({ funnel, filters, search }, dim) {
  const name = filterDimensionName(dim);
  const values = dimensionValues(funnel, dim);
  const picked = filters[dim] ?? [];
  const query = (search ?? "").trim().toLowerCase();
  const shown = values.filter((v) => valueLabel(dim, v).toLowerCase().includes(query));
  const box = values.length > SEARCH_ABOVE ? `<input type="text" class="fsearch" data-fsearch data-key="fsearch" value="${esc(search ?? "")}" placeholder="Search ${esc(name.toLowerCase())}" aria-label="Search ${esc(name.toLowerCase())} values" autocomplete="off" spellcheck="false">` : "";
  const options = shown.map((v) => `<label class="fopt"><input type="checkbox" data-action="fvtoggle" data-dim="${dim}" data-value="${esc(v)}" data-key="fopt:${dim}:${esc(v)}"${picked.includes(v) ? " checked" : ""}><span>${esc(valueLabel(dim, v))}</span></label>`).join("");
  const none = shown.length ? "" : `<div class="fhint">No ${esc(name.toLowerCase())} matches</div>`;
  const clear = picked.length ? `<button type="button" class="fclear" data-action="fvclear" data-dim="${dim}" data-key="fvclear:${dim}">Clear ${esc(name.toLowerCase())}</button>` : "";
  return `<div class="fmenu fvmenu" role="group" aria-label="${esc(name)} values">${box}<div class="fhint">Checked values only</div>${options}${none}${clear}</div>`;
}

/** The filters: one removable chip for each (its label opens its checklist), the Add filter button that never goes away, and Clear filters. */
export function filterBarHtml(ctx) {
  const { funnel, filters, menu } = ctx;
  const chips = filterChips(filters).map((c) => {
    const open = menu === `fv:${c.dim}`;
    return `<span class="chip has-x fchip"><span class="fwrap"><button type="button" class="flabel" data-action="fvmenu" data-dim="${c.dim}" data-key="fbtn:fv:${c.dim}" aria-haspopup="true" aria-expanded="${open}" aria-label="${esc(c.label)}. Change the values.">${esc(c.label)}</button>${open ? valuesMenu(ctx, c.dim) : ""}</span><button type="button" class="x" data-action="fremove" data-dim="${c.dim}" data-key="fx:${c.dim}" aria-label="Remove the filter ${esc(c.label)}">&times;</button></span>`;
  }).join("");
  const open = menu === "addfilter";
  const adding = menu?.startsWith("fv:") && !filters[menu.slice(3)] ? menu.slice(3) : null;
  const items = FILTER_DIMS.map((d) => `<button type="button" class="pitem" role="menuitem" data-action="pickdim" data-dim="${d}" data-key="pitem:f:${d}"><b>${esc(filterDimensionName(d))}</b><span>${dimensionValues(funnel, d).length} values</span></button>`).join("");
  const add = `<div class="fwrap addwrap"><button type="button" class="addsplit" data-action="addfiltermenu" data-key="fbtn:addfilter" aria-haspopup="menu" aria-expanded="${open || !!adding}"><span aria-hidden="true">+</span> Add filter</button>${open ? `<div class="pmenu addmenu" role="menu" aria-label="Add filter">${items}</div>` : adding ? valuesMenu(ctx, adding) : ""}</div>`;
  return `<div class="pfilter"><span class="label">Filter</span>${chips}${add}${isFiltered(filters) ? `<button type="button" class="textbtn" data-action="clearfilters" data-key="clearfilters">Clear filters</button>` : ""}</div>`;
}
