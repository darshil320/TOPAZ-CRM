"""resolve_caller's cache — one salespersons lookup per user per TTL, not per request.

Every authenticated API call used to start with a salespersons read (~130ms from the VPS
to the Supabase pooler). The cache keeps that out of bursts. What must NOT change:
  - a miss still 403s and is never cached (a just-linked user is not locked out);
  - ttl 0 turns it off;
  - the cached Caller is the same frozen value the DB path returns.
"""
import asyncio

import pytest
from fastapi import HTTPException

from src.api import authz
from src.config import get_settings


class _Mappings:
    def __init__(self, row):
        self._row = row

    def mappings(self):
        return self

    def first(self):
        return self._row


class _FakeSession:
    """Counts salespersons lookups; `row` is what the 'database' holds for the uid."""

    def __init__(self, row):
        self.row = row
        self.executed = 0

    async def execute(self, *_a, **_k):
        self.executed += 1
        return _Mappings(self.row)


@pytest.fixture(autouse=True)
def _fresh_cache():
    authz.reset_caller_cache()
    yield
    authz.reset_caller_cache()


def _resolve(session, uid="u-1"):
    return asyncio.run(authz.resolve_caller(session, uid))


def test_second_call_is_served_from_cache():
    s = _FakeSession({"id": "sp-1", "role": "owner"})
    first, second = _resolve(s), _resolve(s)
    assert first == second == authz.Caller(salesperson_id="sp-1", role="owner")
    assert s.executed == 1


def test_different_users_are_cached_separately():
    s = _FakeSession({"id": "sp-1", "role": "owner"})
    _resolve(s, "u-1")
    _resolve(s, "u-2")
    assert s.executed == 2


def test_unknown_user_is_403_and_not_cached():
    s = _FakeSession(None)
    for _ in range(2):
        with pytest.raises(HTTPException) as exc:
            _resolve(s)
        assert exc.value.status_code == 403
    assert s.executed == 2  # both went to the database


def test_a_later_link_is_seen_immediately():
    s = _FakeSession(None)
    with pytest.raises(HTTPException):
        _resolve(s)
    s.row = {"id": "sp-9", "role": "salesperson"}
    assert _resolve(s).salesperson_id == "sp-9"


def test_ttl_zero_disables_the_cache(monkeypatch):
    monkeypatch.setattr(get_settings(), "CALLER_CACHE_TTL_SECONDS", 0, raising=False)
    authz.reset_caller_cache()
    s = _FakeSession({"id": "sp-1", "role": "owner"})
    _resolve(s)
    _resolve(s)
    assert s.executed == 2
