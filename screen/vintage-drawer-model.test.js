// The Forecast by vintage drawer's view model: one vintage's four parts by segment, and its revision from the one before.
import { test } from "node:test";
import assert from "node:assert/strict";
import { docs } from "./drawer-sweep.js";
import { vintageView } from "./vintage-drawer-model.js";
import { vintageSeries } from "./vintage-model.js";
import { drawerFor } from "./overview-model.js";
import { fmtMillions, fmtSignedMillions, fmtSignedThousands } from "./model.js";

const sum = (xs) => xs.reduce((a, b) => a + b, 0);
const PARTS = [["Booked", "booked_cents"], ["Open deals", "open_deals_cents"], ["Lost deals reopening", "lost_reopening_cents"], ["Future pipeline", "future_pipeline_cents"]];

for (const { label, doc } of docs) {
  const vintages = doc.forecast_vintages.vintages;
  const names = Object.keys(vintages[0].segments);

  test(`${label}: every vintage's composition adds up across segments and down the parts, to the cent`, () => {
    for (const x of vintages) {
      const v = vintageView(doc, x.as_of);
      const c = v.composition;
      for (const row of [...c.rows, c.total]) assert.equal(sum(row.cells.slice(1).map((k) => k.cents)), row.cells[0].cents, `${x.as_of} ${row.label} across`);
      for (let k = 0; k <= names.length; k++) assert.equal(sum(c.rows.map((r) => r.cells[k].cents)), c.total.cells[k].cents, `${x.as_of} column ${k} down`);
      assert.equal(c.total.cells[0].cents, x.total.forecast_cents);
    }
  });

  test(`${label}: a vintage's revision adds up the same way, and its total is the revision the card prints`, () => {
    const cols = vintageSeries(doc).columns;
    for (const [i, x] of vintages.entries()) {
      const r = vintageView(doc, x.as_of).revision;
      if (i === 0) {
        assert.equal(r, null, "the plan freeze has no prior vintage");
        continue;
      }
      for (const row of [...r.rows, r.total]) assert.equal(sum(row.cells.slice(1).map((k) => k.cents)), row.cells[0].cents);
      for (let k = 0; k <= names.length; k++) assert.equal(sum(r.rows.map((q) => q.cells[k].cents)), r.total.cells[k].cents);
      assert.equal(r.total.cells[0].cents, cols[i].revision.cents);
      assert.equal(r.total.cells[0].text, cols[i].revision.text);
      assert.equal(r.total.cells[0].tone, cols[i].revision.tone);
    }
  });
}

const { doc } = docs[0];
const vintages = doc.forecast_vintages.vintages;

test("the header names the column, the full-year forecast and its signed difference to plan", () => {
  const first = vintageView(doc, vintages[0].as_of);
  assert.equal(first.title, "Plan freeze");
  assert.match(first.subtitle, /^Full year, as run Jan 24, 2025$/);
  const x = vintages[3];
  const v = vintageView(doc, x.as_of);
  const diff = x.total.forecast_cents - x.total.target_cents;
  assert.equal(v.title, "Apr 30");
  assert.deepEqual(v.figures.map((f) => [f.label, f.text, f.note, f.tone, f.cents]), [
    ["Forecast", fmtMillions(x.total.forecast_cents), `Plan ${fmtMillions(x.total.target_cents)}`, "", x.total.forecast_cents],
    ["Against plan", fmtSignedMillions(diff), "", diff < 0 ? "behind" : diff > 0 ? "ahead" : "on", diff],
  ]);
});

test("composition has a row per part in the chart's stack order and a Total row, Total column first then each segment in document order", () => {
  const c = vintageView(doc, vintages[2].as_of).composition;
  assert.equal(c.title, "Composition");
  assert.deepEqual(c.columns.map((k) => k.label), ["Total", ...Object.keys(vintages[2].segments)]);
  assert.deepEqual(c.rows.map((r) => r.label), PARTS.map(([name]) => name));
  assert.equal(c.total.label, "Total");
  for (const [i, [, key]] of PARTS.entries()) {
    assert.equal(c.rows[i].cells[0].cents, vintages[2].total[key]);
    assert.deepEqual(c.rows[i].cells.slice(1).map((k) => k.cents), Object.values(vintages[2].segments).map((s) => s[key]));
  }
});

test("a part's swatch is the color the chart draws it in; amounts are thousands under $100K and millions above", () => {
  const d = structuredClone(doc);
  const seg = d.forecast_vintages.vintages[2].segments.SMB;
  seg.lost_reopening_cents = 4_000_000;
  const c = vintageView(d, d.forecast_vintages.vintages[2].as_of).composition;
  const col = vintageSeries(d).columns[2];
  assert.deepEqual(c.rows.map((r) => r.color), col.parts.map((p) => p.color));
  assert.equal(c.rows[2].cells[3].text, "$40K");
  assert.match(c.rows[0].cells[0].text, /^\$\d+\.\d\dM$/);
  assert.ok(c.rows.flatMap((r) => r.cells).every((k) => !k.text.includes("$0.00M")));
});

test("the revision is this vintage less the one before, signed and toned, titled with the prior date", () => {
  const r = vintageView(doc, vintages[3].as_of).revision;
  assert.equal(r.title, `Revision since Mar 31`);
  const now = vintages[3].segments.Enterprise;
  const was = vintages[2].segments.Enterprise;
  const cell = r.rows[0].cells[1];
  assert.equal(cell.cents, now.booked_cents - was.booked_cents);
  assert.equal(cell.text, fmtSignedThousands(cell.cents));
  assert.equal(cell.tone, cell.cents < 0 ? "behind" : cell.cents > 0 ? "ahead" : "neutral");
  assert.equal(vintageView(doc, vintages[1].as_of).revision.title, "Revision since Jan 24");
});

test("a complete vintage has no incomplete line and no neighbor gap; an incomplete one says so with the lane count and has no revision", () => {
  assert.deepEqual(vintageView(doc, vintages[3].as_of).notes, []);
  const d = structuredClone(doc);
  const x = d.forecast_vintages.vintages[3];
  x.complete = false;
  x.lanes_without_future = ["segment=SMB;source=Paid", "segment=SMB;source=Events"];
  const v = vintageView(d, x.as_of);
  assert.deepEqual(v.notes, ["2 lanes have no future-production estimate at this date"]);
  assert.equal(v.revision, null);
  x.lanes_without_future = ["segment=SMB;source=Paid"];
  assert.deepEqual(vintageView(d, x.as_of).notes, ["1 lane has no future-production estimate at this date"]);
  x.lanes_without_future = [];
  assert.deepEqual(vintageView(d, x.as_of).notes, ["Some lanes have no future-production estimate at this date"]);
});

test("the vintage after an incomplete one is not compared with it, and says so", () => {
  const d = structuredClone(doc);
  d.forecast_vintages.vintages[3].complete = false;
  const v = vintageView(d, d.forecast_vintages.vintages[4].as_of);
  assert.equal(v.revision, null);
  assert.deepEqual(v.notes, ["Not compared with Apr 30: it has lanes with no future-production estimate"]);
});

test("neighbors are the vintage before and after, by the card's own labels", () => {
  assert.deepEqual(vintageView(doc, vintages[0].as_of).neighbors.map((n) => [n.id, n.label]), [[`vintage:${vintages[1].as_of}`, "Feb 28"]]);
  assert.deepEqual(vintageView(doc, vintages[2].as_of).neighbors.map((n) => [n.id, n.label]), [[`vintage:${vintages[1].as_of}`, "Feb 28"], [`vintage:${vintages[3].as_of}`, "Apr 30"]]);
  assert.deepEqual(vintageView(doc, vintages[1].as_of).neighbors[0].label, "Plan freeze");
});

test("an unknown date has no view, and the Overview's drawer lookup finds a vintage by its column id", () => {
  assert.equal(vintageView(doc, "2020-01-01"), null);
  const model = drawerFor(doc, vintageSeries(doc).columns[3].id);
  assert.equal(model.kind, "vintage");
  assert.equal(model.title, "Apr 30");
  assert.equal(model.boxes.length, 2);
  assert.equal(model.method.length, 1);
  assert.ok(model.method[0].startsWith("Each vintage is the forecast as it would have run on its date") && model.method[0].endsWith("the parts are composition, not a cause."), "the basis's first sentence, which the drawer's disclosure can hold");
  assert.equal(drawerFor(doc, "vintage:2020-01-01"), null);
});
