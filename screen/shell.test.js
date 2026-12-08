// The sidebar both pages share.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { sidebarHtml } from "./shell.js";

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

test("both pages' sidebars credit East Peak with one link under the note", () => {
  for (const current of ["funnel", "accuracy"]) {
    const html = sidebarHtml({ current, href: hrefs, note: "Synthetic company" });
    assert.match(html, /<div class="note">Synthetic company<\/div>\s*<a class="byline" href="https:\/\/eastpeak\.cc" target="_blank" rel="noopener">East Peak Advisors<\/a>\s*<\/nav>/);
  }
});

test("both pages name the author, and the byline is styled like the note and hidden where the note is", () => {
  for (const page of ["index.html", "scorecard.html"]) assert.ok(readFileSync(new URL(`./${page}`, import.meta.url), "utf8").includes('<meta name="author" content="East Peak Advisors">'), page);
  const css = readFileSync(new URL("./screen.css", import.meta.url), "utf8");
  assert.match(css, /\.side \.byline \{[^}]*font-size: var\(--fs-label\)[^}]*color: var\(--ink-3\)[^}]*text-decoration: none/);
  assert.match(css, /\.side \.byline:hover \{[^}]*text-decoration: underline/);
  assert.match(css, /\.group, \.side \.note, \.side \.byline, \.side \.grow \{ display: none/);
});
