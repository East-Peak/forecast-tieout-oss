// The sidebar both pages share.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { sidebarHtml } from "./shell.js";
import { CTA } from "./cta.js";

const hrefs = (view) => `index.html#${view}`;

test("the sidebar lists the views and the trust pages, and marks the current one", () => {
  const html = sidebarHtml({ current: "accuracy", href: hrefs, checks: "665 of 665", note: "Synthetic company" });
  for (const label of ["Overview", "Funnel", "Pipeline", "Plan assumptions", "Forecast accuracy", "Checks"]) assert.ok(html.includes(label), label);
  assert.equal(html.match(/aria-current="page"/g).length, 1);
  assert.match(html, /<a class="nav" href="scorecard.html" aria-current="page"[^>]*>[\s\S]*Forecast accuracy/);
  assert.match(html, /href="index.html#deals"/);
  assert.ok(html.includes("665 of 665") && html.includes("Synthetic company"));
});

test("a page without the check count shows the link alone", () => {
  const html = sidebarHtml({ current: "funnel", href: hrefs });
  assert.ok(!html.includes('class="count"'));
});

test("a page that fills the check count in later reserves its place, so nothing shifts", () => {
  const html = sidebarHtml({ current: "accuracy", href: hrefs, checksPending: true });
  assert.match(html, /<span class="count pending" data-checks[^>]*>[^<]*<\/span>/);
  const filled = sidebarHtml({ current: "accuracy", href: hrefs, checks: "712 of 712" });
  assert.ok(filled.includes("712 of 712") && !filled.includes("pending"));
});

test("checks that compared nothing are named under the count, quietly", () => {
  const html = sidebarHtml({ current: "funnel", href: hrefs, checks: "753 of 753", checksNote: "15 not compared" });
  assert.match(html, /<span class="count">753 of 753<\/span><span class="nc">15 not compared<\/span>/);
  assert.ok(!sidebarHtml({ current: "funnel", href: hrefs, checks: "753 of 753" }).includes('class="nc"'));
});

test("the accuracy link goes where the page says, so the chosen company travels with it", () => {
  const html = sidebarHtml({ current: "funnel", href: hrefs, accuracyHref: "scorecard.html?co=b" });
  assert.match(html, /href="scorecard.html\?co=b"[^>]*data-key="nav:accuracy"/);
  assert.match(sidebarHtml({ current: "funnel", href: hrefs }), /href="scorecard.html"[^>]*data-key="nav:accuracy"/);
});

test("both pages' sidebars end with the call to action, one external link under the note", () => {
  for (const current of ["funnel", "accuracy"]) {
    const html = sidebarHtml({ current, href: hrefs, note: "Synthetic company" });
    assert.match(html, /<div class="note">Synthetic company<\/div>\s*<div class="cta">[\s\S]*<\/div>\s*<\/nav>/);
    assert.equal(html.match(/target="_blank"/g).length, 1);
  }
});

test("both pages name the author, and the call to action sits under a hairline and narrows to the button", () => {
  for (const page of ["index.html", "scorecard.html"]) assert.ok(readFileSync(new URL(`./${page}`, import.meta.url), "utf8").includes('<meta name="author" content="East Peak Advisors">'), page);
  const css = readFileSync(new URL("./screen.css", import.meta.url), "utf8");
  assert.match(css, /\.side \.cta \{[^}]*border-top: 1px solid var\(--line\)/);
  assert.match(css, /\.group, \.side \.note, \.side \.grow \{ display: none/);
  assert.match(css, /\.cta-by, \.cta-pitch, \.cta-firm \{ display: none/);
});

test("the sidebar ends with the call to action, rendered from one constant, and keeps the firm's name beside its mark", () => {
  const html = sidebarHtml({ current: "funnel", href: hrefs, note: "Synthetic company" });
  for (const text of [CTA.byline, CTA.pitch, CTA.button, "East Peak Advisors"]) assert.ok(html.includes(text), text);
  assert.match(html, new RegExp(`<a class="tool cta-button" href="${CTA.url}" target="_blank" rel="noopener">${CTA.button}<span aria-hidden="true">→</span></a>`));
  assert.match(html, /<img src="ep-icon.svg" alt="" width="14"[^>]*>East Peak Advisors/);
  assert.ok(html.indexOf("Synthetic company") < html.indexOf(CTA.byline));
});

test("the call to action's words stay short enough for the 216px sidebar", () => {
  assert.ok(CTA.byline.length <= 28 && CTA.pitch.length <= 28 && CTA.button.length <= 18);
  assert.deepEqual([CTA.byline, CTA.pitch, CTA.button, CTA.url], ["Built by Stuart Watson", "Defeat your data spaghetti", "Contact Stuart", "https://eastpeak.cc"]);
});

test("both pages draw the sidebar from shell.js, so both carry the call to action", () => {
  for (const file of ["screen.js", "scorecard.js"]) assert.match(readFileSync(new URL(file, import.meta.url), "utf8"), /sidebarHtml\(/, file);
});

test("the sidebar stays in view while the page scrolls, and goes back in flow when it becomes the top row", () => {
  const css = readFileSync(new URL("./screen.css", import.meta.url), "utf8");
  const wide = css.match(/^\.side \{[^}]*\}/m)[0];
  for (const rule of ["position: sticky", "top: 0", "height: 100vh", "overflow-y: auto", "box-sizing: border-box", "align-self: flex-start"]) assert.ok(wide.includes(rule), rule);
  const narrow = css.slice(css.indexOf("@media (max-width: 775px)")).match(/\.side \{[^}]*\}/)[0];
  for (const rule of ["position: static", "height: auto"]) assert.ok(narrow.includes(rule), rule);
});
