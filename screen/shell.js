// The sidebar shared by the funnel screen and the accuracy page.
import { CTA } from "./cta.js";

const ICONS = {
  overview: `<rect x="2.5" y="2.5" width="4.5" height="4.5" rx="1"></rect><rect x="9" y="2.5" width="4.5" height="4.5" rx="1"></rect><path d="M2.5 11h11M2.5 13.5h7"></path>`,
  funnel: `<rect x="2" y="3" width="12" height="10" rx="1.5"></rect><path d="M2 6.5h12M2 10h12M6 3v10"></path>`,
  deals: `<path d="M3 4h10M3 8h10M3 12h6"></path>`,
  assumptions: `<path d="M3 5h6M12 5h1M3 11h1M7 11h6"></path><circle cx="10.5" cy="5" r="1.5"></circle><circle cx="5.5" cy="11" r="1.5"></circle>`,
  checks: `<path d="M3 8.5l3 3 7-7"></path>`,
  accuracy: `<circle cx="8" cy="8" r="5.5"></circle><circle cx="8" cy="8" r="2"></circle>`,
};

export const icon = (name) => `<svg aria-hidden="true" width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4">${ICONS[name]}</svg>`;

/** `href(view)` gives the address of a view on the funnel page; `checks` is the count text, when the page has it. */
const NEW_TAB = ` target="_blank" rel="noopener"`;

// A mail link opens the mail app in place; anything else leaves the demo open behind it.
const contactLink = ({ label, name, href }) => `<a class="tool cta-button" href="${href}" aria-label="${name}"${href.startsWith("mailto:") ? "" : NEW_TAB}>${label}</a>`;

export function sidebarHtml({ current, href, accuracyHref = "scorecard.html", checks = "", checksNote = "", checksPending = false, note = "" }) {
  const link = (view, label, extra = "") =>
    `<a class="nav${extra.includes('class="nc"') ? " has-nc" : ""}" href="${href(view)}"${current === view ? ' aria-current="page"' : ""} data-key="nav:${view}">${icon(view)}${label}${extra}</a>`;
  return `<nav class="side" aria-label="Views">
    <div class="wordmark"><img src="ep-icon.svg" alt="">Forecast Tieout</div>
    ${link("overview", "Overview")}${link("funnel", "Funnel")}${link("deals", "Pipeline")}${link("assumptions", "Plan assumptions")}
    <div class="group">Validation</div>
    <a class="nav" href="${accuracyHref}"${current === "accuracy" ? ' aria-current="page"' : ""} data-key="nav:accuracy">${icon("accuracy")}Forecast accuracy</a>
    ${link("checks", "Checks", checks ? `<span class="count">${checks}</span>${checksNote ? `<span class="nc">${checksNote}</span>` : ""}` : checksPending ? `<span class="count pending" data-checks>&nbsp;</span>` : "")}
    <span class="grow"></span>
    <div class="note">${note}</div>
    <div class="cta">
      <div class="cta-by">${CTA.byline}</div>
      <div class="cta-pitch">${CTA.pitch}</div>
      <div class="cta-links">${CTA.links.map(contactLink).join("")}</div>
      <a class="cta-firm" href="${CTA.firm.url}"${NEW_TAB}><img src="ep-icon.svg" alt="" width="14">${CTA.firm.label}</a>
    </div>
  </nav>`;
}
