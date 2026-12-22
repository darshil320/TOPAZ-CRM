/**
 * The customer's view of a set: what it includes, and what each piece costs incl. GST.
 * Takes only the customer-safe part fields (no stock, SKU or photo).
 */
import { formatRupees } from "@/lib/format";
import type { PartPrice } from "@/lib/products/customerPrice";
import type { PublicPart } from "@/lib/products/publicRead";
import { roleLabel } from "@/lib/products/sets";
import ProductSpecs from "./ProductSpecs";

interface Props {
  parts: PublicPart[];
  /** Same order as `parts` (lib/products/customerPrice). */
  prices: PartPrice[];
  /** Sum of the parts incl. GST; null when a part has no price. */
  total: number | null;
}

export default function PublicParts({ parts, prices, total }: Props) {
  if (parts.length === 0) return null;
  return (
    <section className="space-y-2" aria-label="What this set includes">
      <h2 className="text-label uppercase text-t3">This set includes</h2>
      <ul className="space-y-3">
        {parts.map((part, i) => (
          <li key={`${part.role}-${i}`} className="space-y-2 rounded-card border border-ln bg-sf p-4 shadow-sh">
            <div className="flex items-start justify-between gap-3">
              <div className="min-w-0">
                <p className="text-label-sm uppercase text-t3">
                  {roleLabel(part.role)}
                  {part.quantity > 1 && <span className="font-mono tabular-nums"> × {part.quantity}</span>}
                </p>
                <p className="text-body font-semibold text-t1">{part.name}</p>
              </div>
              <PartPriceTag price={prices[i]} quantity={part.quantity} />
            </div>
            <ProductSpecs product={part} />
          </li>
        ))}
      </ul>
      {total != null && (
        <div className="flex items-center justify-between rounded-card border border-ln bg-sf px-4 py-3 shadow-sh">
          <span className="text-ui font-semibold text-t2">Set total · incl. GST</span>
          <span className="font-mono text-section tabular-nums text-t1">{formatRupees(total)}</span>
        </div>
      )}
    </section>
  );
}

function PartPriceTag({ price, quantity }: { price: PartPrice | undefined; quantity: number }) {
  if (!price || price.lineTotal == null) {
    return <span className="shrink-0 text-caption text-t3">On request</span>;
  }
  return (
    <div className="shrink-0 text-right">
      <p className="font-mono text-section tabular-nums text-t1">{formatRupees(price.lineTotal)}</p>
      {quantity > 1 && price.unit != null && (
        <p className="font-mono text-meta tabular-nums text-t3">{formatRupees(price.unit)} each</p>
      )}
    </div>
  );
}
