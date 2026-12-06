// The type scale is one set of tokens; no stylesheet or generated markup sets a size of its own.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const css = (name) => readFileSync(new URL(`./${name}.css`, import.meta.url), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
const STEPS = ["caption", "label", "body", "figure-small", "heading", "figure-large"];
const COMPONENTS = ["screen", "detail", "overview", "scorecard"];

test("tokens.css defines the six steps as size and line height", () => {
  const t = css("tokens");
  for (const s of STEPS) {
    assert.match(t, new RegExp(`--fs-${s}:\\s*\\d+px`), `${s} size`);
    assert.match(t, new RegExp(`--lh-${s}:\\s*\\d+px`), `${s} line height`);
    assert.match(t, new RegExp(`--text-${s}:\\s*var\\(--fs-${s}\\)\\s*/\\s*var\\(--lh-${s}\\)`), `${s} pair`);
  }
  assert.match(t, /b,\s*strong\s*\{\s*font-weight:\s*600/);
});

test("the component stylesheets size text only through the tokens", () => {
  for (const name of COMPONENTS) {
    for (const [, , decl] of css(name).matchAll(/(?:^|[;{\s])(font-size|font):\s*([^;}]+)/g)) {
      if (/^inherit$/.test(decl.trim())) continue;
      assert.match(decl, /var\(--(fs|text)-(caption|label|body|figure-small|heading|figure-large)\)/, `${name}.css: ${decl}`);
      assert.doesNotMatch(decl.replace(/var\([^)]*\)/g, ""), /\d(px|em|rem|pt)\b/, `${name}.css raw size: ${decl}`);
    }
  }
});

test("only the loaded weights are requested: 400, 500, 600", () => {
  for (const name of COMPONENTS) for (const [, w] of css(name).matchAll(/font-weight:\s*(\w+)/g)) assert.ok(["400", "500", "600"].includes(w), `${name}.css weight ${w}`);
});

test("the display face is only ever asked for at 600", () => {
  for (const name of COMPONENTS) for (const [, decl] of css(name).matchAll(/font:\s*([^;}]*var\(--display\))/g)) assert.match(decl, /(^|\s)600\s/, `${name}.css: ${decl}`);
});

test("generated markup carries no inline font size", () => {
  for (const f of ["drawer.js", "views.js", "overview-view.js", "series-drawer.js", "scorecard.js", "shell.js", "screen.js"]) {
    assert.ok(!/style="[^"]*font-(size|weight)/.test(readFileSync(new URL(`./${f}`, import.meta.url), "utf8")), `${f} has an inline font size or weight`);
  }
});

test("a font shorthand resets numeral style, so every one that is not inherit sets tabular numerals again", () => {
  for (const name of ["tokens", ...COMPONENTS]) {
    for (const [, sel, body] of css(name).matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
      if (!/(^|[;\s])font:\s+(?!inherit)/.test(body)) continue;
      assert.match(body, /font-variant-numeric:\s*tabular-nums/, `${name}.css ${sel.trim()}`);
    }
  }
});

test("main values are neutral ink: ahead and behind color deltas and status, never a figure", () => {
  const detail = css("detail");
  const score = css("scorecard");
  assert.doesNotMatch(detail, /\.rates [^{]*\.big[^{]*\{[^}]*color: var\(--(behind|ahead)-text\)/);
  assert.match(score, /\.sfig \.value\.bad \{ color: var\(--ink\); \}/);
});

test("surfaces: one card padding, radii from the tokens only", () => {
  const all = COMPONENTS.map(css).join("\n");
  for (const sel of [".overview .ov-tile", ".ov-card", ".panel .expand", ".toggle"]) {
    const rule = all.split("\n").find((l) => l.startsWith(`${sel} {`));
    assert.ok(rule, sel);
    assert.match(rule, /padding: 16px[;\s]/, sel);
  }
  for (const [, v] of all.matchAll(/border-radius:\s*([^;}]+)/g)) {
    const raw = v.replace(/var\(--radius-(bar|mark|pill|control|panel|drawer|card|tray)\)/g, "").trim();
    assert.ok(/^(0|50%)?(\s*(0|50%))*$/.test(raw), `raw radius: ${v}`);
  }
});

test("one family, IBM Plex: the tokens name it and both pages load the weights the scale uses", () => {
  const tokens = css("tokens");
  assert.match(tokens, /--sans:\s*"IBM Plex Sans"/);
  assert.match(tokens, /--display:\s*"IBM Plex Sans"/);
  assert.match(tokens, /--mono:\s*"IBM Plex Mono"/);
  for (const page of ["index.html", "scorecard.html"]) {
    const html = readFileSync(new URL(`./${page}`, import.meta.url), "utf8");
    assert.ok(html.includes("family=IBM+Plex+Sans:wght@400;500;600&family=IBM+Plex+Mono:wght@400;500"), page);
    assert.ok(!/Inter|Onest/.test(html), `${page} still loads the old faces`);
  }
});
