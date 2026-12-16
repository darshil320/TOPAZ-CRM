/** Shared types for the quotations UI (Module 02). */
import type { BundleRole } from "@/lib/bundles";
import type { ProductKind, SetTemplate } from "@/lib/products/types";

export interface CustomerOption {
  id: string;
  name: string | null;
  phone: string | null;
}

/** One part of a set option — resolved against the other options when the set is picked. */
export interface SetPartRef {
  child_id: string;
  /** Dining: "top" | "base". Custom: the label the set's author typed. */
  role: string;
  quantity: number;
}

export interface ProductOption {
  id: string;
  name: string;
  hsn: string;
  gst_rate: number;
  base_price: number | null;
  unit: string | null;
  /** 'dining_base' / 'dining_top' parts feed the combo card; 'standard' the plain picker (0056);
   * 'set' expands into its parts when picked (0057). */
  kind: ProductKind;
  /** Only for kind 'set'. Null for a custom set. */
  set_template: SetTemplate | null;
  /** The parts of a set, in display order. Empty for every other kind. */
  parts: SetPartRef[];
  sku: string | null;
  dimensions: string | null;
  material: string | null;
  finish: string | null;
}

/**
 * One editable line in the builder. Numeric fields are kept as raw strings so
 * the EXACT value the user typed is what reaches the server (which parses it to
 * Decimal). Keeping them as JS numbers would risk float drift before the server
 * ever sees them.
 */
export interface LineDraft {
  key: string; // stable client-only key for React lists
  product_id: string | null;
  description: string;
  hsn: string;
  gst_rate: string;
  qty: string;
  unit: string;
  unit_price: string;
  dimensions: string;
  material: string;
  fabric: string;
  polish: string;
  customization: string;
  spec_notes: string;
  /** Both set ⇒ this line is one half of a dining table (lib/bundles.ts). */
  bundle_id: string | null;
  bundle_role: BundleRole | null;
}

/** An item as sent to the server action (snake_case, matches QuoteItemIn). */
export interface QuoteItemPayload {
  description: string;
  qty: string;
  unit_price: string;
  hsn: string;
  gst_rate: string;
  product_id: string | null;
  unit: string | null;
  dimensions: string | null;
  material: string | null;
  fabric: string | null;
  polish: string | null;
  customization: string | null;
  spec_notes: string | null;
  bundle_id: string | null;
  bundle_role: BundleRole | null;
}

/** Full payload the builder submits to createQuote / updateQuote. */
export interface QuotePayload {
  customer_id: string;
  discount: string;
  place_of_supply: string;
  valid_until: string | null;
  terms: string | null;
  notes: string | null;
  items: QuoteItemPayload[];
  /** Create only: the salesperson this quotation is FOR, when a dispatcher (front desk,
   * admin, owner) prepares it on their behalf (0052). Null = the caller's own. */
  salesperson_id?: string | null;
}
