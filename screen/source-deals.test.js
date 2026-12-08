// An assumption drawer's By source rows open the deals behind them, as the Won / Lost / Unresolved counts do.
import { test } from "node:test";
import assert from "node:assert/strict";
import { docs } from "./drawer-sweep.js";
import { ui, drawerModel, drawerHtml } from "./drawer.js";
import { outcomeDeals } from "./outcome-deals-model.js";

const winRateItems = (doc) => Object.keys(doc.evidence_by_item).filter((id) => id.startsWith("win_rate") && doc.evidence_by_item[id].by_source_lane?.every((s) => s.lost !== undefined));
const open = (doc, id, state = {}) => {
  Object.assign(ui, { outcome: null, outcomeAll: false, outcomeSource: null, ...state });
  const drawer = { kind: "item", id };
  const model = drawerModel(doc, doc.funnel, drawer, {});
  const html = drawerHtml(drawer, model);
  Object.assign(ui, { outcome: null, outcomeAll: false, outcomeSource: null });
  return { model, html };
};

test("each source row's counts equal the registry's deals of that source's lane, on every win-rate drawer of every company", () => {
  let rows = 0;
  for (const { label, doc } of docs) {
    for (const id of winRateItems(doc)) {
      for (const s of open(doc, id).model.sources) {
        const o = outcomeDeals(doc, [s.lane], { selected: "won" });
        const got = Object.fromEntries(o.parts.map((p) => [p.key, p.count]));
        assert.deepEqual({ won: got.won ?? 0, lost: got.lost ?? 0, unresolved: got.unresolved ?? 0 }, { won: s.won, lost: s.lost, unresolved: s.unresolved }, `${label} ${id} ${s.lane}`);
        rows++;
      }
    }
  }
  assert.ok(rows > 40, `${rows} rows`);
});

test("a source row is a button; pressed, the outcome counts and the deals table are that source's alone", () => {
  const { doc } = docs[0];
  const id = winRateItems(doc)[0];
  const model = open(doc, id).model;
  const s = model.sources.find((x) => x.won > 0);
  const closed = open(doc, id).html;
  assert.match(closed, new RegExp(`<button type="button" class="srcrow" data-action="source" data-lane="${s.lane}"[^>]*aria-pressed="false"`));
  const html = open(doc, id, { outcomeSource: s.lane, outcome: "won" }).html;
  assert.match(html, new RegExp(`data-lane="${s.lane}"[^>]*aria-pressed="true"`));
  assert.match(html, new RegExp(`data-value="won"[^>]*aria-pressed="true"><i class="swatch won"></i>Won <b>${s.won}</b>`));
  const rows = [...html.matchAll(/data-action="deal"/g)].length;
  assert.equal(rows, Math.min(s.won, 10));
  assert.match(html, new RegExp(`${Math.min(s.won, 10)} of ${s.won}, largest first`));
});

test("an unknown or stale source lane changes nothing", () => {
  const { doc } = docs[0];
  const id = winRateItems(doc)[0];
  assert.equal(open(doc, id, { outcomeSource: "segment=Nowhere;source=None", outcome: "won" }).html, open(doc, id, { outcome: "won" }).html);
});

test("a drawer with no outcomes (no lost deals recorded) keeps its source rows plain", () => {
  for (const { doc } of docs) {
    for (const [id, ev] of Object.entries(doc.evidence_by_item)) {
      if (!ev.by_source_lane?.length || ev.by_source_lane.every((s) => s.lost !== undefined) && id.startsWith("win_rate")) continue;
      const { html } = open(doc, id);
      assert.doesNotMatch(html, /data-action="source"/, id);
    }
  }
});
