/** Run: npm run test:unit (Node's built-in runner, TS via type stripping). */
import { test } from "node:test";
import assert from "node:assert/strict";
import { DINING_SET_ROLES } from "../bundles.ts";
import {
  MAX_SET_PARTS,
  PRODUCT_TYPES,
  SET_TEMPLATES,
  blankComponents,
  componentsForType,
  componentsFromParts,
  describeParts,
  isSet,
  isSetTemplate,
  limitText,
  partLabel,
  prefillDiningComponents,
  setAvailability,
  setPricing,
  setsAvailableText,
  summarizeSet,
  templateOf,
  typeById,
  typeFromParams,
  typeLabel,
  typeOf,
  validateSetInput,
} from "./sets.ts";

const part = (child_id: string, role: string, quantity = "1") => ({ child_id, role, quantity });
const dining = (top = "t", base = "b") => ({
  kind: "set" as const,
  set_template: "dining" as const,
  components: [part(top, "top"), part(base, "base")],
});
const custom = (...components: ReturnType<typeof part>[]) => ({
  kind: "set" as const,
  set_template: null,
  components,
});

test("dining template slots are top then base and match the quote-line roles", () => {
  const roles = SET_TEMPLATES.dining.slots.map((s) => s.role);
  assert.deepEqual(roles, [DINING_SET_ROLES.top, DINING_SET_ROLES.base]);
  assert.deepEqual(SET_TEMPLATES.dining.slots.map((s) => s.kind), ["dining_top", "dining_base"]);
});

test("template and kind guards are closed sets", () => {
  assert.ok(isSetTemplate("dining"));
  for (const v of ["", "Dining", "toString", "__proto__", null, 1]) assert.ok(!isSetTemplate(v));
  assert.equal(templateOf("dining"), "dining");
  assert.equal(templateOf("bogus"), null);
  assert.ok(isSet("set"));
  assert.ok(!isSet("standard") && !isSet(null));
});

test("part labels: dining slots are named, custom roles pass through", () => {
  assert.equal(partLabel("dining", "top"), "Dining Top");
  assert.equal(partLabel("dining", "base"), "Dining Base");
  assert.equal(partLabel(null, "Left chair"), "Left chair");
});

test("product types map to (kind, template) and back", () => {
  assert.deepEqual(PRODUCT_TYPES.map((t) => t.id), ["standard", "dining_base", "dining_top", "dining_set", "custom_set"]);
  for (const t of PRODUCT_TYPES) assert.equal(typeOf(t.kind, t.set_template), t.id);
  assert.equal(typeOf("set", "future-template"), "custom_set");
  assert.equal(typeOf("weird", null), "standard");
  assert.equal(typeById("dining_set").kind, "set");
  assert.equal(typeLabel("set", null), "Custom set");
  assert.equal(typeLabel("standard", null), "Standard product");
});

test("a non-set product must not carry parts or a layout", () => {
  assert.equal(validateSetInput({ kind: "standard", set_template: null, components: [] }), null);
  assert.match(validateSetInput({ kind: "standard", set_template: null, components: [part("x", "Sofa")] }) ?? "", /Only a set/);
  assert.match(validateSetInput({ kind: "dining_top", set_template: "dining", components: [] }) ?? "", /Only a set/);
});

test("a dining set needs exactly one top and one base, quantity 1", () => {
  assert.equal(validateSetInput(dining()), null);
  const missing = { ...dining(), components: [part("t", "top")] };
  assert.match(validateSetInput(missing) ?? "", /exactly one Dining Top and one Dining Base/);
  const twoTops = { ...dining(), components: [part("t", "top"), part("t2", "top")] };
  assert.match(validateSetInput(twoTops) ?? "", /exactly one/);
  const unchosen = { ...dining(), components: [part("", "top"), part("b", "base")] };
  assert.equal(validateSetInput(unchosen), "Choose a product for Dining Top");
  const qty = { ...dining(), components: [part("t", "top", "2"), part("b", "base")] };
  assert.equal(validateSetInput(qty), "Dining Top is always 1 per set");
});

test("a custom set needs two distinct, named, positive-quantity parts", () => {
  assert.equal(validateSetInput(custom(part("a", "Sofa"), part("b", "Chair", "4"))), null);
  assert.equal(validateSetInput(custom(part("a", "Sofa"))), "A set needs at least two parts");
  assert.match(validateSetInput(custom(part("a", "Sofa"), part("a", "Chair"))) ?? "", /only once/);
  assert.match(validateSetInput(custom(part("a", ""), part("b", "Chair"))) ?? "", /Give every part a name/);
  assert.match(validateSetInput(custom(part("a", "Sofa"), part("b", "Chair", "0"))) ?? "", /whole number from 1 to 1000/);
  assert.match(validateSetInput(custom(part("a", "Sofa"), part("b", "Chair", "1.5"))) ?? "", /whole number/);
  assert.match(validateSetInput(custom(part("a", "Sofa"), part("b", "Chair", "1001"))) ?? "", /1 to 1000/);
  assert.equal(validateSetInput(custom(part("a", "Sofa"), part("b", "Chair", "1000"))), null);
  assert.match(validateSetInput(custom(part("a", "Sofa"), part("", "Chair"))) ?? "", /Choose a product for Chair/);
  assert.match(validateSetInput(custom(part("a", "x".repeat(41)), part("b", "Chair"))) ?? "", /at most 40/);
});

test("a set cannot contain itself", () => {
  assert.equal(validateSetInput(dining("self", "b"), "self"), "A set cannot contain itself");
  assert.equal(validateSetInput(dining("t", "b"), "other"), null);
});

test("set price is the paise-exact sum of price × quantity", () => {
  const { total, lineTotals } = setPricing([
    { quantity: 1, price: 25000 },
    { quantity: 1, price: 35000 },
  ]);
  assert.equal(total, 60000);
  assert.deepEqual(lineTotals, [25000, 35000]);

  const floaty = setPricing([
    { quantity: 3, price: 0.1 },
    { quantity: 1, price: 0.2 },
  ]);
  assert.equal(floaty.total, 0.5);
  assert.equal(setPricing([{ quantity: 4, price: 1999.99 }]).total, 7999.96);
});

test("set price is null when any part is unpriced, or there are no parts", () => {
  const partial = setPricing([{ quantity: 1, price: 100 }, { quantity: 1, price: null }]);
  assert.equal(partial.total, null);
  assert.deepEqual(partial.lineTotals, [100, null]);
  assert.equal(setPricing([]).total, null);
});

test("availability is the scarcest part, by whole sets", () => {
  const a = setAvailability([
    { name: "Top", quantity: 1, stock: 5 },
    { name: "Base", quantity: 1, stock: 2 },
  ]);
  assert.deepEqual(a, { sets: 2, limitedBy: ["Base"] });

  const multi = setAvailability([
    { name: "Sofa", quantity: 1, stock: 3 },
    { name: "Chair", quantity: 4, stock: 9 },
  ]);
  assert.deepEqual(multi, { sets: 2, limitedBy: ["Chair"] });

  const level = setAvailability([
    { name: "Top", quantity: 1, stock: 3 },
    { name: "Base", quantity: 1, stock: 3 },
  ]);
  assert.deepEqual(level, { sets: 3, limitedBy: ["Top", "Base"] });
});

test("availability edge cases: hidden stock, no parts, negative stock, inactive part", () => {
  assert.deepEqual(setAvailability([{ name: "A", quantity: 1, stock: null }, { name: "B", quantity: 1, stock: 4 }]), {
    sets: null,
    limitedBy: [],
  });
  assert.deepEqual(setAvailability([]), { sets: 0, limitedBy: [] });
  assert.equal(setAvailability([{ name: "A", quantity: 1, stock: -3 }]).sets, 0);
  const inactive = setAvailability([
    { name: "Top", quantity: 1, stock: 9 },
    { name: "Base", quantity: 1, stock: 9, active: false },
  ]);
  assert.deepEqual(inactive, { sets: 0, limitedBy: ["Base"] });
});

test("limit and availability wording", () => {
  assert.equal(limitText({ sets: 2, limitedBy: ["Dining Base"] }, 2), "Limited by Dining Base");
  assert.equal(limitText({ sets: 3, limitedBy: ["A", "B"] }, 2), "Parts are level");
  assert.equal(limitText({ sets: 0, limitedBy: ["A", "B"] }, 2), "No part is in stock");
  assert.equal(limitText({ sets: 2, limitedBy: ["A", "B"] }, 3), "Limited by A and B");
  assert.equal(limitText({ sets: null, limitedBy: [] }, 2), null);
  assert.equal(setsAvailableText(1), "1 set available");
  assert.equal(setsAvailableText(0), "0 sets available");
  assert.equal(setsAvailableText(4), "4 sets available");
  assert.equal(setsAvailableText(null), null);
});

test("summarizeSet combines price and availability from resolved parts", () => {
  const base = {
    childId: "x", role: "top", quantity: 1, sort: 0, name: "Top", kind: "dining_top" as const, sku: null, category: null,
    description: null, sizes: null, dimensions: null, material: null, finish: null, active: true, primaryMediaId: null,
    price: 100, stock: 2,
  };
  const s = summarizeSet([base, { ...base, role: "base", name: "Base", price: 50, stock: 7 }]);
  assert.equal(s.pricing.total, 150);
  assert.deepEqual(s.availability, { sets: 2, limitedBy: ["Top"] });
});

test("blank and carried-over part rows", () => {
  assert.deepEqual(blankComponents("dining"), [part("", "top"), part("", "base")]);
  assert.equal(blankComponents(null).length, 2);

  const picked = [part("t", "top"), part("b", "base")];
  assert.deepEqual(componentsForType(picked, "dining", "dining"), picked);
  // dining → custom keeps the picks and names the parts after their slot
  assert.deepEqual(componentsForType(picked, "dining", null), [part("t", "Dining Top"), part("b", "Dining Base")]);
  // custom → dining cannot map free-text roles onto slots: start blank
  assert.deepEqual(componentsForType([part("a", "Sofa"), part("c", "Chair")], null, "dining"), blankComponents("dining"));
  // never mutates its input
  assert.deepEqual(picked, [part("t", "top"), part("b", "base")]);
});

test("dining prefill keeps only known products", () => {
  const known = [{ id: "t1" }, { id: "b1" }];
  assert.deepEqual(prefillDiningComponents(known, "t1", "b1"), [part("t1", "top"), part("b1", "base")]);
  assert.deepEqual(prefillDiningComponents(known, "nope", "b1"), [part("", "top"), part("b1", "base")]);
  assert.deepEqual(prefillDiningComponents(known, undefined, null), blankComponents("dining"));
});

test("saved parts become form rows; a dining set follows slot order", () => {
  const parts = [
    { childId: "b", role: "base", quantity: 1 },
    { childId: "t", role: "top", quantity: 1 },
  ];
  assert.deepEqual(componentsFromParts("dining", parts), [part("t", "top"), part("b", "base")]);
  assert.deepEqual(componentsFromParts("dining", []), blankComponents("dining"));
  assert.deepEqual(
    componentsFromParts(null, [{ childId: "a", role: "Sofa", quantity: 2 }]),
    [part("a", "Sofa", "2")],
  );
  assert.equal(componentsFromParts(null, []).length, 2);
});

test("a custom set is capped at MAX_SET_PARTS", () => {
  const many = Array.from({ length: MAX_SET_PARTS + 1 }, (_, i) => part(`c${i}`, `P${i}`));
  assert.match(validateSetInput(custom(...many)) ?? "", /at most 50/);
});

test("link params open a blank form of the right type, never anything else", () => {
  assert.equal(typeFromParams("dining_base", undefined), "dining_base");
  assert.equal(typeFromParams("dining_top", "dining"), "dining_top");
  assert.equal(typeFromParams("set", "dining"), "dining_set");
  assert.equal(typeFromParams("set", undefined), "custom_set");
  assert.equal(typeFromParams(["set", "x"], ["dining"]), "dining_set");
  for (const junk of [undefined, "", "standard", "SET", "dining_set", "admin"]) {
    assert.equal(typeFromParams(junk, "dining"), "standard");
  }
});

test("parts read as one line, with quantity only when above one", () => {
  assert.equal(describeParts([{ name: "Marble Top", quantity: 1 }, { name: "Steel Base", quantity: 1 }]), "Marble Top + Steel Base");
  assert.equal(describeParts([{ name: "Sofa", quantity: 1 }, { name: "Chair", quantity: 4 }]), "Sofa + 4 × Chair");
  assert.equal(describeParts([]), "");
});
