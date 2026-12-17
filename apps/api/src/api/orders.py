"""Orders API — create-from-quote / manual create / guarded status / patch.

Writes only (dashboard reads orders + order_outstanding directly from Supabase
under RLS). Totals ALWAYS computed server-side (gst.py); numbers via allocate().
Status changes are guarded by the pure transition map (services/order_status).
"""

import logging
from datetime import date
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from ..config import get_settings
from ..database import get_api_read_session, get_api_session
from ..repositories import order_repo as repo
from ..repositories import payment_repo
from ..repositories import quotation_repo
from ..services import gst, numbering, order_status
from . import authz
from .deps import get_caller_uid, require_dashboard_key

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/orders", dependencies=[Depends(require_dashboard_key)])


async def _authorize_order(session, caller_uid: str, order_id: UUID):
    """Resolve caller + assert write access to the order's customer. 404 if none.
    Returns the Caller."""
    caller = await authz.resolve_caller(session, caller_uid)
    customer_id = await repo.order_customer_id(session, order_id)
    if customer_id is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")
    await authz.assert_can_write_customer(session, caller, customer_id)
    return caller


class OrderItemIn(BaseModel):
    description: str = Field(min_length=1)
    qty: Decimal = Field(gt=0)
    unit_price: Decimal = Field(ge=0)
    hsn: str = Field(min_length=1)
    gst_rate: Decimal = Field(ge=0, le=100)
    product_id: UUID | None = None
    dimensions: str | None = None
    material: str | None = None
    fabric: str | None = None
    polish: str | None = None
    customization: str | None = None
    unit: str | None = None


class OrderCreate(BaseModel):
    customer_id: UUID
    items: list[OrderItemIn] = Field(min_length=1)
    discount: Decimal = Field(default=Decimal(0), ge=0)
    place_of_supply: str = "GJ"
    # (salesperson_id is derived from the verified caller token, not the body.)
    expected_delivery_date: date | None = None
    notes: str | None = None


class StatusPatch(BaseModel):
    status: str
    reason: str | None = None


class OrderPatch(BaseModel):
    expected_delivery_date: date | None = None
    notes: str | None = None


class ScheduleRowIn(BaseModel):
    label: str | None = None
    due_date: date
    amount: Decimal = Field(gt=0)


class ScheduleReplace(BaseModel):
    rows: list[ScheduleRowIn] = Field(default_factory=list)


def _compute(items: list[OrderItemIn], discount: Decimal, place_of_supply: str):
    settings = get_settings()
    lines = [gst.LineInput(qty=it.qty, unit_price=it.unit_price, gst_rate=it.gst_rate) for it in items]
    totals = gst.compute_document(lines, discount, place_of_supply, settings.HOME_STATE)
    order_items = [
        repo.OrderItem(
            description=it.description, qty=it.qty, unit_price=it.unit_price, hsn=it.hsn,
            gst_rate=it.gst_rate, line_total=gst.compute_line(it.qty, it.unit_price).line_total,
            product_id=it.product_id, dimensions=it.dimensions, material=it.material,
            fabric=it.fabric, polish=it.polish, customization=it.customization, unit=it.unit, sort=i,
        )
        for i, it in enumerate(items)
    ]
    return totals, order_items


@router.post("/from-quote/{quotation_id}", status_code=status.HTTP_201_CREATED)
async def create_from_quote(quotation_id: UUID, caller_uid: str = Depends(get_caller_uid)) -> dict:
    settings = get_settings()
    async with get_api_session() as session:
        caller = await authz.resolve_caller(session, caller_uid)
        src_customer = await quotation_repo.quotation_customer_id(session, quotation_id)
        if src_customer is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Quotation not found")
        await authz.assert_can_write_customer(session, caller, src_customer)
        order_no = await numbering.allocate(session, "ORD")
        order_id = await repo.create_from_quote(
            session, quotation_id, order_no=order_no, advance_pct=settings.DEFAULT_ADVANCE_PCT,
            salesperson_id=UUID(caller.salesperson_id),
        )
        if order_id is None:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                detail="Quotation not found or not approved")
        result = await repo.get_order(session, order_id)
        await quotation_repo.upsert_pipeline_stage(session, result["customer_id"], "order_confirmed")
        await session.commit()
    logger.info("Created order %s from quote %s", order_no, quotation_id)
    return result


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_order(req: OrderCreate, caller_uid: str = Depends(get_caller_uid)) -> dict:
    totals, items = _compute(req.items, req.discount, req.place_of_supply)
    async with get_api_session() as session:
        caller = await authz.resolve_caller(session, caller_uid)
        await authz.assert_can_write_customer(session, caller, str(req.customer_id))
        order_no = await numbering.allocate(session, "ORD")
        order_id = await repo.create_order(
            session, order_no=order_no, customer_id=req.customer_id, totals=totals, items=items,
            salesperson_id=UUID(caller.salesperson_id), expected_delivery_date=req.expected_delivery_date,
            notes=req.notes,
        )
        result = await repo.get_order(session, order_id)
        await quotation_repo.upsert_pipeline_stage(session, str(req.customer_id), "order_confirmed")
        await session.commit()
    logger.info("Created manual order %s", order_no)
    return result


def _assert_cancellable(state: dict) -> None:
    """Refuse a cancellation the physical world contradicts.

    Both messages name the ACTION that unblocks it, not just the obstacle: the person
    reading this is holding a phone and needs to know what to go and do.
    """
    in_transit = int(state.get("in_transit_items") or 0)
    if in_transit:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"{in_transit} item(s) are in transit between workshops — receive or "
                "cancel those consignments first, then cancel the order."
            ),
        )
    open_runs = int(state.get("open_delivery_items") or 0)
    if open_runs:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"{open_runs} item(s) are loaded on a delivery that has not completed — "
                "remove them from that run first, then cancel the order."
            ),
        )


@router.get("/{order_id}/cancellation-preview")
async def cancellation_preview(order_id: UUID,
                               caller_uid: str = Depends(get_caller_uid)) -> dict:
    """What cancelling this order would mean — for the confirm dialog.

    Read-only. Exists so the operator sees the consequences BEFORE they type a reason:
    money already taken (a refund the business now owes), pieces already delivered,
    and whether anything blocks the cancellation at all. Discovering "₹2,50,000 was
    paid on this" after cancelling is how a showroom loses trust in the tool.
    """
    async with get_api_read_session() as session:
        await _authorize_order(session, caller_uid, order_id)
        state = await repo.cancellation_state(session, order_id)
    if not state:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")

    blockers: list[str] = []
    try:
        _assert_cancellable(state)
    except HTTPException as exc:
        blockers.append(str(exc.detail))

    paid = Decimal(str(state.get("paid") or 0))
    return {
        "order_id": str(order_id),
        "status": state["status"],
        "cancellable": state["status"] in order_status.CANCELLABLE_FROM and not blockers,
        # Distinct from `cancellable`: a delivered order is not blocked by anything
        # physical, it is simply past the point where cancelling is the right verb.
        "status_allows_cancel": state["status"] in order_status.CANCELLABLE_FROM,
        "blockers": blockers,
        "paid": str(paid),
        "refund_due": str(paid) if paid > 0 else "0",
        "delivered_items": int(state.get("delivered_items") or 0),
        "total_items": int(state.get("total_items") or 0),
    }


@router.patch("/{order_id}/status")
async def patch_status(order_id: UUID, req: StatusPatch,
                       caller_uid: str = Depends(get_caller_uid)) -> dict:
    async with get_api_session() as session:
        caller = await _authorize_order(session, caller_uid, order_id)
        cancelling = req.status == "cancelled"
        if cancelling:
            authz.assert_may_remove(caller, action="cancel an order")
        # The cancel path needs the blocker state anyway, and it carries the status —
        # so it replaces the get_status round-trip rather than adding to it.
        state = await repo.cancellation_state(session, order_id) if cancelling else {}
        current = state.get("status") if cancelling else await repo.get_status(session, order_id)
        if current is None or (cancelling and not state):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")
        if not order_status.can_transition(current, req.status):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                detail=f"Illegal transition: {current} → {req.status}")
        if order_status.requires_reason(req.status) and not (req.reason and req.reason.strip()):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                                detail=f"A reason is required to set status '{req.status}'")
        if cancelling:
            _assert_cancellable(state)
        ok = await repo.set_status(
            session, order_id, from_status=current, to_status=req.status,
            reason=req.reason.strip() if req.reason else None,
        )
        if not ok:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                detail="Order status changed concurrently — retry")
        stood_down = {}
        if cancelling:
            # SAME TRANSACTION as the status flip. An order that is cancelled while its
            # workshops are still queued for it — and still being sent stage reminders
            # — is the failure this whole route exists to prevent.
            stood_down = await repo.cancel_open_production(session, order_id)
        await session.commit()

    if cancelling:
        paid = Decimal(str(state.get("paid") or 0))
        logger.info(
            "Cancelled order %s from %s — %s; paid %s%s",
            order_id, current, stood_down, paid,
            " (REFUND OWED)" if paid > 0 else "",
        )
        return {
            "order_id": str(order_id),
            "status": req.status,
            # Echoed back so the dashboard can tell the operator what was stood down
            # and what the business now owes, instead of a bare success.
            **stood_down,
            "refund_due": str(paid) if paid > 0 else "0",
        }
    return {"order_id": str(order_id), "status": req.status}


@router.post("/{order_id}/schedule")
async def set_schedule(order_id: UUID, req: ScheduleReplace,
                       caller_uid: str = Depends(get_caller_uid)) -> dict:
    """Replace an order's unpaid payment schedule (paid rows are preserved)."""
    async with get_api_session() as session:
        await _authorize_order(session, caller_uid, order_id)
        rows = [
            payment_repo.ScheduleRow(label=r.label, due_date=r.due_date, amount=r.amount)
            for r in req.rows
        ]
        await payment_repo.replace_schedule(session, order_id, rows)
        await session.commit()
    return {"order_id": str(order_id), "rows": len(req.rows)}


@router.patch("/{order_id}")
async def patch_order(order_id: UUID, req: OrderPatch,
                      caller_uid: str = Depends(get_caller_uid)) -> dict:
    async with get_api_session() as session:
        await _authorize_order(session, caller_uid, order_id)
        ok = await repo.patch_order(
            session, order_id, expected_delivery_date=req.expected_delivery_date, notes=req.notes
        )
        if not ok:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")
        result = await repo.get_order(session, order_id)
        await session.commit()
    return result
