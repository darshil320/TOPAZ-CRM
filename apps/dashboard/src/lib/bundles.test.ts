/** Run: npm run test:unit (Node's built-in runner, TS via type stripping). */
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  availableSets,
  bundleTotals,
  comboLines,
  expandSetToLines,
  groupLines,
  limitingPart,
  prefillComboLines,
  sumMoney,
  validateBundles,
  withComponentProduct,
} from "./bundles.ts";

const line = (id: string, bundle_id: string | null = null, bundle_role: string | null = null) => ({
  id,
  bundle_id,
  bundle_role,
});

const BASE = {
  id: "p-base", name: "Oslo Base", unit: "nos", hsn: "9403", gst_rate: 18, base_price: 25000,
  kind: "dining_base", sku: "DB-101", dimensions: "30x30", material: "Steel", finish: "Matte black",
};
const TOP = { ...BASE, id: "p-top", name: "Marble Top", base_price: 35000, kind: "dining_top", sku: "DT-201" };

test("groups a base + top into one table at the first line's position", () => {
  const out = groupLines([line("a"), line("t", "b1", "dining_top"), line("x"), line("b", "b1", "dining_base")]);
  assert.deepEqual(out.map((g) => g.kind), ["single", "bundle", "single"]);
  const bundle = out[1];
  assert.ok(bundle.kind === "bundle");
  assert.equal(bundle.base.id, "b");
  assert.equal(bundle.top.id, "t");
});

test("malformed bundles degrade to single lines and never throw", () => {
  const cases = [
    [line("b", "b1", "dining_base")],
    [line("b", "b1", "dining_base"), line("b2", "b1", "dining_base")],
    [line("b", "b1", "dining_base"), line("t", "b1", "dining_top"), line("t2", "b1", "dining_top")],
    [line("b", "b1", "dining_base"), line("t", "b1", "weird")],
    [line("b", null, "dining_base")],
  ];
  for (const lines of cases) {
    const out = groupLines(lines);
    assert.equal(out.length, lines.length);
    assert.ok(out.every((g) => g.kind === "single"));
  }
});

test("two bundles keep their own pairs", () => {
  const out = groupLines([
    line("b1", "x", "dining_base"), line("t1", "x", "dining_top"),
    line("b2", "y", "dining_base"), line("t2", "y", "dining_top"),
  ]);
  assert.equal(out.length, 2);
  assert.ok(out.every((g) => g.kind === "bundle"));
});

test("totals add up exactly in paise", () => {
  const t = bundleTotals({ qty: 1, unitPrice: 25000 }, { qty: 1, unitPrice: 35000 });
  assert.deepEqual(t, { perSet: 60000, baseTotal: 25000, topTotal: 35000, combinedTotal: 60000 });
  const odd = bundleTotals({ qty: 3, unitPrice: 0.1 }, { qty: 3, unitPrice: 0.2 });
  assert.equal(odd.combinedTotal, 0.9); // 0.3 + 0.6, no 0.8999999 drift
  assert.equal(odd.perSet, 0.3);
});

test("totals tolerate junk input", () => {
  const t = bundleTotals({ qty: NaN, unitPrice: 10 }, { qty: 1, unitPrice: -5 });
  assert.equal(t.combinedTotal, 0);
  assert.equal(t.perSet, 10);
});

test("available sets is the scarcer part, floored at zero", () => {
  assert.equal(availableSets(5, 2), 2);
  assert.equal(availableSets(0, 9), 0);
  assert.equal(availableSets(-3, 9), 0);
  assert.equal(limitingPart(5, 2), "dining_top");
  assert.equal(limitingPart(1, 2), "dining_base");
  assert.equal(limitingPart(2, 2), "both");
});

test("a chosen product fills the line from the catalog", () => {
  const [base, top] = comboLines(BASE, TOP, { bundleId: "bid", keys: ["k1", "k2"], qty: "2" });
  assert.equal(base.bundle_role, "dining_base");
  assert.equal(top.bundle_role, "dining_top");
  assert.equal(base.bundle_id, "bid");
  assert.equal(base.description, "Dining Base — Oslo Base (DB-101)");
  assert.equal(top.unit_price, "35000");
  assert.equal(base.qty, "2");
  assert.equal(base.polish, "Matte black");
});

test("an unchosen slot is blank but still linked", () => {
  const [base, top] = comboLines(null, TOP, { bundleId: "bid", keys: ["k1", "k2"] });
  assert.equal(base.product_id, null);
  assert.equal(base.description, "");
  assert.equal(top.product_id, "p-top");
  assert.equal(withComponentProduct(top, "dining_top", null).product_id, null);
});

const part = (role: string, product_id: string | null, qty = "1", bundle_id: string | null = "b1") => ({
  bundle_id, bundle_role: role, product_id, qty,
});

test("validateBundles accepts a complete table and ordinary lines", () => {
  assert.equal(validateBundles([{ qty: "1", product_id: null }]), null);
  assert.equal(validateBundles([part("dining_base", "a"), part("dining_top", "b")]), null);
});

test("validateBundles gives actionable messages", () => {
  assert.match(validateBundles([part("dining_base", "a")])!, /exactly one Dining Base and one Dining Top/);
  assert.match(validateBundles([part("dining_base", null), part("dining_top", "b")])!, /choose a Dining Base/);
  assert.match(validateBundles([part("dining_base", "a"), part("dining_top", null)])!, /choose a Dining Top/);
  assert.match(validateBundles([part("dining_base", "a", "2"), part("dining_top", "b", "3")])!, /quantity must match/);
  assert.match(validateBundles([part("dining_base", "a", "0"), part("dining_top", "b", "0")])!, /greater than 0/);
  assert.match(validateBundles([part("dining_base", "a", "1", null)])!, /incomplete/);
});

test("prefill needs both parts, of the right kinds", () => {
  const seed = { bundleId: "bid", keys: ["k1", "k2"] } as const;
  const options = [BASE, TOP];
  const ok = prefillComboLines(options, "p-base", "p-top", seed);
  assert.ok(ok);
  assert.equal(ok[0].product_id, "p-base");
  assert.equal(ok[1].product_id, "p-top");
  assert.equal(prefillComboLines(options, "p-top", "p-base", seed), null); // swapped kinds
  assert.equal(prefillComboLines(options, "p-base", "nope", seed), null);
  assert.equal(prefillComboLines(options, null, undefined, seed), null);
});

test("sumMoney adds stored line totals without float drift", () => {
  assert.equal(sumMoney("25000.10", 35000.2), 60000.3);
  assert.equal(sumMoney(0.1, 0.2), 0.3);
  assert.equal(sumMoney(null, undefined, "x"), 0);
});

// ─── Sets → quote lines (0057) ───────────────────────────────────────────────

const counter = () => {
  let n = 0;
  return { newKey: () => `k${++n}`, newBundleId: () => `bundle-${n}` };
};
const STD = (id: string, name: string, price: number | null) => ({
  ...BASE, id, name, kind: "standard", sku: null, base_price: price, parts: [], set_template: null,
});
const SET = (set_template: "dining" | null, parts: { child_id: string; role: string; quantity: number }[]) => ({
  ...BASE, id: "set-1", name: "Royal Set", kind: "set", sku: null, base_price: null, set_template, parts,
});

test("a dining set expands into one linked base + top, in base-then-top order", () => {
  const set = SET("dining", [
    { child_id: "p-top", role: "top", quantity: 1 },
    { child_id: "p-base", role: "base", quantity: 1 },
  ]);
  const out = expandSetToLines(set as never, [BASE, TOP] as never, counter());
  assert.ok(out.ok);
  assert.equal(out.lines.length, 2);
  const [base, top] = out.lines;
  assert.equal(base.bundle_role, "dining_base");
  assert.equal(top.bundle_role, "dining_top");
  assert.equal(base.bundle_id, top.bundle_id);
  assert.equal(base.product_id, "p-base");
  assert.equal(top.unit_price, "35000");
});

test("a dining set whose parts are ordinary products still expands (kind is only a hint)", () => {
  const set = SET("dining", [
    { child_id: "s1", role: "top", quantity: 1 },
    { child_id: "s2", role: "base", quantity: 1 },
  ]);
  const out = expandSetToLines(set as never, [STD("s1", "Glass", 9000), STD("s2", "Frame", 4000)] as never, counter());
  assert.ok(out.ok);
  assert.deepEqual(out.lines.map((l) => l.bundle_role), ["dining_base", "dining_top"]);
});

test("a custom set expands into one plain line per part with its quantity and price", () => {
  const set = SET(null, [
    { child_id: "s1", role: "Sofa", quantity: 1 },
    { child_id: "s2", role: "Chair", quantity: 4 },
  ]);
  const out = expandSetToLines(set as never, [STD("s1", "3-seater", 40000), STD("s2", "Arm chair", 6500.5)] as never, counter());
  assert.ok(out.ok);
  assert.deepEqual(out.lines.map((l) => [l.description, l.qty, l.unit_price]), [
    ["Royal Set — 3-seater", "1", "40000"],
    ["Royal Set — Arm chair", "4", "6500.5"],
  ]);
  assert.ok(out.lines.every((l) => l.bundle_id === null && l.bundle_role === null));
  assert.deepEqual(out.lines.map((l) => l.key), ["k1", "k2"]);
  assert.deepEqual(out.lines.map((l) => l.product_id), ["s1", "s2"]);
});

test("expansion is all-or-nothing: missing, unpriced or absent parts give a message", () => {
  const two = [
    { child_id: "s1", role: "Sofa", quantity: 1 },
    { child_id: "gone", role: "Chair", quantity: 2 },
  ];
  const missing = expandSetToLines(SET(null, two) as never, [STD("s1", "Sofa", 1)] as never, counter());
  assert.ok(!missing.ok);
  assert.match(missing.error, /Chair part is inactive or no longer in the catalog/);

  const unpriced = expandSetToLines(SET(null, two) as never, [STD("s1", "Sofa", 1), STD("gone", "Chair", null)] as never, counter());
  assert.ok(!unpriced.ok);
  assert.match(unpriced.error, /"Chair" \(part of Royal Set\) has no price/);

  const empty = expandSetToLines(SET("dining", []) as never, [] as never, counter());
  assert.ok(!empty.ok);
  assert.match(empty.error, /no parts yet/);

  const noBase = SET("dining", [
    { child_id: "p-top", role: "top", quantity: 1 },
    { child_id: "p-top", role: "top", quantity: 1 },
  ]);
  const lopsided = expandSetToLines(noBase as never, [TOP] as never, counter());
  assert.ok(!lopsided.ok);
  assert.match(lopsided.error, /missing its top or its base/);
});

test("a dining set with a stray third part is refused instead of silently dropping it", () => {
  const malformed = SET("dining", [
    { child_id: "p-top", role: "top", quantity: 1 },
    { child_id: "p-base", role: "base", quantity: 1 },
    { child_id: "s1", role: "chair", quantity: 4 },
  ]);
  const out = expandSetToLines(malformed as never, [BASE, TOP, STD("s1", "Chair", 5000)] as never, counter());
  assert.ok(!out.ok);
  assert.match(out.error, /exactly one top and one base/);
});
