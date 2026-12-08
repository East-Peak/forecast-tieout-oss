import { test } from "node:test";
import assert from "node:assert/strict";
import { docs } from "./drawer-sweep.js";
import { vintageSeries } from "./vintage-model.js";
import { forecastWalk } from "./overview-model.js";
import { fmtMillions, fmtSignedThousands } from "./model.js";

const sum = (xs) => xs.reduce((a, b) => a + b, 0);
const headlineForecast = (doc) => doc.funnel.rows.find((r) => r.level === "total").cells.bookings.forecast;
const clone = (doc) => JSON.parse(JSON.stringify(doc));

for (const { label, doc } of docs) {
  test(`${label}: one column per vintage, the plan freeze first, each month end labeled by its date`, () => {
    const v = vintageSeries(doc);
    const dates = doc.forecast_vintages.vintages.map((x) => x.as_of);
    assert.equal(v.columns.length, dates.length);
    assert.equal(v.columns[0].label, "Plan freeze");
    assert.deepEqual(v.columns.map((c) => c.asOf), dates);
    assert.match(v.columns[1].label, /^[A-Z][a-z]{2} \d{1,2}$/);
    assert.ok(v.columns.at(-1).label !== "Plan freeze");
  });

  test(`${label}: each column's four parts add up to its total, to the cent`, () => {
    const v = vintageSeries(doc);
    for (const [i, c] of v.columns.entries()) {
      const raw = doc.forecast_vintages.vintages[i].total;
      assert.deepEqual(c.parts.map((p) => p.label), ["Booked", "Open deals", "Lost deals reopening", "Future pipeline"]);
      assert.equal(sum(c.parts.map((p) => p.cents)), c.cents, c.label);
      assert.equal(c.cents, raw.forecast_cents, c.label);
    }
  });

  test(`${label}: parts are stacked from the axis up on one scale, the tallest column leaves room for its label`, () => {
    const v = vintageSeries(doc);
    for (const c of v.columns) {
      let level = 0;
      for (const p of c.parts) {
        assert.ok(Math.abs(p.bottom - level) < 0.02, `${c.label} ${p.label} starts where the part below ends`);
        level += p.height;
      }
      assert.ok(level <= 100, `${c.label} fits the box`);
      assert.ok(Math.abs(c.top - level) < 0.05, `${c.label}: the label sits on the top of the stack`);
    }
    const tallest = Math.max(...v.columns.map((c) => c.top), v.plan.bottom);
    assert.ok(tallest < 100 && tallest > 80, `tallest ${tallest}`);
  });

  test(`${label}: the part colors are the Forecast composition chart's own`, () => {
    const v = vintageSeries(doc);
    const walk = forecastWalk(doc).columns;
    const by = (id) => walk.find((c) => c.id === id).color;
    assert.deepEqual(v.columns[0].parts.map((p) => p.color), [by("booked"), by("open"), by("reopen"), by("new")]);
    assert.deepEqual(v.legend.map((l) => l.label), ["Booked", "Open deals", "Lost deals reopening", "Future pipeline"]);
  });

  test(`${label}: revisions are the change in total from the previous vintage and sum to last minus first`, () => {
    const v = vintageSeries(doc);
    assert.equal(v.columns[0].revision, null);
    for (const [i, c] of v.columns.entries()) {
      if (i === 0) continue;
      assert.equal(c.revision.cents, v.columns[i].cents - v.columns[i - 1].cents, c.label);
      assert.equal(c.revision.text, fmtSignedThousands(c.revision.cents));
      assert.equal(c.revision.tone, c.revision.cents < 0 ? "behind" : c.revision.cents > 0 ? "ahead" : "neutral");
    }
    const net = sum(v.columns.map((c) => c.revision?.cents ?? 0));
    assert.equal(net, v.columns.at(-1).cents - v.columns[0].cents);
    assert.equal(v.net.cents, net);
    assert.equal(v.net.text, fmtSignedThousands(net));
    assert.equal(v.footer, `Net revision since plan freeze ${fmtSignedThousands(net)}`);
  });

  test(`${label}: the last vintage's total is the Overview's headline forecast, and the plan line is the plan`, () => {
    const v = vintageSeries(doc);
    assert.equal(v.columns.at(-1).cents, headlineForecast(doc));
    assert.equal(v.plan.cents, doc.grid.Total.target_cents);
    assert.equal(v.plan.text, `Plan ${fmtMillions(doc.grid.Total.target_cents)}`);
  });

  test(`${label}: each column's tip names its label and all four parts, its aria label the total`, () => {
    const v = vintageSeries(doc);
    for (const c of v.columns) {
      assert.ok(c.tip.startsWith(`${c.label}: `), c.label);
      assert.ok(c.aria.includes(fmtMillions(c.cents)), c.label);
      for (const p of c.parts) assert.ok(c.tip.includes(`${p.label} ${fmtMillions(p.cents)}`), `${c.label} ${p.label}`);
      assert.ok(c.aria.includes(c.label));
    }
  });

  test(`${label}: a vintage marked incomplete is muted and left out of the revisions on both sides`, () => {
    const d = clone(doc);
    const at = 3;
    d.forecast_vintages.vintages[at].complete = false;
    d.forecast_vintages.vintages[at].lanes_without_future = ["segment=SMB;source=Paid"];
    const v = vintageSeries(d);
    assert.equal(v.columns[at].muted, true);
    assert.equal(v.columns[at].revision, null);
    assert.equal(v.columns[at + 1].revision, null, "the next one has no complete vintage before it");
    assert.equal(v.columns[at - 1].muted, false);
    assert.ok(v.columns[at - 1].revision, "the one before still has its revision");
    assert.equal(v.excluded, 1);
    assert.equal(v.net.cents, sum(v.columns.map((c) => c.revision?.cents ?? 0)));
    assert.match(v.footer, /1 vintage not compared/);
    assert.match(v.columns[at].tip, /not comparable/);
  });
}

test("two incomplete vintages are counted in the footer; none leaves the footer to the net revision alone", () => {
  const d = clone(docs[0].doc);
  d.forecast_vintages.vintages[2].complete = false;
  d.forecast_vintages.vintages[4].complete = false;
  assert.match(vintageSeries(d).footer, /2 vintages not compared/);
  assert.doesNotMatch(vintageSeries(docs[0].doc).footer, /not compared/);
});

test("a document with no vintages has no series", () => {
  const d = clone(docs[0].doc);
  delete d.forecast_vintages;
  assert.equal(vintageSeries(d), null);
});

test("the method is the document's own basis, as product text", () => {
  const v = vintageSeries(docs[0].doc);
  assert.equal(v.method.length, 1);
  assert.ok(v.method[0].startsWith("Each vintage is the forecast as it would have run on its date"));
  assert.ok(v.method[0].endsWith("."));
});
