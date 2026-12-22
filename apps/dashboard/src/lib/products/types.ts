/**
 * Product catalog + stock shapes (0053). Pure — shared by server reads, server actions
 * and client components.
 */
import type { PillTone } from "@/components/ui/Pill";
import type { BundleRole } from "@/lib/bundles";

/**
 * 'standard' = every ordinary product; the two dining parts are sold as a pair (0056);
 * 'set' = a parent product made of other products (0057, lib/products/sets.ts).
 */
export const PRODUCT_KINDS = ["standard", "dining_base", "dining_top", "set"] as const;
export type ProductKind = "standard" | BundleRole | "set";

export const PRODUCT_KIND_LABEL: Record<ProductKind, string> = {
  standard: "Standard product",
  dining_base: "Dining base",
  dining_top: "Dining top",
  set: "Set",
};

/** Set layouts the API knows (0057). A set with no template is a free-form "custom set". */
export const SET_TEMPLATE_IDS = ["dining"] as const;
export type SetTemplate = (typeof SET_TEMPLATE_IDS)[number];

/** One part of a set as typed in the form: quantity stays a string until validated. */
export interface SetPartInput {
  /** products.id of the part; "" while unchosen. */
  child_id: string;
  /** Dining: "top" | "base". Custom: the label the user typed ("Sofa", "Left chair"). */
  role: string;
  quantity: string;
}

export function isProductKind(value: unknown): value is ProductKind {
  return typeof value === "string" && (PRODUCT_KINDS as readonly string[]).includes(value);
}

/** Components of a dining table — they require a SKU and appear in the dining workspace. */
export const isDiningComponent = (kind: string | null | undefined): kind is BundleRole =>
  kind === "dining_base" || kind === "dining_top";

/**
 * At or below this many pieces (in total) a dining part reads "Low". Mirror of the API's
 * dining low-stock threshold — change both together.
 */
export const DINING_LOW_STOCK_THRESHOLD = 2;

export type StockLevel = "out" | "low" | "ok";

export function stockLevel(totalQuantity: number): StockLevel {
  if (totalQuantity <= 0) return "out";
  return totalQuantity <= DINING_LOW_STOCK_THRESHOLD ? "low" : "ok";
}

export const STOCK_STATUSES = ["in_stock", "low_stock", "out_of_stock", "made_to_order"] as const;
export type StockStatus = (typeof STOCK_STATUSES)[number];

export const STOCK_STATUS_LABEL: Record<StockStatus, string> = {
  in_stock: "In stock",
  low_stock: "Low stock",
  out_of_stock: "Out of stock",
  made_to_order: "Made to order",
};

export const STOCK_STATUS_TONE: Record<StockStatus, PillTone> = {
  in_stock: "pos",
  low_stock: "warn",
  out_of_stock: "warn",
  made_to_order: "neutral",
};

export function isStockStatus(value: unknown): value is StockStatus {
  return typeof value === "string" && (STOCK_STATUSES as readonly string[]).includes(value);
}

export function stockStatusLabel(value: string | null | undefined): string {
  return isStockStatus(value) ? STOCK_STATUS_LABEL[value] : "—";
}

export interface StockLocation {
  id: string;
  code: string;
  name: string;
  sort: number;
}

/** Quantity at one location. Locations with no stock row read as 0. */
export interface StockAt {
  location: StockLocation;
  quantity: number;
}

/** Price/GST — present only when the caller's role may see it (product_prices view). */
export interface ProductPrice {
  base_price: number | null;
  gst_rate: number;
  hsn: string;
  /** GST-inclusive offer customers see behind "View offer" (0058); null = none set. */
  offer_price: number | null;
}

export interface ProductPhoto {
  mediaId: string;
  url: string;
  thumbUrl: string | null;
}

/** The staff view of one product: what a scan or the detail page shows. */
export interface StaffProduct {
  id: string;
  code: string;
  kind: ProductKind;
  /** Only for kind 'set' (0057); null for a custom set and for every other kind. */
  set_template: SetTemplate | null;
  sku: string | null;
  name: string;
  category: string | null;
  description: string | null;
  sizes: string | null;
  dimensions: string | null;
  material: string | null;
  finish: string | null;
  unit: string | null;
  stock_status: string;
  active: boolean;
  primary_media_id: string | null;
  /** Null ⇒ the caller's role may not see prices. */
  price: ProductPrice | null;
  /** Null ⇒ the caller's role may not see stock/locations. */
  stock: StockAt[] | null;
  photos: ProductPhoto[];
}

/** The editable record the form sends to the API (api/products.py ProductSave). */
export interface ProductInput {
  kind: ProductKind;
  /** Only meaningful for kind 'set'; null for a custom set and for every other kind. */
  set_template: SetTemplate | null;
  /** The parts of a set, in display order. Always empty for a non-set product. */
  components: SetPartInput[];
  /** Product code; required (and upper-cased by the API) for dining parts. */
  sku: string;
  name: string;
  category: string;
  description: string;
  sizes: string;
  dimensions: string;
  material: string;
  finish: string;
  base_price: string;
  gst_rate: string;
  /** GST-inclusive customer offer, as typed; "" = none. */
  offer_price: string;
  hsn: string;
  unit: string;
  stock_status: StockStatus;
  /** location_id → quantity as typed. */
  stock: Record<string, string>;
  /** Why the count changed — recorded on the stock history rows of this save. */
  stock_note: string;
}

export function totalQuantity(stock: StockAt[] | null): number {
  return (stock ?? []).reduce((sum, s) => sum + s.quantity, 0);
}
