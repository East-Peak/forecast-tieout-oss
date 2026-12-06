// Which company the page shows: read from the address, never from stored state.
import { test } from "node:test";
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { parseCompanyId, resolveCompany, companySearch, companyHref, pickerHtml, loadCompany, loadManifest, companyFile, FALLBACK_FILE } from "./company.js";
import { SCHEMA_VERSION, checksView } from "./model.js";

const dir = new URL("./data/", import.meta.url);
const manifest = JSON.parse(readFileSync(new URL("companies.json", dir), "utf8"));
const [a, b, c] = manifest;

test("the id comes from the query string, and is null when there is none", () => {
  assert.equal(parseCompanyId("?co=b"), "b");
  assert.equal(parseCompanyId("?x=1&co=c"), "c");
  assert.equal(parseCompanyId(""), null);
  assert.equal(parseCompanyId("?x=1"), null);
  assert.equal(parseCompanyId("?co="), null);
});

test("an id resolves to its entry; no id or an unknown id is the first entry", () => {
  assert.equal(resolveCompany(manifest, "b"), b);
  assert.equal(resolveCompany(manifest, null), a);
  assert.equal(resolveCompany(manifest, "zzz"), a);
  assert.equal(resolveCompany(manifest, "B"), a);
});

test("the default company is written without the parameter", () => {
  assert.equal(companySearch(manifest, a), "");
  assert.equal(companySearch(manifest, b), "?co=b");
});

test("an href names the page, the company and the hash", () => {
  assert.equal(companyHref(manifest, b, { page: "index.html", hash: "#deals-lanes-enterprise" }), "index.html?co=b#deals-lanes-enterprise");
  assert.equal(companyHref(manifest, a, { page: "index.html", hash: "#funnel" }), "index.html#funnel");
  assert.equal(companyHref(manifest, a, { page: "scorecard.html" }), "scorecard.html");
  assert.equal(companyHref(manifest, c, { page: "scorecard.html", hash: "" }), "scorecard.html?co=c");
  assert.equal(companyHref(manifest, c, { page: "index.html", hash: "#" }), "index.html?co=c");
});

test("the manifest has unique ids, the default first, and plain file names", () => {
  assert.ok(Array.isArray(manifest) && manifest.length >= 1);
  assert.equal(new Set(manifest.map((m) => m.id)).size, manifest.length);
  assert.equal(manifest[0].file, FALLBACK_FILE);
  for (const m of manifest) {
    assert.match(m.file, /^[a-z_]+_\d+\.json$/, m.file);
    for (const key of ["id", "label", "kind"]) assert.ok(m[key] && typeof m[key] === "string", `${m.id} ${key}`);
  }
});

for (const m of manifest) {
  test(`${m.label}: the document reads at this schema version and every check passes`, (t) => {
    if (!existsSync(new URL(m.file, dir))) return t.skip(`${m.file} is not on disk yet`);
    const doc = JSON.parse(readFileSync(new URL(m.file, dir), "utf8"));
    assert.equal(doc.schema_version, SCHEMA_VERSION);
    const checks = checksView(doc);
    assert.equal(checks.passing, checks.total);
  });
}

const picker = pickerHtml(manifest, b, { page: "index.html", hash: "#deals", open: true });
const closed = pickerHtml(manifest, b, { page: "index.html", hash: "#deals" });

test("the button says the current company and its kind, and tells whether the list is open", () => {
  assert.match(closed, /<button type="button" class="pbtn"[^>]*data-action="comenu"[^>]*aria-haspopup="menu" aria-expanded="false" aria-label="Company"[^>]*><b>Six Chairs Inc\.<\/b><span>Capacity-constrained<\/span>/);
  assert.ok(!closed.includes("<a "), "a closed list shows no options");
  assert.match(picker, /aria-expanded="true"/);
});

test("the open list has one link per company, the current one marked", () => {
  assert.equal(picker.match(/<a /g).length, 3);
  assert.equal(picker.match(/aria-checked="true"/g).length, 1);
  assert.match(picker, /<a class="pitem" role="menuitemradio" aria-checked="true" href="index\.html\?co=b#deals"[^>]*><b>Six Chairs Inc\.<\/b><span>Capacity-constrained<\/span><\/a>/);
});

test("each link goes to the same page and hash with its own company", () => {
  assert.match(picker, /href="index\.html#deals"[^>]*><b>Hasty Hare Labs<\/b><span>Demand-limited/);
  assert.match(picker, /href="index\.html\?co=c#deals"[^>]*><b>Tortoise Mutual<\/b><span>Demand-limited/);
});

test("the picker escapes what the manifest says", () => {
  const html = pickerHtml([{ id: "a", label: "A <b>", kind: "K", file: "x_1.json" }], null, { page: "index.html", open: true });
  assert.ok(!html.includes("A <b>") && html.includes("A &lt;b&gt;"));
});

// ---- loading ------------------------------------------------------------------------------------

const reply = (body, ok = true) => ({ ok, status: ok ? 200 : 404, json: async () => body });
const serve = (files) => async (url) => (url in files ? (files[url] instanceof Error ? Promise.reject(files[url]) : reply(files[url])) : reply(null, false));
const good = { schema_version: SCHEMA_VERSION };

test("the chosen company's file loads after the manifest", async () => {
  const r = await loadCompany(serve({ "data/companies.json": manifest, "data/capacity_constrained_9.json": good }), "?co=b");
  assert.equal(r.company, b);
  assert.equal(r.doc, good);
  assert.equal(r.error, null);
  assert.equal(r.manifest, manifest);
});

test("no manifest means today's behavior: the first file, no picker", async () => {
  const r = await loadCompany(serve({ "data/demand_limited_1.json": good }), "?co=b");
  assert.equal(r.manifest, null);
  assert.equal(r.company, null);
  assert.equal(r.doc, good);
});

test("a manifest that is not a list of companies counts as no manifest", async () => {
  const r = await loadCompany(serve({ "data/companies.json": { nope: 1 }, "data/demand_limited_1.json": good }), "");
  assert.equal(r.manifest, null);
  assert.equal(r.doc, good);
});

test("a missing company file names the company and keeps the manifest", async () => {
  const r = await loadCompany(serve({ "data/companies.json": manifest }), "?co=b");
  assert.equal(r.doc, null);
  assert.equal(r.company, b);
  assert.equal(r.manifest, manifest);
  assert.equal(r.error, "Six Chairs Inc. could not be loaded.");
});

test("a network failure is the same as a missing file", async () => {
  const r = await loadCompany(serve({ "data/companies.json": manifest, "data/demand_limited_1.json": new Error("offline") }), "");
  assert.equal(r.error, "Hasty Hare Labs could not be loaded.");
});

test("a file at another schema version is refused, naming the company", async () => {
  const r = await loadCompany(serve({ "data/companies.json": manifest, "data/demand_limited_4.json": { schema_version: SCHEMA_VERSION - 1 } }), "?co=c");
  assert.equal(r.doc, null);
  assert.equal(r.error, "Tortoise Mutual has data this page cannot read.");
});

test("with no manifest and no document the page says so plainly", async () => {
  const r = await loadCompany(serve({}), "");
  assert.equal(r.doc, null);
  assert.equal(r.error, "Data unavailable. Reload to try again.");
});

test("the picker reuses the period button and menu styles, so size, radius and type are the same tokens", () => {
  const css = readFileSync(new URL("./screen.css", import.meta.url), "utf8");
  const rule = (sel) => css.split("\n").find((l) => l.startsWith(`${sel} {`)) ?? "";
  assert.match(rule(".pbtn"), /height: 32px[^}]*border-radius: var\(--radius-control\)/);
  assert.match(rule("a.pitem"), /color: inherit/, "a link item reads as the buttons do");
});

test("loadManifest gives the list, or null when it is missing or not a list", async () => {
  assert.equal(await loadManifest(serve({ "data/companies.json": manifest })), manifest);
  assert.equal(await loadManifest(serve({})), null);
  assert.equal(await loadManifest(serve({ "data/companies.json": [] })), null);
});

test("companyFile is the company's file, or the old default without a company", () => {
  assert.equal(companyFile(b), "capacity_constrained_9.json");
  assert.equal(companyFile(null), FALLBACK_FILE);
});
