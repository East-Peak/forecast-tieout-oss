// Plan assumptions says on the page, not on hover, where a plan figure and its evidence are measured differently, why a row's dollars
// can point the other way from its figures, and what each part of the gap is.
import { test } from "node:test";
import assert from "node:assert/strict";
import { assumptionsHtml } from "./views.js";
import { gapSteps, overallRows, segmentDetail, unusedView, tiedCents, fmtSignedMillions } from "./model.js";
import { ui } from "./drawer.js";
import { docs, unescape } from "./drawer-sweep.js";

const render = (doc, segment) => {
  Object.assign(ui, { segment, overall: null, active: null, small: true, unused: false });
  const html = assumptionsHtml(doc);
  Object.assign(ui, { segment: null, small: false });
  return html;
};
/** What a reader sees: the text with every tag, and so every hover, taken out. */
const visible = (html) => unescape(html.replace(/<[^>]*>/g, " ")).replace(/\s+/g, " ");
const rowsOf = (html) => html.split(/(?=<button[^>]*class="item cols)/).slice(1).map((r) => visible(r.split("</button>")[0]));
const names = (doc) => Object.keys(doc.grid);
const every = (fn) => docs.forEach(({ label, doc }) => names(doc).forEach((name) => fn(doc, name, `${label} ${name}`)));
const rowModels = (d) => [...d.overall, ...d.items, ...d.smaller.items];

test("a row whose plan and evidence are measured differently names both measures in the row", () => {
  let marked = 0;
  every((doc, name, where) => {
    const rows = rowsOf(render(doc, name));
    const models = rowModels(segmentDetail(doc, name));
    assert.equal(rows.length, models.length, where);
    models.forEach((m, i) => {
      for (const line of m.basis) assert.ok(rows[i].includes(line), `${where} ${m.name}: ${line}`);
      if (!m.notLikeForLike) return;
      marked++;
      assert.ok(rows[i].includes("Different basis"), `${where} ${m.name}`);
      assert.ok(m.basis.length > 0, `${where} ${m.name}: the pill alone says nothing`);
    });
  });
  assert.ok(marked > 100, `${marked}`);
});

test("no row's dollars point against its figures without a line that says why", () => {
  let against = 0;
  every((doc, name, where) => {
    for (const m of rowModels(segmentDetail(doc, name))) {
      if (!m.against) continue;
      against++;
      const why = m.basis.length - (m.notLikeForLike ? 1 : 0); // what the measures are does not say why the dollars differ
      assert.ok(why > 0, `${where} ${m.name} ${m.lane}: ${m.evidence.text} against ${m.plan.text}, ${m.range.text}`);
    }
  });
  assert.ok(against >= 6, `${against}`);
});

test("Six Chairs Mid-Market: less capacity per AE with a higher forecast names the model rule behind it", () => {
  const row = segmentDetail(docs[1].doc, "Mid-Market").items.find((i) => i.metric === "provisional_carrying_capacity_per_ae");
  assert.equal(row.plan.text, "15");
  assert.equal(row.evidence.text, "13.33");
  assert.equal(row.range.text, "+$109K to +$117K");
  assert.deepEqual(row.basis, ["Ramped AEs counted differently", "Model: higher load, slower closes"]);
  // where capacity and dollars point the same way the cause is not claimed
  const smb = rowModels(segmentDetail(docs[2].doc, "SMB")).find((i) => i.metric === "provisional_carrying_capacity_per_ae");
  assert.deepEqual(smb.basis, ["Ramped AEs counted differently"]);
});

test("the overall average deal says its dollars come from the lane estimates, not from its own figures", () => {
  every((doc, name, where) => {
    const row = overallRows(doc, name).find((r) => r.metric === "average_deal");
    assert.equal(row.lane, "full-year forecast", where);
    assert.deepEqual(row.basis, ["Impact from each lane's estimate"], where); // true whichever lanes a filter leaves on show
  });
});

test("the company's overall row names the segments that pull each way where its figures and dollars disagree, and they add up to it", () => {
  const { doc } = docs[1];
  const cycle = (name) => overallRows(doc, name).find((r) => r.metric === "sales_cycle_median");
  const row = cycle("Total");
  assert.equal(row.against, true);
  assert.deepEqual(row.basis, ["Enterprise, Mid-Market up; SMB down"]);
  const segments = names(doc).filter((n) => n !== "Total").map((n) => cycle(n).range);
  assert.equal(segments.reduce((n, r) => n + r.low, 0), row.range.low);
  assert.equal(segments.reduce((n, r) => n + r.high, 0), row.range.high);
});

test("each part of the gap carries its explanation in sight, and the modeled plan says how many plan inputs it never read", () => {
  every((doc, name, where) => {
    const text = visible(render(doc, name));
    const steps = gapSteps(doc, name).steps;
    for (const s of steps) {
      assert.ok(s.note, `${where} ${s.id}`);
      assert.ok(text.includes(s.note), `${where}: ${s.note}`);
    }
    // the document lists an input once for the freeze and once for today; the modeled plan is the freeze run
    const unused = new Set(doc.unused_plan_inputs.filter((u) => u.when === "freeze").map((u) => `${u.metric}|${u.lane}`)).size;
    assert.equal(unusedView(doc).unusedAtFreeze, unused, where);
    if (steps.some((s) => s.id === "plan_never_tied")) assert.ok(text.includes(`${unused} inputs unused at freeze, company-wide`), where);
  });
});

test("the note under the modeled plan carries the two figures its bar is the difference of", () => {
  every((doc, name, where) => {
    const { A, B } = doc.bridge[name].runs;
    const s = gapSteps(doc, name).steps.find((x) => x.id === "plan_never_tied");
    if (s) assert.equal(s.cents, B - A, where);
  });
});

test("no gap row or basis mark on Plan assumptions is explained by a hover alone", () => {
  every((doc, name, where) => {
    const html = render(doc, name);
    assert.doesNotMatch(html, /<span class="pill"[^>]*title=/, where);
    assert.doesNotMatch(html, /<span class="sl"[^>]*title=/, where);
  });
});

test("a screen reader hears what a row shows: its figures, its impact and its lines, and a gap part's note", () => {
  every((doc, name, where) => {
    const html = render(doc, name);
    const names = [...html.matchAll(/<button[^>]*class="item cols[^>]*aria-label="([^"]*)"/g)].map((m) => unescape(m[1]));
    const models = rowModels(segmentDetail(doc, name));
    assert.equal(names.length, models.length, where);
    models.forEach((m, i) => {
      for (const text of [m.name, m.plan.text, m.evidence.text, m.range.text, ...m.basis]) assert.ok(names[i].includes(text), `${where} ${names[i]}: ${text}`);
    });
    const jump = html.match(/data-target="assumption-items"[^>]*aria-label="([^"]*)"/);
    const step = gapSteps(doc, name).steps.find((s) => s.id === "assumptions_not_holding");
    if (jump) for (const text of [step.note, step.text]) assert.ok(unescape(jump[1]).includes(text), `${where} ${text}`);
  });
});

test("the gap's visible parts add up to its visible total, each within a hundredth of its own figure; the cents stay exact", () => {
  const hundredths = (text) => Math.round(Number(text.replace("−", "-").replace(/[+$M]/g, "")) * 100);
  every((doc, name, where) => {
    const { steps, total } = gapSteps(doc, name);
    assert.equal(steps.reduce((n, s) => n + hundredths(s.text), 0), hundredths(total.text), `${where} ${steps.map((s) => s.text)} ${total.text}`);
    assert.equal(steps.reduce((n, s) => n + s.cents, 0), total.cents, where);
    for (const s of steps) assert.ok(Math.abs(hundredths(s.text) - s.cents / 1e6) < 1, `${where} ${s.text} for ${s.cents}`);
  });
});

test("the bridge rounds as the figures print, also at an exact half", () => {
  for (const c of [-500_000, 500_000, 1_500_000, -100_500_000]) assert.deepEqual(tiedCents([c], c).map(fmtSignedMillions), [fmtSignedMillions(c)], String(c));
});
