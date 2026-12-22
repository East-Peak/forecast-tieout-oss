// Rendering for the accuracy page. Every figure comes from the view model; this file only lays it out.
import { installTips } from "./tip.js";
import { sidebarHtml, installSkip } from "./shell.js";
import { buildScorecard } from "./scorecard-model.js";
import { pageHtml, topbar } from "./scorecard-view.js";
import { checksView, SCHEMA_VERSION } from "./model.js";
import { loadManifest, resolveCompany, parseCompanyId, companyHref, companyFile } from "./company.js";

installTips();
installSkip();

const DATA = "data/scorecard.json";

const $app = document.getElementById("app");

// The chosen company only decides the check count in the sidebar; the page itself is about the held-out companies.
const manifest = await loadManifest(fetch);
const company = manifest ? resolveCompany(manifest, parseCompanyId(location.search)) : null;
const toPage = (page, hash = "") => (manifest ? companyHref(manifest, company, { page, hash }) : `${page}${hash}`);

const shell = (inner) => `<div class="shell">${sidebarHtml({
  current: "accuracy",
  href: (view) => toPage("index.html", view === "overview" ? "" : `#${view}`),
  accuracyHref: toPage("scorecard.html"),
  checksPending: true,
  note: "Synthetic companies",
})}<div class="main">${inner}</div></div>`;

/** The check count lives in the main document; fetch it after the page has drawn and fill the reserved place in. */
async function fillChecks() {
  try {
    const res = await fetch(`data/${companyFile(company)}`);
    if (!res.ok) return;
    const data = await res.json();
    if (data.schema_version !== SCHEMA_VERSION) return; // a count from data this page cannot read would mislead
    const c = checksView(data);
    const slot = document.querySelector("[data-checks]");
    if (slot) slot.textContent = `${c.passing} of ${c.total}`;
    if (slot && c.notCompared) {
      slot.insertAdjacentHTML("afterend", `<span class="nc">${c.notCompared} not compared</span>`);
      slot.closest(".nav")?.classList.add("has-nc"); // the same wrapping the funnel page's sidebar gets
    }
  } catch {
    /* the count is a convenience; the link works without it */
  }
}

async function main() {
  let doc = null;
  try {
    const res = await fetch(DATA);
    if (res.ok) doc = await res.json();
  } catch {
    doc = null;
  }
  $app.innerHTML = shell(doc ? pageHtml(buildScorecard(doc)) : `${topbar()}<p class="failure">Forecast accuracy unavailable</p>`);
  fillChecks();
}

main();
