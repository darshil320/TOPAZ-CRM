"""POST/PUT /products with kind='set' — a parent product made of other products (0057).

What a save of a set must do, with collaborators stubbed (no DB, no network):

  * validate the parts (shape, roles, no nesting) and that every part really exists,
    BEFORE any write — a refused set writes nothing
  * a set owns neither price nor stock: base_price is NULL, stock lines are ignored, and
    converting a stocked product to a set zeroes its counts through the ledger
  * order of writes: parts are deleted BEFORE the kind leaves 'set', and written AFTER
    the kind becomes 'set' (the DB guards both)
  * omitted components on an edit mean "keep the parts", not "remove them"
  * THE QR CODE NEVER CHANGES: no save writes qr_code and every response carries the
    product's existing code, including a standard → set conversion
"""
import asyncio
from contextlib import asynccontextmanager
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError

from src.api import authz, products
from src.repositories import audit_repo, product_repo

GODOWN = str(uuid4())
PRODUCT_ID = uuid4()
QR = "7K3M9QXA"
TOP_ID, BASE_ID, CHAIR_ID = uuid4(), uuid4(), uuid4()


def _existing(**over):
    return {"id": PRODUCT_ID, "qr_code": QR, "active": True, "name": "Old", "category": None,
            "description": None, "sizes": None, "dimensions": None, "material": None,
            "finish": None, "hsn": "9403", "gst_rate": Decimal("18.00"),
            "base_price": Decimal("40000.00"), "unit": "nos", "stock_status": "in_stock",
            "kind": "standard", "sku": None, "set_template": None, **over}


@pytest.fixture
def wired(monkeypatch):
    state = {
        "caller": authz.Caller(salesperson_id=str(uuid4()), role="admin"),
        "existing": _existing(),
        "stock_before": {},
        "kinds": {TOP_ID: "standard", BASE_ID: "dining_base", CHAIR_ID: "standard"},
        "components_before": [], "parent_sets": [], "bundle_lines": 0,
        "calls": [], "created": [], "updated": [], "stock": [], "movements": [],
        "audits": [], "replaced": [], "committed": False,
    }

    class _S:
        async def commit(self):
            state["committed"] = True

    @asynccontextmanager
    async def _session():
        yield _S()

    async def _resolve(session, uid):
        return state["caller"]

    async def _create(session, fields):
        state["calls"].append("create")
        state["created"].append(fields)
        return {"id": PRODUCT_ID, "qr_code": QR}

    async def _update(session, pid, fields):
        state["calls"].append("update")
        state["updated"].append(fields)

    async def _get(session, pid):
        return state["existing"]

    async def _locations(session):
        return {GODOWN}

    async def _get_stock(session, pid):
        return state["stock_before"]

    async def _upsert(session, pid, quantities, *, actor_id):
        state["stock"].append(quantities)

    async def _record(session, product_id, rows, *, actor_id):
        state["movements"].append(rows)

    async def _kinds(session, ids):
        return {i: state["kinds"][i] for i in ids if i in state["kinds"]}

    async def _get_components(session, pid):
        return state["components_before"]

    async def _replace(session, pid, parts):
        state["calls"].append("replace_components")
        state["replaced"].append(parts)

    async def _parent_sets(session, pid):
        return state["parent_sets"]

    async def _bundle_lines(session, pid):
        return state["bundle_lines"]

    async def _no_sku_owner(session, sku, *, exclude_id=None):
        return None

    async def _audit(session, **kw):
        state["audits"].append(kw)

    async def _lock(session, pid):
        return None

    monkeypatch.setattr(products, "get_api_session", _session)

    monkeypatch.setattr(products, "get_api_read_session", _session)
    monkeypatch.setattr(authz, "resolve_caller", _resolve)
    monkeypatch.setattr(product_repo, "create_product", _create)
    monkeypatch.setattr(product_repo, "update_product", _update)
    monkeypatch.setattr(product_repo, "get_product", _get)
    monkeypatch.setattr(product_repo, "active_location_ids", _locations)
    monkeypatch.setattr(product_repo, "get_stock", _get_stock)
    monkeypatch.setattr(product_repo, "upsert_stock", _upsert)
    monkeypatch.setattr(product_repo, "record_movements", _record)
    monkeypatch.setattr(product_repo, "kinds_by_id", _kinds)
    monkeypatch.setattr(product_repo, "get_components", _get_components)
    monkeypatch.setattr(product_repo, "replace_components", _replace)
    monkeypatch.setattr(product_repo, "parent_set_names", _parent_sets)
    monkeypatch.setattr(product_repo, "bundle_line_count", _bundle_lines)
    monkeypatch.setattr(product_repo, "sku_owner", _no_sku_owner)
    monkeypatch.setattr(product_repo, "lock_product", _lock)
    monkeypatch.setattr(audit_repo, "record", _audit)
    return state


def _parts(*specs):
    return [{"child_id": str(c), "role": r, "quantity": q} for c, r, q in specs]


DINING_PARTS = _parts((TOP_ID, "top", 1), (BASE_ID, "base", 1))


def _body(**over):
    body = {"name": "Oslo Dining Set", "kind": "set", "set_template": "dining",
            "components": DINING_PARTS}
    body.update(over)
    return products.ProductSave(**body)


def _create(**over):
    return asyncio.run(products.create_product(_body(**over), uid="uid"))


def _update(**over):
    return asyncio.run(products.update_product(PRODUCT_ID, _body(**over), uid="uid"))


def _refused(call, status=422, needle=""):
    with pytest.raises(HTTPException) as exc:
        call()
    assert exc.value.status_code == status and needle in exc.value.detail
    return exc.value


# ─── create ──────────────────────────────────────────────────────────────────

def test_a_dining_set_is_created_with_its_parts_and_no_price_or_stock(wired):
    out = _create(base_price="99999", stock=[{"location_id": GODOWN, "quantity": 7}])
    fields = wired["created"][0]
    assert fields["kind"] == "set" and fields["set_template"] == "dining"
    assert fields["base_price"] is None and fields["sku"] is None
    assert wired["stock"] == [{}]                 # one upsert call, nothing to write
    assert not any(wired["movements"])
    assert wired["calls"] == ["create", "replace_components"]
    assert [(p["child_id"], p["role"], p["quantity"]) for p in wired["replaced"][0]] == [
        (TOP_ID, "top", 1), (BASE_ID, "base", 1)]
    assert out["qr_code"] == QR and wired["committed"]


def test_a_custom_set_has_no_template_and_keeps_free_roles(wired):
    _create(set_template=None, components=_parts((TOP_ID, "Sofa", 1), (CHAIR_ID, "Armchair", 2)))
    assert wired["created"][0]["set_template"] is None
    assert [(p["role"], p["quantity"]) for p in wired["replaced"][0]] == [("Sofa", 1), ("Armchair", 2)]


def test_the_audit_entry_lists_the_parts(wired):
    _create()
    payload = wired["audits"][0]["payload"]
    assert payload["components"] == {"before": [], "after": [      # same shape as an update
        {"child_id": str(TOP_ID), "role": "top", "quantity": 1},
        {"child_id": str(BASE_ID), "role": "base", "quantity": 1}]}


@pytest.mark.parametrize("components, needle", [
    (None, "at least two"),
    ([], "at least two"),
    (_parts((TOP_ID, "Sofa", 1)), "at least two"),
])
def test_a_custom_set_needs_two_parts(wired, components, needle):
    _refused(lambda: _create(set_template=None, components=components), needle=needle)
    assert wired["created"] == [] and not wired["committed"]


def test_a_dining_set_with_the_wrong_shape_is_refused_before_any_write(wired):
    _refused(lambda: _create(components=_parts((TOP_ID, "top", 1), (BASE_ID, "top", 1))),
             needle="Dining set")
    assert wired["created"] == [] and wired["calls"] == []


def test_a_part_that_is_itself_a_set_is_refused(wired):
    wired["kinds"][TOP_ID] = "set"
    _refused(lambda: _create(), needle="cannot itself be a set")
    assert wired["created"] == []


def test_a_part_that_no_longer_exists_is_refused(wired):
    del wired["kinds"][BASE_ID]
    _refused(lambda: _create(), needle="no longer exists")
    assert wired["created"] == []


def test_a_set_may_use_any_existing_product_as_a_part(wired):
    wired["kinds"].update({TOP_ID: "standard", BASE_ID: "standard"})
    _create()
    assert len(wired["replaced"]) == 1


def test_a_set_does_not_need_a_sku_but_a_dining_part_still_does():
    assert products.ProductSave(name="S", kind="set", components=DINING_PARTS).sku is None
    with pytest.raises(ValidationError, match="product code"):
        products.ProductSave(name="B", kind="dining_base")


def test_only_a_set_may_carry_components_or_a_template():
    with pytest.raises(ValidationError, match="only a set"):
        products.ProductSave(name="X", kind="standard", components=DINING_PARTS)
    with pytest.raises(ValidationError, match="Only a set"):
        products.ProductSave(name="X", kind="standard", set_template="dining")
    with pytest.raises(ValidationError, match="template"):
        products.ProductSave(name="X", kind="set", set_template="bedroom", components=DINING_PARTS)


def test_the_parts_list_is_bounded_at_the_boundary():
    many = _parts(*[(uuid4(), f"r{i}", 1) for i in range(51)])
    with pytest.raises(ValidationError):
        products.ProductSave(name="X", kind="set", components=many)
    with pytest.raises(ValidationError):
        products.ProductSave(name="X", kind="set",
                             components=_parts((TOP_ID, "r", 0), (BASE_ID, "s", 1)))


# ─── update: converting and editing ──────────────────────────────────────────

def test_converting_a_stocked_product_to_a_set_zeroes_its_stock_through_the_ledger(wired):
    wired["stock_before"] = {GODOWN: 5}
    _update()
    assert wired["stock"] == [{GODOWN: 0}]
    [rows] = wired["movements"]
    assert [(r["delta"], r["quantity_after"], r["reason"]) for r in rows] == [(-5, 0, "adjustment")]
    assert "set" in rows[0]["note"].lower()


def test_editing_a_set_that_has_no_stock_writes_no_ledger_rows(wired):
    wired["existing"] = _existing(kind="set", set_template="dining", base_price=None)
    _update(components=None)
    assert not any(wired["movements"])


def test_conversion_writes_the_parts_after_the_kind_changes(wired):
    _update()
    assert wired["calls"] == ["update", "replace_components"]
    assert wired["updated"][0]["kind"] == "set" and wired["updated"][0]["base_price"] is None


def test_a_set_back_to_standard_drops_its_parts_before_the_kind_changes(wired):
    wired["existing"] = _existing(kind="set", set_template="dining", base_price=None)
    wired["components_before"] = [{"child_id": TOP_ID, "role": "top", "quantity": 1}]
    _update(kind="standard", set_template=None, components=None, base_price="1000")
    assert wired["calls"] == ["replace_components", "update"]
    assert wired["replaced"] == [[]]
    assert wired["updated"][0]["set_template"] is None and wired["updated"][0]["kind"] == "standard"


def test_omitted_components_keep_the_parts_and_skip_the_validation(wired, monkeypatch):
    wired["existing"] = _existing(kind="set", set_template="dining", base_price=None)

    async def _boom(session, ids):
        raise AssertionError("parts were not sent — nothing to re-check")

    monkeypatch.setattr(product_repo, "kinds_by_id", _boom)
    _update(components=None, name="Renamed set")
    assert wired["replaced"] == [] and wired["updated"][0]["name"] == "Renamed set"


def test_sent_components_replace_the_parts_and_the_audit_shows_before_and_after(wired):
    wired["existing"] = _existing(kind="set", set_template=None, base_price=None)
    wired["components_before"] = [{"child_id": TOP_ID, "role": "Sofa", "quantity": 1},
                                  {"child_id": CHAIR_ID, "role": "Chair", "quantity": 1}]
    _update(set_template=None, components=_parts((TOP_ID, "Sofa", 1), (CHAIR_ID, "Chair", 4)))
    assert len(wired["replaced"]) == 1
    changes = wired["audits"][0]["payload"]["components"]
    assert changes["before"][1]["quantity"] == 1 and changes["after"][1]["quantity"] == 4


def test_identical_components_are_not_rewritten_or_audited(wired):
    wired["existing"] = _existing(kind="set", set_template="dining", base_price=None,
                                  name="Oslo Dining Set")
    wired["components_before"] = [{"child_id": TOP_ID, "role": "top", "quantity": 1},
                                  {"child_id": BASE_ID, "role": "base", "quantity": 1}]
    _update()
    assert wired["replaced"] == [] and wired["audits"] == []


def test_a_stale_client_that_never_sent_the_kind_cannot_demote_a_set(wired):
    """An old browser tab omits kind/set_template: that must read 'unchanged'."""
    wired["existing"] = _existing(kind="set", set_template="dining", base_price=None)
    body = products.ProductSave(name="Renamed", stock=[])
    asyncio.run(products.update_product(PRODUCT_ID, body, uid="uid"))
    assert wired["updated"][0]["kind"] == "set" and wired["updated"][0]["set_template"] == "dining"
    assert wired["replaced"] == []


def test_a_product_that_is_already_a_part_cannot_become_a_set(wired):
    wired["parent_sets"] = ["Oslo Dining Set"]
    err = _refused(lambda: _update(), status=409, needle="Oslo Dining Set")
    assert "part of" in err.detail and wired["updated"] == []


def test_a_set_cannot_contain_itself(wired):
    wired["kinds"][PRODUCT_ID] = "standard"
    _refused(lambda: _update(components=_parts((PRODUCT_ID, "top", 1), (BASE_ID, "base", 1))),
             needle="itself")
    assert wired["updated"] == []


# ─── THE QR CODE NEVER CHANGES ───────────────────────────────────────────────

def test_no_save_ever_writes_the_qr_code_and_every_response_returns_the_existing_one(wired):
    wired["stock_before"] = {GODOWN: 2}
    out = _update()                                           # standard → set
    assert out["qr_code"] == QR and out["url"].endswith(f"/p/{QR}")
    wired["existing"] = _existing(kind="set", set_template="dining", base_price=None)
    out2 = _update(name="Renamed", components=None)           # edit a set
    wired["existing"] = _existing()
    out3 = asyncio.run(products.update_product(                # edit a plain product
        PRODUCT_ID, products.ProductSave(name="Renamed plain"), uid="uid"))
    assert {out["qr_code"], out2["qr_code"], out3["qr_code"]} == {QR}
    for written in wired["updated"]:
        assert "qr_code" not in written


def test_a_client_cannot_smuggle_a_new_qr_code_through_the_body():
    body = products.ProductSave(name="X", qr_code="AAAAAAAA")           # unknown field is ignored
    assert "qr_code" not in body.product_fields()
    assert "qr_code" not in product_repo.EDITABLE_COLUMNS


# ─── review hardening ────────────────────────────────────────────────────────

def test_changing_the_template_without_resending_parts_rechecks_the_kept_parts(wired):
    """A custom set (Sofa, Ottoman x2, Chair) switched to 'dining' must not be saved as a
    dining set whose parts are not one top and one base."""
    wired["existing"] = _existing(kind="set", set_template=None, base_price=None)
    wired["components_before"] = [{"child_id": TOP_ID, "role": "Sofa", "quantity": 1},
                                  {"child_id": BASE_ID, "role": "Ottoman", "quantity": 2},
                                  {"child_id": CHAIR_ID, "role": "Chair", "quantity": 1}]
    _refused(lambda: _update(set_template="dining", components=None), needle="Dining set")
    assert wired["updated"] == [] and wired["replaced"] == []


def test_a_template_change_that_still_fits_the_kept_parts_is_saved(wired):
    wired["existing"] = _existing(kind="set", set_template=None, base_price=None)
    wired["components_before"] = [{"child_id": TOP_ID, "role": "Top", "quantity": 1},
                                  {"child_id": BASE_ID, "role": "BASE", "quantity": 1}]
    _update(set_template="dining", components=None)
    assert wired["updated"][0]["set_template"] == "dining"
    assert [p["role"] for p in wired["replaced"][0]] == ["top", "base"]   # canonical roles


def test_the_product_is_read_after_it_is_locked(wired):
    """`existing` decides what to drop/carry — it must not be a pre-lock snapshot."""
    order = []

    async def _lock(session, pid):
        order.append("lock")

    async def _get(session, pid):
        order.append("get")
        return wired["existing"]

    import pytest as _pytest
    mp = _pytest.MonkeyPatch()
    mp.setattr(product_repo, "lock_product", _lock)
    mp.setattr(product_repo, "get_product", _get)
    try:
        _update(components=None, kind="standard", set_template=None)
    finally:
        mp.undo()
    assert order[:2] == ["lock", "get"]


@pytest.mark.parametrize("route", ["create", "update"])
def test_a_part_that_changes_mid_save_is_a_409_not_a_500(wired, monkeypatch, route):
    async def _boom(session, pid, parts):
        raise IntegrityError("insert", {}, Exception("foreign key violation"))

    monkeypatch.setattr(product_repo, "replace_components", _boom)
    _refused(lambda: (_create() if route == "create" else _update()), status=409, needle="reload")
    assert not wired["committed"]


def test_an_empty_template_from_a_form_client_reads_as_none():
    body = products.ProductSave(name="Plain", set_template="  ")
    assert body.set_template is None
