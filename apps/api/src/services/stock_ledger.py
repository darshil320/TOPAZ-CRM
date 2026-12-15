"""Stock ledger rows and derived stock status — pure (0056).

`movement_rows` turns a before/after pair of {location_id: quantity} maps into the
`stock_movements` rows for one save, so the ledger and the audit payload
(`product_repo.stock_changes`) are computed from the same diff.
"""

MADE_TO_ORDER = "made_to_order"


def movement_rows(
    before: dict[str, int], after: dict[str, int], *, reason: str, note: str | None
) -> list[dict]:
    """One row per location whose quantity moved (a location absent before counts as
    0, so a zero entry for a never-stocked location is no movement)."""
    return [
        {"location_id": loc, "delta": qty - before.get(loc, 0), "quantity_after": qty,
         "reason": reason, "note": note}
        for loc, qty in after.items()
        if qty != before.get(loc, 0)
    ]


def total_after(before: dict[str, int], after: dict[str, int]) -> int:
    """Total across locations once `after` is applied; locations the save did not name
    keep their current quantity."""
    return sum({**before, **after}.values())


def derive_stock_status(total: int, requested: str, *, low_threshold: int) -> str:
    """The stock status a dining component should carry. For these parts the quantity
    is the source of truth, so the status follows it rather than depending on someone
    remembering to flip a dropdown. `made_to_order` is a deliberate choice and wins."""
    if requested == MADE_TO_ORDER:
        return MADE_TO_ORDER
    if total <= 0:
        return "out_of_stock"
    if total <= low_threshold:
        return "low_stock"
    return "in_stock"
