// The Checks page: the header's not-compared count leads to the list of them, and every label keeps its raw key on hover.
import { test } from "node:test";
import assert from "node:assert/strict";
import { docs } from "./drawer-sweep.js";
import { checksHtml } from "./views.js";
import { checksView } from "./model.js";

test("the header's not-compared count is a button to the list of exactly those checks", () => {
  for (const { label, doc } of docs) {
    const n = checksView(doc).items.filter((i) => i.status === "skipped").length;
    const html = checksHtml(doc);
    if (!n) { assert.doesNotMatch(html, /not compared<\/button>/, label); continue; }
    assert.match(html, new RegExp(`<h1>[^<]*· <button type="button" class="inline" data-action="jump" data-target="not-compared" data-key="jump:not-compared" aria-label="Show the ${n} checks that compared nothing">${n} not compared</button>\\.</h1>`), label);
    assert.match(html, new RegExp(`<details class="cfam quiet" id="not-compared"[^>]*><summary class="csum"><span class="cl">Not compared \\(${n}\\)`), label);
    assert.equal([...html.matchAll(/<li class="nc">/g)].length, n, label);
  }
});

test("every label in the list keeps its raw key as a title", () => {
  for (const { doc } of docs) {
    const html = checksHtml(doc);
    for (const m of html.matchAll(/<li class="nc"><span title="([^"]+)">/g)) assert.ok(checksView(doc).items.some((i) => i.raw === m[1].replace(/&amp;/g, "&")), m[1]);
    assert.ok([...html.matchAll(/<li class="nc"><span title=/g)].length === [...html.matchAll(/<li class="nc">/g)].length);
    for (const m of html.matchAll(/<li(?: class="[^"]*")?(?: title="[^"]*")?><span title="([^"]+)">/g)) assert.ok(m[1].length > 0);
  }
});
