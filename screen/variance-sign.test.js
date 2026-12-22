// One sign convention for the gap to plan: variance = forecast minus plan. A shortfall is negative and red, an
// outperformance positive and green, zero neutral. The document's gap_cents (plan minus forecast) is unchanged.
// Also the All segments tab of Plan assumptions: the roll-up that must tie to the three segment views to the cent.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { variance, varianceTone, gapSteps, segmentDetail, buildView } from "./model.js";
import { assumptionsHtml } from "./views.js";
import { ui } from "./drawer.js";

const at = (f) => new URL(`./data/${f}`, import.meta.url);
const companies = JSON.parse(readFileSync(at("companies.json")));
const docs = companies.map((c) => ({ label: c.label, doc: JSON.parse(readFileSync(at(c.file))) }));
const segments = (doc) => Object.keys(doc.grid).filter((n) => n !== "Total");
const sum = (xs) => xs.reduce((a, b) => a + b, 0);
const KEYS = ["plan_never_tied", "state_against_phasing", "assumptions_not_holding", "evidence_refresh_of_unstated_inputs"];

// ---- the convention, pinned in one place ------------------------------------------------------------------------

test("variance is forecast minus plan: a shortfall is negative and bad, a surplus positive and good, zero neutral", () => {
  assert.equal(variance(311_000_000), -311_000_000, "a gap of plan over forecast is a negative variance");
  assert.equal(varianceTone(variance(311_000_000)), "bad");
  assert.equal(variance(-250_000_000), 250_000_000);
  assert.equal(varianceTone(variance(-250_000_000)), "good");
  assert.ok(Object.is(variance(0), 0), "zero stays zero, never negative zero");
  assert.equal(varianceTone(variance(0)), "neutral");
});

// ---- the bridge speaks it ---------------------------------------------------------------------------------------

test("the bridge's net bar is the signed variance, and every step and tone agrees with its sign, for every segment and company", () => {
  for (const { label, doc } of docs) {
    for (const name of ["Total", ...segments(doc)]) {
      const gap = doc.grid[name].gap_cents;
      const g = gapSteps(doc, name);
      assert.equal(g.total.cents, -gap, `${label} ${name}`);
      assert.equal(g.total.tone, varianceTone(-gap));
      assert.ok(["left", "right"].includes(g.total.side), "the label side is chosen by the label rule (walk-labels.test.js)");
      for (const s of g.steps) {
        assert.equal(s.tone, s.cents < 0 ? "bad" : "good", `${label} ${name} ${s.id}`);
        assert.ok(["left", "right"].includes(s.side));
        if (s.text !== "$0.00M") assert.ok(s.text.startsWith(s.cents < 0 ? "−" : "+"), s.text); // a step under $5K prints as zero
      }
      assert.equal(g.steps.at(-1)?.to ?? g.total.to, g.total.cents);
      const d = segmentDetail(doc, name);
      assert.equal(d.total.cents, -gap);
      assert.equal(d.total.tone, varianceTone(-gap));
      assert.equal(d.reconciles, true);
    }
  }
});

test("the owner's case: a segment short of plan reads negative under a heading that says below plan", () => {
  const { doc } = docs.find((x) => x.label && x.doc.grid.Enterprise.gap_cents > 0);
  const g = gapSteps(doc, "Enterprise");
  assert.ok(g.total.text.startsWith("−$"), g.total.text);
  assert.match(segmentDetail(doc, "Enterprise").heading, /^Enterprise: \$[\d.]+M below plan$/);
});

test("an assumption's impact range is forecast minus plan, low to high: shortfalls negative and bad", () => {
  for (const { label, doc } of docs) {
    for (const name of ["Total", ...segments(doc)]) {
      const d = segmentDetail(doc, name);
      const src = new Map(doc.bridge[name].assumptions.items.map((i) => [i.item_id, i]));
      for (const it of [...d.items, ...d.smaller.items]) {
        const i = src.get(it.itemId);
        const lo = Math.min(i.removal_cents, i.add_back_cents);
        const hi = Math.max(i.removal_cents, i.add_back_cents);
        assert.equal(it.range.low, 0 - hi, `${label} ${name} ${it.itemId} low`);
        assert.equal(it.range.high, 0 - lo);
        assert.equal(it.range.tone, varianceTone((it.range.low + it.range.high) / 2));
        if (it.range.tone === "bad") assert.ok(it.range.low + it.range.high < 0 && it.range.left < d.itemLeft, "a bad bar starts left of zero");
        if (it.range.tone === "good") assert.ok(it.range.high > 0 && it.range.left + it.range.width > d.itemLeft, "a good bar reaches right of zero");
      }
    }
  }
});

// ---- the rendered page ------------------------------------------------------------------------------------------

const pages = () =>
  docs.flatMap(({ label, doc }) =>
    ["Total", ...segments(doc)].map((name) => {
      ui.segment = name;
      ui.active = null;
      return { label, name, html: assumptionsHtml(doc) };
    }),
  );

test("on Plan assumptions no positive figure is red and no negative figure is green, in any tab of any company", () => {
  let seen = 0;
  for (const { label, name, html } of pages()) {
    const figures = [
      ...[...html.matchAll(/<span class="sval( good| bad)?"[^>]*>([^<]*)<\/span>/g)].map((m) => ({ tone: (m[1] ?? "").trim(), text: m[2] })),
      ...[...html.matchAll(/<span class="rangetext( good| bad)?"[^>]*>(?:<i[^>]*><\/i>)?([^<]*)<\/span>/g)]
        .filter((m) => !m[2].endsWith("to the forecast"))
        .map((m) => ({ tone: (m[1] ?? "").trim(), text: m[2] })),
    ];
    for (const f of figures) {
      const signs = [...f.text.matchAll(/([+−])\$/g)].map((m) => m[1]);
      if (!signs.length || new Set(signs).size > 1) continue; // a range that crosses zero is toned on its midpoint
      seen++;
      if (signs[0] === "+") assert.notEqual(f.tone, "bad", `${label} ${name}: ${f.text}`);
      if (signs[0] === "−") assert.notEqual(f.tone, "good", `${label} ${name}: ${f.text}`);
      if (signs[0] === "−") assert.equal(f.tone, "bad", `${label} ${name}: ${f.text}`);
      if (signs[0] === "+") assert.equal(f.tone, "good", `${label} ${name}: ${f.text}`);
    }
  }
  assert.ok(seen > 100, `figures were scanned (${seen})`);
});

test("the assumptions table's axis reads Below plan on the left and Above plan on the right", () => {
  for (const { html } of pages()) {
    assert.match(html, /<span class="rng"><span>Below plan<\/span><span>Above plan<\/span><\/span>/);
    assert.doesNotMatch(html, /Reduces gap|Increases gap/);
  }
});

// ---- All segments -----------------------------------------------------------------------------------------------

test("Overall is the first tab and selects the Total roll-up; it is the default", () => {
  for (const { doc } of docs) {
    ui.segment = null;
    ui.active = null;
    const html = assumptionsHtml(doc);
    const tabs = [...html.matchAll(/<button type="button" data-action="segment" data-value="([^"]+)" data-key="[^"]+" aria-pressed="(true|false)">([^<]+)<\/button>/g)];
    assert.deepEqual(tabs.map((t) => t[1]), ["Total", ...segments(doc)]);
    assert.equal(tabs[0][3], "Overall");
    assert.deepEqual(tabs.map((t) => t[2]), ["true", "false", "false", "false"]);
    assert.match(html, /<h3>Overall: \$[\d.]+M (below|above) plan<\/h3>/);
  }
});

test("All segments ties to the three segment views to the cent: gap, every bridge step, the net bar", () => {
  for (const { label, doc } of docs) {
    const segs = segments(doc);
    const total = gapSteps(doc, "Total");
    const parts = segs.map((s) => gapSteps(doc, s));
    assert.equal(total.total.cents, sum(parts.map((p) => p.total.cents)), `${label} net`);
    assert.equal(segmentDetail(doc, "Total").total.cents, sum(segs.map((s) => segmentDetail(doc, s).total.cents)));
    for (const id of KEYS) {
      const of = (g) => g.steps.find((s) => s.id === id)?.cents ?? 0;
      assert.equal(of(total), sum(parts.map(of)), `${label} ${id}`);
    }
    for (const id of KEYS) {
      const of = (n) => segmentDetail(doc, n).parts.find((p) => p.key === id).cents;
      assert.equal(of("Total"), sum(segs.map(of)), `${label} ${id} (parts)`);
    }
    assert.equal(segmentDetail(doc, "Total").reconciles, true);
  }
});

test("under a what-if, All segments shows the scenario's roll-up and the segments' rows add up to it", () => {
  for (const { label, doc } of docs) {
    const segs = segments(doc);
    for (const [id, sc] of Object.entries(doc.scenario_by_item)) {
      if (!sc?.gap_cents) continue;
      const v = buildView(doc, { active: id });
      const row = (n) => v.rows.find((r) => r.name === n);
      assert.equal(row("Total").gap.cents, -sc.gap_cents.Total, `${label} ${id}`);
      assert.equal(row("Total").gap.cents, sum(segs.map((s) => row(s).gap.cents)), `${label} ${id} sum`);
      assert.equal(row("Total").forecast.cents, sum(segs.map((s) => row(s).forecast.cents)));
      assert.equal(v.headline.gap.cents, row("Total").gap.cents);
    }
  }
});

test("All segments states a rate as the document gives it: plan, evidence and counts match every segment that lists the input, never a blend; the dollars are the segments' sum", () => {
  for (const { label, doc } of docs) {
    const total = segmentDetail(doc, "Total");
    const seen = new Map();
    for (const s of segments(doc)) {
      const d = segmentDetail(doc, s);
      for (const it of [...d.items, ...d.smaller.items]) (seen.get(it.itemId) ?? seen.set(it.itemId, []).get(it.itemId)).push(it);
    }
    const all = [...total.items, ...total.smaller.items];
    assert.equal(all.length, new Set(doc.bridge.Total.assumptions.items.map((i) => i.item_id)).size);
    for (const it of all) {
      const same = seen.get(it.itemId);
      assert.ok(same?.length, `${label} ${it.itemId} is listed by a segment`);
      for (const other of same) {
        assert.deepEqual(
          [it.plan.text, it.evidence.text, it.count],
          [other.plan.text, other.evidence.text, other.count],
          `${label} ${it.itemId}`,
        );
      }
    }
    // the dollars are the one thing that adds: a shared input's company figure is its segments' shares, to the cent
    const raw = (n) => doc.bridge[n].assumptions;
    for (const t of raw("Total").items) {
      const owners = segments(doc).map((n) => raw(n).items.find((i) => i.item_id === t.item_id)).filter(Boolean);
      assert.equal(t.removal_cents, sum(owners.map((i) => i.removal_cents)), `${label} ${t.item_id} removal`);
      assert.equal(t.add_back_cents, sum(owners.map((i) => i.add_back_cents)), `${label} ${t.item_id} add-back`);
    }
    for (const k of ["removal_remainder_cents", "add_back_remainder_cents"]) {
      assert.equal(raw("Total")[k], sum(segments(doc).map((n) => raw(n)[k])), `${label} ${k}`);
    }
  }
});

test("on All segments an assumption row opens its drawer on the owning segment's tab, and segment tabs name no owner", () => {
  for (const { label, doc } of docs) {
    const segs = segments(doc);
    const total = segmentDetail(doc, "Total");
    for (const it of [...total.items, ...total.smaller.items]) {
      assert.ok(segs.includes(it.ownerSegment), `${label} ${it.itemId} owner ${it.ownerSegment}`);
      assert.ok(doc.bridge[it.ownerSegment].assumptions.items.some((i) => i.item_id === it.itemId), "the owner's tab lists it");
      const lane = it.planLane.split(";").find((p) => p.startsWith("segment="));
      if (lane) assert.equal(it.ownerSegment, lane.slice(8));
    }
    for (const s of segs) assert.ok(segmentDetail(doc, s).items.every((i) => i.ownerSegment === null));
    ui.segment = "Total";
    ui.active = null;
    ui.small = true;
    const html = assumptionsHtml(doc);
    ui.small = false;
    const rows = [...html.matchAll(/<button type="button" class="item[^"]*" data-action="item"[^>]*>/g)].map((m) => m[0]);
    assert.ok(rows.length > 0);
    for (const r of rows) assert.match(r, /data-segment="[^"]+"/, r);
    ui.segment = segs[0];
    assert.doesNotMatch(assumptionsHtml(doc), /data-segment=/);
  }
});

test("the item click moves to the owning segment's tab when the row names one", () => {
  const src = readFileSync(new URL("./screen.js", import.meta.url), "utf8");
  const body = src.slice(src.indexOf("  item(el) {"), src.indexOf("  deals(el) {"));
  assert.match(body, /el\.dataset\.segment \? \{ segment: el\.dataset\.segment \} : \{\}/);
});
