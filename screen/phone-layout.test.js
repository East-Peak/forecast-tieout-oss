// At 375 px nothing is clipped and no page scrolls sideways. The rules are pinned here; the look is taken in a browser.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { assumptionsHtml } from "./views.js";
import { docs } from "./drawer-sweep.js";

const css = (f) => readFileSync(new URL(`./${f}`, import.meta.url), "utf8");
/** The rules inside every block that opens with `query`. */
const inside = (sheet, query) => {
  let out = "";
  for (let at = sheet.indexOf(query); at >= 0; at = sheet.indexOf(query, at + 1)) {
    let depth = 0;
    let end = sheet.indexOf("{", at);
    const start = end + 1;
    do {
      if (sheet[end] === "{") depth++;
      if (sheet[end] === "}") depth--;
      end++;
    } while (depth);
    out += sheet.slice(start, end - 1);
  }
  return out;
};

test("the Funnel's controls wrap to the next line whole: a pill never breaks its own words", () => {
  const s = css("screen.css");
  assert.match(s, /\.dims \{[^}]*flex-wrap: wrap/);
  assert.match(s, /\.period button, \.dim, \.addsplit, \.textbtn, \.tool \{ white-space: nowrap; \}/);
  assert.match(inside(s, "@media (max-width: 480px)"), /\.fl-measure \{[^}]*flex-wrap: wrap/);
  const phone = inside(s, "@media (max-width: 480px)");
  assert.match(phone, /\.pathtools \{ flex-wrap: wrap; \}/);
  assert.match(phone, /\.ov-tvalue \{ flex-wrap: wrap;/, "a tile's tag drops under its figure instead of out of the tile");
  assert.match(phone, /\.legend \.info \.pop \{ right: 0; width: auto;/, "the closed grid key does not widen the page");
});

test("Creation pace rows fold on a phone: the difference takes its own line", () => {
  assert.match(inside(css("overview.css"), "@media (max-width: 480px)"), /\.od-row\.cp \{ grid-template-columns: 96px minmax\(0, 1fr\) 40px; \}[^@]*\.od-row\.cp \.od-diff \{ grid-column: 2 \/ -1; \}/);
});

test("a column chart keeps room for every printed value on a phone and scrolls inside its card", () => {
  assert.match(css("overview.css"), /@container ov \(max-width: 560px\) \{ \[role="group"\]:has\(> \.vt-cols\) \{ overflow-x: auto; \} \.vt-cols \{ min-width: calc\(var\(--n\) \* 52px\); \} \}/);
});

test("an assumption row stacks on a phone, each figure under its own word, with nothing held off to the side", () => {
  const narrow = inside(css("detail.css"), "@media (max-width: 640px)");
  assert.match(narrow, /\.items \.cols \{ min-width: 0;/);
  assert.match(narrow, /\.item \.imeta \{ white-space: normal; \}/, "a count under a figure is not cut short");
  assert.match(narrow, /\.item \[data-col\]::before \{ content: attr\(data-col\)/);
  for (const { doc } of docs) {
    const rows = assumptionsHtml(doc).split(/(?=<(?:button|div)[^>]*class="item cols)/).slice(1);
    assert.ok(rows.length > 5);
    for (const r of rows) for (const col of ["Plan", "Evidence", "What-if impact"]) assert.ok(r.includes(`data-col="${col}"`), col);
  }
});

test("on a phone a Forecast accuracy card is a white panel, and its range figure takes a line of its own", () => {
  const narrow = css("scorecard.css").split("@media (max-width: 600px)")[1];
  assert.match(narrow, /\.sgrid \.row \{ display: block; background: var\(--paper\);/);
  assert.match(narrow, /\.sfigs \{ grid-template-columns: repeat\(2, minmax\(0, 1fr\)\); gap: 8px 12px; \} \.sfig:nth-child\(3\) \{ grid-column: 1 \/ -1; \}/);
});
