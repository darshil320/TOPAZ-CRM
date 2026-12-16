"""Empirical: migration 0057 (product sets) + the SQL behind it. Runs via pgtest.sh.

  * a set is a products row of kind 'set' whose parts live in product_components
  * the database refuses: a part that is itself a set, a non-set parent, a self part,
    a repeated part, a bad role/quantity, a set_template on a non-set
  * a part cannot be hard-deleted while a set uses it; deleting a set drops its parts
  * kind transitions are guarded both ways (a part cannot become a set; a set with parts
    cannot stop being one)
  * THE QR CODE NEVER CHANGES — not when a product is converted to a set, not on edit
  * browser roles: staff read, anon nothing, nobody writes
"""
import asyncio
import os
from decimal import Decimal
from uuid import uuid4

import psycopg2
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from src.repositories import product_repo
from tests.rls_support import DB_URL as RLS_DB_URL
from tests.rls_support import as_anon, as_owner, as_sp1, seed_db

DB_URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DB_URL, reason="needs TEST_DATABASE_URL (run via pgtest.sh)")


def run(scenario):
    async def wrapped():
        engine = create_async_engine(DB_URL.replace("postgresql://", "postgresql+asyncpg://"),
                                     connect_args={"ssl": False})
        try:
            async with async_sessionmaker(engine, expire_on_commit=False)() as session:
                try:
                    return await scenario(session)
                finally:
                    await session.rollback()
        finally:
            await engine.dispose()
    return asyncio.run(wrapped())


def _fields(name, kind="standard", sku=None, **over):
    return {"name": name, "kind": kind, "sku": sku, "hsn": "9403", "gst_rate": Decimal(18),
            "base_price": Decimal(10000), "unit": "nos", "stock_status": "in_stock", **over}


async def _make(s, name, kind="standard", sku=None, **over):
    return (await product_repo.create_product(s, _fields(name, kind, sku, **over)))["id"]


async def _expect_refused(s, sql, params, match):
    nested = await s.begin_nested()
    with pytest.raises((IntegrityError, DBAPIError), match=match):
        await s.execute(text(sql), params)
    await nested.rollback()


_ADD = ("insert into product_components (parent_id, child_id, role, quantity, sort)"
        " values (:p, :c, :r, :q, 0)")


def _args(p, c, r="top", q=1):
    return {"p": str(p), "c": str(c), "r": r, "q": q}


# ─── schema shape ─────────────────────────────────────────────────────────────

def test_a_set_needs_no_sku_and_carries_a_template():
    async def scenario(s):
        made = await _make(s, "Dining Set A", "set", None, set_template="dining", base_price=None)
        row = (await s.execute(text("select kind, sku, set_template from products where id=:i"),
                               {"i": str(made)})).one()
        assert row == ("set", None, "dining")
    run(scenario)


def test_set_template_is_only_for_sets_and_must_be_a_slug():
    async def scenario(s):
        await _expect_refused(
            s, "insert into products (name, kind, set_template) values ('x', 'standard', 'dining')",
            {}, "products_set_template_check")
        for bad in ("Dining", "1dining", "d", "dining set"):
            await _expect_refused(
                s, "insert into products (name, kind, set_template) values ('x', 'set', :t)",
                {"t": bad}, "products_set_template_check")
    run(scenario)


def test_a_set_cannot_carry_a_price_but_a_standard_product_can():
    async def scenario(s):
        await _make(s, "Priced standard")                                  # 10000, fine
        await _expect_refused(
            s, "insert into products (name, kind, base_price) values ('x', 'set', 5)", {},
            "products_set_no_price")
        plain = await _make(s, "Convert me")
        await _expect_refused(s, "update products set kind='set' where id=:i", {"i": str(plain)},
                              "products_set_no_price")           # still priced → refused
        await s.execute(text("update products set kind='set', base_price=null where id=:i"),
                        {"i": str(plain)})
    run(scenario)


def test_dining_parts_still_need_a_sku():
    async def scenario(s):
        await _expect_refused(
            s, "insert into products (name, kind) values ('x', 'dining_top')", {},
            "products_component_needs_sku")
    run(scenario)


# ─── component rules ─────────────────────────────────────────────────────────

def test_parts_can_be_any_existing_non_set_product():
    async def scenario(s):
        parent = await _make(s, "Set", "set", set_template="dining", base_price=None)
        top = await _make(s, "Plain Slab")                       # a STANDARD product
        base = await _make(s, "Oslo Base", "dining_base", "S-B1")
        await s.execute(text(_ADD), _args(parent, top, "top"))
        await s.execute(text(_ADD), _args(parent, base, "base"))
        got = (await s.execute(text(
            "select role, quantity from product_components where parent_id=:p order by role"),
            {"p": str(parent)})).all()
        assert got == [("base", 1), ("top", 1)]
    run(scenario)


def test_the_database_refuses_bad_components():
    async def scenario(s):
        parent = await _make(s, "Set", "set", base_price=None)
        other_set = await _make(s, "Inner Set", "set", base_price=None)
        plain = await _make(s, "Plain")
        notaset = await _make(s, "Not A Set")
        await _expect_refused(s, _ADD, _args(parent, other_set), "cannot itself be a set")
        await _expect_refused(s, _ADD, _args(notaset, plain), "is not a set")
        await _expect_refused(s, _ADD, _args(parent, parent), "cannot itself be a set")
        await _expect_refused(s, _ADD, _args(parent, plain, r=""), "product_components_role_check")
        await _expect_refused(s, _ADD, _args(parent, plain, r="x" * 41), "product_components_role_check")
        await _expect_refused(s, _ADD, _args(parent, plain, q=0), "product_components_quantity_check")
        await _expect_refused(s, _ADD, _args(parent, plain, q=1001), "product_components_quantity_check")
        await s.execute(text(_ADD), _args(parent, plain))
        await _expect_refused(s, _ADD, _args(parent, plain, r="again"), "product_components_pkey")
    run(scenario)


def test_a_part_cannot_be_deleted_while_a_set_uses_it_but_a_set_takes_its_parts_with_it():
    async def scenario(s):
        parent = await _make(s, "Set", "set", base_price=None)
        part = await _make(s, "Part")
        await s.execute(text(_ADD), _args(parent, part))
        await _expect_refused(s, "delete from products where id = :i", {"i": str(part)},
                              "product_components_child_id_fkey")
        await s.execute(text("delete from products where id = :i"), {"i": str(parent)})
        left = (await s.execute(text("select count(*) from product_components where child_id=:c"),
                                {"c": str(part)})).scalar_one()
        assert left == 0
    run(scenario)


def test_the_self_reference_check_holds_even_with_the_guard_trigger_off():
    """The CHECK is the second line of defence: with triggers disabled (as a superuser
    maintenance script might) a set still cannot list itself."""
    async def scenario(s):
        parent = await _make(s, "Self", "set", base_price=None)
        nested = await s.begin_nested()
        await s.execute(text("set local session_replication_role = replica"))
        with pytest.raises(IntegrityError, match="product_components_not_self"):
            await s.execute(text(_ADD), _args(parent, parent))
        await nested.rollback()
    run(scenario)


# ─── kind transitions ────────────────────────────────────────────────────────

def test_a_product_that_is_a_part_cannot_become_a_set():
    async def scenario(s):
        parent = await _make(s, "Set", "set", base_price=None)
        part = await _make(s, "Part")
        await s.execute(text(_ADD), _args(parent, part))
        await _expect_refused(s, "update products set kind='set' where id=:i", {"i": str(part)},
                              "is a part of a set")
    run(scenario)


def test_a_set_with_parts_cannot_stop_being_a_set_until_they_are_removed():
    async def scenario(s):
        parent = await _make(s, "Set", "set", base_price=None)
        part = await _make(s, "Part")
        await s.execute(text(_ADD), _args(parent, part))
        await _expect_refused(s, "update products set kind='standard' where id=:i",
                              {"i": str(parent)}, "has parts")
        await s.execute(text("delete from product_components where parent_id=:i"), {"i": str(parent)})
        await s.execute(text("update products set kind='standard' where id=:i"), {"i": str(parent)})
    run(scenario)


def test_the_combo_line_rule_from_0056_still_holds():
    """0057 replaced products_guard_kind(); the 0056 rule must survive — a product on a
    combo line cannot change kind, whatever kind it started as."""
    from src.repositories import quotation_repo
    from tests.test_dining_0056_empirical import _combo_items, _customer, _totals

    async def scenario(s):
        base = await _make(s, "Plain base", "standard")           # any non-set product may be a part
        top = await _make(s, "Plain top", "standard")
        items = _combo_items(base, top, uuid4())
        await quotation_repo.create_quotation(
            s, quote_no=f"QTN-{uuid4().hex[:8]}", customer_id=await _customer(s),
            totals=_totals(items), items=items)
        await _expect_refused(s, "update products set kind='set' where id=:i", {"i": str(base)},
                              "cannot be changed")
        await _expect_refused(s, "update products set kind='dining_base' where id=:i", {"i": str(top)},
                              "cannot be changed")
        await s.execute(text("update products set name='Renamed' where id=:i"), {"i": str(base)})
    run(scenario)


# ─── THE QR CODE NEVER CHANGES ───────────────────────────────────────────────

async def _qr(s, pid):
    return (await s.execute(text("select qr_code from products where id=:i"), {"i": str(pid)})).scalar_one()


def test_converting_a_product_to_a_set_and_editing_it_keeps_its_qr_code():
    async def scenario(s):
        pid = await _make(s, "Sofa")
        code = await _qr(s, pid)
        assert len(code) == 8
        await product_repo.update_product(s, pid, _fields("Sofa (renamed)", "set", None,
                                                          set_template="dining", base_price=None))
        assert await _qr(s, pid) == code
        await product_repo.update_product(s, pid, _fields("Sofa again", "standard", None, set_template=None))
        assert await _qr(s, pid) == code
    run(scenario)


def test_the_database_refuses_to_change_a_qr_code():
    async def scenario(s):
        pid = await _make(s, "Chair")
        await _expect_refused(s, "update products set qr_code='AAAAAAAA' where id=:i",
                              {"i": str(pid)}, "qr_code")
    run(scenario)


def test_the_repository_can_never_write_a_qr_code():
    assert "qr_code" not in product_repo.EDITABLE_COLUMNS


# ─── repository ──────────────────────────────────────────────────────────────

def test_replace_components_swaps_the_whole_list_and_reads_it_back_in_order():
    async def scenario(s):
        parent = await _make(s, "Set", "set", base_price=None)
        a, b, c = [await _make(s, n) for n in ("A", "B", "C")]
        await product_repo.replace_components(s, parent, [
            {"child_id": a, "role": "top", "quantity": 1},
            {"child_id": b, "role": "base", "quantity": 2}])
        got = await product_repo.get_components(s, parent)
        assert [(g["child_id"], g["role"], g["quantity"]) for g in got] == [(a, "top", 1), (b, "base", 2)]
        await product_repo.replace_components(s, parent, [{"child_id": c, "role": "only", "quantity": 3}])
        got = await product_repo.get_components(s, parent)
        assert [(g["child_id"], g["role"], g["quantity"]) for g in got] == [(c, "only", 3)]
        await product_repo.replace_components(s, parent, [])
        assert await product_repo.get_components(s, parent) == []
    run(scenario)


def test_set_membership_lookups():
    async def scenario(s):
        parent = await _make(s, "Set", "set", base_price=None)
        part = await _make(s, "Part")
        free = await _make(s, "Free")
        await product_repo.replace_components(s, parent, [{"child_id": part, "role": "x", "quantity": 1}])
        assert await product_repo.parent_set_names(s, part) == ["Set"]
        assert await product_repo.parent_set_names(s, free) == []
        kinds = await product_repo.kinds_by_id(s, [parent, part])
        assert kinds == {parent: "set", part: "standard"}
    run(scenario)


def test_public_parts_carry_the_allowlist_and_nothing_else():
    async def scenario(s):
        parent = await _make(s, "Set", "set", base_price=None, description="Matching pair")
        top = await _make(s, "Marble Top", "dining_top", "PP-T", category="Dining", dimensions="180 x 90",
                          material="Marble", finish="Polished", base_price=Decimal(35000))
        await product_repo.replace_components(s, parent, [{"child_id": top, "role": "top", "quantity": 1}])
        parts = await product_repo.get_public_parts(s, await _qr(s, parent))
        assert parts == [{
            "role": "top", "quantity": 1, "name": "Marble Top", "category": "Dining", "description": None,
            "sizes": None, "dimensions": "180 x 90", "material": "Marble", "finish": "Polished"}]
        flat = repr(parts)
        assert "35000" not in flat and "PP-T" not in flat
    run(scenario)


def test_public_parts_hide_a_deactivated_part():
    async def scenario(s):
        parent = await _make(s, "Set", "set", base_price=None)
        gone = await _make(s, "Retired")
        live = await _make(s, "Live")
        await product_repo.replace_components(s, parent, [
            {"child_id": gone, "role": "a", "quantity": 1}, {"child_id": live, "role": "b", "quantity": 1}])
        await s.execute(text("update products set active=false where id=:i"), {"i": str(gone)})
        assert [p["name"] for p in await product_repo.get_public_parts(s, await _qr(s, parent))] == ["Live"]
    run(scenario)


# ─── concurrency ─────────────────────────────────────────────────────────────

def test_adding_a_part_blocks_a_concurrent_kind_change_of_that_part():
    """Two transactions must not each pass their check and nest a set inside a set: the
    component guard takes a share lock on the part, so turning the part into a set waits
    for the insert (and then the kind guard sees the component and refuses)."""
    seed_db()
    parent, part = str(uuid4()), str(uuid4())
    setup = psycopg2.connect(RLS_DB_URL)
    setup.autocommit = True
    with setup.cursor() as cur:
        cur.execute("insert into products (id, name, kind) values (%s, 'Race Set', 'set')", (parent,))
        cur.execute("insert into products (id, name) values (%s, 'Race Part')", (part,))
    adder, changer = psycopg2.connect(RLS_DB_URL), psycopg2.connect(RLS_DB_URL)
    try:
        with adder.cursor() as cur:
            cur.execute("insert into product_components (parent_id, child_id, role) values (%s, %s, 'x')",
                        (parent, part))                      # uncommitted: holds the share lock
        with changer.cursor() as cur:
            cur.execute("set lock_timeout = '300ms'")
            with pytest.raises(psycopg2.errors.LockNotAvailable):
                cur.execute("update products set kind = 'set' where id = %s", (part,))
        changer.rollback()
        adder.commit()
        with changer.cursor() as cur, pytest.raises(psycopg2.errors.CheckViolation, match="part of a set"):
            cur.execute("update products set kind = 'set' where id = %s", (part,))
    finally:
        adder.close()
        changer.close()
        with setup.cursor() as cur:
            cur.execute("delete from product_components where parent_id = %s", (parent,))
            cur.execute("delete from products where id in (%s, %s)", (parent, part))
        setup.close()


# ─── permissions (browser roles) ─────────────────────────────────────────────

@pytest.fixture
def a_set():
    seed_db()
    conn = psycopg2.connect(RLS_DB_URL)
    conn.autocommit = True
    with conn.cursor() as cur:
        parent, part = str(uuid4()), str(uuid4())
        cur.execute("insert into products (id, name, kind) values (%s, 'RLS Set', 'set')", (parent,))
        cur.execute("insert into products (id, name) values (%s, 'RLS Part')", (part,))
        cur.execute("insert into product_components (parent_id, child_id, role, quantity, sort)"
                    " values (%s, %s, 'top', 1, 0)", (parent, part))
    conn.close()
    return parent


def test_staff_read_components_but_nobody_writes_from_the_browser(a_set):
    for persona in (as_owner, as_sp1):
        with persona() as cur:
            cur.execute("select role, quantity from product_components where parent_id = %s", (a_set,))
            assert cur.fetchall() == [("top", 1)]
    for sql in ("delete from product_components where parent_id = %s",
                "update product_components set quantity = 9 where parent_id = %s"):
        with as_owner() as cur, pytest.raises(psycopg2.errors.InsufficientPrivilege):
            cur.execute(sql, (a_set,))


def test_anon_reaches_no_components(a_set):
    with as_anon() as cur, pytest.raises(psycopg2.errors.InsufficientPrivilege):
        cur.execute("select * from product_components")


def test_the_price_view_carries_set_template_for_sellers(a_set):
    with as_sp1() as cur:
        cur.execute("select kind, set_template from product_prices where product_id = %s", (a_set,))
        assert cur.fetchone() == ("set", None)


def test_the_migration_can_be_applied_twice():
    """A timed-out apply (lock_timeout) must be safely re-runnable. Rolled back."""
    from pathlib import Path

    sql = (Path(__file__).resolve().parents[3] / "supabase/migrations/0057_product_sets.sql").read_text()
    conn = psycopg2.connect(RLS_DB_URL)
    try:
        with conn.cursor() as cur:
            cur.execute(sql)
            cur.execute("select count(*) from product_components")
    finally:
        conn.rollback()
        conn.close()
