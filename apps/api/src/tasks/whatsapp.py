"""Celery tasks for WhatsApp Cloud API — salesperson alerts + customer messages.

Auth: Meta System User token (WA_TOKEN) sent as Bearer in Authorization header.
Phone-number-ID (WA_PHONE_NUMBER_ID) identifies the sending business number.
All HTTP calls are synchronous (httpx in sync mode) — Celery workers are sync.

Rate limits: Meta enforces per-number per-second limits; the retry policy here
is conservative (3 attempts, 10s initial delay) and backs off on 429s.
"""

import asyncio
import logging
from uuid import UUID

import httpx

from .celery_app import celery_app
from ..config import get_settings
from ..database import make_task_session
from ..repositories import inbox_repo
from ..repositories.message_repo import mark_message_failed, mark_message_sent
from ..services.wa_webhook import parse_error

logger = logging.getLogger(__name__)

_WA_API_BASE = "https://graph.facebook.com/v20.0"
_RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


def _post_wa_payload(payload: dict) -> str | None:
    """POST a message payload to the WhatsApp Cloud API; return the wamid.

    Returns None when WhatsApp is not configured (dev mode — send skipped).
    Raises httpx.HTTPStatusError on non-2xx responses.
    """
    settings = get_settings()
    if not settings.WA_PHONE_NUMBER_ID or not settings.WA_TOKEN:
        logger.warning("WhatsApp not configured — skipping send to %s", payload.get("to"))
        return None

    url = f"{_WA_API_BASE}/{settings.WA_PHONE_NUMBER_ID}/messages"
    resp = httpx.post(
        url,
        json=payload,
        headers={"Authorization": f"Bearer {settings.WA_TOKEN}"},
        timeout=15,
    )
    if resp.status_code >= 400:
        # httpx.HTTPStatusError's own str() is just "400 Bad Request for url ...' — it
        # drops Meta's actual error body, which is the ONLY thing that says WHY (wrong
        # template name, param-count mismatch, template not yet approved, etc). Logged
        # here, once, so every WhatsApp send failure across the whole app — not just
        # this one call site — is diagnosable from the log line instead of needing a
        # second round trip to reproduce it.
        logger.error("WhatsApp API error %s sending to %s: %s",
                    resp.status_code, payload.get("to"), resp.text)
    resp.raise_for_status()
    wamid = resp.json().get("messages", [{}])[0].get("id")
    logger.info("WhatsApp message sent to %s: wamid=%s", payload.get("to"), wamid)
    return wamid


def send_wa_text(to: str, body: str) -> str | None:
    """Free-form text send (24h service window only). to: E.164 without +."""
    return _post_wa_payload(
        {
            "messaging_product": "whatsapp",
            "to": to.lstrip("+"),
            "type": "text",
            "text": {"body": body},
        }
    )


def _download_face_crop(photo_key: str) -> bytes | None:
    """Fetch a private face-crop from Supabase Storage via the service role.

    Returns None (never raises) when Storage is unconfigured or the object is
    missing — the caller falls back to a text-only alert.
    """
    settings = get_settings()
    if not settings.SUPABASE_URL or not settings.SUPABASE_SERVICE_ROLE_KEY:
        logger.info("Supabase Storage not configured — alert will be text-only")
        return None
    url = (
        f"{settings.SUPABASE_URL.rstrip('/')}/storage/v1/object/"
        f"{settings.FACE_CROP_BUCKET}/{photo_key}"
    )
    try:
        resp = httpx.get(
            url,
            headers={
                "Authorization": f"Bearer {settings.SUPABASE_SERVICE_ROLE_KEY}",
                "apikey": settings.SUPABASE_SERVICE_ROLE_KEY,
            },
            timeout=15,
        )
        resp.raise_for_status()
        return resp.content
    except Exception:
        logger.warning("Face-crop download failed for %s — text-only alert", photo_key, exc_info=True)
        return None


def _upload_media_to_meta(jpeg: bytes) -> str | None:
    """Upload image bytes to the WhatsApp Cloud API; return the media id.

    Uploading (vs. a public link) keeps the biometric crop off any public URL —
    Meta holds it transiently for the send. Returns None on any failure.
    """
    settings = get_settings()
    if not settings.WA_PHONE_NUMBER_ID or not settings.WA_TOKEN:
        return None
    url = f"{_WA_API_BASE}/{settings.WA_PHONE_NUMBER_ID}/media"
    try:
        resp = httpx.post(
            url,
            headers={"Authorization": f"Bearer {settings.WA_TOKEN}"},
            data={"messaging_product": "whatsapp", "type": "image/jpeg"},
            files={"file": ("arrival.jpg", jpeg, "image/jpeg")},
            timeout=20,
        )
        resp.raise_for_status()
        return resp.json().get("id")
    except Exception:
        logger.warning("Meta media upload failed — text-only alert", exc_info=True)
        return None


def send_wa_image(to: str, media_id: str, caption: str) -> str | None:
    """Send an uploaded image (by media id) with a caption. 24h-window rules apply."""
    return _post_wa_payload(
        {
            "messaging_product": "whatsapp",
            "to": to.lstrip("+"),
            "type": "image",
            "image": {"id": media_id, "caption": caption},
        }
    )


def _upload_document_to_meta(pdf: bytes, filename: str) -> str | None:
    """Upload PDF bytes to the WhatsApp Cloud API; return the media id (or None)."""
    settings = get_settings()
    if not settings.WA_PHONE_NUMBER_ID or not settings.WA_TOKEN:
        return None
    url = f"{_WA_API_BASE}/{settings.WA_PHONE_NUMBER_ID}/media"
    try:
        resp = httpx.post(
            url,
            headers={"Authorization": f"Bearer {settings.WA_TOKEN}"},
            data={"messaging_product": "whatsapp", "type": "application/pdf"},
            files={"file": (filename, pdf, "application/pdf")},
            timeout=30,
        )
        resp.raise_for_status()
        return resp.json().get("id")
    except Exception:
        logger.warning("Meta document upload failed", exc_info=True)
        return None


def send_wa_document(to: str, media_id: str, filename: str, caption: str) -> str | None:
    """Send an uploaded document (by media id) with a filename + caption.
    24h-window rules apply (free-form document only inside the window)."""
    return _post_wa_payload(
        {
            "messaging_product": "whatsapp",
            "to": to.lstrip("+"),
            "type": "document",
            "document": {"id": media_id, "filename": filename, "caption": caption},
        }
    )


def send_wa_template(
    to: str, template_name: str, params: list[dict], lang: str = "en",
    button_params: list[dict] | None = None,
) -> str | None:
    """Approved-template send (allowed outside the 24h window).

    params: prebuilt body-component parameter objects, e.g.
    {"type": "text", "parameter_name": "customer_name", "text": "Hemant"} —
    our registered templates use NAMED parameter format
    (see services/templates.meta_template_params).

    button_params: only needed for a template that HAS a button — e.g. an
    Authentication-category template's "Copy code" option, which Meta registers
    internally as a URL-type button (confirmed empirically: sending one with no
    button component 400s with "(#131008) buttons: Button at index 0 of type Url
    requires a parameter" — the WhatsApp Manager UI gives no indication a plain
    "Copy code" choice produces a button at all). When set, one button component
    is appended at index 0 carrying these parameters — services/auth_otp.py is the
    only caller today, reusing the same OTP value for both body and button.
    """
    components = []
    if params:
        components.append({"type": "body", "parameters": params})
    if button_params:
        components.append({
            "type": "button", "sub_type": "url", "index": "0", "parameters": button_params,
        })
    return _post_wa_payload(
        {
            "messaging_product": "whatsapp",
            "to": to.lstrip("+"),
            "type": "template",
            "template": {
                "name": template_name,
                "language": {"code": lang},
                "components": components,
            },
        }
    )


def _meta_error(resp: httpx.Response) -> tuple[int | None, str | None]:
    """Meta's reason for refusing a send, from the HTTP error body (0061)."""
    try:
        body = resp.json()
    except ValueError:
        body = None
    code, detail = parse_error(body.get("error") if isinstance(body, dict) else None)
    return code, detail or f"WhatsApp refused the message (HTTP {resp.status_code})"


def _record_send_result(
    message_id: str, wamid: str | None, *, failed: bool = False,
    error: tuple[int | None, str | None] = (None, None),
) -> None:
    """Persist the send outcome on the messages row (best-effort)."""

    async def _update() -> None:
        async with make_task_session() as session:
            if failed:
                await mark_message_failed(
                    session, UUID(message_id), error_code=error[0], error_detail=error[1])
            elif wamid:
                await mark_message_sent(session, UUID(message_id), wamid)
            await session.commit()

    try:
        asyncio.run(_update())
    except Exception:
        logger.exception("Failed to record send result for message %s", message_id)


@celery_app.task(
    bind=True,
    name="src.tasks.whatsapp.send_salesperson_alert",
    max_retries=3,
    default_retry_delay=10,
    acks_late=True,
)
def send_salesperson_alert(
    self,
    salesperson_whatsapp: str,
    customer_id: str,
    visit_id: str,
    customer_name: str | None = None,
    photo_key: str | None = None,
) -> None:
    """WhatsApp alert to a salesperson when their assigned customer walks in.

    Sent immediately after a REPEAT visit is written to the DB.
    salesperson_whatsapp: E.164 number, e.g. "+919426529230".
    photo_key: Storage key of the customer's face crop — attached as an image
    when available; the alert falls back to text if it can't be fetched/uploaded.
    """
    settings = get_settings()
    display = customer_name or "a familiar face"
    dashboard_link = f"{settings.DASHBOARD_URL}/dashboard/customers/{customer_id}"

    body = (
        f"🔔 *Repeat visitor spotted!*\n\n"
        f"{display.title()} just walked into the showroom.\n"
        f"View on dashboard → {dashboard_link}"
    )
    try:
        sent_with_photo = False
        if photo_key:
            jpeg = _download_face_crop(photo_key)
            if jpeg:
                media_id = _upload_media_to_meta(jpeg)
                if media_id:
                    send_wa_image(salesperson_whatsapp, media_id, body)
                    sent_with_photo = True
        if not sent_with_photo:
            send_wa_text(salesperson_whatsapp, body)
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code in _RETRYABLE_STATUS_CODES:
            raise self.retry(exc=exc)
        logger.error(
            "WhatsApp alert failed (non-retryable %s) for salesperson %s visit %s",
            exc.response.status_code,
            salesperson_whatsapp,
            visit_id,
        )
    except Exception as exc:
        raise self.retry(exc=exc)


@celery_app.task(
    bind=True,
    name="src.tasks.whatsapp.send_new_registration_alert",
    max_retries=3,
    default_retry_delay=10,
    acks_late=True,
)
def send_new_registration_alert(
    self,
    staff_whatsapp: str,
    customer_name: str | None,
    primary_interest: str | None,
) -> None:
    """WhatsApp alert to ONE staff member that a new customer just registered at
    the kiosk. Called once per active staff member (api/enrollment.py fans this
    out — one Celery task per recipient, matching how send_salesperson_alert is
    already dispatched, so one person's retry/failure never blocks another's).

    Broadcasts to EVERY active salesperson regardless of role, per the client's
    own words: "every salesperson, owner, everyone" — this is a stand-in for the
    entrance-camera arrival alert while the camera hardware is not yet installed
    (docs/HARDWARE_SPEC.md). Once the camera is live, REPEAT visits still alert
    only the assigned salesperson (send_salesperson_alert); this one is
    specifically the "brand new person, nobody's assigned yet" broadcast.

    Sent via the approved `topaz_new_customer` Utility template (client asked for
    guaranteed delivery — see services/registration_alert.py) rather than free
    text: a staff member has no `last_inbound_at`-style tracking the way a
    customer does, so there is no reliable 24h-window to even check before
    falling back, unlike the customer-facing send path in tasks/quotes.py.
    """
    from ..services.registration_alert import TEMPLATE_NEW_CUSTOMER, new_customer_params

    params = new_customer_params(customer_name, primary_interest)
    try:
        send_wa_template(staff_whatsapp, TEMPLATE_NEW_CUSTOMER, params)
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code in _RETRYABLE_STATUS_CODES:
            raise self.retry(exc=exc)
        logger.error(
            "New-registration alert failed (non-retryable %s) for staff %s",
            exc.response.status_code, staff_whatsapp,
        )
    except Exception as exc:
        raise self.retry(exc=exc)


@celery_app.task(
    bind=True,
    name="src.tasks.whatsapp.send_intent_alert",
    max_retries=3,
    default_retry_delay=10,
    acks_late=True,
)
def send_intent_alert(
    self,
    salesperson_whatsapp: str,
    customer_id: str,
    customer_name: str | None,
    labels: list[str],
    snippet: str | None = None,
) -> None:
    """WhatsApp alert to a salesperson when an inbound message trips an intent trigger.

    Reuses the free-form text path (same channel as the arrival alert).
    labels: human-readable reasons, e.g. ["wants a call back", "showing a buying signal"].
    salesperson_whatsapp: E.164 number; falls back to the owner when unclaimed.
    """
    settings = get_settings()
    display = (customer_name or "A customer").title()
    dashboard_link = f"{settings.DASHBOARD_URL}/dashboard/customers/{customer_id}"
    reasons = "; ".join(labels) if labels else "needs attention"
    quote = f"\n\n_“{snippet}”_" if snippet else ""
    body = (
        f"⚡ *Action needed — {display}*\n"
        f"{display} {reasons}.{quote}\n\n"
        f"Reply on dashboard → {dashboard_link}"
    )
    try:
        send_wa_text(salesperson_whatsapp, body)
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code in _RETRYABLE_STATUS_CODES:
            raise self.retry(exc=exc)
        logger.error(
            "Intent alert failed (non-retryable %s) for salesperson %s customer %s",
            exc.response.status_code,
            salesperson_whatsapp,
            customer_id,
        )
    except Exception as exc:
        raise self.retry(exc=exc)


@celery_app.task(
    bind=True,
    name="src.tasks.whatsapp.send_customer_message",
    max_retries=3,
    default_retry_delay=10,
    acks_late=True,
)
def send_customer_message(
    self,
    wa_id: str,
    content: str,
    message_id: str,
) -> str | None:
    """Send an approved outbound message to a customer and return the wamid.

    wa_id: customer WhatsApp number WITHOUT leading +.
    message_id: the messages.id UUID — updated to sent/failed here after the call.
    """
    try:
        wamid = send_wa_text(wa_id, content)
        if wamid:
            _record_send_result(message_id, wamid)
        else:
            # WhatsApp unconfigured (dev) — mark failed so the dashboard
            # doesn't show the message as pending forever.
            logger.warning("Message %s not sent — WhatsApp unconfigured; marking failed", message_id)
            _record_send_result(message_id, None, failed=True)
        return wamid
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code in _RETRYABLE_STATUS_CODES:
            raise self.retry(exc=exc)
        logger.error(
            "Customer message send failed (non-retryable %s) for message %s",
            exc.response.status_code,
            message_id,
        )
        _record_send_result(message_id, None, failed=True, error=_meta_error(exc.response))
        return None
    except Exception as exc:
        # AMBIGUOUS SEND: the request may have reached Meta before the error —
        # the Celery retry could double-send. Logged distinctly for audit.
        logger.warning(
            "AMBIGUOUS SEND: message %s errored mid-flight — retrying; duplicate possible",
            message_id,
        )
        raise self.retry(exc=exc)


async def _lead_reply_unsent(message_id: str) -> bool:
    async with make_task_session() as session:
        return await inbox_repo.is_unsent(session, UUID(message_id))


def _record_lead_result(message_id: str, **result) -> None:
    async def _update() -> None:
        async with make_task_session() as session:
            await inbox_repo.set_lead_message_result(session, UUID(message_id), **result)
            await session.commit()

    asyncio.run(_update())


@celery_app.task(
    bind=True, name="src.tasks.whatsapp.send_lead_message",
    max_retries=3, default_retry_delay=10, acks_late=True,
)
def send_lead_message(self, wa_id: str, content: str, message_id: str) -> str | None:
    """Send a staff reply to somebody who is still a lead (0061), to the number they wrote from."""
    if not asyncio.run(_lead_reply_unsent(message_id)):
        logger.info("Lead reply %s already handled — not sending again", message_id)
        return None
    try:
        wamid = send_wa_text(wa_id, content)
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code in _RETRYABLE_STATUS_CODES and self.request.retries < self.max_retries:
            raise self.retry(exc=exc)
        code, detail = _meta_error(exc.response)
        _record_lead_result(message_id, status="failed", error_code=code, error_detail=detail)
        return None
    except httpx.HTTPError as exc:
        # The request may have reached Meta: say so rather than risk sending it twice.
        logger.warning("Lead reply %s errored mid-flight: %s", message_id, exc)
        _record_lead_result(message_id, status="failed",
                            error_detail="Connection dropped while sending — it may not have arrived")
        return None
    if wamid:
        _record_lead_result(message_id, status="sent", wamid=wamid)
    else:
        _record_lead_result(message_id, status="failed", error_detail="WhatsApp is not configured")
    return wamid
