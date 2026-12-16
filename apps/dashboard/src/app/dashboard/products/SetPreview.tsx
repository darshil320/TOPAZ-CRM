"use client";

/** Live "what this set will be" under the parts editor: parts total and sets available. */
import { formatINR } from "@/lib/format";
import { limitText, setAvailability, setPricing, setsAvailableText } from "@/lib/products/sets";
import type { PartCandidate } from "@/lib/products/setReads";
import type { SetPartInput, SetTemplate } from "@/lib/products/types";

interface Props {
  components: SetPartInput[];
  candidates: ReadonlyMap<string, PartCandidate>;
  showPrices: boolean;
  template: SetTemplate | null;
}

export default function SetPreview({ components, candidates, showPrices, template }: Props) {
  const chosen = components.flatMap((row) => {
    const product = candidates.get(row.child_id);
    return product ? [{ product, quantity: Number.parseInt(row.quantity, 10) || 0 }] : [];
  });
  const complete = chosen.length === components.length && components.length > 0;
  if (!complete) {
    return <p className="text-meta text-t3">Choose every part to see the set&apos;s price and availability.</p>;
  }

  const pricing = setPricing(chosen.map((c) => ({ quantity: c.quantity, price: c.product.price })));
  const availability = setAvailability(
    chosen.map((c) => ({ name: c.product.name, quantity: Math.max(1, c.quantity), stock: c.product.stock, active: c.product.active })),
  );
  const available = setsAvailableText(availability.sets);
  const limit = limitText(availability, chosen.length);

  return (
    <dl className="space-y-1.5 rounded-md border border-ln bg-sf px-3 py-2.5 text-ui" aria-live="polite">
      {showPrices && (
        <div className="flex items-center justify-between gap-2">
          <dt className="text-t2">{template ? "Combined price" : "Parts total"} (before GST)</dt>
          <dd className="font-mono font-semibold tabular-nums text-t1">
            {pricing.total === null ? "A part has no price" : formatINR(pricing.total)}
          </dd>
        </div>
      )}
      {available && (
        <div className="flex items-center justify-between gap-2">
          <dt className="text-t2">{limit ?? "Stock"}</dt>
          <dd className={`font-mono font-semibold tabular-nums ${availability.sets === 0 ? "text-warn" : "text-t1"}`}>{available}</dd>
        </div>
      )}
    </dl>
  );
}
