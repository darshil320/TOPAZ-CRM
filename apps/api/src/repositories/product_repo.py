"""Products + stock repository (0053). Raw SQL on an AsyncSession; the caller owns
the transaction.

─── THE PUBLIC READ IS AN ALLOWLIST ─────────────────────────────────────────────
`get_public_by_code` serves the customer-facing QR page through an unauthenticated
route, on the service-role connection where RLS does not apply. So the SELECT itself
is the boundary: it names PUBLIC_COLUMNS + PUBLIC_PRICE_COLUMNS and nothing else, and
never joins stock, locations or media. HSN, SKU, stock and location are not fetched, so no
later bug can serialise them. (Price, GST rate and the offer price are public since
2026-12-22.) tests/test_product_public.py pins the query text.
"""

import json
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

# The details a customer may see about a product (and about each part of a set).
# Adding a column here publishes it to anyone holding a sticker — it needs the same
# sign-off as a change to the page.
PUBLIC_COLUMNS: tuple[str, ...] = (
    "name", "category", "description", "sizes", "dimensions", "material", "finish",
)
# Prices became public on 2026-12-22 (client decision): price + GST rate, and the
# GST-inclusive offer price (0058). HSN, SKU, stock, location and photos stay private.
PUBLIC_PRICE_COLUMNS: tuple[str, ...] = ("base_price", "gst_rate", "offer_price")
# A part shows its own price; an offer belongs to the set as a whole.
PUBLIC_PART_PRICE_COLUMNS: tuple[str, ...] = ("base_price", "gst_rate")

# Columns the admin form writes. qr_code is absent on purpose — the DB assigns it and
# refuses to change it (0053).
EDITABLE_COLUMNS: tuple[str, ...] = (
    "name", "category", "description", "sizes", "dimensions", "material", "finish",
    "hsn", "gst_rate", "base_price", "unit", "stock_status", "kind", "sku", "set_template",
    "offer_price",
)

_PART_FIELDS = ", ".join(
    ["'role', pc.role", "'quantity', pc.quantity"]
    + [f"'{c}', c.{c}" for c in (*PUBLIC_COLUMNS, *PUBLIC_PART_PRICE_COLUMNS)]
)

# ONE statement for the product and a set's parts: the QR page has a 1-2 s budget from
# scan, and every statement costs ~128 ms from the VPS to the database. An allowlist on
# both levels; never joins stock, locations or media (customers see no photos — client
# decision 2026-11-19). A retired part is hidden.
PUBLIC_PRODUCT_SQL = (
    "SELECT p.qr_code AS code, "
    + ", ".join(f"p.{c}" for c in (*PUBLIC_COLUMNS, *PUBLIC_PRICE_COLUMNS))
    + ", COALESCE((SELECT json_agg(json_build_object(" + _PART_FIELDS + ") ORDER BY pc.sort, c.name)"
    " FROM product_components pc JOIN products c ON c.id = pc.child_id"
    " WHERE pc.parent_id = p.id AND c.active = true), '[]'::json) AS parts,"
    # False when a part is hidden (deactivated): the visible parts then do NOT add up to
    # the set's price, so the page must not show their sum as one.
    " NOT EXISTS (SELECT 1 FROM product_components pc2 JOIN products c2 ON c2.id = pc2.child_id"
    " WHERE pc2.parent_id = p.id AND c2.active = false) AS parts_complete"
    " FROM products p WHERE p.qr_code = :code AND p.active = true"
)


async def get_public_by_code(session: AsyncSession, code: str) -> dict | None:
    """The customer view of an ACTIVE product — with its parts if it is a set — or None."""
    result = await session.execute(text(PUBLIC_PRODUCT_SQL), {"code": code})
    row = result.mappings().first()
    if row is None:
        return None
    parts = row["parts"]
    return {**row, "parts": json.loads(parts) if isinstance(parts, str) else list(parts or [])}


async def get_product(session: AsyncSession, product_id: UUID) -> dict | None:
    result = await session.execute(
        text(f"SELECT id, qr_code, active, {', '.join(EDITABLE_COLUMNS)} FROM products"
             " WHERE id = :id"),
        {"id": str(product_id)},
    )
    row = result.mappings().first()
    return None if row is None else dict(row)


async def create_product(session: AsyncSession, fields: dict) -> dict:
    """Insert and return {id, qr_code}. `fields` keys must be EDITABLE_COLUMNS."""
    cols = [c for c in EDITABLE_COLUMNS if c in fields]
    result = await session.execute(
        text(f"INSERT INTO products ({', '.join(cols)})"
             f" VALUES ({', '.join(f':{c}' for c in cols)}) RETURNING id, qr_code"),
        {c: fields[c] for c in cols},
    )
    return dict(result.mappings().one())


async def update_product(session: AsyncSession, product_id: UUID, fields: dict) -> None:
    cols = [c for c in EDITABLE_COLUMNS if c in fields]
    if not cols:
        return
    await session.execute(
        text(f"UPDATE products SET {', '.join(f'{c} = :{c}' for c in cols)} WHERE id = :id"),
        {**{c: fields[c] for c in cols}, "id": str(product_id)},
    )


async def sku_owner(
    session: AsyncSession, sku: str, *, exclude_id: UUID | None = None
) -> str | None:
    """Name of the product that already holds `sku` (case-insensitive), or None. The
    unique index is the real guard; this exists so the operator is told WHICH product
    has the code instead of a bare constraint error."""
    result = await session.execute(
        text("SELECT name FROM products WHERE lower(sku) = lower(:sku)"
             " AND (cast(:exclude as uuid) IS NULL OR id <> cast(:exclude as uuid)) LIMIT 1"),
        {"sku": sku, "exclude": str(exclude_id) if exclude_id else None},
    )
    row = result.first()
    return None if row is None else row[0]


async def lock_product(session: AsyncSession, product_id: UUID) -> None:
    """Row-lock the product for the rest of the transaction, so two saves of the same
    product serialise and the stale-stock check below cannot race."""
    await session.execute(
        text("SELECT 1 FROM products WHERE id = :id FOR UPDATE"), {"id": str(product_id)}
    )


async def active_location_ids(session: AsyncSession) -> set[str]:
    result = await session.execute(text("SELECT id FROM stock_locations WHERE active = true"))
    return {str(r[0]) for r in result.all()}


async def get_stock(session: AsyncSession, product_id: UUID) -> dict[str, int]:
    """{location_id: quantity} for one product."""
    result = await session.execute(
        text("SELECT location_id, quantity FROM product_stock WHERE product_id = :id"),
        {"id": str(product_id)},
    )
    return {str(r[0]): int(r[1]) for r in result.all()}


async def upsert_stock(
    session: AsyncSession, product_id: UUID, quantities: dict[str, int], *, actor_id: str
) -> None:
    """Set each location's quantity in ONE statement. Unchanged rows are not touched,
    so `updated_at`/`updated_by` keep meaning "last real change"."""
    if not quantities:
        return
    location_ids = list(quantities)
    await session.execute(
        text(
            "INSERT INTO product_stock (product_id, location_id, quantity, updated_by)"
            " SELECT :pid, q.location_id, q.quantity, :actor"
            " FROM unnest(cast(:location_ids as uuid[]), cast(:quantities as int[]))"
            "   AS q(location_id, quantity)"
            " ON CONFLICT (product_id, location_id) DO UPDATE"
            "   SET quantity = excluded.quantity, updated_by = excluded.updated_by"
            "   WHERE product_stock.quantity IS DISTINCT FROM excluded.quantity"
        ),
        {
            "pid": str(product_id),
            "actor": actor_id,
            "location_ids": location_ids,
            "quantities": [quantities[k] for k in location_ids],
        },
    )


async def record_movements(
    session: AsyncSession, product_id: UUID, rows: list[dict], *, actor_id: str
) -> None:
    """Append stock-ledger rows (services/stock_ledger.movement_rows) in ONE statement.
    The ledger is append-only: there is no update or delete path anywhere."""
    if not rows:
        return
    await session.execute(
        text(
            "INSERT INTO stock_movements"
            " (product_id, location_id, delta, quantity_after, reason, note, created_by, actor_name)"
            " SELECT :pid, m.location_id, m.delta, m.quantity_after, m.reason, m.note,"
            "        cast(:actor as uuid),"
            "        (SELECT sp.name FROM salespersons sp WHERE sp.id = cast(:actor as uuid))"
            " FROM unnest(cast(:locs as uuid[]), cast(:deltas as int[]), cast(:afters as int[]),"
            "             cast(:reasons as text[]), cast(:notes as text[]))"
            "   AS m(location_id, delta, quantity_after, reason, note)"
        ),
        {
            "pid": str(product_id),
            "actor": actor_id,
            "locs": [r["location_id"] for r in rows],
            "deltas": [r["delta"] for r in rows],
            "afters": [r["quantity_after"] for r in rows],
            "reasons": [r["reason"] for r in rows],
            "notes": [r["note"] for r in rows],
        },
    )


async def bundle_line_count(session: AsyncSession, product_id: UUID) -> int:
    """How many quotation/order lines use this product as part of a dining combo. While
    it is non-zero the product's kind is frozen (products_guard_kind, 0056)."""
    result = await session.execute(
        text("SELECT (SELECT count(*) FROM quotation_items"
             "         WHERE product_id = :id AND bundle_id IS NOT NULL)"
             "     + (SELECT count(*) FROM order_items"
             "         WHERE product_id = :id AND bundle_id IS NOT NULL)"),
        {"id": str(product_id)},
    )
    return int(result.scalar_one())


async def kinds_by_id(session: AsyncSession, product_ids: list[UUID]) -> dict[UUID, str]:
    """{product_id: kind} for the given ids; unknown ids are simply absent."""
    if not product_ids:
        return {}
    result = await session.execute(
        text("SELECT id, kind FROM products WHERE id = ANY(cast(:ids as uuid[]))"),
        {"ids": [str(i) for i in product_ids]},
    )
    return {UUID(str(r[0])): r[1] for r in result.all()}


async def get_components(session: AsyncSession, parent_id: UUID) -> list[dict]:
    """A set's parts in display order: [{child_id, role, quantity}]."""
    result = await session.execute(
        text("SELECT child_id, role, quantity FROM product_components"
             " WHERE parent_id = :id ORDER BY sort, role"),
        {"id": str(parent_id)},
    )
    return [{"child_id": UUID(str(r[0])), "role": r[1], "quantity": int(r[2])}
            for r in result.all()]


async def replace_components(
    session: AsyncSession, parent_id: UUID, parts: list[dict]
) -> None:
    """Make `parts` ([{child_id, role, quantity}]) the whole parts list of the set: the
    old rows go, the new ones are written in list order. Two statements, one caller
    transaction. The parts table has no browser write path, so this is the only writer."""
    await session.execute(
        text("DELETE FROM product_components WHERE parent_id = :id"), {"id": str(parent_id)}
    )
    if not parts:
        return
    await session.execute(
        text(
            "INSERT INTO product_components (parent_id, child_id, role, quantity, sort)"
            " SELECT :pid, p.child_id, p.role, p.quantity, p.sort"
            " FROM unnest(cast(:children as uuid[]), cast(:roles as text[]),"
            "             cast(:quantities as int[]), cast(:sorts as int[]))"
            "   AS p(child_id, role, quantity, sort)"
        ),
        {
            "pid": str(parent_id),
            "children": [str(p["child_id"]) for p in parts],
            "roles": [p["role"] for p in parts],
            "quantities": [p["quantity"] for p in parts],
            "sorts": list(range(len(parts))),
        },
    )


async def parent_set_names(session: AsyncSession, product_id: UUID) -> list[str]:
    """Names of the sets this product is a part of (blocks it becoming a set itself)."""
    result = await session.execute(
        text("SELECT p.name FROM product_components pc JOIN products p ON p.id = pc.parent_id"
             " WHERE pc.child_id = :id ORDER BY p.name"),
        {"id": str(product_id)},
    )
    return [r[0] for r in result.all()]


async def sticker_rows(session: AsyncSession, product_ids: list[UUID]) -> list[dict]:
    """name + qr_code for each requested product, in REQUEST order (the admin's
    selection order is the print order). Unknown ids are dropped."""
    result = await session.execute(
        text("SELECT id, name, qr_code FROM products WHERE id = ANY(cast(:ids as uuid[]))"),
        {"ids": [str(i) for i in product_ids]},
    )
    by_id = {str(r["id"]): dict(r) for r in result.mappings().all()}
    return [by_id[str(i)] for i in product_ids if str(i) in by_id]


def stale_locations(current: dict[str, int], loaded: dict[str, int]) -> list[str]:
    """Locations whose stock moved since the editor loaded the form (missing ⇒ 0).
    Non-empty means saving would silently overwrite someone else's count."""
    return [loc for loc, qty in loaded.items() if current.get(loc, 0) != qty]


def stock_changes(before: dict[str, int], after: dict[str, int]) -> dict[str, list[int]]:
    """{location_id: [old, new]} for every location whose quantity moved — the audit
    payload. A location absent before counts as 0."""
    return {
        loc: [before.get(loc, 0), qty]
        for loc, qty in after.items()
        if before.get(loc, 0) != qty
    }
