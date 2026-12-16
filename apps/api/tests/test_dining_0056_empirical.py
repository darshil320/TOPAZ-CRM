"""Empirical: migration 0056 + the SQL behind dining components. Runs via pgtest.sh.

  * SKU: unique case-insensitively, mandatory for dining parts, format-checked;
    sku_owner names the holder and can exclude the product being edited
  * bundle lines: DB refuses a role without an id, a second base in one combo
  * order-from-quote copies the combo link, so the order keeps base+top together
  * stock ledger: one statement writes N rows; zero delta refused; append-only for
    the browser (select for staff, nothing for anon, no write grants)
  * product_stock_totals sums across locations; product_prices carries kind/sku
"""
import asyncio
import os
from decimal import Decimal
from uuid import uuid4

import psycopg2
import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from src.repositories import order_repo, product_repo, quotation_repo
from src.services import bundles, gst, stock_ledger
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


def _fields(name, kind="dining_base", sku="DB-101", **over):
    return {"name": name, "kind": kind, "sku": sku, "hsn": "9403", "gst_rate": Decimal(18),
            "base_price": Decimal(25000), "unit": "nos", "stock_status": "in_stock", **over}


async def _location(session):
    return str((await session.execute(text(
        "select id from stock_locations where code = 'godown'"))).scalar_one())


async def _salesperson(session):
    sid = uuid4()
    await session.execute(text(
        "insert into salespersons (id, auth_uid, name, whatsapp, role)"
        " values (:id, :uid, 'Desk', :wa, 'front_desk')"),
        {"id": str(sid), "uid": str(uuid4()), "wa": f"+91{uuid4().int % 10**10:010d}"})
    return str(sid)


# ─── SKU ──────────────────────────────────────────────────────────────────────

def test_sku_is_unique_ignoring_case_and_owner_is_named():
    async def scenario(s):
        made = await product_repo.create_product(s, _fields("Oslo Base", sku="DB-101"))
        assert await product_repo.sku_owner(s, "db-101") == "Oslo Base"
        assert await product_repo.sku_owner(s, "db-101", exclude_id=made["id"]) is None
        assert await product_repo.sku_owner(s, "DB-999") is None
        with pytest.raises(IntegrityError, match="products_sku_key"):
            await product_repo.create_product(s, _fields("Clone", sku="db-101"))
    run(scenario)


def test_a_dining_part_cannot_exist_without_a_sku_and_the_format_is_enforced():
    async def scenario(s):
        with pytest.raises(IntegrityError, match="products_component_needs_sku"):
            await product_repo.create_product(s, _fields("No code", sku=None))
    run(scenario)
    async def bad_format(s):
        with pytest.raises(IntegrityError, match="products_sku_format"):
            await product_repo.create_product(s, _fields("Spaced", sku="DB 1"))
    run(bad_format)


def test_standard_products_need_no_sku_and_many_may_have_none():
    async def scenario(s):
        for n in ("A", "B"):
            await product_repo.create_product(s, _fields(n, kind="standard", sku=None))
        got = await s.execute(text("select count(*) from products where sku is null and kind='standard'"))
        assert got.scalar_one() >= 2
    run(scenario)


def test_kinds_by_id_reports_known_products_only():
    async def scenario(s):
        base = await product_repo.create_product(s, _fields("Base", sku="K-1"))
        top = await product_repo.create_product(s, _fields("Top", "dining_top", "K-2"))
        ghost = uuid4()
        kinds = await product_repo.kinds_by_id(s, [base["id"], top["id"], ghost])
        assert kinds == {base["id"]: "dining_base", top["id"]: "dining_top"}
        assert await product_repo.kinds_by_id(s, []) == {}
    run(scenario)


# ─── ledger ───────────────────────────────────────────────────────────────────

def test_record_movements_writes_every_row_in_one_call():
    async def scenario(s):
        made = await product_repo.create_product(s, _fields("Ledger Base", sku="L-1"))
        loc, actor = await _location(s), await _salesperson(s)
        rows = stock_ledger.movement_rows({}, {loc: 4}, reason="initial", note="opening")
        await product_repo.record_movements(s, made["id"], rows, actor_id=actor)
        rows2 = stock_ledger.movement_rows({loc: 4}, {loc: 1}, reason="adjustment", note=None)
        await product_repo.record_movements(s, made["id"], rows2, actor_id=actor)
        got = (await s.execute(text(
            "select delta, quantity_after, reason, note, created_by::text from stock_movements"
            " where product_id = :p order by created_at, delta desc"), {"p": str(made["id"])})).all()
        assert [(r[0], r[1], r[2], r[3]) for r in got] == [
            (4, 4, "initial", "opening"), (-3, 1, "adjustment", None)]
        assert {r[4] for r in got} == {actor}
        await product_repo.record_movements(s, made["id"], [], actor_id=actor)   # no-op
    run(scenario)


def test_the_database_refuses_a_zero_delta_and_an_unknown_reason():
    async def scenario(s):
        made = await product_repo.create_product(s, _fields("Guard", sku="G-1"))
        loc = await _location(s)
        for bad in ({"delta": 0, "reason": "adjustment"}, {"delta": 1, "reason": "theft"}):
            nested = await s.begin_nested()
            with pytest.raises(IntegrityError):
                await s.execute(text(
                    "insert into stock_movements (product_id, location_id, delta, quantity_after, reason)"
                    " values (:p, :l, :d, 1, :r)"),
                    {"p": str(made["id"]), "l": loc, "d": bad["delta"], "r": bad["reason"]})
            await nested.rollback()
    run(scenario)


def test_stock_totals_view_sums_across_locations():
    async def scenario(s):
        made = await product_repo.create_product(s, _fields("Totals", sku="T-1"))
        locs = [str(r[0]) for r in (await s.execute(text(
            "select id from stock_locations order by sort limit 3"))).all()]
        actor = await _salesperson(s)
        await product_repo.upsert_stock(s, made["id"], {locs[0]: 2, locs[1]: 5, locs[2]: 0}, actor_id=actor)
        total = (await s.execute(text(
            "select total_quantity from product_stock_totals where product_id = :p"),
            {"p": str(made["id"])})).scalar_one()
        assert total == 7
    run(scenario)


# ─── bundle lines ─────────────────────────────────────────────────────────────

def _combo_items(base_id, top_id, bid, cls=quotation_repo.QuoteItem, qty="2"):
    mk = lambda desc, pid, price, role: cls(
        description=desc, qty=Decimal(qty), unit_price=Decimal(price), hsn="9403",
        gst_rate=Decimal(18), line_total=gst.compute_line(qty, price).line_total,
        product_id=pid, bundle_id=bid, bundle_role=role)
    return [mk("Dining Base — Oslo", base_id, "25000", bundles.BASE),
            mk("Dining Top — Marble", top_id, "35000", bundles.TOP)]


async def _customer(s):
    consent = (await s.execute(text(
        "insert into consents (face_tracking, personal_data, whatsapp_marketing, method)"
        " values (true, true, true, 'kiosk') returning id"))).scalar_one()
    return (await s.execute(text(
        "insert into customers (consent_id, name) values (:c, 'Test') returning id"),
        {"c": str(consent)})).scalar_one()


def _totals(items):
    return gst.compute_document(
        [gst.LineInput(qty=i.qty, unit_price=i.unit_price, gst_rate=i.gst_rate) for i in items],
        0, "GJ", "GJ")


def test_the_combo_link_survives_quote_then_order():
    async def scenario(s):
        base = await product_repo.create_product(s, _fields("Oslo", sku="Q-1"))
        top = await product_repo.create_product(s, _fields("Marble", "dining_top", "Q-2"))
        bid = uuid4()
        qitems = _combo_items(base["id"], top["id"], bid)
        cust = await _customer(s)
        qid = await quotation_repo.create_quotation(
            s, quote_no=f"QTN-{uuid4().hex[:8]}", customer_id=cust, totals=_totals(qitems), items=qitems)
        quote = await quotation_repo.get_quotation(s, qid)
        assert [(i["bundle_role"], str(i["bundle_id"])) for i in quote["items"]] == [
            ("dining_base", str(bid)), ("dining_top", str(bid))]
        grouped = bundles.group_rows(quote["items"])
        assert grouped[0]["kind"] == "bundle" and grouped[0]["combined_total"] == Decimal("120000.00")

        rev = await quotation_repo.clone_for_revision(s, qid, new_quote_no=f"QTN-{uuid4().hex[:8]}")
        revised = await quotation_repo.get_quotation(s, rev)
        assert {str(i["bundle_id"]) for i in revised["items"]} == {str(bid)}   # per-quote uniqueness

        await s.execute(text("update quotations set status='approved' where id=:id"), {"id": str(qid)})
        oid = await order_repo.create_from_quote(s, qid, order_no=f"ORD-{uuid4().hex[:8]}", advance_pct=50)
        order = await order_repo.get_order(s, oid)
        assert [(i["bundle_role"], str(i["bundle_id"]), i["product_id"]) for i in order["items"]] == [
            ("dining_base", str(bid), base["id"]), ("dining_top", str(bid), top["id"])]
    run(scenario)


def test_the_database_refuses_a_malformed_bundle_even_without_the_api():
    async def scenario(s):
        base = await product_repo.create_product(s, _fields("B2", sku="M-1"))
        cust = await _customer(s)
        bid = uuid4()
        two_bases = _combo_items(base["id"], base["id"], bid)
        two_bases[1] = quotation_repo.QuoteItem(**{**two_bases[1].__dict__, "bundle_role": bundles.BASE})
        nested = await s.begin_nested()
        with pytest.raises(IntegrityError, match="quotation_items_bundle_role_key"):
            await quotation_repo.create_quotation(
                s, quote_no=f"QTN-{uuid4().hex[:8]}", customer_id=cust,
                totals=_totals(two_bases), items=two_bases)
        await nested.rollback()
        await s.execute(text("insert into quotations (quote_no, customer_id) values ('QTN-RAW', :c)"),
                        {"c": str(cust)})
        with pytest.raises(IntegrityError, match="quotation_items_bundle_check"):
            await s.execute(text(
                "insert into quotation_items (quotation_id, description, qty, unit_price, hsn, gst_rate,"
                " line_total, bundle_role) select id, 'x', 1, 1, '9403', 18, 1, 'dining_top'"
                " from quotations where quote_no = 'QTN-RAW'"))
    run(scenario)


# ─── permissions (browser roles) ──────────────────────────────────────────────

@pytest.fixture
def ledger_row():
    seed_db()
    conn = psycopg2.connect(RLS_DB_URL)
    conn.autocommit = True
    with conn.cursor() as cur:
        pid = str(uuid4())
        cur.execute("insert into products (id, name, kind, sku, base_price) values"
                    " (%s, 'RLS Base', 'dining_base', %s, 25000)", (pid, f"R-{pid[:6]}"))
        cur.execute("insert into product_stock (product_id, location_id, quantity)"
                    " select %s, id, 3 from stock_locations where code in ('godown', 'workshop')", (pid,))
        cur.execute("insert into stock_movements (product_id, location_id, delta, quantity_after, reason)"
                    " select %s, id, 3, 3, 'initial' from stock_locations where code = 'godown'", (pid,))
    conn.close()
    return pid


def test_staff_read_the_ledger_and_totals_but_nobody_writes_from_the_browser(ledger_row):
    for persona in (as_owner, as_sp1):
        with persona() as cur:
            cur.execute("select count(*) from stock_movements where product_id = %s", (ledger_row,))
            assert cur.fetchone() == (1,)
            cur.execute("select total_quantity from product_stock_totals where product_id = %s", (ledger_row,))
            assert cur.fetchone() == (6,)
    with as_owner() as cur, pytest.raises(psycopg2.errors.InsufficientPrivilege):
        cur.execute("insert into stock_movements (product_id, location_id, delta, quantity_after, reason)"
                    " select %s, id, 1, 1, 'adjustment' from stock_locations limit 1", (ledger_row,))


def test_anon_reaches_neither_the_ledger_nor_the_totals(ledger_row):
    for sql in ("select * from stock_movements", "select * from product_stock_totals"):
        with as_anon() as cur, pytest.raises(psycopg2.errors.InsufficientPrivilege):
            cur.execute(sql)


def test_the_price_view_now_carries_kind_and_sku_for_sellers(ledger_row):
    with as_sp1() as cur:
        cur.execute("select kind, sku, base_price from product_prices where product_id = %s", (ledger_row,))
        kind, sku, price = cur.fetchone()
        assert kind == "dining_base" and sku.startswith("R-") and price == 25000


# ─── hardening from review ────────────────────────────────────────────────────

def test_a_bundle_id_without_a_role_is_refused_on_both_tables():
    """CHECK treats NULL as a pass, so `role in (...)` alone let (id, NULL) through."""
    async def scenario(s):
        cust = await _customer(s)
        await s.execute(text("insert into quotations (quote_no, customer_id) values ('QTN-NULLROLE', :c)"),
                        {"c": str(cust)})
        nested = await s.begin_nested()
        with pytest.raises(IntegrityError, match="quotation_items_bundle_check"):
            await s.execute(text(
                "insert into quotation_items (quotation_id, description, qty, unit_price, hsn, gst_rate,"
                " line_total, bundle_id) select id, 'x', 1, 1, '9403', 18, 1, gen_random_uuid()"
                " from quotations where quote_no = 'QTN-NULLROLE'"))
        await nested.rollback()
        order_id = await order_repo.create_order(
            s, order_no=f"ORD-{uuid4().hex[:8]}", customer_id=cust,
            totals=_totals(_combo_items(uuid4(), uuid4(), uuid4(), order_repo.OrderItem)),
            items=[], salesperson_id=None, expected_delivery_date=None, notes=None)
        with pytest.raises(IntegrityError, match="order_items_bundle_check"):
            await s.execute(text(
                "insert into order_items (order_id, description, qty, unit_price, hsn, gst_rate,"
                " line_total, bundle_id) values (:o, 'x', 1, 1, '9403', 18, 1, gen_random_uuid())"),
                {"o": str(order_id)})
    run(scenario)


def test_an_order_refuses_two_bases_in_one_combo():
    async def scenario(s):
        base = await product_repo.create_product(s, _fields("OB", sku="OB-1"))
        cust = await _customer(s)
        bid = uuid4()
        items = _combo_items(base["id"], base["id"], bid, order_repo.OrderItem)
        items[1] = order_repo.OrderItem(**{**items[1].__dict__, "bundle_role": bundles.BASE})
        with pytest.raises(IntegrityError, match="order_items_bundle_role_key"):
            await order_repo.create_order(
                s, order_no=f"ORD-{uuid4().hex[:8]}", customer_id=cust, totals=_totals(items),
                items=items, salesperson_id=None, expected_delivery_date=None, notes=None)
    run(scenario)


def test_a_part_on_a_combo_cannot_change_kind_in_the_database():
    async def scenario(s):
        base = await product_repo.create_product(s, _fields("Guarded", sku="GK-1"))
        top = await product_repo.create_product(s, _fields("GT", "dining_top", "GK-2"))
        cust = await _customer(s)
        assert await product_repo.bundle_line_count(s, base["id"]) == 0
        await s.execute(text("update products set kind='standard' where id=:i"), {"i": str(top["id"])})
        await s.execute(text("update products set kind='dining_top' where id=:i"), {"i": str(top["id"])})
        items = _combo_items(base["id"], top["id"], uuid4())
        await quotation_repo.create_quotation(
            s, quote_no=f"QTN-{uuid4().hex[:8]}", customer_id=cust, totals=_totals(items), items=items)
        assert await product_repo.bundle_line_count(s, base["id"]) == 1
        nested = await s.begin_nested()
        with pytest.raises(IntegrityError, match="cannot be changed"):
            await s.execute(text("update products set kind='standard' where id=:i"), {"i": str(base["id"])})
        await nested.rollback()
        await s.execute(text("update products set name='Renamed' where id=:i"), {"i": str(base["id"])})
    run(scenario)


def test_ledger_orders_by_seq_snapshots_the_actor_and_is_append_only():
    async def scenario(s):
        made = await product_repo.create_product(s, _fields("Append", sku="AP-1"))
        loc, actor = await _location(s), await _salesperson(s)
        for before, after in ((0, 5), (5, 2), (2, 9)):
            rows = stock_ledger.movement_rows({loc: before}, {loc: after}, reason="adjustment", note=None)
            await product_repo.record_movements(s, made["id"], rows, actor_id=actor)
        got = (await s.execute(text(
            "select quantity_after, actor_name from stock_movements where product_id=:p order by seq desc"),
            {"p": str(made["id"])})).all()
        assert [r[0] for r in got] == [9, 2, 5] and {r[1] for r in got} == {"Desk"}

        for sql in ("update stock_movements set delta = 1 where product_id = :p",
                    "update stock_movements set note = 'edited' where product_id = :p",
                    "delete from stock_movements where product_id = :p"):
            nested = await s.begin_nested()
            with pytest.raises(IntegrityError, match="append-only"):
                await s.execute(text(sql), {"p": str(made["id"])})
            await nested.rollback()

        nested = await s.begin_nested()
        with pytest.raises(IntegrityError):               # history outlives a product delete
            await s.execute(text("delete from products where id = :p"), {"p": str(made["id"])})
        await nested.rollback()

        # Removing the staff row (the 'remove number' flow) clears the FK but keeps the name.
        await s.execute(text("delete from salespersons where id = :a"), {"a": actor})
        kept = (await s.execute(text(
            "select created_by, actor_name from stock_movements where product_id=:p limit 1"),
            {"p": str(made["id"])})).one()
        assert kept == (None, "Desk")
    run(scenario)


def test_a_ledger_row_must_imply_a_real_prior_balance():
    async def scenario(s):
        made = await product_repo.create_product(s, _fields("Balance", sku="BL-1"))
        loc = await _location(s)
        nested = await s.begin_nested()
        with pytest.raises(IntegrityError, match="stock_movements_balance_check"):
            await s.execute(text(
                "insert into stock_movements (product_id, location_id, delta, quantity_after, reason)"
                " values (:p, :l, 50, 3, 'adjustment')"), {"p": str(made["id"]), "l": loc})
        await nested.rollback()
    run(scenario)


def test_the_public_quote_summary_carries_the_combo_link():
    async def scenario(s):
        base = await product_repo.create_product(s, _fields("PB", sku="PB-1"))
        top = await product_repo.create_product(s, _fields("PT", "dining_top", "PB-2"))
        cust = await _customer(s)
        bid = uuid4()
        items = _combo_items(base["id"], top["id"], bid)
        qid = await quotation_repo.create_quotation(
            s, quote_no=f"QTN-{uuid4().hex[:8]}", customer_id=cust, totals=_totals(items), items=items)
        token = (await s.execute(text("select approval_token from quotations where id=:i"),
                                 {"i": str(qid)})).scalar_one()
        summary = await quotation_repo.get_public_summary(s, token)
        assert [(i["bundle_role"], str(i["bundle_id"])) for i in summary["items"]] == [
            ("dining_base", str(bid)), ("dining_top", str(bid))]
    run(scenario)


def test_the_migration_can_be_applied_twice():
    """A timed-out apply (lock_timeout) must be safely re-runnable. Rolled back."""
    from pathlib import Path

    sql = (Path(__file__).resolve().parents[3] / "supabase/migrations/0056_dining_components.sql").read_text()
    conn = psycopg2.connect(RLS_DB_URL)
    try:
        with conn.cursor() as cur:
            # 0057 appended a column to product_prices; `create or replace view` cannot
            # shrink it back, so 0056's narrower definition is replayed on a fresh view.
            # (The re-run scenario is "0056 timed out, before 0057 existed".)
            cur.execute("drop view if exists product_prices")
            cur.execute(sql)
            cur.execute("select count(*) from stock_movements")
    finally:
        conn.rollback()
        conn.close()
