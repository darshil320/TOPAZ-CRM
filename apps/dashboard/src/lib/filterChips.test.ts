import { test } from "node:test";
import assert from "node:assert/strict";
import { appliedFilters, visibleFilters } from "./filterChips.ts";

const opts = (...ids: string[]) => ids.map((id) => ({ id, label: id.toUpperCase() }));
const f = (param: string, ...ids: string[]) => ({ param, allLabel: `All ${param}`, options: opts(...ids) });

test("visibleFilters drops dropdowns with fewer than two options, keeps order", () => {
  const out = visibleFilters(f("cat", "a", "b"), [f("loc", "x"), f("kind", "s", "t"), f("none")]);
  assert.deepEqual(out.map((x) => x.param), ["cat", "kind"]);
});

test("visibleFilters does not mutate its inputs", () => {
  const extras = [f("loc", "x", "y")];
  visibleFilters(f("cat", "a"), extras);
  assert.equal(extras.length, 1);
});

test("appliedFilters labels each set param with its option label", () => {
  const filters = [f("cat", "sofa", "bed"), f("loc", "g", "b")];
  const params: Record<string, string> = { cat: "bed", loc: "g" };
  assert.deepEqual(appliedFilters(filters, (p) => params[p] ?? null), [
    { param: "cat", label: "BED" },
    { param: "loc", label: "G" },
  ]);
});

test("appliedFilters skips empty and missing params", () => {
  const filters = [f("cat", "a", "b"), f("loc", "x", "y")];
  assert.deepEqual(appliedFilters(filters, (p) => (p === "cat" ? "" : null)), []);
});

test("appliedFilters falls back to the raw value for an unknown option", () => {
  const filters = [f("cat", "a", "b")];
  assert.deepEqual(appliedFilters(filters, () => "legacy"), [{ param: "cat", label: "legacy" }]);
});
