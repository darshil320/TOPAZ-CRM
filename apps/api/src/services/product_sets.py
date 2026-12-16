"""Product sets — pure logic (0057). No DB, no I/O.

A set is a parent product made of other catalog products ("parts"). The shape is a
`set_template`:

  'dining'  exactly one TOP and one BASE (quantity 1 each) — quoted as the 0056 combo
  None      a custom set: any 2..MAX_PARTS distinct parts, each with a free-text role

A part is any existing product that is not itself a set, so a set's price and
availability are one level deep and can never loop. Adding a template is one entry in
TEMPLATES (plus how the dashboard quotes it) — no schema change.

  check_template    a template only on a set, and a known one
  validate_parts    the parts list is well formed for its template (shape, roles, counts)
  validate_children every part exists in the catalog and none is a set (needs a DB read)
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from uuid import UUID

SET = "set"
MAX_PARTS = 50
MIN_PARTS = 2
MAX_ROLE_LENGTH = 40
MAX_QUANTITY = 1000

DINING = "dining"
TOP = "top"
BASE = "base"
# template → the roles it consists of, in display order. None means "custom".
TEMPLATES: dict[str, tuple[str, ...]] = {DINING: (TOP, BASE)}


class SetError(ValueError):
    """A set that cannot be saved. The message is user-facing and actionable."""


@dataclass(frozen=True)
class Part:
    child_id: UUID
    role: str
    quantity: int = 1


def is_template(name: str | None) -> bool:
    return name is None or name in TEMPLATES


def check_template(kind: str, template: str | None) -> None:
    """A template belongs to a set, and must be one we know."""
    if template is None:
        return
    if kind != SET:
        raise SetError("Only a set can have a set template")
    if template not in TEMPLATES:
        raise SetError(f"Unknown set template '{template}'")


def _clean(part: Part, *, canonical_case: bool) -> Part:
    role = part.role.strip()
    if not role or len(role) > MAX_ROLE_LENGTH:
        raise SetError(f"Each part needs a role of 1 to {MAX_ROLE_LENGTH} characters")
    if not 1 <= part.quantity <= MAX_QUANTITY:
        raise SetError(f"Part quantity must be between 1 and {MAX_QUANTITY}")
    return replace(part, role=role.lower() if canonical_case else role)


def _check_dining(parts: list[Part]) -> list[Part]:
    wanted = TEMPLATES[DINING]
    if sorted(p.role for p in parts) != sorted(wanted):
        raise SetError("A Dining set needs exactly one top and one base")
    if any(p.quantity != 1 for p in parts):
        raise SetError("A Dining set takes one of each part — set the quantity on the quotation")
    return sorted(parts, key=lambda p: wanted.index(p.role))


def validate_parts(
    template: str | None, parts: Sequence[Part], *, parent_id: UUID | None = None
) -> list[Part]:
    """The parts as they will be stored (new objects: roles trimmed, dining roles
    canonical and ordered top-first), or SetError. Input is never mutated."""
    if template is not None and template not in TEMPLATES:
        raise SetError(f"Unknown set template '{template}'")
    if len(parts) > MAX_PARTS:
        raise SetError(f"A set can have at most {MAX_PARTS} parts")
    cleaned = [_clean(p, canonical_case=template == DINING) for p in parts]
    ids = [p.child_id for p in cleaned]
    if len(ids) != len(set(ids)):
        if template == DINING:
            raise SetError("A Dining set needs a different product for the top and the base")
        raise SetError("The same product is listed more than once — raise its quantity instead")
    if parent_id is not None and parent_id in ids:
        raise SetError("A set cannot contain itself")
    if template == DINING:
        return _check_dining(cleaned)
    if len(cleaned) < MIN_PARTS:
        raise SetError("A set needs at least two parts")
    return cleaned


def validate_children(parts: Sequence[Part], kinds: Mapping[UUID, str]) -> None:
    """Raise SetError unless every part exists and none is a set. `kinds` maps
    product id → products.kind for (at least) the parts' products."""
    for part in parts:
        kind = kinds.get(part.child_id)
        if kind is None:
            raise SetError(f"The {part.role} product no longer exists"
                           " — refresh the catalog and choose it again")
        if kind == SET:
            raise SetError(f"The {part.role} part cannot itself be a set — sets do not nest")
