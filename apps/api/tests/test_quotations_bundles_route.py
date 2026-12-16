"""Dining-table combos on POST/PUT /quotations (0056).

A combo is two linked lines. Pinned here:
  * a malformed combo (lone part, two bases, unequal qty) is a 422 with a readable
    `detail` string — the dashboard shows `detail` verbatim — and nothing is written
  * each part must be the right KIND of catalog product (checked against the DB)
  * a valid combo is stored as two lines, base then top, adjacent, each carrying
    bundle_id/bundle_role, and the money is still computed per line (GST per part)
  * the same rules guard an edit

Collaborators stubbed — no DB, no network.
"""
import asyncio
from contextlib import asynccontextmanager
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi import HTTPException

from src.api import authz, quotations
from src.repositories import product_repo, quotation_repo
from src.services import numbering

CALLER = str(uuid4())
CUSTOMER = uuid4()
BASE_ID, TOP_ID = uuid4(), uuid4()
BUNDLE = uuid4()


@pytest.fixture
def wired(monkeypatch):
    state = {"kinds": {BASE_ID: "dining_base", TOP_ID: "dining_top"}, "created": [],
             "updated": [], "committed": False}

    class _S:
        async def commit(self):
            state["committed"] = True

    @asynccontextmanager
    async def _session():
        yield _S()

    async def _resolve(session, uid):
        return authz.Caller(salesperson_id=CALLER, role="salesperson")

    async def _assert_write(session, caller, customer_id):
        return None

    async def _allocate(session, series):
        return "QTN-0056-0001"

    async def _create(session, **kw):
        state["created"].append(kw)
        return {"id": str(uuid4()), **kw}

    async def _ctx(session, quotation_id):
        return {"customer_id": CUSTOMER, "prepared_by": CALLER}

    async def _update_draft(session, quotation_id, **kw):
        state["updated"].append(kw)
        return True

    async def _get(session, quotation_id):
        return {"id": str(quotation_id)}

    async def _kinds(session, ids):
        return {i: state["kinds"][i] for i in ids if i in state["kinds"]}

    monkeypatch.setattr(quotations, "get_api_session", _session)
    monkeypatch.setattr(authz, "resolve_caller", _resolve)
    monkeypatch.setattr(authz, "assert_can_write_quote", _assert_write)
    monkeypatch.setattr(numbering, "allocate", _allocate)
    monkeypatch.setattr(quotation_repo, "create_quotation_returning", _create)
    monkeypatch.setattr(quotation_repo, "get_write_context", _ctx)
    monkeypatch.setattr(quotation_repo, "update_draft", _update_draft)
    monkeypatch.setattr(quotation_repo, "get_quotation", _get)
    monkeypatch.setattr(product_repo, "kinds_by_id", _kinds)
    return state


def _line(desc="Sofa", price="1000", **over):
    return {"description": desc, "qty": "1", "unit_price": price, "hsn": "9403",
            "gst_rate": "18", **over}


def _combo(**over):
    base = _line("Dining Base — Oslo", "25000", product_id=str(BASE_ID),
                 bundle_id=str(BUNDLE), bundle_role="dining_base")
    top = _line("Dining Top — Marble", "35000", product_id=str(TOP_ID),
                bundle_id=str(BUNDLE), bundle_role="dining_top")
    return [{**base, **over.get("base", {})}, {**top, **over.get("top", {})}]


def _create(items):
    req = quotations.QuoteCreate(customer_id=CUSTOMER, items=items)
    return asyncio.run(quotations.create_quotation(req, caller_uid="uid"))


def _update(items):
    req = quotations.QuoteUpdate(items=items)
    return asyncio.run(quotations.update_quotation(uuid4(), req, caller_uid="uid"))


def test_a_valid_combo_is_two_adjacent_lines_with_per_line_money(wired):
    _create([_line("Chair"), *reversed(_combo())])          # sent top-first, after a plain line
    kw = wired["created"][0]
    assert [i.description for i in kw["items"]] == ["Chair", "Dining Base — Oslo", "Dining Top — Marble"]
    assert [(i.bundle_role, i.sort) for i in kw["items"]] == [
        (None, 0), ("dining_base", 1), ("dining_top", 2)]
    assert kw["items"][1].bundle_id == BUNDLE == kw["items"][2].bundle_id
    totals = kw["totals"]
    assert totals.subtotal == Decimal("61000.00")
    assert totals.cgst == totals.sgst == Decimal("5490.00")
    assert wired["committed"]


@pytest.mark.parametrize("items, needle", [
    (lambda: _combo()[:1], "exactly one Dining Base and one Dining Top"),
    (lambda: _combo(top={"qty": "2"}), "same quantity"),
    (lambda: _combo(top={"product_id": None}), "from the catalog"),
])
def test_a_malformed_combo_is_a_readable_422_and_writes_nothing(wired, items, needle):
    with pytest.raises(HTTPException) as exc:
        _create(items())
    assert exc.value.status_code == 422 and needle in exc.value.detail
    assert wired["created"] == [] and not wired["committed"]


def test_a_set_cannot_be_quoted_as_a_part(wired):
    wired["kinds"][TOP_ID] = "set"
    with pytest.raises(HTTPException) as exc:
        _create(_combo())
    assert exc.value.status_code == 422 and "Dining Top" in exc.value.detail
    assert wired["created"] == []


def test_a_standard_product_is_accepted_as_a_part(wired):
    wired["kinds"][TOP_ID] = "standard"
    _create(_combo())
    assert len(wired["created"]) == 1


def test_a_retired_product_is_refused(wired):
    del wired["kinds"][BASE_ID]
    with pytest.raises(HTTPException) as exc:
        _create(_combo())
    assert exc.value.status_code == 422 and "no longer exists" in exc.value.detail


def test_a_role_without_an_id_is_a_validation_error():
    with pytest.raises(Exception, match="combo id and its role"):
        quotations.QuoteItemIn(**_line(bundle_role="dining_base"))


def test_plain_quotes_never_touch_the_product_table(wired, monkeypatch):
    async def _never(session, ids):
        raise AssertionError("kinds_by_id must not run for a quote without combos")

    monkeypatch.setattr(product_repo, "kinds_by_id", _never)
    _create([_line(), _line("Table")])
    assert len(wired["created"]) == 1


def test_an_edit_is_held_to_the_same_rules(wired):
    with pytest.raises(HTTPException) as exc:
        _update(_combo()[:1])
    assert exc.value.status_code == 422 and wired["updated"] == []
    _update(_combo())
    assert [i.bundle_role for i in wired["updated"][0]["items"]] == ["dining_base", "dining_top"]


def test_a_quote_has_a_sane_upper_bound_on_lines():
    """One bind parameter per column per line: an unbounded list is a 500 (asyncpg's
    32,767-parameter cap) after the whole list has been validated."""
    from pydantic import ValidationError

    lines = [_line(f"L{i}") for i in range(quotations.MAX_QUOTE_LINES + 1)]
    with pytest.raises(ValidationError):
        quotations.QuoteCreate(customer_id=CUSTOMER, items=lines)
    with pytest.raises(ValidationError):
        quotations.QuoteUpdate(items=lines)
    quotations.QuoteUpdate(items=lines[:-1])


def test_an_edit_with_a_set_as_a_part_is_refused(wired):
    wired["kinds"][BASE_ID] = "set"
    with pytest.raises(HTTPException) as exc:
        _update(_combo())
    assert exc.value.status_code == 422 and "Dining Base" in exc.value.detail
    assert wired["updated"] == []
