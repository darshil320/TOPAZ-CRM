/**
 * The customer side of a QR sticker: details, price incl. GST and "View offer". No photos,
 * stock, location, HSN or SKU — the props are the public API's allowlist (publicRead.ts),
 * so none of those can reach this component. Server component; only OfferSheet hydrates.
 */
import { formatRupees } from "@/lib/format";
import { customerPricing, type CustomerPricing } from "@/lib/products/customerPrice";
import type { PublicProduct } from "@/lib/products/publicRead";
import OfferSheet from "./OfferSheet";
import ProductSpecs from "./ProductSpecs";
import PublicParts from "./PublicParts";

export default function CustomerProductView({ product }: { product: PublicProduct }) {
  const pricing = customerPricing(product);
  const isSet = product.parts.length > 0;
  return (
    <>
      <article className="space-y-4 rounded-card border border-ln bg-sf p-4 shadow-sh motion-safe:animate-popIn">
        <div className="space-y-1">
          {(product.category || isSet) && (
            <p className="text-label-sm uppercase text-t3">{product.category ?? "Set"}</p>
          )}
          <h1 className="text-title text-t1">{product.name}</h1>
        </div>
        <PriceBlock pricing={pricing} isSet={isSet} />
        <OfferSheet productName={product.name} offer={pricing.offer} regular={pricing.regular} saving={pricing.saving} />
      </article>

      {(product.description || hasSpecs(product)) && (
        <section className="space-y-2" aria-label="Details">
          <h2 className="text-label uppercase text-t3">Details</h2>
          <ProductSpecs product={product} />
        </section>
      )}

      <PublicParts parts={product.parts} prices={pricing.parts} total={pricing.regular} />

      <footer className="space-y-1 pb-6 pt-2 text-center">
        <p className="text-caption text-t3">Prices include GST. For more details, contact the nearest salesperson.</p>
        <p className="font-mono text-meta tabular-nums text-t3">#{product.code}</p>
      </footer>
    </>
  );
}

function PriceBlock({ pricing, isSet }: { pricing: CustomerPricing; isSet: boolean }) {
  if (pricing.regular == null) {
    return (
      <div className="rounded-card bg-sf2 px-3 py-3">
        <p className="text-section text-t1">Price on request</p>
        <p className="text-meta text-t3">Ask the nearest salesperson for the price.</p>
      </div>
    );
  }
  const breakdown =
    pricing.base == null
      ? null
      : `${formatRupees(pricing.base)} + ${pricing.gstRate == null ? "GST" : `${pricing.gstRate}% GST`}`;
  return (
    <div className="rounded-card bg-sf2 px-3 py-3">
      <p className="text-label-sm uppercase text-t3">{isSet ? "Set price" : "Price"}</p>
      <p className="mt-0.5">
        <span className="font-mono text-title tabular-nums text-t1">{formatRupees(pricing.regular)}</span>
        <span className="ml-1.5 text-meta text-t3">incl. GST</span>
      </p>
      {breakdown && <p className="font-mono text-meta tabular-nums text-t3">{breakdown}</p>}
    </div>
  );
}

function hasSpecs(p: PublicProduct): boolean {
  return Boolean(p.sizes || p.dimensions || p.material || p.finish);
}
