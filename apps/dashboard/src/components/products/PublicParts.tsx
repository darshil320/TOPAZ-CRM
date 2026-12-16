/**
 * The customer's view of a set: what it includes. Takes only the customer-safe part fields
 * (no price, stock, SKU or photo), so it cannot be handed a price by accident.
 */
import { roleLabel } from "@/lib/products/sets";
import type { PublicPart } from "@/lib/products/publicRead";
import ProductSpecs from "./ProductSpecs";

export default function PublicParts({ parts }: { parts: PublicPart[] }) {
  if (parts.length === 0) return null;
  return (
    <section className="space-y-3" aria-label="What this set includes">
      <h2 className="text-section text-t1">This set includes</h2>
      <ul className="space-y-3">
        {parts.map((part, i) => (
          <li key={`${part.role}-${i}`} className="space-y-2 rounded-card border border-ln bg-sf p-4 shadow-sh">
            <p className="text-label-sm uppercase text-t3">
              {roleLabel(part.role)}
              {part.quantity > 1 && <span className="font-mono tabular-nums"> × {part.quantity}</span>}
            </p>
            <p className="text-body font-semibold text-t1">{part.name}</p>
            <ProductSpecs product={part} />
          </li>
        ))}
      </ul>
    </section>
  );
}
