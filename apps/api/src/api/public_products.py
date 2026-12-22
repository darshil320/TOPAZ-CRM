"""Customer-facing product lookup for the QR sticker page (0053).

NO auth, NO dashboard key — whoever holds the sticker holds the code. Registered
without require_dashboard_key, like the public quote route; the dashboard page that
calls it (/p/[code]) renders server-side, so the browser never sees this API either.

WHAT A CUSTOMER SEES: the product's details, its price and GST rate, and its
GST-inclusive offer price (0058) — prices became public on 2026-12-22 (client decision;
before that they were staff-only). HSN, SKU, stock, stock status, location, photos and
internal ids still never leave this route. Three things hold that, any one is enough:
  1. product_repo.PUBLIC_PRODUCT_SQL selects an allowlist — the forbidden columns
     are never read;
  2. `PublicProduct` is the response_model with extra="forbid", so FastAPI serialises
     those fields and nothing else even if a future change put more in the dict;
  3. tests/test_product_public.py pins both.

A SET (0057) also lists its parts — each with the same details, its own price and GST
rate, its role and how many go into the set. The offer belongs to the set as a whole.

No photos: customers see text details only (client decision, 2026-11-19). Staff still
see photos in their own view.

An unknown, malformed or deactivated code is a uniform 404 — the response never says
which, so codes cannot be probed for "exists but hidden".
"""

import logging

from fastapi import APIRouter, HTTPException, Response, status
from pydantic import BaseModel, ConfigDict

from ..database import get_api_read_session
from ..repositories import product_repo
from ..services import product_codes

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/public/products")


class PublicPart(BaseModel):
    """One part of a set, as a customer sees it: the product allowlist plus its role
    ("top", "base", "Ottoman") and how many of it the set contains. `quantity` here is
    the set's composition, not stock."""

    model_config = ConfigDict(extra="forbid")

    role: str
    quantity: int = 1
    base_price: float | None = None     # excl. GST; None = price on request
    gst_rate: float | None = None
    name: str
    category: str | None = None
    description: str | None = None
    sizes: str | None = None
    dimensions: str | None = None
    material: str | None = None
    finish: str | None = None


class PublicProduct(BaseModel):
    """Everything a customer may see. Adding a field here publishes it to anyone who
    scans a sticker — same sign-off as product_repo.PUBLIC_COLUMNS."""

    model_config = ConfigDict(extra="forbid")

    code: str
    name: str
    category: str | None = None
    description: str | None = None
    sizes: str | None = None
    dimensions: str | None = None
    material: str | None = None
    finish: str | None = None
    base_price: float | None = None     # excl. GST; always None for a set (priced by its parts)
    gst_rate: float | None = None
    offer_price: float | None = None    # GST-INCLUSIVE; None = "ask a salesperson"
    parts: list[PublicPart] = []        # empty unless the product is a set
    # False when a part of the set is hidden (deactivated) — the parts shown then do not
    # add up to the set's price. Says nothing about WHICH part.
    parts_complete: bool = True


def _not_found() -> HTTPException:
    """A NEW exception per miss: re-raising one module-level instance would grow its
    traceback (and keep every request's locals alive) on each junk code — an
    unauthenticated memory leak."""
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")


def _pick(row: dict, columns: tuple[str, ...]) -> dict:
    return {c: row.get(c) for c in columns}


def to_public_part(row: dict) -> PublicPart:
    """A part from the allowlist only — never `**row`."""
    return PublicPart(role=row["role"], quantity=row["quantity"],
                      **_pick(row, product_repo.PUBLIC_COLUMNS),
                      **_pick(row, product_repo.PUBLIC_PART_PRICE_COLUMNS))


def to_public(row: dict) -> PublicProduct:
    """Build the response from the allowlist only — never `**row`."""
    return PublicProduct(
        code=row["code"],
        parts=[to_public_part(p) for p in row.get("parts") or []],
        parts_complete=row.get("parts_complete") is not False,
        **_pick(row, product_repo.PUBLIC_COLUMNS),
        **_pick(row, product_repo.PUBLIC_PRICE_COLUMNS),
    )


@router.get("/{code}", response_model=PublicProduct)
async def public_product(code: str, response: Response) -> PublicProduct:
    canonical = product_codes.normalize_code(code)
    if canonical is None:
        raise _not_found()
    # Read-only and public: ONE statement (product + parts), no BEGIN/COMMIT round trips.
    # Deliberately NOT cached — edits must show on the very next scan (Cache-Control below).
    async with get_api_read_session() as session:
        row = await product_repo.get_public_by_code(session, canonical)
    if row is None:
        raise _not_found()

    # Edits must show on the next scan: nothing may cache this.
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Robots-Tag"] = "noindex"
    return to_public(row)
