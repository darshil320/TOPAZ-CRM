"""WhatsApp inbox persistence (0061): lead threads and per-person notifications."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

# A reply older than this stops showing in the bell; the chat itself keeps it.
NOTIFICATION_DAYS = 30


async def lock_sender(session: AsyncSession, wa_id: str) -> None:
    """Serialise one sender's messages until commit. People send three lines in five
    seconds; without this each line would open its own lead."""
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtext('wa:' || normalize_wa_id(:w)))"), {"w": wa_id}
    )


async def already_stored(session: AsyncSession, wamid: str) -> bool:
    row = await session.execute(
        text("SELECT 1 FROM messages WHERE wamid = :w"
             " UNION ALL SELECT 1 FROM lead_messages WHERE wamid = :w LIMIT 1"),
        {"w": wamid},
    )
    return row.first() is not None


async def is_staff_number(session: AsyncSession, wa_id: str) -> bool:
    row = await session.execute(
        text("SELECT 1 FROM salespersons WHERE active = true"
             " AND normalize_wa_id(whatsapp) = normalize_wa_id(:w) LIMIT 1"),
        {"w": wa_id},
    )
    return row.first() is not None


async def open_lead_for(session: AsyncSession, wa_id: str) -> UUID | None:
    """Newest live lead with this number. Lost/converted ones are finished enquiries."""
    row = (await session.execute(
        text("SELECT id FROM leads"
             " WHERE (normalize_wa_id(phone) = :w OR regexp_replace(phone, '[^0-9]', '', 'g') = :w)"
             " AND status NOT IN ('converted', 'lost') ORDER BY created_at DESC LIMIT 1"),
        {"w": wa_id},
    )).first()
    return UUID(str(row[0])) if row else None


async def add_lead_message(
    session: AsyncSession, *, lead_id: UUID, direction: str, content: str,
    status: str, wamid: str | None = None, sender_id: str | None = None,
    sender_wa_id: str | None = None, created_at: datetime | None = None,
) -> UUID:
    row = await session.execute(
        text("INSERT INTO lead_messages"
             " (lead_id, direction, content, status, wamid, sender_salesperson_id,"
             "  sender_wa_id, created_at)"
             " VALUES (:lead, :dir, :content, :status, :wamid, :sender, :from_wa,"
             "         coalesce(cast(:at AS timestamptz), now())) RETURNING id"),
        {"lead": str(lead_id), "dir": direction, "content": content, "status": status,
         "wamid": wamid, "sender": sender_id, "from_wa": sender_wa_id, "at": created_at},
    )
    return UUID(str(row.scalar_one()))


async def list_lead_messages(session: AsyncSession, lead_id: UUID) -> list[dict]:
    rows = await session.execute(
        text("SELECT m.id, m.direction, m.content, m.status, m.error_code, m.error_detail,"
             "       m.created_at, s.name AS sender_name"
             " FROM lead_messages m LEFT JOIN salespersons s ON s.id = m.sender_salesperson_id"
             " WHERE m.lead_id = :lead ORDER BY m.created_at DESC LIMIT 200"),
        {"lead": str(lead_id)},
    )
    return [dict(r) for r in rows.mappings().all()][::-1]


async def lead_last_inbound(session: AsyncSession, lead_id: UUID) -> tuple[datetime | None, str | None]:
    """(when they last wrote, the exact number they wrote from)."""
    row = (await session.execute(
        text("SELECT created_at, sender_wa_id FROM lead_messages"
             " WHERE lead_id = :lead AND direction = 'inbound' ORDER BY created_at DESC LIMIT 1"),
        {"lead": str(lead_id)},
    )).first()
    return (row[0], row[1]) if row else (None, None)


async def is_unsent(session: AsyncSession, message_id: UUID) -> bool:
    """Still waiting to go out? A task re-run after a crash must not send twice."""
    row = await session.execute(
        text("SELECT 1 FROM lead_messages WHERE id = :id AND status = 'pending'"
             " UNION ALL SELECT 1 FROM messages WHERE id = :id AND status = 'pending'"),
        {"id": str(message_id)},
    )
    return row.first() is not None


async def set_lead_message_result(
    session: AsyncSession, message_id: UUID, *, status: str, wamid: str | None = None,
    error_code: int | None = None, error_detail: str | None = None,
) -> None:
    # The lead may have been converted while the send was in flight, moving the row.
    for table in ("lead_messages", "messages"):
        result = await session.execute(
            text(f"UPDATE {table} SET status = :status, wamid = coalesce(:wamid, wamid),"
                 " error_code = :code, error_detail = :detail WHERE id = :id"),
            {"status": status, "wamid": wamid, "code": error_code, "detail": error_detail,
             "id": str(message_id)},
        )
        if result.rowcount:
            return


async def move_thread_to_customer(session: AsyncSession, lead_id: UUID, customer_id: UUID) -> None:
    """On convert: the conversation continues on the customer's chat, window included.

    The caller holds lock_sender, so no reply can land mid-move. One statement moves the
    rows, and ids are kept so a reply still being sent can record its result.
    """
    params = {"lead": str(lead_id), "cust": str(customer_id)}
    await session.execute(
        text("WITH moved AS (DELETE FROM lead_messages WHERE lead_id = :lead RETURNING *),"
             " ins AS (INSERT INTO messages (id, customer_id, direction, content, sender_type,"
             "   status, wamid, sender_salesperson_id, error_code, error_detail, created_at)"
             "  SELECT id, :cust, direction, content,"
             "   CASE direction WHEN 'inbound' THEN 'customer' ELSE 'salesperson' END,"
             "   status, wamid, sender_salesperson_id, error_code, error_detail, created_at"
             "  FROM moved)"
             " UPDATE customers c SET last_inbound_at = greatest(c.last_inbound_at, m.at)"
             " FROM (SELECT max(created_at) AS at FROM moved WHERE direction = 'inbound') m"
             " WHERE c.id = :cust AND m.at IS NOT NULL"),
        params,
    )
    # The unread notification follows the person, with who has already cleared it.
    await session.execute(
        text("INSERT INTO wa_threads (customer_id, preview, last_at)"
             " SELECT :cust, preview, last_at FROM wa_threads WHERE lead_id = :lead"
             " ON CONFLICT (customer_id) DO UPDATE SET"
             "  preview = CASE WHEN EXCLUDED.last_at > wa_threads.last_at"
             "                 THEN EXCLUDED.preview ELSE wa_threads.preview END,"
             "  last_at = greatest(EXCLUDED.last_at, wa_threads.last_at)"),
        params,
    )
    await session.execute(
        text("INSERT INTO wa_thread_reads (thread_id, salesperson_id, cleared_at)"
             " SELECT n.id, r.salesperson_id, r.cleared_at FROM wa_threads o"
             " JOIN wa_thread_reads r ON r.thread_id = o.id"
             " JOIN wa_threads n ON n.customer_id = :cust WHERE o.lead_id = :lead"
             " ON CONFLICT (thread_id, salesperson_id) DO UPDATE"
             " SET cleared_at = greatest(EXCLUDED.cleared_at, wa_thread_reads.cleared_at)"),
        params,
    )
    await session.execute(text("DELETE FROM wa_threads WHERE lead_id = :lead"), params)


# ─── notifications ───────────────────────────────────────────────────────────

async def bump_thread(
    session: AsyncSession, *, preview: str,
    customer_id: UUID | None = None, lead_id: UUID | None = None,
) -> None:
    """Mark a conversation unread for everyone who should see it."""
    column = "customer_id" if customer_id else "lead_id"
    await session.execute(
        text(f"INSERT INTO wa_threads ({column}, preview, last_at)"
             " VALUES (:id, :preview, clock_timestamp())"
             f" ON CONFLICT ({column}) DO UPDATE"
             " SET preview = EXCLUDED.preview, last_at = EXCLUDED.last_at"),
        {"id": str(customer_id or lead_id), "preview": preview[:160]},
    )


# Who sees a thread is derived live, so reassigning a customer or lead moves its
# notifications too. `holder` is the active primary / assignee, null when nobody has it.
_VISIBLE = """
    FROM wa_threads t
    LEFT JOIN customers c ON c.id = t.customer_id
    LEFT JOIN leads l ON l.id = t.lead_id
    LEFT JOIN LATERAL (
        SELECT s.id FROM salespersons s
         WHERE s.active = true AND (
               s.id = l.assigned_to
            OR s.id = (SELECT ca.salesperson_id FROM customer_assignments ca
                        WHERE ca.customer_id = t.customer_id
                          AND ca.role = 'primary' AND ca.active = true))
         LIMIT 1
    ) holder ON true
    LEFT JOIN wa_thread_reads r ON r.thread_id = t.id AND r.salesperson_id = :me
    WHERE t.last_at > now() - make_interval(days => :days)
      AND (r.cleared_at IS NULL OR r.cleared_at < t.last_at)
      AND (:see_all
           OR holder.id = :me
           OR l.created_by = :me
           OR EXISTS (SELECT 1 FROM customer_assignments mine
                       WHERE mine.customer_id = t.customer_id
                         AND mine.salesperson_id = :me AND mine.active = true)
           OR (holder.id IS NULL AND t.lead_id IS NOT NULL AND :pool_leads)
           OR (holder.id IS NULL AND t.customer_id IS NOT NULL AND :pool_customers))
"""


async def list_notifications(session: AsyncSession, *, me: str, scope: dict) -> list[dict]:
    rows = await session.execute(
        text("SELECT t.id, t.customer_id, t.lead_id, t.preview, t.last_at,"
             " coalesce(c.name, l.name) AS name, coalesce(c.phone, c.wa_id, l.phone) AS phone,"
             " count(*) OVER () AS total" + _VISIBLE + " ORDER BY t.last_at DESC LIMIT 50"),
        {"me": me, "days": NOTIFICATION_DAYS, **scope},
    )
    return [dict(r) for r in rows.mappings().all()]


async def clear_notification(session: AsyncSession, *, me: str, thread_id: UUID) -> bool:
    """Clear for this person only. False when the thread does not exist."""
    row = await session.execute(
        text("INSERT INTO wa_thread_reads (thread_id, salesperson_id, cleared_at)"
             " SELECT id, :me, clock_timestamp() FROM wa_threads WHERE id = :id"
             " ON CONFLICT (thread_id, salesperson_id)"
             " DO UPDATE SET cleared_at = EXCLUDED.cleared_at RETURNING thread_id"),
        {"me": me, "id": str(thread_id)},
    )
    return row.first() is not None


async def clear_all(session: AsyncSession, *, me: str, scope: dict) -> int:
    result = await session.execute(
        text("INSERT INTO wa_thread_reads (thread_id, salesperson_id, cleared_at)"
             " SELECT t.id, :me, clock_timestamp()" + _VISIBLE +
             " ON CONFLICT (thread_id, salesperson_id)"
             " DO UPDATE SET cleared_at = EXCLUDED.cleared_at"),
        {"me": me, "days": NOTIFICATION_DAYS, **scope},
    )
    return result.rowcount
