"""WhatsApp inbox API (0061).

    GET  /api/inbox/notifications              unread conversations for the caller
    POST /api/inbox/notifications/{id}/clear   clear one, for the caller only
    POST /api/inbox/notifications/clear-all
    GET  /api/inbox/leads/{lead_id}/messages   a lead's WhatsApp thread
    POST /api/inbox/leads/{lead_id}/messages   reply — inside the 24h window only

Customers' threads already have their own screen; this covers people who are not
customers yet, and the bell for both.
"""

import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator

from ..database import get_api_read_session, get_api_session
from ..repositories import inbox_repo as repo, lead_repo
from ..services import roles
from ..services.wa_window import within_service_window
from . import authz
from .deps import get_caller_uid, require_dashboard_key

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/inbox", dependencies=[Depends(require_dashboard_key)])


class LeadReply(BaseModel):
    content: str = Field(max_length=4096)

    @field_validator("content")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("Type a message first")
        return v.strip()


def _scope(caller: authz.Caller) -> dict:
    """Owner-level/admin see every reply. Unassigned enquiries go to whoever works
    enquiries; unclaimed customers to whoever hands them out."""
    return {
        "see_all": caller.role in roles.VIEW_ALL,
        "pool_leads": caller.role in roles.LEAD_CHAT_ANY,
        "pool_customers": caller.role in roles.DISPATCH,
    }


def _shape(row: dict, caller: authz.Caller) -> dict:
    # The front desk assigns customers but does not read their chats (0052).
    hide = caller.role == "front_desk" and row["customer_id"] is not None
    return {**{k: v for k, v in row.items() if k != "total"},
            "preview": "Sent a WhatsApp message" if hide else row["preview"]}


@router.get("/notifications")
async def list_notifications(auth_uid: str = Depends(get_caller_uid)) -> dict:
    async with get_api_read_session() as session:
        caller = await authz.resolve_caller(session, auth_uid)
        rows = await repo.list_notifications(
            session, me=caller.salesperson_id, scope=_scope(caller))
    return {"notifications": [_shape(r, caller) for r in rows],
            "unread_count": rows[0]["total"] if rows else 0}


@router.post("/notifications/clear-all")
async def clear_all(auth_uid: str = Depends(get_caller_uid)) -> dict:
    async with get_api_session() as session:
        caller = await authz.resolve_caller(session, auth_uid)
        cleared = await repo.clear_all(session, me=caller.salesperson_id, scope=_scope(caller))
        await session.commit()
    return {"cleared": cleared}


@router.post("/notifications/{thread_id}/clear")
async def clear_notification(thread_id: UUID, auth_uid: str = Depends(get_caller_uid)) -> dict:
    async with get_api_session() as session:
        caller = await authz.resolve_caller(session, auth_uid)
        if not await repo.clear_notification(session, me=caller.salesperson_id, thread_id=thread_id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Notification not found")
        await session.commit()
    return {"cleared": 1}


async def _lead_or_404(session, caller: authz.Caller, lead_id: UUID) -> dict:
    lead = await lead_repo.get_lead(session, lead_id)
    if lead is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lead not found")
    authz.assert_can_chat_with_lead(caller, lead)
    return lead


@router.get("/leads/{lead_id}/messages")
async def lead_messages(lead_id: UUID, auth_uid: str = Depends(get_caller_uid)) -> dict:
    async with get_api_read_session() as session:
        caller = await authz.resolve_caller(session, auth_uid)
        await _lead_or_404(session, caller, lead_id)
        messages = await repo.list_lead_messages(session, lead_id)
        last_inbound, _ = await repo.lead_last_inbound(session, lead_id)
    return {"messages": messages, "can_reply": within_service_window(last_inbound)}


@router.post("/leads/{lead_id}/messages", status_code=status.HTTP_202_ACCEPTED)
async def reply_to_lead(
    lead_id: UUID, req: LeadReply, auth_uid: str = Depends(get_caller_uid)
) -> dict:
    async with get_api_session() as session:
        caller = await authz.resolve_caller(session, auth_uid)
        await _lead_or_404(session, caller, lead_id)
        last_inbound, send_to = await repo.lead_last_inbound(session, lead_id)
        if not (send_to and within_service_window(last_inbound)):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="WhatsApp only allows replies within 24 hours of their last message — call them instead",
            )
        message_id = await repo.add_lead_message(
            session, lead_id=lead_id, direction="outbound", content=req.content,
            status="pending", sender_id=caller.salesperson_id)
        await session.commit()

    from ..tasks.whatsapp import send_lead_message

    send_lead_message.delay(send_to, req.content, str(message_id))
    logger.info("Lead reply %s queued by %s", message_id, caller.salesperson_id)
    return {"id": str(message_id), "status": "pending"}
