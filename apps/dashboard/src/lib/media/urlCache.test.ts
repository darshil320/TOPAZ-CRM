/** Run: npm run test:unit (Node's built-in runner, TS via type stripping). */
import { test } from "node:test";
import assert from "node:assert/strict";
import { MediaUrlCache, splitCached } from "./urlCache.ts";

const url = (id: string) => ({ url: `https://signed/${id}`, is_thumb: true });

function clock(start = 0) {
  const t = { now: start };
  return { t, now: () => t.now };
}

test("a stored url is returned until it expires", () => {
  const { t, now } = clock();
  const c = new MediaUrlCache({ ttlMs: 1000, maxEntries: 10, now });
  c.set("u1", true, "m1", url("m1"));
  t.now = 999;
  assert.deepEqual(c.get("u1", true, "m1"), url("m1"));
  t.now = 1000;
  assert.equal(c.get("u1", true, "m1"), null);
});

test("entries are scoped per user: one person's url is never served to another", () => {
  const c = new MediaUrlCache({ ttlMs: 1000, maxEntries: 10, now: () => 0 });
  c.set("alice", true, "m1", url("m1"));
  assert.equal(c.get("bob", true, "m1"), null);
});

test("thumb and full-size are different entries", () => {
  const c = new MediaUrlCache({ ttlMs: 1000, maxEntries: 10, now: () => 0 });
  c.set("u", true, "m1", url("thumb"));
  assert.equal(c.get("u", false, "m1"), null);
});

test("it is bounded: the oldest entry is evicted first", () => {
  const c = new MediaUrlCache({ ttlMs: 1000, maxEntries: 2, now: () => 0 });
  c.set("u", true, "a", url("a"));
  c.set("u", true, "b", url("b"));
  c.set("u", true, "c", url("c"));
  assert.equal(c.get("u", true, "a"), null);
  assert.deepEqual(c.get("u", true, "c"), url("c"));
});

test("a zero ttl disables the cache", () => {
  const c = new MediaUrlCache({ ttlMs: 0, maxEntries: 10, now: () => 0 });
  c.set("u", true, "a", url("a"));
  assert.equal(c.get("u", true, "a"), null);
});

test("splitCached separates hits from the ids still to fetch, in order, without duplicates", () => {
  const c = new MediaUrlCache({ ttlMs: 1000, maxEntries: 10, now: () => 0 });
  c.set("u", true, "a", url("a"));
  const { hits, missing } = splitCached(c, "u", true, ["b", "a", "b", "c"]);
  assert.deepEqual(hits, { a: url("a") });
  assert.deepEqual(missing, ["b", "c"]);
});

test("splitCached treats everything as missing when there is no user", () => {
  const c = new MediaUrlCache({ ttlMs: 1000, maxEntries: 10, now: () => 0 });
  c.set("u", true, "a", url("a"));
  const { hits, missing } = splitCached(c, null, true, ["a"]);
  assert.deepEqual(hits, {});
  assert.deepEqual(missing, ["a"]);
});
