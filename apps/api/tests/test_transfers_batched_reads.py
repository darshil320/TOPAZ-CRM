"""Transfers reads that used to cost one round trip PER ROW.

`GET /transfers/my` loaded each run's items with its own query, and the workshop queue
loaded incoming transfers once per workshop — each a ~130ms trip to the Supabase pooler.
An owner (every active workshop) or a courier with several runs paid it N times. Both are
now one query. What is pinned here: the query count, and that the grouped result is
identical to what the per-row version returned (same order, empty lists kept).

No DB: a recording fake session stands in for the connection.
"""
import asyncio
from contextlib import asynccontextmanager
from uuid import uuid4

import pytest

from src.api import authz, production, transfers
from src.repositories import transfer_repo, workshop_staff_repo
from src.repositories import production_repo, stage_plan_repo


class _Result:
    def __init__(self, rows):
        self._rows = rows

    def mappings(self):
        return self

    def all(self):
        return list(self._rows)


class _RecordingSession:
    def __init__(self, rows):
        self.rows = rows
        self.calls: list[tuple[str, dict]] = []

    async def execute(self, statement, params=None):
        self.calls.append((str(statement), dict(params or {})))
        return _Result(self.rows)


def _run(coro):
    return asyncio.run(coro)


# ── transfer_items_many ─────────────────────────────────────────────────────
def test_items_many_is_one_query_for_any_number_of_transfers():
    a, b = uuid4(), uuid4()
    s = _RecordingSession([
        {"transfer_id": a, "id": 1, "description": "Sofa"},
        {"transfer_id": b, "id": 2, "description": "Bed"},
        {"transfer_id": a, "id": 3, "description": "Table"},
    ])
    out = _run(transfer_repo.transfer_items_many(s, [a, b]))
    assert len(s.calls) == 1
    assert "any(cast(:ids as uuid[]))" in s.calls[0][0].lower()
    assert s.calls[0][1]["ids"] == [str(a), str(b)]
    assert [r["id"] for r in out[str(a)]] == [1, 3]   # query order preserved per transfer
    assert [r["id"] for r in out[str(b)]] == [2]


def test_items_many_keeps_an_empty_list_for_a_transfer_with_no_lines():
    a, b = uuid4(), uuid4()
    s = _RecordingSession([{"transfer_id": a, "id": 1}])
    out = _run(transfer_repo.transfer_items_many(s, [a, b]))
    assert out[str(b)] == []


def test_items_many_rows_do_not_leak_the_grouping_column():
    a = uuid4()
    s = _RecordingSession([{"transfer_id": a, "id": 1, "description": "Sofa"}])
    out = _run(transfer_repo.transfer_items_many(s, [a]))
    assert "transfer_id" not in out[str(a)][0]


def test_items_many_with_no_ids_does_not_query():
    s = _RecordingSession([])
    assert _run(transfer_repo.transfer_items_many(s, [])) == {}
    assert s.calls == []


def test_single_transfer_items_still_returns_a_plain_list():
    a = uuid4()
    s = _RecordingSession([{"transfer_id": a, "id": 1}, {"transfer_id": a, "id": 2}])
    out = _run(transfer_repo.transfer_items(s, a))
    assert [r["id"] for r in out] == [1, 2]
    assert len(s.calls) == 1


# ── list_transfers across several workshops ─────────────────────────────────
def test_list_transfers_accepts_many_workshops_in_one_query():
    s = _RecordingSession([])
    ids = [str(uuid4()), str(uuid4())]
    _run(transfer_repo.list_transfers(s, workshop_ids=ids, direction="in"))
    sql, params = s.calls[0]
    assert len(s.calls) == 1
    assert "t.to_workshop_id = any(cast(:ws_ids as uuid[]))" in sql
    assert params["ws_ids"] == ids


def test_list_transfers_with_an_empty_workshop_list_returns_nothing_without_querying():
    s = _RecordingSession([])
    assert _run(transfer_repo.list_transfers(s, workshop_ids=[], direction="in")) == []
    assert s.calls == []


def test_workshop_id_and_workshop_ids_are_mutually_exclusive():
    with pytest.raises(ValueError):
        _run(transfer_repo.list_transfers(_RecordingSession([]), workshop_id=uuid4(), workshop_ids=[uuid4()]))


# ── routes ──────────────────────────────────────────────────────────────────
@pytest.fixture
def courier(monkeypatch):
    state = {"item_batches": [], "list_calls": []}

    @asynccontextmanager
    async def _session():
        yield object()

    async def _resolve(session, uid):
        return authz.Caller(salesperson_id=str(uuid4()), role="delivery")

    runs = [{"id": uuid4()}, {"id": uuid4()}, {"id": uuid4()}]

    async def _list(session, **kw):
        state["list_calls"].append(kw)
        return [dict(r) for r in runs]

    async def _items_many(session, ids):
        state["item_batches"].append([str(i) for i in ids])
        return {str(i): [{"description": f"item-of-{i}"}] for i in ids}

    async def _items_one(session, tid):
        raise AssertionError("my_runs must not load items one transfer at a time")

    monkeypatch.setattr(transfers, "get_api_read_session", _session)
    monkeypatch.setattr(authz, "resolve_caller", _resolve)
    monkeypatch.setattr(transfer_repo, "list_transfers", _list)
    monkeypatch.setattr(transfer_repo, "transfer_items_many", _items_many)
    monkeypatch.setattr(transfer_repo, "transfer_items", _items_one)
    state["runs"] = runs
    return state


def test_my_runs_loads_every_runs_items_in_one_query(courier):
    out = _run(transfers.my_runs(caller_uid="u"))
    assert len(courier["item_batches"]) == 1
    assert len(out["transfers"]) == 3
    for run, src in zip(out["transfers"], courier["runs"]):
        assert run["items"] == [{"description": f"item-of-{src['id']}"}]


@pytest.fixture
def owner_queue(monkeypatch):
    ws1, ws2 = uuid4(), uuid4()
    state = {"transfer_calls": [], "ws": (ws1, ws2)}

    @asynccontextmanager
    async def _session():
        yield object()

    async def _resolve(session, uid):
        return authz.Caller(salesperson_id=str(uuid4()), role="owner")

    class _Rows:
        def mappings(self):
            return self

        def all(self):
            return [
                {"id": ws1, "name": "A", "type": "own", "address": None, "staff_role": "lead"},
                {"id": ws2, "name": "B", "type": "own", "address": None, "staff_role": "lead"},
            ]

    class _S:
        async def execute(self, *a, **k):
            return _Rows()

    @asynccontextmanager
    async def _session2():
        yield _S()

    async def _queue(session, ids):
        return []

    async def _stages(session):
        return []

    async def _due(session, ids):
        return {}

    async def _list(session, **kw):
        state["transfer_calls"].append(kw)
        # SQL order: B's transfer sorts before A's (earlier pickup).
        return [
            {"id": "t-b", "to_workshop_id": ws2},
            {"id": "t-a1", "to_workshop_id": ws1},
            {"id": "t-a2", "to_workshop_id": ws1},
        ]

    monkeypatch.setattr(production, "get_api_read_session", _session2)
    monkeypatch.setattr(authz, "resolve_caller", _resolve)
    monkeypatch.setattr(production.repo, "queue_for_workshop", _queue)
    monkeypatch.setattr(production.repo, "stage_defs", _stages)
    monkeypatch.setattr(stage_plan_repo, "due_state_for_items", _due)
    monkeypatch.setattr(transfer_repo, "list_transfers", _list)
    return state


def test_my_queue_loads_incoming_transfers_in_one_query(owner_queue):
    _run(production.my_queue(caller_uid="u"))
    assert len(owner_queue["transfer_calls"]) == 1
    kw = owner_queue["transfer_calls"][0]
    assert kw["direction"] == "in"
    assert kw["workshop_ids"] == [str(w) for w in owner_queue["ws"]]


def test_my_queue_keeps_incoming_grouped_in_workshop_order(owner_queue):
    out = _run(production.my_queue(caller_uid="u"))
    # Workshop A first (its two, in SQL order), then B — what the per-workshop loop gave.
    assert [t["id"] for t in out["incoming_transfers"]] == ["t-a1", "t-a2", "t-b"]
