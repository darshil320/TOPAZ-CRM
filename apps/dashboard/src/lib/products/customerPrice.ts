/**
 * What a customer sees as the price on the QR page — pure, no runtime imports (so the Node
 * test runner can load it without the app's path aliases).
 *
 * Prices became public on 2026-12-22. The regular price is shown INCLUDING GST (what the
 * customer pays) with the "₹base + n% GST" breakdown underneath. The offer price is stored
 * GST-inclusive (0058), so it is shown as-is. A set has no price of its own: it is the sum
 * of its parts, each incl. its own GST rate, times quantity.
 */

export interface PricedProduct {
  base_price?: number | null;
  gst_rate?: number | null;
  offer_price?: number | null;
  parts: readonly PricedPart[];
  /** False when a part of the set is hidden: the visible parts do not add up to its price. */
  parts_complete?: boolean;
}

export interface PricedPart {
  quantity: number;
  base_price?: number | null;
  gst_rate?: number | null;
}

export interface PartPrice {
  /** One piece, incl. GST. */
  unit: number | null;
  /** unit × quantity. */
  lineTotal: number | null;
}

export interface CustomerPricing {
  /** Incl. GST; null = price on request. */
  regular: number | null;
  /** Excl. GST, for the breakdown line. */
  base: number | null;
  /** Null when there is no price, or a set's parts carry different rates. */
  gstRate: number | null;
  /** GST-inclusive offer; null = "ask a salesperson". */
  offer: number | null;
  /** Only when the offer is below the regular price. `percent` is floored — never overstated. */
  saving: { amount: number; percent: number } | null;
  /** One entry per part (empty for a plain product). */
  parts: PartPrice[];
}

function round2(value: number): number {
  const scaled = value * 100;
  return Math.round(scaled + (scaled >= 0 ? 1e-6 : -1e-6)) / 100;
}

const isNum = (v: number | null | undefined): v is number => typeof v === "number" && Number.isFinite(v);

export function inclGst(base: number | null | undefined, gstRate: number | null | undefined): number | null {
  return isNum(base) && isNum(gstRate) ? round2(base * (1 + gstRate / 100)) : null;
}

function sumOrNull(values: readonly (number | null)[]): number | null {
  return values.every(isNum) ? round2(values.reduce((a, b) => a + b, 0)) : null;
}

function savingOf(regular: number | null, offer: number | null): CustomerPricing["saving"] {
  if (!isNum(regular) || !isNum(offer) || offer >= regular || regular <= 0) return null;
  const amount = round2(regular - offer);
  return { amount, percent: Math.floor((amount / regular) * 100) };
}

function setPricing(parts: readonly PricedPart[]) {
  const priced = parts.map((p) => {
    const unit = inclGst(p.base_price, p.gst_rate);
    return { unit, lineTotal: unit == null ? null : round2(unit * p.quantity) };
  });
  const rates = new Set(parts.map((p) => p.gst_rate));
  const [onlyRate] = [...rates];
  return {
    parts: priced,
    regular: sumOrNull(priced.map((p) => p.lineTotal)),
    base: sumOrNull(parts.map((p) => (isNum(p.base_price) ? p.base_price * p.quantity : null))),
    gstRate: rates.size === 1 && isNum(onlyRate) ? onlyRate : null,
  };
}

export function customerPricing(product: PricedProduct): CustomerPricing {
  const offer = isNum(product.offer_price) ? product.offer_price : null;
  if (product.parts.length > 0) {
    const set = setPricing(product.parts);
    if (product.parts_complete === false) {
      // Never present a partial sum as the set price — "on request" instead.
      return { ...set, regular: null, base: null, gstRate: null, offer, saving: null };
    }
    return { ...set, offer, saving: savingOf(set.regular, offer) };
  }
  const regular = inclGst(product.base_price, product.gst_rate);
  return {
    regular,
    base: isNum(product.base_price) ? product.base_price : null,
    gstRate: regular == null || !isNum(product.gst_rate) ? null : product.gst_rate,
    offer,
    saving: savingOf(regular, offer),
    parts: [],
  };
}
