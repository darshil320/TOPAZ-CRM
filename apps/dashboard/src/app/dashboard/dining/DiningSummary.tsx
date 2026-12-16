"use client";

/**
 * The combination card: the chosen base + top, the price breakup, and how many complete
 * tables the stock allows. All figures come from lib/bundles.ts (whole-paise sums), so
 * Base + Top always equals the Combined price shown.
 */
import Link from "next/link";
import { Card } from "@/components/ui/Card";
import SectionHeader from "@/components/ui/SectionHeader";
import Button, { buttonVariants } from "@/components/ui/Button";
import { formatINR } from "@/lib/format";
import {
  BUNDLE_ROLE_LABEL,
  BUNDLE_TITLE,
  availableSets,
  bundleTotals,
  limitingPart,
  type BundleRole,
} from "@/lib/bundles";
import type { DiningPart } from "@/lib/products/dining";

interface Props {
  base: DiningPart | null;
  top: DiningPart | null;
  showPrices: boolean;
  canQuote: boolean;
  /** May save the pair as a set product (owner / admin / front desk). */
  canSaveSet: boolean;
  onClear: () => void;
}

export default function DiningSummary({ base, top, showPrices, canQuote, canSaveSet, onClear }: Props) {
  const both = base !== null && top !== null;
  const priced = both && base.price !== null && top.price !== null;
  const combined = priced ? bundleTotals({ qty: 1, unitPrice: base.price ?? 0 }, { qty: 1, unitPrice: top.price ?? 0 }).perSet : null;
  const quoteHref = both ? `/dashboard/quotes/new?dbase=${base.id}&dtop=${top.id}` : null;
  // The form validates both ids against the catalog, so a stale link only opens it half-filled.
  const saveSetHref = both ? `/dashboard/products/new?kind=set&template=dining&top=${top.id}&base=${base.id}` : null;

  return (
    <Card className="space-y-3 lg:sticky lg:top-4">
      <SectionHeader label={BUNDLE_TITLE} />
      <PartLine role="dining_base" part={base} />
      <PartLine role="dining_top" part={top} />

      {showPrices && (
        <dl className="space-y-1.5 border-t border-ln pt-3 text-ui">
          <Money label={`${BUNDLE_ROLE_LABEL.dining_base} price`} value={base?.price ?? null} muted={!base} />
          <Money label={`${BUNDLE_ROLE_LABEL.dining_top} price`} value={top?.price ?? null} muted={!top} />
          <div className="flex items-center justify-between border-t border-ln pt-2">
            <dt className="font-semibold text-t1">Combined price</dt>
            <dd className="font-mono text-metric tabular-nums text-t1">{combined === null ? "—" : formatINR(combined)}</dd>
          </div>
          <p className="text-meta text-t3">
            {both && !priced ? "A part has no price yet — set it on the product to quote this table. " : ""}
            Before GST, at one table.
          </p>
        </dl>
      )}

      {both && <Availability base={base} top={top} />}

      <div className="flex flex-wrap gap-2 border-t border-ln pt-3">
        {canQuote &&
          (quoteHref ? (
            <Link href={quoteHref} className={buttonVariants({ variant: "primary" })}>
              Create quotation
            </Link>
          ) : (
            <Button type="button" disabled>
              Create quotation
            </Button>
          ))}
        {canSaveSet && saveSetHref && (
          <Link href={saveSetHref} className={buttonVariants({ variant: "secondary" })}>
            Save as set
          </Link>
        )}
        {(base || top) && (
          <Button type="button" variant="secondary" onClick={onClear}>
            Clear
          </Button>
        )}
      </div>
      {!both && <p className="text-meta text-t3">Choose one base and one top to see the table.</p>}
    </Card>
  );
}

function PartLine({ role, part }: { role: BundleRole; part: DiningPart | null }) {
  return (
    <div className="rounded-md border border-ln bg-sf2 px-3 py-2">
      <p className="text-label-sm uppercase text-t3">{BUNDLE_ROLE_LABEL[role]}</p>
      {part ? (
        <>
          <Link href={`/dashboard/products/${part.id}`} className="block truncate text-body font-semibold text-t1 hover:underline">
            {part.name}
          </Link>
          <p className="font-mono text-meta tabular-nums text-t3">
            {[part.sku, `${part.quantity} pcs`].filter(Boolean).join(" · ")}
            {part.stock.length > 0 && ` · ${part.stock.map((s) => `${s.locationName} ${s.quantity}`).join(" · ")}`}
          </p>
        </>
      ) : (
        <p className="text-caption text-t3">Not chosen yet</p>
      )}
    </div>
  );
}

function Money({ label, value, muted }: { label: string; value: number | null; muted: boolean }) {
  return (
    <div className="flex items-center justify-between">
      <dt className={muted ? "text-t3" : "text-t2"}>{label}</dt>
      <dd className={`font-mono tabular-nums ${muted ? "text-t3" : "font-semibold text-t1"}`}>
        {value === null ? "—" : formatINR(value)}
      </dd>
    </div>
  );
}

function Availability({ base, top }: { base: DiningPart; top: DiningPart }) {
  const sets = availableSets(base.quantity, top.quantity);
  const limit = limitingPart(base.quantity, top.quantity);
  const reason =
    sets === 0
      ? limit === "both"
        ? "Both parts are out of stock."
        : `${BUNDLE_ROLE_LABEL[limit]} is out of stock.`
      : limit === "both"
        ? "Base and top stock are level."
        : `Limited by the ${BUNDLE_ROLE_LABEL[limit].toLowerCase()} (${limit === "dining_base" ? base.quantity : top.quantity} in stock).`;
  return (
    <div className="flex items-center justify-between gap-3 border-t border-ln pt-3">
      <div className="min-w-0">
        <p className="text-label-sm uppercase text-t3">Tables available</p>
        <p className="text-caption text-t2">{reason}</p>
      </div>
      <p className={`font-mono text-metric tabular-nums ${sets === 0 ? "text-warn" : "text-t1"}`}>{sets}</p>
    </div>
  );
}
