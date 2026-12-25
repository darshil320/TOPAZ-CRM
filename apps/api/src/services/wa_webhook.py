"""Pure parsers for Meta WhatsApp webhook payloads.

Separated from the FastAPI route so payload extraction is unit-testable and
the route stays a thin dispatch layer. Meta payload reference:
entry[].changes[].value.{messages[], contacts[], statuses[]}.
"""

from dataclasses import dataclass
from datetime import datetime, timezone

# messages.status CHECK constraint values we accept from Meta status events.
_ALLOWED_STATUSES = {"sent", "delivered", "read", "failed"}

# What staff see for a message whose content we cannot show yet. The point is that a
# photo or voice note still ARRIVES — it used to be discarded without a trace.
_MEDIA_LABELS = {
    "image": "[Photo]",
    "video": "[Video]",
    "audio": "[Voice message]",
    "document": "[Document]",
    "sticker": "[Sticker]",
    "location": "[Location]",
    "contacts": "[Contact card]",
    "order": "[Catalog order]",
}
_OTHER_LABEL = "[Message type not supported — ask them to resend as text]"

# Not something a person said to us: an emoji reaction, or a number-change notice.
_SILENT_TYPES = {"reaction", "system"}


@dataclass(frozen=True)
class InboundMessage:
    wa_id: str
    wamid: str
    text: str
    received_at: str  # ISO 8601 UTC
    has_text: bool = True  # False when `text` is only a media label
    profile_name: str | None = None
    ad_detail: str | None = None  # the ad they tapped (click-to-WhatsApp)


@dataclass(frozen=True)
class StatusUpdate:
    wamid: str
    status: str
    error_code: int | None = None
    error_detail: str | None = None


def _iter_change_values(payload: dict) -> list[dict]:
    values = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value")
            if isinstance(value, dict):
                values.append(value)
    return values


def _content(msg: dict) -> tuple[str, bool]:
    """(what to store, whether the customer actually typed or tapped words)."""
    kind = msg.get("type", "")
    body = msg.get(kind) if isinstance(msg.get(kind), dict) else {}
    if kind == "text":
        return body.get("body", ""), True
    if kind == "button":
        return body.get("text", "") or _OTHER_LABEL, bool(body.get("text"))
    if kind == "interactive":
        reply = body.get("button_reply") or body.get("list_reply") or {}
        return reply.get("title", "") or _OTHER_LABEL, bool(reply.get("title"))
    label = _MEDIA_LABELS.get(kind, _OTHER_LABEL)
    caption = body.get("caption", "")
    return (f"{label} {caption}", True) if caption else (label, False)


def _received_at(msg: dict) -> str:
    try:
        ts = int(msg["timestamp"])
    except (KeyError, TypeError, ValueError):
        return datetime.now(timezone.utc).isoformat()
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()


def _ad_detail(msg: dict) -> str | None:
    referral = msg.get("referral")
    if not isinstance(referral, dict):
        return None
    label = referral.get("headline") or referral.get("source_url") or referral.get("source_id")
    return f"Ad: {label}"[:200] if label else "Ad"


def parse_inbound_messages(payload: dict) -> list[InboundMessage]:
    """Every message a person sent us, whatever its type."""
    messages: list[InboundMessage] = []
    for value in _iter_change_values(payload):
        names = {
            c.get("wa_id"): (c.get("profile") or {}).get("name")
            for c in value.get("contacts", [])
        }
        for msg in value.get("messages", []):
            wa_id, wamid = msg.get("from", ""), msg.get("id", "")
            if not (wa_id and wamid) or msg.get("type") in _SILENT_TYPES:
                continue
            text, has_text = _content(msg)
            if not text:
                continue
            messages.append(InboundMessage(
                wa_id=wa_id, wamid=wamid, text=text, received_at=_received_at(msg),
                has_text=has_text, profile_name=names.get(wa_id), ad_detail=_ad_detail(msg),
            ))
    return messages


def parse_error(error: object) -> tuple[int | None, str | None]:
    """(code, readable reason) from a Meta error object — webhook or HTTP response."""
    if not isinstance(error, dict):
        return None, None
    code = error.get("code")
    details = (error.get("error_data") or {}).get("details")
    headline = error.get("title") or error.get("message")
    parts = [p for p in dict.fromkeys((headline, details)) if p]
    return (code if isinstance(code, int) else None), (" — ".join(parts)[:500] or None)


def parse_status_updates(payload: dict) -> list[StatusUpdate]:
    """Extract delivery-status events (sent/delivered/read/failed) keyed by wamid."""
    updates: list[StatusUpdate] = []
    for value in _iter_change_values(payload):
        for st in value.get("statuses", []):
            wamid = st.get("id", "")
            status = st.get("status", "")
            if not (wamid and status in _ALLOWED_STATUSES):
                continue
            code, detail = parse_error((st.get("errors") or [None])[0])
            updates.append(StatusUpdate(wamid, status, code, detail))
    return updates
