// The soft shape: rounder marks, layered surfaces, a floating drawer. Every radius and shadow is a token.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { overviewHtml } from "./overview-view.js";
import { withBackdrop } from "./drawer.js";

const doc = JSON.parse(readFileSync(new URL("./data/demand_limited_1.json", import.meta.url)));
const names = readdirSync(new URL("./", import.meta.url)).filter((f) => f.endsWith(".css"));
const css = (n) => readFileSync(new URL(`./${n}.css`, import.meta.url), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
const all = names.map((f) => css(f.replace(/\.css$/, ""))).join("\n");
const bodies = (text, sel) =>
  [...text.matchAll(/([^{}@]+)\{([^{}]*)\}/g)].filter((m) => m[1].split(",").some((s) => s.trim() === sel)).map((m) => m[2]).join(" ");
const rule = (file, sel) => {
  const b = bodies(css(file), sel);
  assert.ok(b, `${file}.css has a rule for ${sel}`);
  return b;
};
const radius = (file, sel) => rule(file, sel).match(/border-radius:\s*([^;]+)/)?.[1].trim();

test("tokens: the radii, shadows, ground and tray", () => {
  const t = css("tokens");
  const want = {
    "--radius-bar": "999px",
    "--radius-mark": "6px",
    "--radius-pill": "999px",
    "--radius-control": "10px",
    "--radius-panel": "18px",
    "--radius-drawer": "22px",
    "--radius-card": "14px",
    "--radius-tray": "26px",
    "--shadow-lift": "0 1px 2px rgba(20,36,28,.06), 0 10px 24px -14px rgba(20,36,28,.18)",
    "--shadow-control": "0 1px 1.5px rgba(20,36,28,.08), inset 0 -1px 0 rgba(20,36,28,.04)",
    "--shadow-drawer": "0 0 0 1px rgba(20,36,28,.08), 0 24px 60px -12px rgba(20,36,28,.35), 0 8px 20px -8px rgba(20,36,28,.2)",
    "--ground": "#f6f7f6",
    "--ground-dots": "radial-gradient(rgba(20,36,28,.10) 1px, transparent 1.2px) 0 0 / 14px 14px",
    "--tray": "#e9edeb",
  };
  for (const [k, v] of Object.entries(want)) {
    const got = t.match(new RegExp(`${k}:\\s*([^;]+);`))?.[1].trim();
    assert.equal(got, v, k);
  }
});

test("no border-radius in any stylesheet is a raw length: only 0, 50% or radius tokens", () => {
  assert.ok(names.length >= 5);
  for (const [, v] of all.matchAll(/border-radius:\s*([^;}]+)/g)) {
    const raw = v.replace(/var\(--radius-(bar|mark|pill|control|panel|drawer|card|tray)\)/g, "").trim();
    assert.ok(/^(0|50%)?(\s+(0|50%))*$/.test(raw), `raw radius: ${v}`);
  }
});

test("each element gets the radius of what it is", () => {
  const pill = "var(--radius-pill)";
  for (const [f, s] of [["screen", ".pbtn"], ["screen", ".planpill"], ["screen", ".chip"], ["screen", ".tool"], ["screen", ".dim"], ["screen", ".addsplit"], ["screen", ".period"], ["screen", ".period button"], ["detail", ".btn"], ["detail", ".fbtn"], ["detail", ".seg"], ["detail", ".seg button"], ["detail", ".seg.filters button"], ["detail", ".close"], ["detail", ".pill"]]) {
    assert.equal(radius(f, s), pill, s);
  }
  for (const [f, s] of [["screen", ".pmenu"], ["detail", ".fmenu"], ["detail", ".fsearch"], ["screen", ".info .pop"], ["screen", ".addwrap .why"], ["detail", ".toggle"]]) {
    assert.equal(radius(f, s), "var(--radius-control)", s);
  }
  const tipRule = bodies(css("tokens"), ".tip");
  assert.match(tipRule, /border-radius: var\(--radius-control\)/);
  for (const [f, s] of [["screen", ".gridbox"], ["screen", ".panel .expand"], ["overview", ".overview .ov-tile"], ["overview", ".ov-card"], ["scorecard", ".stable"], ["detail", ".cfams"]]) {
    assert.equal(radius(f, s), "var(--radius-panel)", s);
  }
});

test("vertical columns and waterfall steps use the mark radius; horizontal bars use the bar radius", () => {
  assert.equal(radius("overview", ".ov-col .ov-bar"), "var(--radius-mark)", "a floating step rounds all four corners");
  assert.match(rule("overview", ".ov-col .ov-bar.base"), /border-radius: var\(--radius-mark\) var\(--radius-mark\) 0 0/, "a step standing on the axis rounds the top");
  assert.equal(radius("overview", ".od-bar.up"), "var(--radius-mark) var(--radius-mark) 0 0");
  assert.equal(radius("overview", ".od-bar.dn"), "0 0 var(--radius-mark) var(--radius-mark)");
  assert.equal(radius("detail", ".mc-bars .b"), "var(--radius-mark) var(--radius-mark) 0 0");
  assert.equal(radius("detail", ".dbar i"), "var(--radius-mark) var(--radius-mark) 0 0");
  assert.equal(radius("detail", ".step .sbar"), "var(--radius-mark)"); // a short signed step must not turn into a blob
  assert.match(css("screen"), /\.panel\.sheet \{[^}]*background: var\(--paper\)[^}]*box-shadow: var\(--shadow-lift\)/); // the Pipeline table sits on a card, not on the dots
  for (const [f, s] of [["screen", ".bar"], ["scorecard", ".track"], ["detail", ".ibar"], ["detail", ".ibar .rg"], ["detail", ".rategrid .lbar"], ["detail", ".rategrid .lbar i"], ["detail", ".cbar"], ["detail", ".srcrow .sb"], ["detail", ".resolve .rbar"], ["overview", ".od-track"], ["overview", ".od-fill"], ["overview", ".od-wbar"], ["overview", ".od-wbar i"], ["overview", ".od-comp"]]) {
    assert.equal(radius(f, s), "var(--radius-bar)", s);
  }
});

test("a waterfall step that does not stand on the axis is marked as floating, and the others as based", () => {
  const html = overviewHtml(doc);
  const bars = [...html.matchAll(/<i class="ov-bar([^"]*)" style="bottom:([\d.]+)%/g)];
  assert.ok(bars.length > 6);
  for (const [, cls, bottom] of bars) assert.equal(cls.trim(), Number(bottom) > 0 ? "" : "base", `bottom ${bottom}`);
  assert.ok(bars.some((b) => b[1].includes("base")) && bars.some((b) => !b[1].includes("base")));
});

test("legend swatches are rounded", () => {
  for (const [f, s] of [["detail", ".sw"], ["detail", ".ks-bar"], ["detail", ".rategrid .sw"], ["detail", ".resolve .swatch"], ["overview", ".od-sw"], ["overview", ".ov-key .ov-sw"], ["screen", ".key-bar"], ["screen", ".key-dot"]]) {
    assert.match(radius(f, s) ?? "", /^var\(--radius-(mark|bar)\)$/, s);
  }
});

test("surfaces: a ground of dots under paper cards that lift", () => {
  assert.match(rule("screen", ".main"), /background:\s*var\(--ground-dots\),\s*var\(--ground\)/);
  assert.doesNotMatch(rule("screen", ".side"), /--ground/);
  assert.match(rule("screen", ".topbar"), /background: var\(--paper\)/);
  for (const [f, s] of [["screen", ".gridbox"], ["screen", ".panel .expand"], ["overview", ".overview .ov-tile"], ["overview", ".ov-card"]]) {
    const b = rule(f, s);
    assert.match(b, /box-shadow: var\(--shadow-lift\)/, s);
    assert.match(b, /background: var\(--paper\)/, s);
    assert.match(b, /border: 1px solid var\(--line\)/, s);
  }
});

test("the Overview tiles sit in a recessed tray", () => {
  const b = rule("overview", ".ov-tiles");
  assert.match(b, /padding: 8px/);
  assert.match(b, /gap: 8px/);
  assert.match(b, /border-radius: var\(--radius-tray\)/);
  assert.match(b, /background: var\(--tray\)/);
  assert.match(b, /box-shadow: inset 0 1px 2px rgba\(20, ?36, ?28, ?\.06\)/);
});

test("controls are pills with a small lift on paper", () => {
  for (const [f, s] of [["screen", ".pbtn"], ["screen", ".planpill"], ["screen", ".chip"], ["screen", ".tool"], ["screen", ".dim"], ["detail", ".btn"], ["detail", ".fbtn"]]) {
    const b = rule(f, s);
    assert.match(b, /box-shadow: var\(--shadow-control\)/, s);
    assert.match(b, /background: (var\(--paper\)|#fff)/, s);
  }
});

test("a segmented toggle: a soft track with 3px padding, the active segment a raised white pill", () => {
  for (const [f, s] of [["screen", ".period"], ["detail", ".seg"]]) {
    const b = rule(f, s);
    assert.match(b, /padding: 3px/, s);
    assert.match(b, /background: var\(--tray\)/, s);
  }
  for (const [f, s] of [["screen", '.period button[aria-pressed="true"]'], ["detail", '.seg button[aria-pressed="true"]']]) {
    const b = rule(f, s);
    assert.match(b, /background: var\(--paper\)/, s);
    assert.match(b, /box-shadow: var\(--shadow-control\)/, s);
  }
  assert.doesNotMatch(css("detail"), /\.seg button\[aria-pressed="true"\] \.fx \{[^}]*rgba\(255/, "the pressed segment is white now");
});

test("every focus-visible outline survives", () => {
  assert.match(css("tokens"), /button:focus-visible[^{]*\{ outline: 2px solid var\(--link\)/);
  const bare = [...all.matchAll(/([^{}]*focus-visible[^{}]*)\{([^}]*)\}/g)].filter((m) => /outline:\s*(none|0)\b/.test(m[2]) && !/background:/.test(m[2]));
  assert.deepEqual(bare.map((m) => m[1].trim()), [], "a focus-visible rule drops its outline only where it swaps in a background");
});

test("the close button is a 36px circle that lifts", () => {
  const b = rule("detail", ".close");
  assert.match(b, /width: 36px; height: 36px/);
  assert.match(b, /box-shadow: var\(--shadow-lift\)/);
});

test("the funnel bar is 8px, one rounded shape clipped as a whole", () => {
  const b = rule("screen", ".bar");
  assert.match(b, /height: 8px/);
  assert.match(b, /overflow: hidden/);
  assert.match(rule("screen", ".bar i"), /height: 8px/);
  assert.doesNotMatch(rule("screen", ".bar i"), /border-radius/, "the parts are square; the wrapper rounds them");
  assert.match(rule("detail", ".cbar"), /overflow: hidden/);
  assert.match(rule("detail", ".srcrow .sb"), /overflow: hidden/);
});

test("the burn-up: round joins and caps, a dotted forecast, white-outlined points, a fade under the actual line", () => {
  const html = overviewHtml(doc);
  const svg = html.match(/<svg viewBox="[^"]*" role="img"[\s\S]*?<\/svg>/)[0];
  for (const cls of ["ov-plan", "ov-fc", "ov-act"]) {
    const tag = svg.match(new RegExp(`<polyline class="${cls}"[^>]*>`))[0];
    assert.match(tag, /stroke-linejoin="round"/, cls);
    assert.match(tag, /stroke-linecap="round"/, cls);
  }
  assert.match(svg.match(/<polyline class="ov-fc"[^>]*>/)[0], /stroke-dasharray="1 7"/);
  assert.doesNotMatch(css("overview"), /\.ov-fc \{[^}]*stroke-dasharray/, "a CSS dash would override the dotted attribute");
  assert.match(css("overview"), /\.ov-band\.shut::after \{[^}]*box-shadow: 0 0 0 1\.5px var\(--paper\)/);
  const grad = svg.match(/<linearGradient id="(ov-area)"[^>]*x2="0" y2="1"[^>]*>([\s\S]*?)<\/linearGradient>/);
  assert.ok(grad, "a vertical gradient");
  assert.match(grad[2], /offset="0"[^>]*stop-color:var\(--peak\);stop-opacity:\.16/);
  assert.match(grad[2], /offset="1"[^>]*stop-color:var\(--peak\);stop-opacity:0/);
  const area = svg.match(/<polygon class="ov-area" fill="url\(#ov-area\)" points="([^"]+)"/);
  assert.ok(area, "an area under the actual line");
  const act = svg.match(/<polyline class="ov-act"[^>]*points="([^"]+)"/)[1].split(" ");
  assert.ok(area[1].startsWith(act.join(" ")), "the area follows the actual line only");
  assert.equal(area[1].split(" ").length, act.length + 2, "closed down to the axis, nothing else");
  assert.doesNotMatch(svg, /<path|[CcSsQqTt]\d/, "straight segments only");
});

test("the drawer floats: inset 12px, round, deep shadow, a plain ground, no left border", () => {
  const b = rule("screen", ".drawer");
  assert.match(b, /top: 64px; right: 12px; bottom: 12px/);
  assert.match(b, /border-radius: var\(--radius-drawer\)/);
  assert.match(b, /box-shadow: var\(--shadow-drawer\)/);
  assert.match(b, /background: #f7f8f7;/); // plain: dots are the page ground, never a foreground surface
  assert.doesNotMatch(b, /ground-dots/);
  assert.doesNotMatch(b, /border-left/);
});

test("the headline figure blocks at the top of a drawer are white raised cards", () => {
  const b = rule("detail", ".rates > .box");
  assert.match(b, /border-radius: var\(--radius-card\)/);
  assert.match(b, /box-shadow: var\(--shadow-lift\)/);
  assert.match(b, /border: 1px solid var\(--line\)/);
  assert.match(b, /background: var\(--paper\)/);
});

test("the backdrop is a visual layer: over the main area only, blurred, never catching a click", () => {
  const b = rule("screen", ".drawer-backdrop");
  assert.match(b, /position: fixed/);
  assert.match(b, /top: 52px; left: 216px; right: 0; bottom: 0/);
  assert.match(b, /z-index: 4/);
  assert.match(b, /background: rgba\(24, ?33, ?28, ?\.10\)/); // the page behind stays in use, so it is dimmed, barely softened
  assert.match(b, /backdrop-filter: blur\(0\.6px\)/);
  assert.match(b, /-webkit-backdrop-filter: blur\(0\.6px\)/);
  assert.match(b, /pointer-events: none/);
  assert.doesNotMatch(b, /transition/);
  const rt = css("screen").match(/@media \(prefers-reduced-transparency: reduce\) \{([\s\S]*?\})\s*\}/);
  assert.ok(rt, "reduced transparency");
  assert.match(rt[1], /\.drawer-backdrop \{[^}]*backdrop-filter: none; -webkit-backdrop-filter: none/);
});

test("withBackdrop adds the layer before an open drawer, and nothing when none is open", () => {
  const drawer = `<aside class="drawer">x</aside>`;
  assert.equal(withBackdrop(drawer), `<div class="drawer-backdrop" aria-hidden="true"></div>${drawer}`);
  assert.equal(withBackdrop(""), "");
});

test("narrow screens: the drawer goes back to full bleed with no inset and no radius, and no backdrop", () => {
  const narrow = css("screen").match(/@media \(max-width: 775px\) \{([\s\S]*?\n)\}/)[1];
  assert.match(narrow, /\.drawer \{[^}]*top: 0; right: 0; bottom: 0[^}]*border-radius: 0/);
  assert.match(narrow, /\.drawer-backdrop \{ display: none; \}/);
});

test("no new transition is longer than 150ms", () => {
  for (const [, ms] of all.matchAll(/transition[^;}]*?(\d+)ms/g)) assert.ok(Number(ms) <= 150, `${ms}ms`);
});

test("the Creation pace rows are the page's rows, not the browser's gray buttons", () => {
  const css = readFileSync(new URL("./overview.css", import.meta.url), "utf8");
  assert.match(css, /\.pb button\.od-row \{ border: 0; background: transparent; font: inherit;/);
});
