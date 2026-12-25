"""Customer repository — lookup by id or wa_id, handler state updates."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


@dataclass(frozen=True)
class CustomerInfo:
    id: UUID
    name: str | None
    wa_id: str | None
    ai_followup_enabled: bool
    handler_mode: str
    alerts_muted: bool = False


async def get_customer_by_id(
    session: AsyncSession,
    customer_id: UUID,
) -> CustomerInfo | None:
    result = await session.execute(
        text(
            "SELECT id, name, wa_id, ai_followup_enabled, handler_mode, alerts_muted"
            " FROM customers WHERE id = :cid"
        ),
        {"cid": str(customer_id)},
    )
    row = result.first()
    if not row:
        return None
    return CustomerInfo(
        id=UUID(str(row.id)),
        name=str(row.name) if row.name else None,
        wa_id=str(row.wa_id) if row.wa_id else None,
        ai_followup_enabled=bool(row.ai_followup_enabled),
        handler_mode=str(row.handler_mode),
        alerts_muted=bool(row.alerts_muted),
    )


async def get_customer_by_wa_id(
    session: AsyncSession,
    wa_id: str,
) -> CustomerInfo | None:
    result = await session.execute(
        text(
            "SELECT id, name, wa_id, ai_followup_enabled, handler_mode, alerts_muted"
            # Any spelling of the number (0061): an exact match here silently discarded
            # replies from everyone saved without the 91. `:wid` is Meta's own number, country
            # code included, so it is never re-prefixed. `phone` counts only when wa_id is
            # empty — otherwise a relative's number would open someone else's chat. Where two
            # customers share a number, the one a salesperson holds wins.
            " FROM customers"
            " WHERE wa_id = :wid OR normalize_wa_id(wa_id) = :wid"
            "    OR (wa_id IS NULL AND normalize_wa_id(phone) = :wid)"
            " ORDER BY (wa_id IS NOT NULL) DESC, customer_has_active_primary(id) DESC,"
            "          (wa_id = :wid) DESC, created_at DESC LIMIT 1"
        ),
        {"wid": wa_id.lstrip("+")},
    )
    row = result.first()
    if not row:
        return None
    return CustomerInfo(
        id=UUID(str(row.id)),
        name=str(row.name) if row.name else None,
        wa_id=str(row.wa_id) if row.wa_id else None,
        ai_followup_enabled=bool(row.ai_followup_enabled),
        handler_mode=str(row.handler_mode),
        alerts_muted=bool(row.alerts_muted),
    )


async def set_wa_id(session: AsyncSession, customer_id: UUID, wa_id: str) -> None:
    await session.execute(
        text("UPDATE customers SET wa_id = :w WHERE id = :cid AND wa_id IS NULL"),
        {"w": wa_id, "cid": str(customer_id)},
    )


async def touch_last_inbound_at(
    session: AsyncSession,
    customer_id: UUID,
    at: datetime,
) -> None:
    """Update last_inbound_at to track the 24-h free-form window."""
    await session.execute(
        text("UPDATE customers SET last_inbound_at = cast(:at AS timestamptz) WHERE id = :cid"),
        {"at": at, "cid": str(customer_id)},
    )
