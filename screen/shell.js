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

/** The first stop on the page: past the sidebar, to the page itself. A button, because the address after # is the route. */
const SKIP = `<button type="button" class="skip" data-skip>Skip to content</button>`;
export function installSkip(doc = document) {
  doc.addEventListener("click", (e) => {
    const main = e.target.closest?.("[data-skip]") && doc.querySelector("main");
    if (!main) return;
    main.tabIndex = -1;
    main.focus();
  });
}

/** `href(view)` gives the address of a view on the funnel page; `checks` is the count text, when the page has it. */
const NEW_TAB = ` target="_blank" rel="noopener"`;

// The contact marks: the envelope is drawn like the nav icons; LinkedIn's is its own solid glyph.
const CONTACT_ICONS = {
  mail: `<svg aria-hidden="true" width="18" height="18" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.3"><rect x="2" y="3.5" width="12" height="9" rx="1.5"></rect><path d="M2.5 5l5.5 4 5.5-4"></path></svg>`,
  linkedin: `<svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="currentColor"><path d="M20.447 20.452h-3.554v-5.569c0-1.328-.027-3.037-1.852-3.037-1.853 0-2.136 1.445-2.136 2.939v5.667H9.351V9h3.414v1.561h.046c.477-.9 1.637-1.85 3.37-1.85 3.601 0 4.267 2.37 4.267 5.455v6.286zM5.337 7.433c-1.144 0-2.063-.926-2.063-2.065 0-1.138.92-2.063 2.063-2.063 1.14 0 2.064.925 2.064 2.063 0 1.139-.925 2.065-2.064 2.065zm1.782 13.019H3.555V9h3.564v11.452zM22.225 0H1.771C.792 0 0 .774 0 1.729v20.542C0 23.227.792 24 1.771 24h20.451C23.2 24 24 23.227 24 22.271V1.729C24 .774 23.2 0 22.222 0h.003z"></path></svg>`,
};

// A mail link opens the mail app in place; anything else leaves the demo open behind it.
const contactLink = ({ icon: mark, name, href }) => `<a class="tool cta-button" href="${href}" aria-label="${name}" data-tip="${name}"${href.startsWith("mailto:") ? "" : NEW_TAB}>${CONTACT_ICONS[mark]}</a>`;

export function sidebarHtml({ current, href, accuracyHref = "scorecard.html", checks = "", checksNote = "", checksPending = false, note = "" }) {
  const link = (view, label, extra = "") =>
    `<a class="nav${extra.includes('class="nc"') ? " has-nc" : ""}" href="${href(view)}"${current === view ? ' aria-current="page"' : ""} data-key="nav:${view}">${icon(view)}${label}${extra}</a>`;
  return `${SKIP}<nav class="side" aria-label="Views">
    <div class="wordmark"><img src="ep-icon.svg" alt="">Forecast Tieout</div>
    ${link("overview", "Overview")}${link("funnel", "Funnel")}${link("deals", "Pipeline")}${link("assumptions", "Plan assumptions")}
    <div class="group">Validation</div>
    <a class="nav" href="${accuracyHref}"${current === "accuracy" ? ' aria-current="page"' : ""} data-key="nav:accuracy">${icon("accuracy")}Forecast accuracy</a>
    ${link("checks", "Checks", checks ? `<span class="count">${checks}</span>${checksNote ? `<span class="nc">${checksNote}</span>` : ""}` : checksPending ? `<span class="count pending" data-checks>&nbsp;</span>` : "")}
    <span class="grow"></span>
    <div class="note">${note}</div>
    <div class="cta">
      <div class="cta-by">${CTA.byline.replace(CTA.author.name, `<a href="${CTA.author.url}"${NEW_TAB}>${CTA.author.name}</a>`)}</div>
      <div class="cta-pitch">${CTA.pitch}</div>
      <div class="cta-links">${CTA.links.map(contactLink).join("")}</div>
      <a class="cta-firm" href="${CTA.firm.url}"${NEW_TAB}><img src="ep-icon.svg" alt="" width="14">${CTA.firm.label}</a>
    </div>
  </nav>`;
}
