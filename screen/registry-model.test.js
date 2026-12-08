// The deal registry, indexed once per document load.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { registryIndex, registryDeal } from "./registry-model.js";

const at = (f) => new URL(`./data/${f}`, import.meta.url);
const docs = JSON.parse(readFileSync(at("companies.json"))).map((c) => ({ label: c.label, doc: JSON.parse(readFileSync(at(c.file))) }));

test("every registry deal is found by its id and by the hash's lower-case word", () => {
  for (const { label, doc } of docs) {
    for (const row of doc.deal_registry.deals) {
      const d = registryDeal(doc, row[0]);
      assert.equal(d?.id, row[0], `${label} ${row[0]}`);
      assert.equal(d.stage, row[3]);
      assert.equal(d.images.length, row[11].length);
    }
    assert.equal(registryDeal(doc, doc.deal_registry.deals[0][0].toLowerCase()).id, doc.deal_registry.deals[0][0]);
    assert.equal(registryDeal(doc, "nosuchdeal"), null);
  }
});

test("the index is built once per document and the deals are not scanned again", () => {
  const { doc } = docs[0];
  const fresh = { deal_registry: { ...doc.deal_registry } };
  let reads = 0;
  fresh.deal_registry.deals = new Proxy(doc.deal_registry.deals, {
    get(target, key, receiver) {
      if (key !== "length") reads += 1;
      return Reflect.get(target, key, receiver);
    },
  });
  const first = registryIndex(fresh);
  assert.ok(reads > 0, "the first call reads the deals");
  reads = 0;
  for (const row of doc.deal_registry.deals.slice(0, 200)) registryDeal(fresh, row[0]);
  assert.equal(registryIndex(fresh), first);
  assert.equal(reads, 0, "later lookups read none of the deals");
});

test("the index is lazy: nothing is read until a deal is asked for", () => {
  const { doc } = docs[0];
  let reads = 0;
  const fresh = { deal_registry: { ...doc.deal_registry, deals: new Proxy(doc.deal_registry.deals, { get: (t, k, r) => (reads++, Reflect.get(t, k, r)) }) } };
  assert.equal(reads, 0);
  registryDeal(fresh, "x");
  assert.ok(reads > 0);
});

test("a document with no registry has an empty index", () => {
  assert.equal(registryDeal({}, "006SY0000000034"), null);
});
