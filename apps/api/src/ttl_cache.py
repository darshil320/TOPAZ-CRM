"""A small bounded in-process TTL cache (pure; the caller supplies the clock).

Used by `authz.resolve_caller` so a burst of API calls from one signed-in user pays the
salespersons lookup (one ~130ms round trip to Supabase) once instead of per request.
Bounded so a stream of distinct keys cannot grow it without limit.

State lives only inside the instance; entries are replaced, never mutated in place.
"""
from collections import OrderedDict
from typing import Generic, Hashable, TypeVar

V = TypeVar("V")


class TTLCache(Generic[V]):
    def __init__(self, *, ttl_seconds: float, max_entries: int) -> None:
        self._ttl = ttl_seconds
        self._max = max(1, max_entries)
        # key -> (expires_at, value); insertion order doubles as age order.
        self._items: OrderedDict[Hashable, tuple[float, V]] = OrderedDict()

    def get(self, key: Hashable, *, now: float) -> V | None:
        entry = self._items.get(key)
        if entry is None:
            return None
        expires_at, value = entry
        if now >= expires_at:
            self._items.pop(key, None)
            return None
        return value

    def set(self, key: Hashable, value: V, *, now: float) -> None:
        if self._ttl <= 0:
            return
        self._items.pop(key, None)
        self._items[key] = (now + self._ttl, value)
        while len(self._items) > self._max:
            self._items.popitem(last=False)

    def invalidate(self, key: Hashable) -> None:
        self._items.pop(key, None)

    def clear(self) -> None:
        self._items.clear()
