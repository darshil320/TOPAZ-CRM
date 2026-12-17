"""TTLCache — the in-process cache behind authz.resolve_caller.

Every authenticated API request used to open with a salespersons lookup: one more
~130ms round trip to Supabase before the route's own work. A short-lived cache removes
it from bursts (a page that fires several API calls) while keeping staff removal
effective within the TTL.
"""
from src.ttl_cache import TTLCache


def test_miss_returns_none():
    assert TTLCache(ttl_seconds=30, max_entries=8).get("k", now=0.0) is None


def test_hit_within_ttl():
    c = TTLCache(ttl_seconds=30, max_entries=8)
    c.set("k", "v", now=0.0)
    assert c.get("k", now=29.9) == "v"


def test_expires_at_ttl():
    c = TTLCache(ttl_seconds=30, max_entries=8)
    c.set("k", "v", now=0.0)
    assert c.get("k", now=30.0) is None


def test_zero_ttl_disables_the_cache():
    c = TTLCache(ttl_seconds=0, max_entries=8)
    c.set("k", "v", now=0.0)
    assert c.get("k", now=0.0) is None


def test_is_bounded_and_evicts_oldest():
    c = TTLCache(ttl_seconds=100, max_entries=2)
    c.set("a", 1, now=0.0)
    c.set("b", 2, now=1.0)
    c.set("c", 3, now=2.0)
    assert c.get("a", now=3.0) is None
    assert c.get("b", now=3.0) == 2
    assert c.get("c", now=3.0) == 3


def test_overwriting_a_key_does_not_evict_others():
    c = TTLCache(ttl_seconds=100, max_entries=2)
    c.set("a", 1, now=0.0)
    c.set("b", 2, now=1.0)
    c.set("a", 10, now=2.0)
    assert c.get("a", now=3.0) == 10
    assert c.get("b", now=3.0) == 2


def test_invalidate_drops_one_key():
    c = TTLCache(ttl_seconds=100, max_entries=8)
    c.set("a", 1, now=0.0)
    c.invalidate("a")
    assert c.get("a", now=1.0) is None


def test_clear_drops_everything():
    c = TTLCache(ttl_seconds=100, max_entries=8)
    c.set("a", 1, now=0.0)
    c.set("b", 2, now=0.0)
    c.clear()
    assert c.get("a", now=1.0) is None and c.get("b", now=1.0) is None
