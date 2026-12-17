"""Process-local caches for the media read path.

Two things were paid on every page load that shows photos:
  1. the media rows query (1 round trip to the Supabase pooler, ~130ms from the VPS), and
  2. a Storage sign call (another cross-continent HTTPS trip) that minted a FRESH token
     each time — so the URL changed on every load and the phone re-downloaded every
     thumbnail, even though Storage sends ETag/Last-Modified.

Rules pinned here:
  - only SETTLED rows (ready AND a thumbnail exists) are cached: a pending/ready-but-
    thumbless row is mid-transition (the Celery thumb task writes it from another
    process, which we cannot invalidate), so it is always re-read;
  - a cached signed URL is reused for at most half of its signed lifetime, so a handed-out
    URL always has at least half its life left;
  - everything expires, and reset() clears it.
"""
import pytest

from src.config import get_settings
from src.services import media_cache


@pytest.fixture(autouse=True)
def _clock(monkeypatch):
    t = {"now": 1000.0}
    monkeypatch.setattr(media_cache, "_now", lambda: t["now"])
    media_cache.reset()
    yield t
    media_cache.reset()


def _row(i, *, status="ready", thumb="t.jpg"):
    return {"id": f"id-{i}", "status": status, "thumb_key": thumb, "storage_key": f"k{i}.jpg",
            "entity_type": "product"}


def test_settled_rows_are_cached_and_returned_as_hits():
    media_cache.remember_rows([_row(1), _row(2)])
    hits, misses = media_cache.get_rows(["id-1", "id-2", "id-3"])
    assert set(hits) == {"id-1", "id-2"}
    assert misses == ["id-3"]


def test_a_ready_row_without_a_thumbnail_is_not_cached():
    media_cache.remember_rows([_row(1, thumb=None)])
    assert media_cache.get_rows(["id-1"]) == ({}, ["id-1"])


def test_a_pending_row_is_not_cached():
    media_cache.remember_rows([_row(1, status="pending")])
    assert media_cache.get_rows(["id-1"]) == ({}, ["id-1"])


def test_rows_expire(_clock):
    media_cache.remember_rows([_row(1)])
    _clock["now"] += get_settings().MEDIA_ROW_CACHE_SECONDS + 1
    assert media_cache.get_rows(["id-1"]) == ({}, ["id-1"])


def test_returned_rows_are_copies():
    media_cache.remember_rows([_row(1)])
    hits, _ = media_cache.get_rows(["id-1"])
    hits["id-1"]["status"] = "poisoned"
    again, _ = media_cache.get_rows(["id-1"])
    assert again["id-1"]["status"] == "ready"


def test_misses_keep_request_order_and_drop_duplicates():
    assert media_cache.get_rows(["b", "a", "b"]) == ({}, ["b", "a"])


def test_urls_round_trip_per_bucket():
    media_cache.remember_urls("media", {"k1": "https://s/1"})
    hits, misses = media_cache.get_urls("media", ["k1", "k2"])
    assert hits == {"k1": "https://s/1"} and misses == ["k2"]
    # the same key in another bucket is a different object
    assert media_cache.get_urls("documents", ["k1"]) == ({}, ["k1"])


def test_url_cache_lifetime_is_at_most_half_the_signed_lifetime(_clock, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "MEDIA_URL_TTL_SECONDS", 600, raising=False)
    monkeypatch.setattr(s, "MEDIA_URL_CACHE_SECONDS", 3600, raising=False)  # asks for more than allowed
    media_cache.reset()
    media_cache.remember_urls("media", {"k": "https://s/k"})
    _clock["now"] += 299
    assert media_cache.get_urls("media", ["k"])[0] == {"k": "https://s/k"}
    _clock["now"] += 2  # 301s > 600/2
    assert media_cache.get_urls("media", ["k"]) == ({}, ["k"])


def test_zero_url_cache_disables_it(monkeypatch):
    monkeypatch.setattr(get_settings(), "MEDIA_URL_CACHE_SECONDS", 0, raising=False)
    media_cache.reset()
    media_cache.remember_urls("media", {"k": "https://s/k"})
    assert media_cache.get_urls("media", ["k"]) == ({}, ["k"])


def test_reset_clears_everything():
    media_cache.remember_rows([_row(1)])
    media_cache.remember_urls("media", {"k": "u"})
    media_cache.reset()
    assert media_cache.get_rows(["id-1"])[0] == {}
    assert media_cache.get_urls("media", ["k"])[0] == {}
