"""Dining-table bundles — pure logic (0056). No DB, no I/O.

A combo is two ordinary quotation/order lines that share a `bundle_id`: one with
`bundle_role='dining_base'`, one with `'dining_top'`. Nothing about a combo is stored
as its own row, so every downstream feature (GST per line, discount pro-rating, the
production board, deliveries) keeps working per part. This module is the only place
that knows the pairing rules, in three layers:

  validate_structure  the two lines belong together (no DB needed)
  validate_kinds      each line's catalog product exists and is not a set
  normalize_order     base then top, adjacent, at the combo's first position
  group_rows          documents: fold the two persisted lines back into one table row
"""

from collections.abc import Mapping, Sequence
from decimal import Decimal
from typing import Any
from uuid import UUID

BASE = "dining_base"
TOP = "dining_top"
BUNDLE_ROLES: tuple[str, str] = (BASE, TOP)
ROLE_LABEL: dict[str, str] = {BASE: "Dining Base", TOP: "Dining Top"}
BUNDLE_TITLE = "Dining Table"


class BundleError(ValueError):
    """A combo that cannot be saved. The message is user-facing and actionable."""


def _groups(items: Sequence[Any]) -> dict[Any, list[Any]]:
    groups: dict[Any, list[Any]] = {}
    for it in items:
        if it.bundle_id is not None:
            groups.setdefault(it.bundle_id, []).append(it)
    return groups


def validate_structure(items: Sequence[Any]) -> None:
    """Raise BundleError unless every bundle is exactly one base + one top, with the
    same quantity, both from the catalog. `items` expose bundle_id / bundle_role /
    qty / product_id as attributes."""
    for it in items:
        if (it.bundle_id is None) != (it.bundle_role is None):
            raise BundleError("A dining-table line must carry both its combo id and its role")
        if it.bundle_role is not None and it.bundle_role not in BUNDLE_ROLES:
            raise BundleError(f"Unknown dining-table part '{it.bundle_role}'")
    for members in _groups(items).values():
        roles = sorted(m.bundle_role for m in members)
        if roles != sorted(BUNDLE_ROLES):
            raise BundleError("A dining table needs exactly one Dining Base and one Dining Top")
        if any(m.product_id is None for m in members):
            raise BundleError("Choose both the Dining Base and the Dining Top from the catalog")
        if members[0].qty != members[1].qty:
            raise BundleError("The Dining Base and Dining Top must have the same quantity")


def validate_kinds(items: Sequence[Any], kinds: Mapping[UUID, str]) -> None:
    """Raise BundleError unless each bundle line's product exists and is not a set.
    `kinds` maps product id → products.kind for (at least) the bundle lines' products.

    Since 0057 a combo's base and top may be ANY catalog product — a dining set picks
    its parts from the whole catalog — so the product's kind no longer has to equal the
    role. A set is the one thing refused: it is not a physical part, it has no price of
    its own, and quoting it means quoting its parts."""
    for it in items:
        if it.bundle_id is None:
            continue
        kind = kinds.get(it.product_id)
        if kind is None:
            raise BundleError(f"The {ROLE_LABEL[it.bundle_role]} product no longer exists"
                              " — refresh the catalog and choose it again")
        if kind == "set":
            raise BundleError(f"The {ROLE_LABEL[it.bundle_role]} line is a set — quote the"
                              " set's own parts (a Dining Table needs a base and a top product)")


def normalize_order(items: Sequence[Any]) -> list[Any]:
    """New list with each combo's lines adjacent — base, then top — at the position of
    the combo's first line. Input is not mutated; plain lines keep their order."""
    groups = _groups(items)
    seen: set[Any] = set()
    out: list[Any] = []
    for it in items:
        if it.bundle_id is None:
            out.append(it)
        elif it.bundle_id not in seen:
            seen.add(it.bundle_id)
            members = groups[it.bundle_id]
            out.extend(sorted(members, key=lambda m: BUNDLE_ROLES.index(m.bundle_role)
                              if m.bundle_role in BUNDLE_ROLES else len(BUNDLE_ROLES)))
    return out


def anonymize_bundle_ids(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Copies of `rows` with each real bundle_id replaced by an opaque per-document key
    ("b1", "b2", …) in order of first appearance. For the public approval page: it needs
    to know which lines belong together, not the database ids."""
    keys: dict[Any, str] = {}
    out: list[dict[str, Any]] = []
    for row in rows:
        bid = row.get("bundle_id")
        if bid is not None:
            bid = keys.setdefault(bid, f"b{len(keys) + 1}")
        out.append({**row, "bundle_id": bid})
    return out


def _dec(value: Any) -> Decimal:
    return Decimal(str(value or 0))


def group_rows(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Fold persisted line dicts (quotation_items / order_items rows) into document rows:

      {"kind": "single", "item": row}
      {"kind": "bundle", "id", "base", "top", "qty", "set_price", "combined_total"}

    `set_price` is base + top per unit; `combined_total` is the two line totals summed
    (pre-tax, like every other line total). A bundle that is somehow incomplete — it
    cannot be saved that way, but a document must still print — degrades to singles."""
    members: dict[Any, dict[str, Mapping[str, Any]]] = {}
    for row in rows:
        bid, role = row.get("bundle_id"), row.get("bundle_role")
        if bid is not None and role in BUNDLE_ROLES:
            members.setdefault(bid, {})[role] = row
    complete = {bid for bid, parts in members.items() if len(parts) == len(BUNDLE_ROLES)}

    out: list[dict[str, Any]] = []
    emitted: set[Any] = set()
    for row in rows:
        bid = row.get("bundle_id")
        if bid not in complete or row.get("bundle_role") not in BUNDLE_ROLES:
            out.append({"kind": "single", "item": row})
        elif bid not in emitted:
            emitted.add(bid)
            base, top = members[bid][BASE], members[bid][TOP]
            out.append({
                "kind": "bundle", "id": bid, "base": base, "top": top,
                "qty": base["qty"],
                "set_price": _dec(base["unit_price"]) + _dec(top["unit_price"]),
                "combined_total": _dec(base["line_total"]) + _dec(top["line_total"]),
            })
    return out
