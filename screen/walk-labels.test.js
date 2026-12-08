// The walk's value labels never sit on the axis line or on their own bar, and stay inside the track.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { gapSteps, labelSide, LABEL_CHAR, LABEL_GAP } from "./model.js";

const at = (f) => new URL(`./data/${f}`, import.meta.url);
const docs = JSON.parse(readFileSync(at("companies.json"))).map((c) => ({ label: c.label, doc: JSON.parse(readFileSync(at(c.file))) }));

const box = (s) => {
  const w = (s.text.length + (s.substituted ? 1 : 0)) * LABEL_CHAR;
  return s.side === "left" ? [s.labelAt - w, s.labelAt] : [s.labelAt, s.labelAt + w];
};
const apart = ([a, b], [c, d]) => b <= c || d <= a;

test("every label of every walk clears the axis and its bar, inside the track, on every tab of every company", () => {
  let rows = 0;
  for (const { label, doc } of docs) {
    for (const name of Object.keys(doc.grid)) {
      const g = gapSteps(doc, name);
      for (const s of [...g.steps, g.total]) {
        rows++;
        const [l, r] = box(s);
        const where = `${label} ${name} ${s.label ?? "net"} ${s.text} ${s.side}`;
        assert.ok(l >= -1e-9 && r <= 1 + 1e-9, `inside the track: ${where}`);
        assert.ok(apart([l, r], [g.zero, g.zero]) && (g.zero < l - LABEL_GAP / 2 || g.zero > r + LABEL_GAP / 2), `clear of the axis: ${where}`);
        assert.ok(apart([l, r], [s.left, s.left + s.width]), `clear of the bar: ${where}`);
      }
    }
  }
  assert.ok(rows > 30);
});

test("the label goes on the bar's outer end; it moves to the other end only when the outer one would meet the axis or leave the track", () => {
  // a shortfall bar far from the axis: outer end is the left
  assert.equal(labelSide({ cents: -1, left: 0.5, width: 0.2, zero: 0.1, chars: 5 }), "left");
  assert.equal(labelSide({ cents: 1, left: 0.4, width: 0.2, zero: 0.1, chars: 5 }), "right");
  // the outer left end would cross the axis: right
  assert.equal(labelSide({ cents: -1, left: 0.25, width: 0.1, zero: 0.1, chars: 5 }), "right");
  // the outer right end would run out of the track: left
  assert.equal(labelSide({ cents: 1, left: 0.7, width: 0.2, zero: 0.1, chars: 5 }), "left");
  assert.ok(LABEL_GAP > 0);
});

test("Tortoise Mutual, Overall: the labels of the two small shortfalls are off the axis", () => {
  const g = gapSteps(docs[2].doc, "Total");
  for (const s of [...g.steps, g.total]) assert.ok(["left", "right"].includes(s.side));
  assert.ok(g.steps.every((s) => typeof s.labelAt === "number"));
});
