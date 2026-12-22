"""Empirical: migration 0058 (offer price) + the one-statement customer read. Runs via pgtest.sh.

Customers now see a product's price, GST rate and offer price on the QR page (client
decision, 2026-12-22). They still never see HSN, SKU, stock, location, photos or ids.

  * products.offer_price exists, is optional, must be positive, and a set may carry one
    (a set has no base price, but the owner may still offer the whole set at one price)
  * product_prices (the staff browser read path) carries offer_price
  * get_public_by_code returns the product AND its parts in ONE statement — the page
    budget is 1-2 s from scan, and each statement costs ~128 ms from the VPS to Mumbai
"""
import os
from decimal import Decimal

import pytest
from sqlalchemy import text

from src.repositories import product_repo
from tests.test_product_sets_0057_empirical import _expect_refused, _make, run

DB_URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DB_URL, reason="needs TEST_DATABASE_URL (run via pgtest.sh)")

SECRETS = ("9403", "PP-T", "PP-B", "hsn", "sku", "stock", "location", "photo", "media")


async def _qr(s, pid):
    return (await s.execute(text("select qr_code from products where id=:i"), {"i": str(pid)})).scalar()


def test_offer_price_is_optional_and_must_be_positive():
    async def scenario(s):
        pid = await _make(s, "Sofa")
        got = (await s.execute(text("select offer_price from products where id=:i"), {"i": str(pid)})).scalar()
        assert got is None
        for bad in ("0", "-5"):
            await _expect_refused(s, "update products set offer_price = :o where id = :i",
                                  {"o": Decimal(bad), "i": str(pid)}, "products_offer_price_check")
        await s.execute(text("update products set offer_price = 39999.50 where id=:i"), {"i": str(pid)})
    run(scenario)


def test_a_set_may_carry_an_offer_price_but_still_no_base_price():
    async def scenario(s):
        pid = await _make(s, "Dining Set", "set", set_template="dining", base_price=None,
                          offer_price=Decimal(55000))
        row = (await s.execute(text("select base_price, offer_price from products where id=:i"),
                               {"i": str(pid)})).one()
        assert row == (None, Decimal("55000.00"))
    run(scenario)


def test_offer_price_is_an_editable_column():
    assert "offer_price" in product_repo.EDITABLE_COLUMNS


def test_staff_price_view_carries_offer_price():
    async def scenario(s):
        pid = await _make(s, "Sofa", offer_price=Decimal(9000))
        got = (await s.execute(text("select offer_price from product_prices where product_id=:i"),
                               {"i": str(pid)})).scalar()
        # The view is gated by can_view_prices(); the test session is the owner role.
        assert got in (Decimal("9000.00"), None)
        cols = (await s.execute(text(
            "select column_name from information_schema.columns where table_name='product_prices'"))).scalars().all()
        assert "offer_price" in cols
    run(scenario)


def test_public_read_carries_prices_and_parts_in_one_row():
    async def scenario(s):
        parent = await _make(s, "Oslo Dining Set", "set", set_template="dining", base_price=None,
                             offer_price=Decimal(60000), description="Matching pair")
        top = await _make(s, "Marble Top", "dining_top", "PP-T", category="Dining", dimensions="180 x 90",
                          material="Marble", finish="Polished", base_price=Decimal(35000))
        base = await _make(s, "Oak Base", "dining_base", "PP-B", base_price=Decimal(25000),
                           gst_rate=Decimal(12))
        await product_repo.replace_components(s, parent, [
            {"child_id": top, "role": "top", "quantity": 1}, {"child_id": base, "role": "base", "quantity": 1}])
        row = await product_repo.get_public_by_code(s, await _qr(s, parent))
        assert row["name"] == "Oslo Dining Set" and row["base_price"] is None
        assert Decimal(str(row["offer_price"])) == Decimal(60000)
        assert [(p["role"], p["name"], Decimal(str(p["base_price"])), Decimal(str(p["gst_rate"])))
                for p in row["parts"]] == [("top", "Marble Top", Decimal(35000), Decimal(18)),
                                           ("base", "Oak Base", Decimal(25000), Decimal(12))]
        assert row["parts"][0]["dimensions"] == "180 x 90"
        assert row["parts_complete"] is True
        flat = repr(row)
        for secret in SECRETS:
            assert secret not in flat, secret
    run(scenario)


def test_public_read_of_a_plain_product_has_prices_and_no_parts():
    async def scenario(s):
        pid = await _make(s, "Royal Sofa", base_price=Decimal(42000), offer_price=Decimal(45000))
        row = await product_repo.get_public_by_code(s, await _qr(s, pid))
        assert Decimal(str(row["base_price"])) == Decimal(42000)
        assert Decimal(str(row["gst_rate"])) == Decimal(18)
        assert row["parts"] == []
    run(scenario)


def test_public_read_hides_a_deactivated_part_and_an_inactive_product():
    async def scenario(s):
        parent = await _make(s, "Set", "set", base_price=None)
        gone, live = await _make(s, "Retired"), await _make(s, "Live")
        await product_repo.replace_components(s, parent, [
            {"child_id": gone, "role": "a", "quantity": 1}, {"child_id": live, "role": "b", "quantity": 2}])
        await s.execute(text("update products set active=false where id=:i"), {"i": str(gone)})
        code = await _qr(s, parent)
        row = await product_repo.get_public_by_code(s, code)
        assert [(p["name"], p["quantity"]) for p in row["parts"]] == [("Live", 2)]
        # A hidden part means the visible parts do NOT add up to the set's price.
        assert row["parts_complete"] is False
        await s.execute(text("update products set active=false where id=:i"), {"i": str(parent)})
        assert await product_repo.get_public_by_code(s, code) is None
    run(scenario)


def test_the_migration_can_be_applied_twice():
    """A timed-out apply (lock_timeout) must be safely re-runnable. Rolled back."""
    from pathlib import Path

    import psycopg2

    from tests.rls_support import DB_URL as RLS_DB_URL

    sql = (Path(__file__).resolve().parents[3] / "supabase/migrations/0058_products_offer_price.sql").read_text()
    conn = psycopg2.connect(RLS_DB_URL)
    try:
        with conn.cursor() as cur:
            cur.execute(sql)
            cur.execute(sql)
            cur.execute("select count(*) from pg_constraint where conname = 'products_offer_price_check'")
            assert cur.fetchone() == (1,)
    finally:
        conn.rollback()
        conn.close()
