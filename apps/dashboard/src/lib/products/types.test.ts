/** Run: npm run test:unit (Node's built-in runner, TS via type stripping). */
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  DINING_LOW_STOCK_THRESHOLD,
  isDiningComponent,
  isProductKind,
  stockLevel,
} from "./types.ts";

test("stock level bands follow the low-stock threshold", () => {
  assert.equal(stockLevel(0), "out");
  assert.equal(stockLevel(-1), "out");
  assert.equal(stockLevel(1), "low");
  assert.equal(stockLevel(DINING_LOW_STOCK_THRESHOLD), "low");
  assert.equal(stockLevel(DINING_LOW_STOCK_THRESHOLD + 1), "ok");
});

test("product kinds are a closed set", () => {
  for (const k of ["standard", "dining_base", "dining_top", "set"]) assert.ok(isProductKind(k));
  for (const k of ["", "dining", "DINING_BASE", null, 3]) assert.ok(!isProductKind(k));
  assert.ok(isDiningComponent("dining_top"));
  assert.ok(!isDiningComponent("standard"));
  assert.ok(!isDiningComponent(null));
});
