"""Celery tasks for AI follow-up drafting and inbound message routing.

Layer 2 scope:
  - draft_followup: generates a pending_approval message draft in the DB.
    Content is template-based for now; swap in LLM call when budget is confirmed.
  - handle_inbound_reply: logs the inbound message, triggers draft if AI mode active.

The "human-in-the-loop" flow:
  edge REPEAT visit → draft_followup → messages row (draft_status=pending_approval)
  → salesperson sees ⏳ chip in ConversationThread → approves → send_customer_message
"""

import asyncio
import logging
from datetime import datetime, timezone
from uuid import UUID

from .celery_app import celery_app
from ..config import get_settings
from ..database import make_task_session
from ..repositories.alert_repo import create_alert, get_owner_whatsapp
from ..repositories.assignment_repo import get_primary_salesperson
from ..repositories import inbox_repo, lead_repo
from ..repositories.customer_repo import CustomerInfo, get_customer_by_id, get_customer_by_wa_id, set_wa_id, touch_last_inbound_at
from ..repositories.message_repo import create_message
from ..services.intent import INTENT_LABELS, detect_intents

logger = logging.getLogger(__name__)


_SYSTEM_PROMPT = (
    "You are {salesperson}, a sales consultant at Topaz Furniture — a premium furniture "
    "showroom in Ahmedabad, India. Write a warm, concise WhatsApp follow-up message (max 80 words) "
    "to a customer who just visited the showroom. Be personal, reference their specific interest "
    "if known, and end with exactly one easy yes/no question to keep the conversation going. "
    "Sign off as '— {salesperson}'. No markdown, no bullet points — plain conversational text only."
)


def _template_body(customer: CustomerInfo, salesperson_name: str | None) -> str:
    name_greeting = f"Hi {customer.name}," if customer.name else "Hi there,"
    sign = f"— {salesperson_name}" if salesperson_name else "— The Topaz Team"
    return (
        f"{name_greeting}\n\n"
        "It was wonderful having you at our showroom today! "
        "I wanted to personally follow up — did anything catch your eye? "
        "Whether it's a sofa, a full living room set, or something entirely custom, "
        "I'd love to help you find exactly what you're looking for.\n\n"
        "Just reply here and I'll get back to you right away.\n\n"
        f"{sign}"
    )


async def _llm_draft_body(
    customer: CustomerInfo,
    salesperson_name: str | None,
    recent_messages: list[dict],
    api_key: str,
) -> str:
    import anthropic  # lazy import — optional dependency

    sp = salesperson_name or "The Topaz Team"
    interest = f"Their stated interest: {customer.primary_interest}." if customer.primary_interest else ""
    history = ""
    if recent_messages:
        lines = [f"  [{m['direction']}] {m['content']}" for m in recent_messages]
        history = "Recent conversation:\n" + "\n".join(lines)

    user_prompt = (
        f"Customer name: {customer.name or 'Unknown'}.\n"
        f"{interest}\n"
        f"{history}\n\n"
        "Write the follow-up WhatsApp message now."
    ).strip()

    client = anthropic.AsyncAnthropic(api_key=api_key)
    response = await client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=200,
        system=_SYSTEM_PROMPT.format(salesperson=sp),
        messages=[{"role": "user", "content": user_prompt}],
    )
    return response.content[0].text.strip()


@celery_app.task(
    bind=True,
    name="src.tasks.ai.draft_followup",
    max_retries=2,
    default_retry_delay=5,
    acks_late=True,
)
def draft_followup(self, customer_id: str, visit_id: str | None = None) -> dict:
    """Create a pending_approval AI draft message for a customer visit.

    visit_id is logging context only — inbound-reply triggers pass None.
    Only runs if ai_followup_enabled is true on the customer. Idempotent by
    intent but not by constraint — the caller (recognition pipeline) should only
    enqueue this once per visit.
    """
    try:
        return asyncio.run(_draft_followup(UUID(customer_id), visit_id))
    except Exception as exc:
        logger.exception("draft_followup failed for customer=%s visit=%s", customer_id, visit_id)
        raise self.retry(exc=exc)


async def _draft_followup(customer_id: UUID, visit_id: str | None) -> dict:
    async with make_task_session() as session:
        customer = await get_customer_by_id(session, customer_id)
        if not customer:
            logger.warning("draft_followup: customer %s not found", customer_id)
            return {"status": "skipped", "reason": "customer_not_found"}

        if not customer.ai_followup_enabled:
            logger.info("draft_followup: AI follow-up disabled for customer %s", customer_id)
            return {"status": "skipped", "reason": "ai_followup_disabled"}

        if customer.alerts_muted:
            logger.info("draft_followup: customer %s is muted — no draft", customer_id)
            return {"status": "skipped", "reason": "alerts_muted"}

        sp_info = await get_primary_salesperson(session, customer_id)
        salesperson_name: str | None = None
        if sp_info:
            from sqlalchemy import text as sa_text
            row = await session.execute(
                sa_text("SELECT name FROM salespersons WHERE id = :sid"),
                {"sid": str(sp_info[0])},
            )
            r = row.first()
            if r:
                salesperson_name = str(r.name)

        # Fetch the last 3 messages for context.
        from sqlalchemy import text as sa_text
        msg_rows = await session.execute(
            sa_text(
                "SELECT direction, content FROM messages"
                " WHERE customer_id = :cid ORDER BY created_at DESC LIMIT 3"
            ),
            {"cid": str(customer_id)},
        )
        recent_messages = [{"direction": r.direction, "content": r.content} for r in msg_rows.all()]

        settings = get_settings()
        content: str
        if settings.ANTHROPIC_API_KEY:
            try:
                content = await _llm_draft_body(customer, salesperson_name, recent_messages, settings.ANTHROPIC_API_KEY)
            except Exception:
                logger.warning("LLM draft failed for customer=%s — falling back to template", customer_id, exc_info=True)
                content = _template_body(customer, salesperson_name)
        else:
            content = _template_body(customer, salesperson_name)
        message_id = await create_message(
            session,
            customer_id=customer_id,
            direction="outbound",
            content=content,
            sender_type="ai",
            draft_status="pending_approval",
            status="pending",
            ai_generated=True,
        )
        await session.commit()
        logger.info(
            "AI draft created: message=%s customer=%s visit=%s",
            message_id, customer_id, visit_id,
        )
        return {"status": "drafted", "message_id": str(message_id)}


@celery_app.task(
    bind=True,
    name="src.tasks.ai.handle_inbound_reply",
    max_retries=2,
    default_retry_delay=5,
    acks_late=True,
)
def handle_inbound_reply(
    self,
    wa_id: str,
    content: str,
    wamid: str,
    received_at: str,
    has_text: bool = True,
    profile_name: str | None = None,
    ad_detail: str | None = None,
) -> dict:
    """Log an inbound WhatsApp message and queue an AI draft if appropriate.

    wa_id: customer's number (without +), used to look up the customer row.
    wamid: Meta message id — stored for deduplication.
    """
    try:
        return asyncio.run(_handle_inbound(
            wa_id, content, wamid, received_at,
            has_text=has_text, profile_name=profile_name, ad_detail=ad_detail,
        ))
    except Exception as exc:
        logger.exception("handle_inbound_reply failed for wa_id=%s wamid=%s", wa_id, wamid)
        raise self.retry(exc=exc)


async def _log_unknown_sender(
    session, *, wa_id: str, content: str, wamid: str, at: datetime,
    profile_name: str | None, ad_detail: str | None,
) -> dict:
    """Somebody we do not know wrote in: keep it as a lead, never drop it (0061)."""
    lead_id = await inbox_repo.open_lead_for(session, wa_id)
    if lead_id is None and await inbox_repo.is_staff_number(session, wa_id):
        # Staff answering an alert are not an enquiry.
        logger.info("Inbound from a staff number — not logged as a lead (wamid=%s)", wamid)
        return {"status": "ignored", "reason": "staff_number"}
    created = lead_id is None
    if lead_id is None:
        lead = await lead_repo.create_lead(
            session, created_by=None, name=profile_name, phone=f"+{wa_id.lstrip('+')}",
            source="whatsapp", source_detail=ad_detail, comments=content[:500],
        )
        lead_id = lead["id"]
    await inbox_repo.add_lead_message(
        session, lead_id=lead_id, direction="inbound", content=content,
        status="delivered", wamid=wamid, created_at=at, sender_wa_id=wa_id,
    )
    await inbox_repo.bump_thread(session, lead_id=lead_id, preview=content)
    await session.commit()
    logger.info("Inbound logged on lead %s (new=%s)", lead_id, created)
    return {"status": "lead_created" if created else "lead_message", "lead_id": str(lead_id)}


async def _handle_inbound(
    wa_id: str, content: str, wamid: str, received_at: str, *,
    has_text: bool = True, profile_name: str | None = None, ad_detail: str | None = None,
) -> dict:
    async with make_task_session() as session:
        await inbox_repo.lock_sender(session, wa_id)
        if await inbox_repo.already_stored(session, wamid):
            return {"status": "duplicate"}   # Meta redelivers; the first copy won
        customer = await get_customer_by_wa_id(session, wa_id)
        if not customer:
            return await _log_unknown_sender(
                session, wa_id=wa_id, content=content, wamid=wamid,
                at=datetime.fromisoformat(received_at),
                profile_name=profile_name, ad_detail=ad_detail,
            )

        at = datetime.fromisoformat(received_at).replace(tzinfo=timezone.utc)

        message_id = await create_message(
            session,
            customer_id=customer.id,
            direction="inbound",
            content=content,
            sender_type="customer",
            status="delivered",
            wamid=wamid,
        )
        await touch_last_inbound_at(session, customer.id, at)
        if not customer.wa_id:
            # Matched on `phone`: record the number they wrote from, or nobody can reply.
            await set_wa_id(session, customer.id, wa_id)
        await inbox_repo.bump_thread(session, customer_id=customer.id, preview=content)

        # ── Intent-trigger detection (M5): flag high-value signals for the SP ──
        intents = detect_intents(content) if has_text else []
        alert_recipient: str | None = None
        alert_labels: list[str] = []
        if intents:
            primary = await get_primary_salesperson(session, customer.id)
            sp_id = primary[0] if primary else None
            alert_recipient = primary[1] if primary else await get_owner_whatsapp(session)
            for hit in intents:
                await create_alert(
                    session,
                    customer_id=customer.id,
                    type_=hit.type,
                    salesperson_id=sp_id,
                    detail=hit.matched,
                    message_id=message_id,
                )
                alert_labels.append(INTENT_LABELS.get(hit.type, hit.type))

        await session.commit()
        logger.info(
            "Inbound logged: message=%s customer=%s intents=%s",
            message_id, customer.id, [h.type for h in intents],
        )

        # Fire the salesperson WhatsApp alert (outside the tx; best-effort delivery).
        if intents and alert_recipient:
            from .whatsapp import send_intent_alert  # local import avoids task-module cycle

            send_intent_alert.delay(
                alert_recipient,
                str(customer.id),
                customer.name,
                alert_labels,
                content.strip()[:160],
            )

        # Queue AI draft if the customer is in AI-handler mode and follow-up is enabled.
        result_status = "logged"
        if has_text and customer.ai_followup_enabled and customer.handler_mode == "ai":
            draft_followup.delay(str(customer.id), None)
            result_status = "logged_and_queued_draft"

        return {
            "status": result_status,
            "message_id": str(message_id),
            "intents": [h.type for h in intents],
        }
