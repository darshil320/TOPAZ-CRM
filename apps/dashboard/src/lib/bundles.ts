/**
 * Dining-table bundles (0056) — pure helpers, no runtime imports so the Node test
 * runner can load this file directly.
 *
 * A "Dining Table" is NOT a stored product. On a quotation/order it is two ordinary
 * lines — one Dining Base, one Dining Top — that share a `bundle_id`. Each line keeps
 * its own price, HSN and GST rate, so tax, discount, production and delivery all work
 * per part; documents group the pair back into one table for display.
 *
 * Money here is DISPLAY ONLY (the API recomputes totals). Sums are done in integer
 * paise so the three figures shown — base, top, combined — always add up exactly.
 */
import type { LineDraft, ProductOption, SetPartRef } from "@/app/dashboard/quotes/types";

export const BUNDLE_ROLES = ["dining_base", "dining_top"] as const;
export type BundleRole = (typeof BUNDLE_ROLES)[number];

export const BUNDLE_ROLE_LABEL: Record<BundleRole, string> = {
  dining_base: "Dining Base",
  dining_top: "Dining Top",
};

/** Heading of a grouped base + top on documents and screens. */
export const BUNDLE_TITLE = "Dining Table";

export function isBundleRole(value: unknown): value is BundleRole {
  return typeof value === "string" && (BUNDLE_ROLES as readonly string[]).includes(value);
}

/** The columns that link a line into a bundle (both null for an ordinary line). */
export interface BundleFields {
  bundle_id?: string | null;
  bundle_role?: string | null;
}

export type GroupedLine<T> =
  | { kind: "single"; line: T }
  | { kind: "bundle"; bundleId: string; base: T; top: T };

/**
 * Flat lines → display groups, in document order. A bundle is emitted where its first
 * line sits. Anything malformed (a lone half, two bases, an unknown role) degrades to
 * plain single lines rather than hiding money from the reader. Never throws.
 */
export function groupLines<T extends BundleFields>(lines: readonly T[]): GroupedLine<T>[] {
  const parts = new Map<string, { base: T[]; top: T[]; other: number }>();
  for (const line of lines) {
    const id = line.bundle_id;
    if (!id) continue;
    const entry = parts.get(id) ?? { base: [], top: [], other: 0 };
    if (line.bundle_role === "dining_base") entry.base.push(line);
    else if (line.bundle_role === "dining_top") entry.top.push(line);
    else entry.other += 1;
    parts.set(id, entry);
  }
  const intact = (id: string) => {
    const e = parts.get(id);
    return e !== undefined && e.base.length === 1 && e.top.length === 1 && e.other === 0;
  };

  const out: GroupedLine<T>[] = [];
  const emitted = new Set<string>();
  for (const line of lines) {
    const id = line.bundle_id;
    if (!id || !intact(id)) {
      out.push({ kind: "single", line });
      continue;
    }
    if (emitted.has(id)) continue;
    emitted.add(id);
    const e = parts.get(id)!;
    out.push({ kind: "bundle", bundleId: id, base: e.base[0], top: e.top[0] });
  }
  return out;
}

/** Whole paise from rupees, half-up (same nudge as lib/gst round2 for binary floats). */
const paise = (rupees: number): number =>
  Number.isFinite(rupees) && rupees > 0 ? Math.round(rupees * 100 + 1e-6) : 0;

const linePaise = (qty: number, unitPrice: number): number =>
  Number.isFinite(qty) && Number.isFinite(unitPrice) && qty > 0 && unitPrice > 0
    ? Math.round(qty * unitPrice * 100 + 1e-6)
    : 0;

export interface PricedPart {
  qty: number;
  unitPrice: number;
}

export interface BundleTotals {
  /** Base unit price + top unit price: what ONE table costs, pre-tax. */
  perSet: number;
  /** Each part's line total (qty × its own unit price), pre-tax. */
  baseTotal: number;
  topTotal: number;
  /** baseTotal + topTotal — the figure a document shows as the final price. */
  combinedTotal: number;
}

export function bundleTotals(base: PricedPart, top: PricedPart): BundleTotals {
  const baseP = linePaise(base.qty, base.unitPrice);
  const topP = linePaise(top.qty, top.unitPrice);
  return {
    perSet: (paise(base.unitPrice) + paise(top.unitPrice)) / 100,
    baseTotal: baseP / 100,
    topTotal: topP / 100,
    combinedTotal: (baseP + topP) / 100,
  };
}

/** Exact sum of already-rounded money values (e.g. two stored `line_total`s). */
export function sumMoney(...values: ReadonlyArray<number | string | null | undefined>): number {
  const total = values.reduce<number>((acc, v) => acc + paise(Number(v)), 0);
  return total / 100;
}

/** Complete tables that can be made from the stock on hand: the scarcer part rules. */
export function availableSets(baseQty: number, topQty: number): number {
  const sets = Math.min(Math.trunc(baseQty), Math.trunc(topQty));
  return Number.isFinite(sets) && sets > 0 ? sets : 0;
}

/** Which part caps the number of tables ("both" when they are level). */
export function limitingPart(baseQty: number, topQty: number): BundleRole | "both" {
  if (baseQty < topQty) return "dining_base";
  if (topQty < baseQty) return "dining_top";
  return "both";
}

// ─── Quote-builder line construction ─────────────────────────────────────────

/** "Dining Base — Oslo Marble (DB-101)": what the line is called on every document. */
export function componentDescription(role: BundleRole, product: Pick<ProductOption, "name" | "sku">): string {
  const sku = product.sku ? ` (${product.sku})` : "";
  return `${BUNDLE_ROLE_LABEL[role]} — ${product.name}${sku}`;
}

/** Fill one component line from a catalog product (or clear it when `product` is null). */
export function withComponentProduct(
  line: LineDraft,
  role: BundleRole,
  product: ProductOption | null,
): LineDraft {
  if (!product) {
    return { ...line, product_id: null, description: "", unit_price: "", dimensions: "", material: "", polish: "" };
  }
  return {
    ...line,
    product_id: product.id,
    description: componentDescription(role, product),
    unit_price: String(product.base_price ?? 0),
    hsn: product.hsn ?? line.hsn,
    gst_rate: String(product.gst_rate ?? line.gst_rate),
    unit: product.unit ?? line.unit,
    dimensions: product.dimensions ?? "",
    material: product.material ?? "",
    polish: product.finish ?? "",
  };
}

const BLANK_COMPONENT = {
  product_id: null,
  description: "",
  hsn: "9403",
  gst_rate: "18",
  unit: "nos",
  unit_price: "",
  dimensions: "",
  material: "",
  fabric: "",
  polish: "",
  customization: "",
  spec_notes: "",
} as const;

export interface ComboSeed {
  bundleId: string;
  /** Stable React keys for the base and top lines. */
  keys: readonly [string, string];
  qty?: string;
}

/** A base line + a top line for one table; either product may still be unchosen. */
export function comboLines(
  base: ProductOption | null,
  top: ProductOption | null,
  seed: ComboSeed,
): [LineDraft, LineDraft] {
  const qty = seed.qty ?? "1";
  const blank = (key: string, role: BundleRole): LineDraft => ({
    ...BLANK_COMPONENT,
    key,
    qty,
    bundle_id: seed.bundleId,
    bundle_role: role,
  });
  return [
    withComponentProduct(blank(seed.keys[0], "dining_base"), "dining_base", base),
    withComponentProduct(blank(seed.keys[1], "dining_top"), "dining_top", top),
  ];
}

/**
 * `?dbase=&dtop=` from the dining workspace → a ready table, or null. Both ids must be
 * known catalog parts of the matching kind; anything else (stale link, hand-edited URL)
 * is ignored so the builder simply opens blank.
 */
export function prefillComboLines(
  options: readonly ProductOption[],
  baseId: string | null | undefined,
  topId: string | null | undefined,
  seed: ComboSeed,
): [LineDraft, LineDraft] | null {
  const base = options.find((p) => p.id === baseId && p.kind === "dining_base");
  const top = options.find((p) => p.id === topId && p.kind === "dining_top");
  return base && top ? comboLines(base, top, seed) : null;
}

// ─── Validation (shared by the builder and the server action) ────────────────

export interface BundleCheckLine extends BundleFields {
  product_id?: string | null;
  qty: string;
}

/** An actionable message for the first malformed dining table, or null. */
export function validateBundles(lines: readonly BundleCheckLine[]): string | null {
  const order: string[] = [];
  const byId = new Map<string, BundleCheckLine[]>();
  for (const [i, line] of lines.entries()) {
    const hasId = Boolean(line.bundle_id);
    if (hasId !== Boolean(line.bundle_role) || (line.bundle_role && !isBundleRole(line.bundle_role))) {
      return `Line ${i + 1}: this dining table line is incomplete — remove it and add the table again`;
    }
    if (!line.bundle_id) continue;
    if (!byId.has(line.bundle_id)) order.push(line.bundle_id);
    byId.set(line.bundle_id, [...(byId.get(line.bundle_id) ?? []), line]);
  }
  for (const [n, id] of order.entries()) {
    const message = checkBundle(byId.get(id) ?? [], `Dining table ${n + 1}`);
    if (message) return message;
  }
  return null;
}

function checkBundle(parts: readonly BundleCheckLine[], label: string): string | null {
  const base = parts.filter((p) => p.bundle_role === "dining_base");
  const top = parts.filter((p) => p.bundle_role === "dining_top");
  if (base.length !== 1 || top.length !== 1) {
    return `${label}: a table needs exactly one Dining Base and one Dining Top`;
  }
  if (!base[0].product_id) return `${label}: choose a Dining Base`;
  if (!top[0].product_id) return `${label}: choose a Dining Top`;
  const qty = Number(base[0].qty);
  if (!(qty > 0)) return `${label}: quantity must be greater than 0`;
  if (Number(top[0].qty) !== qty) return `${label}: base and top quantity must match`;
  return null;
}

// ─── Sets → quote lines (0057) ───────────────────────────────────────────────

/**
 * product_components.role of a dining set's two parts. Mirrors SET_TEMPLATES.dining in
 * lib/products/sets.ts (that module cannot be imported here at runtime, so a unit test
 * keeps the two equal).
 */
export const DINING_SET_ROLES = { top: "top", base: "base" } as const;

/** Fresh React keys / bundle ids, injected so expansion stays pure and testable. */
export interface SetExpandSeed {
  newKey: () => string;
  newBundleId: () => string;
}

export type SetExpansion = { ok: true; lines: LineDraft[] } | { ok: false; error: string };

type PartWithProduct = { part: SetPartRef; product: ProductOption };

/**
 * Pick a set from the quote builder's catalog → the lines it stands for.
 *  - dining set → one linked base + top (the existing combo card edits it);
 *  - custom set → one ordinary line per part (qty = part quantity, price = part price).
 * All or nothing: a part that is inactive, missing or unpriced blocks the whole set with
 * a message, so a quotation never silently carries half a set. The set itself is not a
 * line — the parts are what get priced, taxed, produced and delivered.
 */
export function expandSetToLines(
  set: ProductOption,
  options: readonly ProductOption[],
  seed: SetExpandSeed,
): SetExpansion {
  const parts = set.parts ?? [];
  if (parts.length === 0) {
    return { ok: false, error: `"${set.name}" has no parts yet — open it in Products and add them.` };
  }
  const resolved: PartWithProduct[] = [];
  for (const part of parts) {
    const product = options.find((o) => o.id === part.child_id);
    if (!product) {
      return {
        ok: false,
        error: `"${set.name}" can't be added — its ${part.role} part is inactive or no longer in the catalog. Reactivate it or edit the set.`,
      };
    }
    if (product.base_price == null) {
      return { ok: false, error: `"${product.name}" (part of ${set.name}) has no price — set one before quoting this set.` };
    }
    resolved.push({ part, product });
  }
  return set.set_template === "dining" ? expandDining(set, resolved, seed) : expandCustom(set, resolved, seed);
}

function expandDining(set: ProductOption, resolved: PartWithProduct[], seed: SetExpandSeed): SetExpansion {
  const top = resolved.find((r) => r.part.role === DINING_SET_ROLES.top);
  const base = resolved.find((r) => r.part.role === DINING_SET_ROLES.base);
  if (!top || !base) {
    return { ok: false, error: `"${set.name}" is missing its top or its base — edit the set to fix it.` };
  }
  // A dining table is exactly two lines. Any further part would silently fall off the
  // quote (an undercharge), so a set saved with extras is refused until it is fixed.
  if (resolved.length !== 2) {
    return { ok: false, error: `"${set.name}" is a Dining set but does not have exactly one top and one base — edit the set to fix it.` };
  }
  const [baseLine, topLine] = comboLines(base.product, top.product, {
    bundleId: seed.newBundleId(),
    keys: [seed.newKey(), seed.newKey()],
  });
  return { ok: true, lines: [baseLine, topLine] };
}

function expandCustom(set: ProductOption, resolved: PartWithProduct[], seed: SetExpandSeed): SetExpansion {
  const lines = resolved.map(({ part, product }): LineDraft => ({
    ...BLANK_COMPONENT,
    key: seed.newKey(),
    product_id: product.id,
    description: `${set.name} — ${product.name}`,
    qty: String(part.quantity),
    unit: product.unit ?? BLANK_COMPONENT.unit,
    unit_price: String(product.base_price ?? 0),
    hsn: product.hsn ?? BLANK_COMPONENT.hsn,
    gst_rate: String(product.gst_rate ?? BLANK_COMPONENT.gst_rate),
    dimensions: product.dimensions ?? "",
    material: product.material ?? "",
    polish: product.finish ?? "",
    bundle_id: null,
    bundle_role: null,
  }));
  return { ok: true, lines };
}
