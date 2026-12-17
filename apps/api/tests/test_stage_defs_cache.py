"""production_repo.stage_defs — the production stage table, cached.

It is static configuration (the stages and their order change by migration, not at run
time; the per-stage day budgets an owner edits live in a different column that this
function does not select) yet it was read on seven production paths — every stage
advance/block/override, the workshop queue, routing — each paying a ~130ms round trip.
"""
import asyncio

import pytest

from src.config import get_settings
from src.repositories import production_repo


class _Result:
    def __init__(self, rows):
        self._rows = rows

    def mappings(self):
        return self

    def all(self):
        return [dict(r) for r in self._rows]


class _Session:
    def __init__(self, rows):
        self.rows = rows
        self.executed = 0

    async def execute(self, *_a, **_k):
        self.executed += 1
        return _Result(self.rows)


ROWS = [{"code": "cut", "sort": 1, "label_en": "Cutting", "label_gu": "x", "photo_required": False, "active": True}]


@pytest.fixture(autouse=True)
def _fresh():
    production_repo.reset_stage_defs_cache()
    yield
    production_repo.reset_stage_defs_cache()


def _run(s, **kw):
    return asyncio.run(production_repo.stage_defs(s, **kw))


def test_second_read_is_served_from_cache():
    s = _Session(ROWS)
    assert _run(s) == _run(s) == ROWS
    assert s.executed == 1


def test_active_only_and_all_are_cached_separately():
    s = _Session(ROWS)
    _run(s, active_only=True)
    _run(s, active_only=False)
    assert s.executed == 2


def test_callers_get_copies_so_mutating_a_result_cannot_poison_the_cache():
    s = _Session(ROWS)
    first = _run(s)
    first[0]["label_en"] = "POISONED"
    first.append({"code": "junk"})
    assert _run(s) == ROWS


def test_ttl_zero_disables_the_cache(monkeypatch):
    monkeypatch.setattr(get_settings(), "STAGE_DEFS_CACHE_SECONDS", 0, raising=False)
    production_repo.reset_stage_defs_cache()
    s = _Session(ROWS)
    _run(s)
    _run(s)
    assert s.executed == 2


def test_reset_forces_a_re_read():
    s = _Session(ROWS)
    _run(s)
    production_repo.reset_stage_defs_cache()
    _run(s)
    assert s.executed == 2
