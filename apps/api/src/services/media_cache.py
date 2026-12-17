"""Process-local caches for the media read path (rows + signed URLs).

WHY: every page that shows photos paid (1) a media-rows query and (2) a Storage sign call,
each a cross-continent round trip from the VPS to Supabase — and the sign call minted a
fresh token every time, so the URL changed on every load and phones re-downloaded every
thumbnail although Storage sends ETag/Last-Modified. Reusing a URL for a while makes it
stable, so the browser and the CDN can serve a photo they already have.

RULES THAT KEEP IT SAFE
  - Only SETTLED rows are cached (status 'ready' AND a thumbnail exists). The Celery thumb
    task writes thumb_key from ANOTHER process, which this one cannot invalidate, so a
    row still in transition is always re-read.
  - Authorization is never cached: callers re-check the caller's role against the cached
    row on every request. Only the row and the signed URL for a storage key are shared.
  - A cached URL is reused for at most half its signed lifetime.
  - Everything expires; `reset()` clears all of it (tests, and any code that knows media
    just changed).

This module is the only place that holds the caches; nothing outside reads their state.
"""
import time
from collections.abc import Iterable, Mapping, Sequence

from ..config import get_settings
from ..ttl_cache import TTLCache

_MAX_ROWS = 4096
_MAX_URLS = 4096

# Indirection so tests can drive the clock.
_now = time.monotonic

_rows: TTLCache[dict] | None = None
_urls: TTLCache[str] | None = None


def _row_cache() -> TTLCache[dict]:
    global _rows
    if _rows is None:
        _rows = TTLCache(ttl_seconds=get_settings().MEDIA_ROW_CACHE_SECONDS, max_entries=_MAX_ROWS)
    return _rows


def _url_cache() -> TTLCache[str]:
    global _urls
    if _urls is None:
        s = get_settings()
        # Never hand out a URL that is past half of its signed lifetime.
        ttl = max(0, min(s.MEDIA_URL_CACHE_SECONDS, s.MEDIA_URL_TTL_SECONDS // 2))
        _urls = TTLCache(ttl_seconds=ttl, max_entries=_MAX_URLS)
    return _urls


def reset() -> None:
    """Drop every cached row and URL and re-read the TTL settings."""
    global _rows, _urls
    _rows = None
    _urls = None


def is_settled(row: Mapping) -> bool:
    """A row that will not change under us: ready, with its thumbnail already written."""
    return row.get("status") == "ready" and bool(row.get("thumb_key"))


def get_rows(ids: Iterable[object]) -> tuple[dict[str, dict], list[str]]:
    """Split `ids` into ({id: row copy} for cache hits, [ids to query]).

    Misses keep request order and drop duplicates.
    """
    cache = _row_cache()
    now = _now()
    hits: dict[str, dict] = {}
    misses: list[str] = []
    seen: set[str] = set()
    for raw in ids:
        key = str(raw)
        if key in seen:
            continue
        seen.add(key)
        row = cache.get(key, now=now)
        if row is None:
            misses.append(key)
        else:
            hits[key] = dict(row)
    return hits, misses


def remember_rows(rows: Iterable[Mapping]) -> None:
    """Cache the settled rows among `rows`; anything still in transition is ignored."""
    cache = _row_cache()
    now = _now()
    for row in rows:
        if is_settled(row):
            cache.set(str(row["id"]), dict(row), now=now)


def get_urls(bucket: str, keys: Sequence[str]) -> tuple[dict[str, str], list[str]]:
    """Split storage `keys` into ({key: url} hits, [keys still to sign])."""
    cache = _url_cache()
    now = _now()
    hits: dict[str, str] = {}
    misses: list[str] = []
    for key in dict.fromkeys(keys):
        url = cache.get(f"{bucket}/{key}", now=now)
        if url is None:
            misses.append(key)
        else:
            hits[key] = url
    return hits, misses


def remember_urls(bucket: str, urls: Mapping[str, str]) -> None:
    cache = _url_cache()
    now = _now()
    for key, url in urls.items():
        cache.set(f"{bucket}/{key}", url, now=now)
