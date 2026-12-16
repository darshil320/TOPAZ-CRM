/**
 * Sets (0057) — pure rules for a "set": a product whose parts are other products.
 *
 * A set has no price and no stock of its own. Its price is the sum of its parts
 * (price × quantity each) and the number of sets you can sell is how many complete
 * copies the parts' stock allows. Both are DERIVED here, on read — nothing about a set's
 * money is ever stored, so a change to a part's price shows up everywhere at once.
 *
 * Runtime imports are limited to this file's own contents: the Node test runner cannot
 * resolve the `@/` alias, so only type imports (erased) are allowed. Money is summed in
 * whole paise, like lib/bundles.ts, so the figures shown always add up.
 */
import type { BundleRole } from "@/lib/bundles";
import type { ProductKind, SetPartInput, SetTemplate } from "./types";

// ─── Templates ───────────────────────────────────────────────────────────────

export interface SetSlot {
  /** Stored in product_components.role. */
  role: string;
  /** The catalog kind this slot is normally filled with (a hint, not a rule). */
  kind: BundleRole;
  label: string;
}

export interface SetTemplateDef {
  id: SetTemplate;
  label: string;
  /** Fixed parts, in display order. */
  slots: readonly SetSlot[];
}

/** Layouts with a fixed part list. Adding one here is all the form and pages need. */
export const SET_TEMPLATES: Record<SetTemplate, SetTemplateDef> = {
  dining: {
    id: "dining",
    label: "Dining set",
    slots: [
      { role: "top", kind: "dining_top", label: "Dining Top" },
      { role: "base", kind: "dining_base", label: "Dining Base" },
    ],
  },
};

export function isSetTemplate(value: unknown): value is SetTemplate {
  return typeof value === "string" && Object.prototype.hasOwnProperty.call(SET_TEMPLATES, value);
}

/** A database value → a known template, or null (custom set / not a set). */
export function templateOf(value: unknown): SetTemplate | null {
  return isSetTemplate(value) ? value : null;
}

export const isSet = (kind: string | null | undefined): boolean => kind === "set";

/** "Dining Top" for a dining slot; the typed label ("Sofa") for a custom part. */
export function partLabel(template: SetTemplate | null, role: string): string {
  const slot = template ? SET_TEMPLATES[template].slots.find((s) => s.role === role) : undefined;
  return slot?.label ?? role;
}

/**
 * Label for a part when only its role is known (the public QR page, which is not told the
 * layout): a dining slot's role reads as its label, anything else is shown as typed.
 */
export function roleLabel(role: string): string {
  return partLabel("dining", role);
}

// ─── Product types (the form's one picker) ───────────────────────────────────

export type ProductTypeId = "standard" | "dining_base" | "dining_top" | "dining_set" | "custom_set";

export interface ProductType {
  id: ProductTypeId;
  label: string;
  hint: string;
  kind: ProductKind;
  set_template: SetTemplate | null;
}

export const PRODUCT_TYPES: readonly ProductType[] = [
  { id: "standard", label: "Standard product", hint: "Sofa, bed, chair…", kind: "standard", set_template: null },
  { id: "dining_base", label: "Dining base", hint: "Sold with any dining top", kind: "dining_base", set_template: null },
  { id: "dining_top", label: "Dining top", hint: "Sold with any dining base", kind: "dining_top", set_template: null },
  { id: "dining_set", label: "Dining set", hint: "One top + one base", kind: "set", set_template: "dining" },
  { id: "custom_set", label: "Custom set", hint: "Any products, your own parts", kind: "set", set_template: null },
];

export function isProductTypeId(value: unknown): value is ProductTypeId {
  return typeof value === "string" && PRODUCT_TYPES.some((t) => t.id === value);
}

export function typeById(id: ProductTypeId): ProductType {
  return PRODUCT_TYPES.find((t) => t.id === id) ?? PRODUCT_TYPES[0];
}

/** The picker entry for a stored (kind, set_template). An unknown template reads as custom. */
export function typeOf(kind: string | null | undefined, template: string | null | undefined): ProductTypeId {
  if (kind === "set") return isSetTemplate(template) ? "dining_set" : "custom_set";
  if (kind === "dining_base" || kind === "dining_top") return kind;
  return "standard";
}

const first = (raw: string | string[] | undefined): string | undefined => (Array.isArray(raw) ? raw[0] : raw);

/**
 * `?kind=&template=` from a link (dining workspace, "Add" buttons) → the picker entry.
 * Anything unknown means a standard product, so a hand-edited URL can only open a blank form.
 */
export function typeFromParams(
  rawKind: string | string[] | undefined,
  rawTemplate: string | string[] | undefined,
): ProductTypeId {
  const kind = first(rawKind);
  if (kind === "dining_base" || kind === "dining_top") return kind;
  return kind === "set" ? typeOf("set", first(rawTemplate)) : "standard";
}

/** Label for a stored (kind, set_template) — "Dining set", "Custom set", "Standard product". */
export function typeLabel(kind: string | null | undefined, template: string | null | undefined): string {
  return typeById(typeOf(kind, template)).label;
}

// ─── Validation (mirrors api/products.py; the API stays the authority) ───────

/** Mirror of apps/api/src/services/product_sets.py (MAX_QUANTITY / MAX_PARTS / MAX_ROLE_LENGTH). */
export const MAX_PART_QUANTITY = 1000;
export const MAX_SET_PARTS = 50;
export const MAX_ROLE_LENGTH = 40;

export interface SetFormState {
  kind: ProductKind;
  set_template: SetTemplate | null;
  components: readonly SetPartInput[];
}

const wholeNumber = (raw: string): number | null => (/^\d+$/.test(raw.trim()) ? Number(raw.trim()) : null);

/** An actionable message for the first problem with a product's set fields, or null. */
export function validateSetInput(input: SetFormState, selfId: string | null = null): string | null {
  const { kind, set_template: template, components } = input;
  if (kind !== "set") {
    if (components.length > 0) return "Only a set can have parts — change the type to Dining set or Custom set";
    return template ? "Only a set can have a layout" : null;
  }
  const slots = template ? SET_TEMPLATES[template].slots : null;
  const countError = partCountError(components, slots);
  if (countError) return countError;

  const seen = new Set<string>();
  for (const [i, part] of components.entries()) {
    const label = partLabel(template, part.role).trim() || `part ${i + 1}`;
    const problem = partError(part, label, slots !== null, selfId);
    if (problem) return problem;
    if (seen.has(part.child_id)) return "Each product can appear only once in a set — remove the duplicate";
    seen.add(part.child_id);
  }
  return null;
}

function partCountError(components: readonly SetPartInput[], slots: readonly SetSlot[] | null): string | null {
  if (!slots) {
    if (components.length > MAX_SET_PARTS) return `A set can have at most ${MAX_SET_PARTS} parts`;
    return components.length >= 2 ? null : "A set needs at least two parts";
  }
  const roles = components.map((c) => c.role).sort();
  const wanted = slots.map((s) => s.role).sort();
  const exact = roles.length === wanted.length && roles.every((r, i) => r === wanted[i]);
  return exact ? null : `A dining set needs exactly one ${slots.map((s) => s.label).join(" and one ")}`;
}

function partError(part: SetPartInput, label: string, fixed: boolean, selfId: string | null): string | null {
  if (!part.child_id) return `Choose a product for ${label}`;
  if (selfId && part.child_id === selfId) return "A set cannot contain itself";
  const qty = wholeNumber(part.quantity);
  if (fixed) return qty === 1 ? null : `${label} is always 1 per set`;
  if (!part.role.trim()) return "Give every part a name, e.g. Sofa or Left chair";
  if (part.role.trim().length > MAX_ROLE_LENGTH) return `Part names are at most ${MAX_ROLE_LENGTH} characters`;
  if (qty === null || qty < 1 || qty > MAX_PART_QUANTITY) {
    return `Quantity of ${label} must be a whole number from 1 to ${MAX_PART_QUANTITY}`;
  }
  return null;
}

// ─── Derived price and availability ──────────────────────────────────────────

/** A resolved part of a set, as read from the database for display and maths. */
export interface SetPart {
  childId: string;
  role: string;
  quantity: number;
  sort: number;
  name: string;
  kind: ProductKind;
  sku: string | null;
  category: string | null;
  description: string | null;
  sizes: string | null;
  dimensions: string | null;
  material: string | null;
  finish: string | null;
  active: boolean;
  primaryMediaId: string | null;
  /** Unit price excl. GST. Null when the caller's role may not see prices, or none is set. */
  price: number | null;
  /** Total pieces across locations. Null when the caller's role may not see stock. */
  stock: number | null;
}

const paise = (rupees: number): number => (Number.isFinite(rupees) && rupees > 0 ? Math.round(rupees * 100 + 1e-6) : 0);

const linePaise = (qty: number, unitPrice: number): number =>
  Number.isFinite(qty) && qty > 0 ? Math.round(qty * paise(unitPrice) + 1e-6) : 0;

export interface PricedPart {
  quantity: number;
  price: number | null;
}

export interface SetPricing {
  /** Σ price × quantity; null when there are no parts or any part has no (visible) price. */
  total: number | null;
  /** price × quantity per part, same order as the input; null for an unpriced part. */
  lineTotals: (number | null)[];
}

export function setPricing(parts: readonly PricedPart[]): SetPricing {
  const lineTotals = parts.map((p) => (p.price === null ? null : linePaise(p.quantity, p.price) / 100));
  const complete = parts.length > 0 && lineTotals.every((t) => t !== null);
  const total = complete ? lineTotals.reduce<number>((sum, t) => sum + paise(t ?? 0), 0) / 100 : null;
  return { total, lineTotals };
}

export interface StockedPart {
  name: string;
  quantity: number;
  /** Pieces in stock; null when the caller's role may not see stock. */
  stock: number | null;
  /** An inactive part cannot be sold, so it caps the set at 0. Default true. */
  active?: boolean;
}

export interface SetAvailability {
  /** Complete sets the stock allows; null when stock is hidden from this role. */
  sets: number | null;
  /** Names of the part(s) that cap the number — every part when they are level. */
  limitedBy: string[];
}

export function setAvailability(parts: readonly StockedPart[]): SetAvailability {
  if (parts.length === 0) return { sets: 0, limitedBy: [] };
  if (parts.some((p) => p.stock === null)) return { sets: null, limitedBy: [] };
  const capacity = parts.map((p) =>
    p.active === false ? 0 : Math.trunc(Math.max(0, p.stock ?? 0) / Math.max(1, p.quantity)),
  );
  const sets = Math.min(...capacity);
  return { sets, limitedBy: parts.filter((_, i) => capacity[i] === sets).map((p) => p.name) };
}

/** Pricing + availability of one resolved set, from its SetPart rows. */
export function summarizeSet(parts: readonly SetPart[]): { pricing: SetPricing; availability: SetAvailability } {
  return {
    pricing: setPricing(parts),
    availability: setAvailability(parts.map((p) => ({ name: p.name, quantity: p.quantity, stock: p.stock, active: p.active }))),
  };
}

/** "Oslo Marble Top + Steel Base" / "Sofa + 4 × Arm chair" — the parts in one line, for list rows. */
export function describeParts(parts: readonly Pick<SetPart, "quantity" | "name">[]): string {
  return parts.map((p) => (p.quantity > 1 ? `${p.quantity} × ${p.name}` : p.name)).join(" + ");
}

/** "Limited by Dining Top" / "Limited by A and B"; null when every part is level or stock is hidden. */
export function limitText(availability: SetAvailability, partCount: number): string | null {
  const { limitedBy } = availability;
  if (availability.sets === null || limitedBy.length === 0) return null;
  if (partCount > 1 && limitedBy.length === partCount) {
    return availability.sets === 0 ? "No part is in stock" : "Parts are level";
  }
  return `Limited by ${limitedBy.join(" and ")}`;
}

/** Drop-in plural: "1 set available" / "3 sets available". */
export function setsAvailableText(sets: number | null): string | null {
  return sets === null ? null : `${sets} set${sets === 1 ? "" : "s"} available`;
}

// ─── Form helpers ────────────────────────────────────────────────────────────

/** The empty part rows a type starts with: the template's slots, or two blank custom rows. */
export function blankComponents(template: SetTemplate | null): SetPartInput[] {
  if (template) return SET_TEMPLATES[template].slots.map((s) => ({ child_id: "", role: s.role, quantity: "1" }));
  return [
    { child_id: "", role: "", quantity: "1" },
    { child_id: "", role: "", quantity: "1" },
  ];
}

/**
 * Part rows to carry over when the user switches the type. Switching to the same layout
 * keeps them; dining → custom keeps the chosen products with readable names; anything
 * else starts blank. Never mutates.
 */
export function componentsForType(
  current: readonly SetPartInput[],
  from: SetTemplate | null,
  to: SetTemplate | null,
): SetPartInput[] {
  if (from === to) return current.length > 0 ? [...current] : blankComponents(to);
  if (to === null) {
    // dining → custom: keep the picks, name the parts after their slot.
    return current.length > 0
      ? current.map((c) => ({ ...c, role: partLabel(from, c.role) }))
      : blankComponents(null);
  }
  return blankComponents(to);
}

/**
 * `?top=&base=` from the dining workspace → part rows. An id is kept only if it is a known
 * catalog product (stale link, hand-edited URL → that slot starts empty).
 */
export function prefillDiningComponents(
  known: readonly { id: string }[],
  topId: string | null | undefined,
  baseId: string | null | undefined,
): SetPartInput[] {
  const has = (id: string | null | undefined): id is string => Boolean(id) && known.some((k) => k.id === id);
  return SET_TEMPLATES.dining.slots.map((slot) => {
    const id = slot.role === "top" ? topId : baseId;
    return { child_id: has(id) ? id : "", role: slot.role, quantity: "1" };
  });
}

/** Saved parts → form rows. A dining set's rows follow the template's slot order. */
export function componentsFromParts(
  template: SetTemplate | null,
  parts: readonly Pick<SetPart, "childId" | "role" | "quantity">[],
): SetPartInput[] {
  const rows = parts.map((p) => ({ child_id: p.childId, role: p.role, quantity: String(p.quantity) }));
  if (!template) return rows.length > 0 ? rows : blankComponents(null);
  return SET_TEMPLATES[template].slots.map(
    (slot) => rows.find((r) => r.role === slot.role) ?? { child_id: "", role: slot.role, quantity: "1" },
  );
}
