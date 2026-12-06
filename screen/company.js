// Which synthetic company the page shows. The choice lives in the address (`?co=<id>`; the hash stays the route),
// so a reload, a shared link and the back button all agree. The first manifest entry is the default.
import { SCHEMA_VERSION } from "./model.js";

export const MANIFEST = "data/companies.json";
/** What the page loaded before there was a manifest; the manifest's first entry points here too. */
export const FALLBACK_FILE = "demand_limited_1.json";

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

/** The company id in a search string, or null. */
export function parseCompanyId(search) {
  return new URLSearchParams(search).get("co") || null;
}

/** The manifest entry for an id; no id or an unknown one is the default (the first entry). */
export function resolveCompany(manifest, id) {
  return manifest.find((m) => m.id === id) ?? manifest[0];
}

/** The search string that selects a company: empty for the default. */
export function companySearch(manifest, company) {
  return company.id === manifest[0].id ? "" : `?co=${encodeURIComponent(company.id)}`;
}

/** An address on `page` for a company, keeping the hash (a bare "#" counts as none). */
export function companyHref(manifest, company, { page, hash = "" }) {
  return `${page}${companySearch(manifest, company)}${hash === "#" ? "" : hash}`;
}

/** The company chooser: a button saying which company and kind, and under it (when open) a link to each company.
 *  Links, not scripted choices: the address is the whole state, and a click is a plain page load. */
export function pickerHtml(manifest, current, { page, hash = "", open = false, caret = "" }) {
  const items = manifest
    .map((m) => `<a class="pitem" role="menuitemradio" aria-checked="${m.id === current?.id}" href="${esc(companyHref(manifest, m, { page, hash }))}" data-key="coitem:${esc(m.id)}"><b>${esc(m.label)}</b><span>${esc(m.kind)}</span></a>`)
    .join("");
  const menu = open ? `<div class="pmenu addmenu" role="menu" aria-label="Company">${items}</div>` : "";
  return `<div class="fwrap pwrap"><button type="button" class="pbtn" data-action="comenu" data-key="fbtn:company" aria-haspopup="menu" aria-expanded="${open}" aria-label="Company"><b>${esc(current?.label)}</b><span>${esc(current?.kind)}</span>${caret}</button>${menu}</div>`;
}

const validManifest = (m) =>
  Array.isArray(m) && m.length > 0 && m.every((e) => e && ["id", "label", "kind", "file"].every((k) => typeof e[k] === "string" && e[k]));

async function getJson(fetchFn, url) {
  try {
    const res = await fetchFn(url);
    return res.ok ? await res.json() : null;
  } catch {
    return null;
  }
}

/**
 * Fetch the manifest, then the chosen company's document.
 * Without a usable manifest the page behaves as it did before: the default file, no company, no picker.
 * With one, a file that is missing or at another schema version gives `error` (a sentence naming the company) and no doc.
 */
/** The manifest, or null when it is missing, unreadable or not a list of companies. */
export async function loadManifest(fetchFn) {
  const list = await getJson(fetchFn, MANIFEST);
  return validManifest(list) ? list : null;
}

/** The file a company is read from; with no company, the one the page always read. */
export const companyFile = (company) => company?.file ?? FALLBACK_FILE;

export async function loadCompany(fetchFn, search) {
  const manifest = await loadManifest(fetchFn);
  const company = manifest ? resolveCompany(manifest, parseCompanyId(search)) : null;
  const doc = await getJson(fetchFn, `data/${companyFile(company)}`);
  let error = null;
  if (!company && !doc) error = "Data unavailable. Reload to try again.";
  else if (company && !doc) error = `${company.label} could not be loaded.`;
  else if (company && doc.schema_version !== SCHEMA_VERSION) error = `${company.label} has data this page cannot read.`;
  return { manifest, company, doc: error ? null : doc, error };
}
