"""GET /api/public/products/{code} — the customer side of a QR sticker.

What a customer may see changed on 2026-12-22 (client decision): price, GST rate and the
offer price are now PUBLIC. A customer must still NEVER receive HSN, SKU, stock, stock
status, location, photos or internal ids — not on screen, not in page source, not by
calling the API directly. These tests pin each layer independently:

  * the SQL never reads a forbidden column (query-text check)
  * the response model cannot carry one (schema check)
  * even if the repository returned one by mistake, the HTTP body does not (end-to-end
    through the real app, with the repository stubbed to leak on purpose)
  * malformed / unknown / inactive codes are one uniform 404, and a malformed one never
    reaches the database

No DB, no network: the session and Storage are stubbed.
"""
from contextlib import asynccontextmanager

import pytest
from fastapi.testclient import TestClient
from src.api import public_products
from src.main import create_app
from src.repositories import product_repo
from src.services import storage

FORBIDDEN = ("photos", "photo_keys", "hsn", "stock", "location", "stock_status", "qr_code_id", "id",
             "sku", "kind", "set_template", "child_id", "cost_price")
PRICES = ("base_price", "gst_rate", "offer_price")

LEAKY_ROW = {
    "code": "7K3M9QXA",
    "name": "Royal Sofa",
    "category": "Sofa",
    "description": "Teak frame",
    "sizes": "3-seater",
    "dimensions": "84 x 36 x 32 in",
    "material": "Teak",
    "finish": "Walnut",
    "photo_keys": ["product/p1/m1.jpg"],     # a future bug that joined media
    # A future bug that selected too much — none of this may reach the customer.
    "id": "60000000-0000-0000-0000-000000000001",
    "base_price": 42000,
    "gst_rate": 18,
    "offer_price": 47000,
    "hsn": "9401",
    "sku": "RS-77",
    "stock_status": "in_stock",
    "stock": [{"location": "Godown", "quantity": 3}],
    "parts": [],
}


@pytest.fixture
def wired(monkeypatch):
    state = {"row": dict(LEAKY_ROW), "repo_calls": [], "sign_fails": False}

    @asynccontextmanager
    async def _session():
        yield object()

    async def _get_public(session, code):
        state["repo_calls"].append(code)
        return state["row"]

    async def _sign(bucket, keys, expires_in):
        if state["sign_fails"]:
            raise storage.StorageError("storage down")
        return {k: f"https://signed.example/{k}?token=t" for k in keys}

    monkeypatch.setattr(public_products, "get_api_read_session", _session)
    monkeypatch.setattr(product_repo, "get_public_by_code", _get_public)
    monkeypatch.setattr(storage, "signed_urls_async", _sign)
    return state


@pytest.fixture
def client():
    return TestClient(create_app(), raise_server_exceptions=False)


def _keys(obj) -> set[str]:
    if isinstance(obj, dict):
        return set(obj) | {k for v in obj.values() for k in _keys(v)}
    if isinstance(obj, list):
        return {k for v in obj for k in _keys(v)}
    return set()


# ─── Layer 1: the SQL ───────────────────────────────────────────────────────

@pytest.mark.parametrize("token", ["hsn", "sku", "product_stock", "stock_locations", "stock_status",
                                   "location", "set_template"])
def test_public_sql_never_reads_a_forbidden_column(token):
    assert token not in product_repo.PUBLIC_PRODUCT_SQL


@pytest.mark.parametrize("token", ["base_price", "gst_rate", "offer_price"])
def test_public_sql_reads_the_prices(token):
    assert token in product_repo.PUBLIC_PRODUCT_SQL


def test_public_read_is_one_statement_with_the_parts_embedded():
    """1-2 s from scan to page: every statement is ~128 ms from the VPS to the DB."""
    sql = product_repo.PUBLIC_PRODUCT_SQL
    assert "json_agg" in sql and "product_components" in sql
    assert not hasattr(product_repo, "get_public_parts")


def test_public_sql_only_serves_active_products():
    sql = product_repo.PUBLIC_PRODUCT_SQL
    assert "p.active = true" in sql and "c.active = true" in sql


# ─── Layer 2: the response model ────────────────────────────────────────────

def test_response_model_is_exactly_the_allowlist():
    fields = set(public_products.PublicProduct.model_fields)
    assert fields == {"code", "parts", "parts_complete", *product_repo.PUBLIC_COLUMNS, *PRICES}
    assert not fields & set(FORBIDDEN)


def test_quantity_belongs_to_parts_only_never_to_the_product():
    assert "quantity" not in public_products.PublicProduct.model_fields


def test_a_part_is_exactly_the_allowlist_plus_role_and_quantity():
    fields = set(public_products.PublicPart.model_fields)
    assert fields == {"role", "quantity", "base_price", "gst_rate", *product_repo.PUBLIC_COLUMNS}
    assert not fields & set(FORBIDDEN)
    with pytest.raises(ValueError):
        public_products.PublicPart(role="top", quantity=1, name="X", hsn="9401")


def test_response_model_refuses_extra_fields():
    with pytest.raises(ValueError):
        public_products.PublicProduct(code="7K3M9QXA", name="X", hsn="9401")


# ─── Layer 3: end to end through the real app ───────────────────────────────

def test_http_body_never_carries_a_forbidden_field_even_if_the_repo_leaks(wired, client):
    resp = client.get("/api/public/products/7K3M9QXA")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert not _keys(body) & set(FORBIDDEN)
    assert "9401" not in resp.text and "Godown" not in resp.text and "RS-77" not in resp.text
    assert body["name"] == "Royal Sofa" and body["dimensions"] == "84 x 36 x 32 in"


def test_customers_now_see_price_gst_and_offer(wired, client):
    body = client.get("/api/public/products/7K3M9QXA").json()
    assert (body["base_price"], body["gst_rate"], body["offer_price"]) == (42000, 18, 47000)


def test_prices_may_be_absent(wired, client):
    wired["row"] = {**LEAKY_ROW, "base_price": None, "offer_price": None}
    body = client.get("/api/public/products/7K3M9QXA").json()
    assert body["base_price"] is None and body["offer_price"] is None


def test_needs_no_dashboard_key(wired, client):
    assert client.get("/api/public/products/7K3M9QXA").status_code == 200


def test_customers_get_no_photos_and_storage_is_never_touched(wired, client, monkeypatch):
    async def _boom(*a, **k):
        raise AssertionError("public route signed a photo")

    monkeypatch.setattr(storage, "signed_urls_async", _boom)
    resp = client.get("/api/public/products/7K3M9QXA")
    assert resp.status_code == 200
    assert "photos" not in resp.json() and "product/p1" not in resp.text


@pytest.mark.parametrize("token", ["media", "storage_key", "thumb_key"])
def test_public_sql_never_reads_media(token):
    assert token not in product_repo.PUBLIC_PRODUCT_SQL


def test_response_is_never_cached(wired, client):
    resp = client.get("/api/public/products/7K3M9QXA")
    assert resp.headers["cache-control"] == "no-store"
    assert resp.headers["x-robots-tag"] == "noindex"


def test_code_is_canonicalised_before_the_lookup(wired, client):
    client.get("/api/public/products/7k3m-9qxa")
    assert wired["repo_calls"] == ["7K3M9QXA"]


@pytest.mark.parametrize("code", ["nope", "7K3M9QXU", "' or 1=1 --", "A" * 40])
def test_malformed_code_is_404_and_never_queries(wired, client, code):
    resp = client.get(f"/api/public/products/{code}")
    assert resp.status_code == 404
    assert wired["repo_calls"] == []


def test_unknown_or_inactive_code_is_the_same_404(wired, client):
    wired["row"] = None
    resp = client.get("/api/public/products/7K3M9QXA")
    assert resp.status_code == 404
    assert resp.json() == {"detail": "Product not found"}


# ─── product sets (0057): customers see each part's details and price ─────────

LEAKY_PART = {
    "role": "top", "quantity": 1, "name": "Marble Top", "category": "Dining",
    "description": "Italian marble", "sizes": None, "dimensions": "180 x 90 cm",
    "material": "Marble", "finish": "Polished",
    "base_price": 35000, "gst_rate": 18,
    # A future bug that joined stock/SKU/HSN onto the part — none may reach the customer.
    "hsn": "6802", "sku": "DT-9", "stock_status": "in_stock",
    "child_id": "60000000-0000-0000-0000-000000000002", "photo_keys": ["product/p2/m2.jpg"],
}


def test_a_set_lists_its_parts_with_details_and_prices(wired, client):
    wired["row"] = {**LEAKY_ROW, "base_price": None, "parts": [
        dict(LEAKY_PART), {**LEAKY_PART, "role": "base", "name": "Oslo Base", "quantity": 1, "base_price": 25000}]}
    resp = client.get("/api/public/products/7K3M9QXA")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert [(p["role"], p["name"]) for p in body["parts"]] == [("top", "Marble Top"), ("base", "Oslo Base")]
    assert body["parts"][0]["dimensions"] == "180 x 90 cm" and body["parts"][0]["material"] == "Marble"
    assert [p["base_price"] for p in body["parts"]] == [35000, 25000]
    assert not _keys(body) & set(FORBIDDEN)
    for secret in ("6802", "DT-9", "product/p2", "60000000"):
        assert secret not in resp.text


def test_a_plain_product_has_an_empty_parts_list(wired, client):
    assert client.get("/api/public/products/7K3M9QXA").json()["parts"] == []


def test_every_404_is_a_fresh_exception():
    """A module-level HTTPException re-raised on each miss accumulates traceback frames
    (and their locals) forever on an unauthenticated route."""
    first, second = public_products._not_found(), public_products._not_found()
    assert first is not second
    assert first.status_code == 404 and first.detail == "Product not found"


def test_a_set_with_a_hidden_part_says_so(wired, client):
    """The visible parts of such a set do not add up to its price — the page must not
    present their sum as the set price."""
    wired["row"] = {**LEAKY_ROW, "base_price": None, "parts": [dict(LEAKY_PART)], "parts_complete": False}
    assert client.get("/api/public/products/7K3M9QXA").json()["parts_complete"] is False


def test_parts_complete_defaults_to_true(wired, client):
    assert client.get("/api/public/products/7K3M9QXA").json()["parts_complete"] is True
