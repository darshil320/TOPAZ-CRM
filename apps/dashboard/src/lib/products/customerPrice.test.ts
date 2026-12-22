/** Run: npm run test:unit (Node's built-in runner, TS via type stripping). */
import { test } from "node:test";
import assert from "node:assert/strict";
import { customerPricing, inclGst } from "./customerPrice.ts";

const sofa = { base_price: 42000, gst_rate: 18, offer_price: null, parts: [] };

test("incl. GST is rounded to paise", () => {
  assert.equal(inclGst(42000, 18), 49560);
  assert.equal(inclGst(999.99, 12), 1119.99);
  assert.equal(inclGst(null, 18), null);
  assert.equal(inclGst(100, null), null);
});

test("a plain product shows its price incl. GST with the breakdown", () => {
  const p = customerPricing(sofa);
  assert.deepEqual(
    { regular: p.regular, base: p.base, gstRate: p.gstRate, offer: p.offer, saving: p.saving },
    { regular: 49560, base: 42000, gstRate: 18, offer: null, saving: null },
  );
});

test("an offer below the regular price shows the saving, never overstated", () => {
  const p = customerPricing({ ...sofa, offer_price: 44999 });
  assert.equal(p.offer, 44999);
  assert.deepEqual(p.saving, { amount: 4561, percent: 9 }); // 9.2% → 9, not 10
});

test("an offer at or above the regular price shows no saving", () => {
  assert.equal(customerPricing({ ...sofa, offer_price: 49560 }).saving, null);
  assert.equal(customerPricing({ ...sofa, offer_price: 60000 }).saving, null);
});

test("a product with no price is 'on request', but may still have an offer", () => {
  const p = customerPricing({ base_price: null, gst_rate: 18, offer_price: 30000, parts: [] });
  assert.equal(p.regular, null);
  assert.equal(p.offer, 30000);
  assert.equal(p.saving, null);
});

const top = { role: "top", quantity: 1, base_price: 35000, gst_rate: 18 };
const base = { role: "base", quantity: 1, base_price: 25000, gst_rate: 12 };

test("a set is priced by its parts (each incl. its own GST, times quantity)", () => {
  const p = customerPricing({ base_price: null, gst_rate: null, offer_price: null, parts: [top, { ...base, quantity: 2 }] });
  assert.equal(p.regular, 41300 + 2 * 28000);
  assert.equal(p.base, 35000 + 2 * 25000);
  assert.equal(p.gstRate, null, "mixed rates: no single GST rate to show");
  assert.deepEqual(p.parts.map((x) => x.lineTotal), [41300, 56000]);
});

test("a set whose parts share one GST rate shows it", () => {
  const p = customerPricing({ base_price: null, gst_rate: null, offer_price: null, parts: [top, { ...base, gst_rate: 18 }] });
  assert.equal(p.gstRate, 18);
});

test("a set with an unpriced part has no total, but its offer still shows", () => {
  const p = customerPricing({ base_price: null, gst_rate: null, offer_price: 60000, parts: [top, { ...base, base_price: null }] });
  assert.equal(p.regular, null);
  assert.equal(p.offer, 60000);
  assert.equal(p.parts[1].lineTotal, null);
});

test("a set offer saves against the parts total", () => {
  const p = customerPricing({ base_price: null, gst_rate: null, offer_price: 60000, parts: [top, base] });
  assert.deepEqual(p.saving, { amount: 9300, percent: 13 });
});

test("a set with a hidden (deactivated) part is 'on request' — its visible parts do not add up", () => {
  const p = customerPricing({ base_price: null, gst_rate: null, offer_price: 60000, parts: [base], parts_complete: false });
  assert.equal(p.regular, null);
  assert.equal(p.base, null);
  assert.equal(p.saving, null);
  assert.equal(p.offer, 60000, "an offer the owner set for the whole set still shows");
  assert.equal(p.parts[0].lineTotal, 28000, "each visible part still shows its own price");
});
