"""GET /api/public/products/{code} — the customer side of a QR sticker.

The strict client requirement: a customer must NEVER receive price, GST, HSN, stock or
location — not on screen, not in page source, not by calling the API directly. These
tests pin each layer independently:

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

FORBIDDEN = ("photos", "photo_keys", "base_price", "gst_rate", "hsn", "price", "gst", "stock", "location",
             "stock_status", "qr_code_id", "id", "sku", "kind", "set_template", "child_id")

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
    "hsn": "9401",
    "stock_status": "in_stock",
    "stock": [{"location": "Godown", "quantity": 3}],
}


@pytest.fixture
def wired(monkeypatch):
    state = {"row": dict(LEAKY_ROW), "repo_calls": [], "sign_fails": False, "parts": [], "part_calls": []}

    @asynccontextmanager
    async def _session():
        yield object()

    async def _get_public(session, code):
        state["repo_calls"].append(code)
        return state["row"]

    async def _get_parts(session, code):
        state["part_calls"].append(code)
        return state["parts"]

    async def _sign(bucket, keys, expires_in):
        if state["sign_fails"]:
            raise storage.StorageError("storage down")
        return {k: f"https://signed.example/{k}?token=t" for k in keys}

    monkeypatch.setattr(public_products, "get_api_read_session", _session)
    monkeypatch.setattr(product_repo, "get_public_by_code", _get_public)
    monkeypatch.setattr(product_repo, "get_public_parts", _get_parts)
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

@pytest.mark.parametrize("token", ["base_price", "gst_rate", "hsn", "product_stock",
                                   "stock_locations", "stock_status", "location"])
def test_public_sql_never_reads_a_forbidden_column(token):
    assert token not in product_repo.PUBLIC_PRODUCT_SQL


def test_public_sql_only_serves_active_products():
    assert "p.active = true" in product_repo.PUBLIC_PRODUCT_SQL


# ─── Layer 2: the response model ────────────────────────────────────────────

def test_response_model_is_exactly_the_allowlist():
    fields = set(public_products.PublicProduct.model_fields)
    assert fields == {"code", "parts", *product_repo.PUBLIC_COLUMNS}
    assert not fields & set(FORBIDDEN)


def test_quantity_belongs_to_parts_only_never_to_the_product():
    assert "quantity" not in public_products.PublicProduct.model_fields


def test_a_part_is_exactly_the_allowlist_plus_role_and_quantity():
    fields = set(public_products.PublicPart.model_fields)
    assert fields == {"role", "quantity", *product_repo.PUBLIC_COLUMNS}
    assert not fields & set(FORBIDDEN)
    with pytest.raises(ValueError):
        public_products.PublicPart(role="top", quantity=1, name="X", base_price=1)


def test_response_model_refuses_extra_fields():
    with pytest.raises(ValueError):
        public_products.PublicProduct(code="7K3M9QXA", name="X", base_price=1)


# ─── Layer 3: end to end through the real app ───────────────────────────────

def test_http_body_never_carries_a_forbidden_field_even_if_the_repo_leaks(wired, client):
    resp = client.get("/api/public/products/7K3M9QXA")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert not _keys(body) & set(FORBIDDEN)
    assert "42000" not in resp.text and "9401" not in resp.text and "Godown" not in resp.text
    assert body["name"] == "Royal Sofa" and body["dimensions"] == "84 x 36 x 32 in"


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


# ─── product sets (0057): customers see the parts' details — never their prices ─────────

LEAKY_PART = {
    "role": "top", "quantity": 1, "name": "Marble Top", "category": "Dining",
    "description": "Italian marble", "sizes": None, "dimensions": "180 x 90 cm",
    "material": "Marble", "finish": "Polished",
    # A future bug that joined price/stock/SKU onto the part — none may reach the customer.
    "base_price": 35000, "gst_rate": 18, "hsn": "6802", "sku": "DT-9", "stock_status": "in_stock",
    "child_id": "60000000-0000-0000-0000-000000000002", "photo_keys": ["product/p2/m2.jpg"],
}


def test_a_set_lists_its_parts_with_details_only(wired, client):
    wired["parts"] = [dict(LEAKY_PART), {**LEAKY_PART, "role": "base", "name": "Oslo Base", "quantity": 1}]
    resp = client.get("/api/public/products/7K3M9QXA")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert [(p["role"], p["name"]) for p in body["parts"]] == [("top", "Marble Top"), ("base", "Oslo Base")]
    assert body["parts"][0]["dimensions"] == "180 x 90 cm" and body["parts"][0]["material"] == "Marble"
    assert not _keys(body) & set(FORBIDDEN)
    for secret in ("35000", "6802", "DT-9", "product/p2", "60000000"):
        assert secret not in resp.text


def test_a_plain_product_has_an_empty_parts_list(wired, client):
    assert client.get("/api/public/products/7K3M9QXA").json()["parts"] == []


def test_the_parts_lookup_uses_the_canonical_code(wired, client):
    client.get("/api/public/products/7k3m-9qxa")
    assert wired["part_calls"] == ["7K3M9QXA"]


def test_an_unknown_code_never_looks_up_parts(wired, client):
    wired["row"] = None
    assert client.get("/api/public/products/7K3M9QXA").status_code == 404
    assert wired["part_calls"] == []


@pytest.mark.parametrize("token", ["base_price", "gst_rate", "hsn", "sku", "product_stock", "stock_locations",
                                   "media", "storage_key", "thumb_key", "stock_status"])
def test_public_parts_sql_never_reads_a_forbidden_column(token):
    assert token not in product_repo.PUBLIC_PARTS_SQL


def test_public_parts_sql_only_serves_active_sets_and_active_parts():
    sql = product_repo.PUBLIC_PARTS_SQL
    assert "p.active = true" in sql and "c.active = true" in sql


def test_every_404_is_a_fresh_exception():
    """A module-level HTTPException re-raised on each miss accumulates traceback frames
    (and their locals) forever on an unauthenticated route."""
    first, second = public_products._not_found(), public_products._not_found()
    assert first is not second
    assert first.status_code == 404 and first.detail == "Product not found"
