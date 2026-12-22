"""Products API — create/edit with stock, the QR image, sticker PDFs (0053).

Writes come through here rather than straight to Supabase because a product save is
the product row AND its stock at four locations: one transaction, validated as a
whole, audited with the stock delta. product_stock has no browser write grant at all.

Reads stay on Supabase under RLS (list, detail, staff scan view) — the house pattern.
The customer-facing read is api/public_products.py, not this router.

Who: create/edit/print = roles.PRODUCT_MANAGE (owner-level, admin, front desk). The QR image is
for any staff member (it encodes nothing a sticker does not already show).
Deactivation stays on the existing dashboard action (NO_REMOVAL applies there).
"""

import logging
import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy.exc import IntegrityError

from ..config import get_settings
from ..database import get_api_read_session, get_api_session
from ..repositories import audit_repo, product_repo
from ..services import product_codes, product_sets, qr_stickers, roles, stock_ledger, storage
from . import authz
from .deps import get_caller_uid, require_dashboard_key

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/products", dependencies=[Depends(require_dashboard_key)])

StockStatus = Literal["in_stock", "low_stock", "out_of_stock", "made_to_order"]
ProductKind = Literal["standard", "dining_base", "dining_top", "set"]
_DINING_PART_KINDS = ("dining_base", "dining_top")
_SET_STOCK_NOTE = "Converted to a set — a set has no stock of its own"

# Mirrors products_sku_format (0056): printable, no spaces, no quoting hazards.
_SKU_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,39}$")
_SKU_INDEX = "products_sku_key"


class StockLine(BaseModel):
    location_id: UUID
    quantity: int = Field(ge=0, le=100_000)


class ComponentIn(BaseModel):
    """One part of a set: any existing non-set product, with a role and a quantity."""

    child_id: UUID
    role: str = Field(min_length=1, max_length=product_sets.MAX_ROLE_LENGTH)
    quantity: int = Field(default=1, ge=1, le=product_sets.MAX_QUANTITY)

    @field_validator("role", mode="before")
    @classmethod
    def _strip_role(cls, v):
        return v.strip() if isinstance(v, str) else v


class ProductSave(BaseModel):
    """The whole editable record. A full replace (PUT semantics) on purpose: the
    mobile form always sends every field, so "omitted" vs "cleared" never arises."""

    name: str = Field(min_length=1, max_length=200)
    # "standard" is everything sold as one piece; the two dining kinds are the halves of
    # a dining table, each with its own SKU, price and stock (0056); "set" is a parent
    # product made of other products (0057) — no price or stock of its own.
    kind: ProductKind = "standard"
    sku: str | None = Field(default=None, max_length=40)
    # Sets only. The template names the shape ('dining' = a top and a base; None = any
    # parts). `components` is the WHOLE parts list; omitted on an edit = keep the parts.
    set_template: str | None = Field(default=None, max_length=31)
    components: list[ComponentIn] | None = Field(default=None, max_length=product_sets.MAX_PARTS)
    category: str | None = Field(default=None, max_length=80)
    description: str | None = Field(default=None, max_length=4000)
    sizes: str | None = Field(default=None, max_length=300)
    dimensions: str | None = Field(default=None, max_length=300)
    material: str | None = Field(default=None, max_length=200)
    finish: str | None = Field(default=None, max_length=200)
    base_price: Decimal | None = Field(default=None, ge=0, le=Decimal("9999999999.99"))
    gst_rate: Decimal = Field(default=Decimal(18), ge=0, le=Decimal("99.99"))
    # GST-INCLUSIVE offer customers see behind "View offer" on the QR page (0058). A set
    # may carry one too (it has no base price, but can be offered at one price).
    offer_price: Decimal | None = Field(default=None, gt=0, le=Decimal("9999999999.99"),
                                        decimal_places=2)
    hsn: str = Field(default="9403", pattern=r"^[0-9]{4,8}$")
    unit: str = Field(default="nos", min_length=1, max_length=20)
    stock_status: StockStatus = "in_stock"
    stock: list[StockLine] = Field(default_factory=list, max_length=50)
    # Edit only: the quantities the form was LOADED with. When present, a save is
    # refused (409) if any of them moved since — two people counting the Godown at
    # once must not silently overwrite each other.
    stock_loaded: list[StockLine] | None = Field(default=None, max_length=50)
    # Why the count changed ("recount", "received from workshop") — stored on the
    # stock-ledger rows this save writes.
    stock_note: str | None = Field(default=None, max_length=200)

    @field_validator("name", "category", "description", "sizes", "dimensions",
                     "material", "finish", "hsn", "unit", "sku", "stock_note", "set_template",
                     mode="before")
    @classmethod
    def _strip(cls, v):
        if isinstance(v, str):
            v = v.strip()
            return v or None
        return v

    @field_validator("sku")
    @classmethod
    def _sku_format(cls, v):
        if v is None:
            return v
        if not _SKU_PATTERN.match(v):
            raise ValueError("Product code may use letters, digits and . _ / - only (no spaces),"
                             " up to 40 characters")
        return v.upper()

    @model_validator(mode="after")
    def _component_needs_sku(self):
        if self.kind in _DINING_PART_KINDS and self.sku is None:
            raise ValueError("A dining base or top needs a product code (SKU)")
        return self

    @model_validator(mode="after")
    def _set_shape(self):
        if self.kind != product_sets.SET and self.components is not None:
            raise ValueError("A product that is not a set cannot have parts — only a set can")
        product_sets.check_template(self.kind, self.set_template)
        return self

    @model_validator(mode="after")
    def _offer_below_regular(self):
        """An offer at or above the regular price incl. GST is a typo, not an offer. A set's
        regular price lives on its parts, so the dashboard warns for sets instead."""
        if self.offer_price is None or self.base_price is None or self.kind == product_sets.SET:
            return self
        regular = (self.base_price * (1 + self.gst_rate / 100)).quantize(Decimal("0.01"))
        if self.offer_price >= regular:
            raise ValueError(f"The offer price must be lower than the regular price incl. GST (₹{regular})")
        return self

    @model_validator(mode="after")
    def _one_line_per_location(self):
        ids = [line.location_id for line in self.stock]
        if len(ids) != len(set(ids)):
            raise ValueError("Each location may appear only once in the stock list")
        return self

    def loaded_quantities(self) -> dict[str, int] | None:
        if self.stock_loaded is None:
            return None
        return {str(line.location_id): line.quantity for line in self.stock_loaded}

    def product_fields(self) -> dict:
        return self.model_dump(include=set(product_repo.EDITABLE_COLUMNS))

    def fields_for_write(self, before: dict[str, int]) -> dict:
        """The columns to write. For a dining part the status follows the quantity
        (stock_ledger.derive_stock_status) instead of trusting the dropdown."""
        fields = self.product_fields()
        if self.kind == "standard":
            return fields
        if self.kind == product_sets.SET:       # no price and no stock of its own
            return {**fields, "base_price": None, "stock_status": "in_stock"}
        total = stock_ledger.total_after(before, self.quantities())
        threshold = get_settings().DINING_LOW_STOCK_THRESHOLD
        return {**fields, "stock_status": stock_ledger.derive_stock_status(
            total, self.stock_status, low_threshold=threshold)}

    def quantities(self) -> dict[str, int]:
        if self.kind == product_sets.SET:
            return {}
        return {str(line.location_id): line.quantity for line in self.stock}

    def target_quantities(self, before: dict[str, int]) -> dict[str, int]:
        """What stock should be after this save. A set holds none, so converting a
        stocked product to a set zeroes its counts (through the ledger, not silently)."""
        if self.kind == product_sets.SET:
            return {loc: 0 for loc, qty in before.items() if qty}
        return self.quantities()

    def ledger_note(self) -> str | None:
        return self.stock_note or (_SET_STOCK_NOTE if self.kind == product_sets.SET else None)

    def parts(self) -> list[product_sets.Part]:
        return [product_sets.Part(c.child_id, c.role, c.quantity) for c in self.components or []]


class StickerRequest(BaseModel):
    product_ids: list[UUID] = Field(min_length=1, max_length=300)
    size: Literal["small", "medium", "large"] = "small"
    layout: Literal["sheet", "roll"] = "sheet"
    copies: int = Field(default=1, ge=1, le=20)


async def _manager(session, uid: str) -> authz.Caller:
    caller = await authz.resolve_caller(session, uid)
    authz.assert_role(caller, set(roles.PRODUCT_MANAGE), action="manage products and stock")
    return caller


async def _check_locations(session, body: ProductSave) -> None:
    unknown = set(body.quantities()) - await product_repo.active_location_ids(session)
    if unknown:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail="Stock names a location that does not exist or is retired"
                                   " — refresh the page and try again")


async def _check_sku(session, body: ProductSave, *, exclude_id: UUID | None = None) -> None:
    """Refuse a SKU another product already holds, naming it — before any write."""
    if body.sku is None:
        return
    holder = await product_repo.sku_owner(session, body.sku, exclude_id=exclude_id)
    if holder is not None:
        raise _sku_conflict(body.sku, holder)


def _sku_conflict(sku: str, holder: str | None = None) -> HTTPException:
    who = f" (used by \"{holder}\")" if holder else ""
    return HTTPException(status_code=status.HTTP_409_CONFLICT,
                         detail=f"Product code {sku} is already in use{who} — choose another")


def _is_sku_violation(exc: IntegrityError) -> bool:
    return _SKU_INDEX in str(exc.orig)


def _carry_identity(body: ProductSave, existing: dict) -> ProductSave:
    """A full-replace PUT whose `kind`/`sku` were never sent (an old browser tab or a
    cached mobile form from before 0056) must not read as "standard, no SKU" — that
    would quietly drop a dining part out of the picker and break every draft quote that
    uses it, or demote a set. Absent means unchanged; an explicit value always wins.
    A set's template follows its kind: carried while it stays a set, cleared otherwise."""
    sent = body.model_fields_set
    carried = {k: existing[k] for k in ("kind", "sku") if k not in sent}
    kind = carried.get("kind", body.kind)
    if kind != product_sets.SET:
        carried["set_template"] = None
    elif "set_template" not in sent:
        carried["set_template"] = existing.get("set_template")
    return body.model_copy(update=carried) if carried else body


@dataclass(frozen=True)
class _PartsPlan:
    """What a save does to a set's parts: drop them (kind leaves 'set'), write a new
    list, or leave them alone. `before` feeds the audit entry."""

    drop: bool = False
    write: list[product_sets.Part] | None = None
    before: list[dict] | None = None


def _rows(parts: list[product_sets.Part]) -> list[dict]:
    return [{"child_id": p.child_id, "role": p.role, "quantity": p.quantity} for p in parts]


def _audit_rows(rows: list[dict]) -> list[dict]:
    return [{**r, "child_id": str(r["child_id"])} for r in rows]


async def _validated_parts(
    session, template: str | None, parts: list[product_sets.Part], parent_id: UUID | None
) -> list[product_sets.Part]:
    """`parts` checked against the template AND the catalog — 422 with a plain sentence,
    before any write."""
    try:
        cleaned = product_sets.validate_parts(template, parts, parent_id=parent_id)
        kinds = await product_repo.kinds_by_id(session, [p.child_id for p in cleaned])
        product_sets.validate_children(cleaned, kinds)
    except product_sets.SetError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    return cleaned


async def _replace_parts(session, product_id: UUID, rows: list[dict]) -> None:
    """Write a set's parts. A part deleted or turned into a set between validation and
    this write trips an FK/trigger: that is the operator's stale view, not a server fault."""
    try:
        await product_repo.replace_components(session, product_id, rows)
    except IntegrityError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A part of this set was changed or removed while you were saving —"
                   " reload the page and try again",
        ) from exc


def _stored_parts(rows: list[dict]) -> list[product_sets.Part]:
    return [product_sets.Part(r["child_id"], r["role"], r["quantity"]) for r in rows]


async def _plan_parts(session, body: ProductSave, existing: dict, product_id: UUID) -> _PartsPlan:
    was_set = existing["kind"] == product_sets.SET
    if body.kind != product_sets.SET:
        return _PartsPlan(drop=was_set,
                          before=await product_repo.get_components(session, product_id) if was_set else None)
    keep = was_set and body.components is None
    if keep and body.set_template == existing.get("set_template"):
        return _PartsPlan()                      # parts not sent, shape unchanged: keep them
    if not was_set:
        sets = await product_repo.parent_set_names(session, product_id)
        if sets:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"This product is already a part of {', '.join(sets)} — remove it from"
                       " there before turning it into a set itself")
    before = await product_repo.get_components(session, product_id) if was_set else []
    # A new template with the parts left as they were: those parts must fit the new shape
    # (the DB does not enforce it), so they are checked like freshly sent ones.
    wanted = _stored_parts(before) if keep else body.parts()
    parts = await _validated_parts(session, body.set_template, wanted, product_id)
    return _PartsPlan(write=None if _rows(parts) == before else parts, before=before)


async def _check_kind_change(session, body: ProductSave, existing: dict, product_id: UUID) -> None:
    if body.kind == existing["kind"]:
        return
    if await product_repo.bundle_line_count(session, product_id) > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This product is used in dining-table quotations or orders — its type cannot be"
                   " changed. Deactivate it and add a new part instead.",
        )


def _qr_url(code: str) -> str:
    settings = get_settings()
    base = product_codes.qr_base_url(settings.PRODUCT_QR_BASE_URL, settings.DASHBOARD_URL)
    return product_codes.product_url(base, code)


async def _write_stock(session, product_id: UUID, body: ProductSave, before: dict[str, int],
                       *, actor_id: str, reason: str) -> dict[str, list[int]]:
    """Apply the save's stock to product_stock and the ledger; returns the audit delta."""
    after = body.target_quantities(before)
    await product_repo.upsert_stock(session, product_id, after, actor_id=actor_id)
    await product_repo.record_movements(
        session, product_id,
        stock_ledger.movement_rows(before, after, reason=reason, note=body.ledger_note()),
        actor_id=actor_id,
    )
    return product_repo.stock_changes(before, after)


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_product(body: ProductSave, uid: str = Depends(get_caller_uid)) -> dict:
    async with get_api_session() as session:
        caller = await _manager(session, uid)
        await _check_locations(session, body)
        await _check_sku(session, body)
        parts = (await _validated_parts(session, body.set_template, body.parts(), None)
                 if body.kind == product_sets.SET else [])
        fields = body.fields_for_write({})
        try:
            created = await product_repo.create_product(session, fields)
        except IntegrityError as exc:  # lost a race for the SKU between check and insert
            if _is_sku_violation(exc):
                raise _sku_conflict(body.sku or "") from exc
            raise
        stock = await _write_stock(session, created["id"], body, {},
                                   actor_id=caller.salesperson_id, reason="initial")
        payload = {**fields, "stock": stock}
        if parts:
            await _replace_parts(session, created["id"], _rows(parts))
            payload["components"] = {"before": [], "after": _audit_rows(_rows(parts))}
        await audit_repo.record(
            session, entity="product", entity_id=created["id"], action="product_created",
            actor=caller.salesperson_id, payload=payload,
        )
        await session.commit()
    code = created["qr_code"]
    return {"id": str(created["id"]), "qr_code": code, "url": _qr_url(code)}


async def _apply_parts(session, product_id: UUID, plan: _PartsPlan) -> dict | None:
    """Write the plan's parts change; returns its audit entry, or None if nothing moved."""
    if plan.drop:
        await _replace_parts(session, product_id, [])
        return {"before": _audit_rows(plan.before or []), "after": []}
    if plan.write is None:
        return None
    await _replace_parts(session, product_id, _rows(plan.write))
    return {"before": _audit_rows(plan.before or []), "after": _audit_rows(_rows(plan.write))}


async def _update_row(session, product_id: UUID, fields: dict, body: ProductSave) -> None:
    try:
        await product_repo.update_product(session, product_id, fields)
    except IntegrityError as exc:
        if _is_sku_violation(exc):
            raise _sku_conflict(body.sku or "") from exc
        raise


@router.put("/{product_id}")
async def update_product(
    product_id: UUID, body: ProductSave, uid: str = Depends(get_caller_uid)
) -> dict:
    async with get_api_session() as session:
        caller = await _manager(session, uid)
        # Lock first, read second: `existing` decides what to drop and carry, so it must
        # not be a snapshot taken before a concurrent save of this product committed.
        await product_repo.lock_product(session, product_id)
        existing = await product_repo.get_product(session, product_id)
        if existing is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")
        body = _carry_identity(body, existing)
        await _check_locations(session, body)
        await _check_sku(session, body, exclude_id=product_id)
        await _check_kind_change(session, body, existing, product_id)
        plan = await _plan_parts(session, body, existing, product_id)
        before = await product_repo.get_stock(session, product_id)
        loaded = body.loaded_quantities()
        if loaded is not None and product_repo.stale_locations(before, loaded):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Someone changed this product's stock after you opened the form —"
                       " reload the page and enter your change again",
            )
        fields = body.fields_for_write(before)
        # The parts go BEFORE the kind leaves 'set' and arrive AFTER it becomes one — the
        # database refuses both the other way round (0057 guards).
        components = await _apply_parts(session, product_id, plan) if plan.drop else None
        await _update_row(session, product_id, fields, body)
        if not plan.drop:
            components = await _apply_parts(session, product_id, plan)
        stock_moves = await _write_stock(session, product_id, body, before,
                                         actor_id=caller.salesperson_id, reason="adjustment")
        changed_fields = {k: v for k, v in fields.items() if existing.get(k) != v}
        if changed_fields or stock_moves or components:
            payload = {"fields": changed_fields, "stock": stock_moves}
            await audit_repo.record(
                session, entity="product", entity_id=product_id, action="product_updated",
                actor=caller.salesperson_id,
                payload={**payload, "components": components} if components else payload,
            )
        await session.commit()
    code = existing["qr_code"]      # never rewritten: the sticker on the shelf stays valid
    return {"id": str(product_id), "qr_code": code, "url": _qr_url(code)}


@router.get("/{product_id}/qr")
async def product_qr(product_id: UUID, uid: str = Depends(get_caller_uid)) -> dict:
    """The sticker's QR as an SVG data URI, for the product page preview."""
    async with get_api_read_session() as session:
        caller = await authz.resolve_caller(session, uid)
        authz.assert_role(caller, set(roles.STOCK_VIEW), action="view product QR codes")
        product = await product_repo.get_product(session, product_id)
    if product is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")
    url = _qr_url(product["qr_code"])
    return {"code": product["qr_code"], "url": url, "image": qr_stickers.qr_data_uri(url)}


def _enqueue_sticker_render(job_id: str, products: list[dict], body: "StickerRequest", base_url: str) -> None:
    # Lazy: tasks.qr_stickers drags Celery + Playwright into the web process
    # (import-light rule), same as quotations._enqueue_pdf_render.
    from ..tasks.qr_stickers import render_qr_stickers

    render_qr_stickers.delay(job_id, products, body.size, body.layout, body.copies, base_url)


@router.post("/stickers", status_code=status.HTTP_202_ACCEPTED)
async def queue_sticker_pdf(body: StickerRequest, uid: str = Depends(get_caller_uid)) -> dict:
    """Queue a printable PDF of QR stickers (A4 sheet, or one per label for a roll
    printer). Headless Chromium spikes ~1GB per render, so it runs in the Celery worker,
    never in the 1GB api container (infra/hetzner/docker-compose.prod.yml). Poll
    GET /products/stickers/{job_id} for the signed URL."""
    settings = get_settings()
    unique_ids = list(dict.fromkeys(body.product_ids))
    if len(unique_ids) * body.copies > settings.PRODUCT_QR_MAX_STICKERS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"At most {settings.PRODUCT_QR_MAX_STICKERS} stickers per PDF —"
                   " print in smaller batches or fewer copies",
        )
    async with get_api_session() as session:
        await _manager(session, uid)
        rows = await product_repo.sticker_rows(session, unique_ids)
    if not rows:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail="None of the selected products exist any more")

    # Only what a sticker prints travels to the worker: name + code, never a price.
    products = [{"name": r["name"], "qr_code": r["qr_code"]} for r in rows]
    base = product_codes.qr_base_url(settings.PRODUCT_QR_BASE_URL, settings.DASHBOARD_URL)
    job_id = str(uuid4())
    try:
        _enqueue_sticker_render(job_id, products, body, base)
    except Exception as exc:  # a broker hiccup is not a 500 for the operator
        logger.warning("Could not enqueue sticker render (%d products): %s", len(products), exc)
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY,
                            detail="Could not start the sticker PDF — try again in a moment") from exc
    return {"job_id": job_id, "count": len(products) * body.copies}


@router.get("/stickers/{job_id}")
async def sticker_pdf_url(job_id: UUID, uid: str = Depends(get_caller_uid)) -> dict:
    """Signed URL of a finished sticker PDF; 404 until the worker has stored it."""
    settings = get_settings()
    async with get_api_read_session() as session:
        await _manager(session, uid)
    key = qr_stickers.sticker_pdf_key(job_id)
    try:
        if await storage.object_size_async(settings.DOCUMENTS_BUCKET, key) is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                                detail="Sticker PDF not ready yet")
        url = await storage.signed_url_async(
            settings.DOCUMENTS_BUCKET, key, expires_in=settings.PRODUCT_QR_PDF_URL_TTL_S
        )
    except storage.StorageError as exc:
        logger.error("Sticker PDF lookup failed for %s: %s", job_id, exc)
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY,
                            detail="Could not fetch the sticker PDF — try again") from exc
    return {"url": url, "filename": f"topaz-qr-stickers-{str(job_id)[:8]}.pdf"}
