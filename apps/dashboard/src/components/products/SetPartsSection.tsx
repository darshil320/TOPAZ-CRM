/**
 * The "Parts" half of a set's staff page: the derived total and availability, then each
 * part with the details a salesperson needs to talk about it. Server component — it only
 * renders what the reads gave it (a price or stock figure is null when the caller's role
 * may not see it, so there is nothing here to leak).
 */
import Link from "next/link";
import { ImageOff } from "lucide-react";
import Pill from "@/components/ui/Pill";
import { formatINR } from "@/lib/format";
import { limitText, partLabel, setsAvailableText, summarizeSet, type SetPart } from "@/lib/products/sets";
import { PRODUCT_KIND_LABEL, type SetTemplate } from "@/lib/products/types";
import ProductSpecs from "./ProductSpecs";

interface Props {
  template: SetTemplate | null;
  parts: SetPart[];
  thumbs: Record<string, string>;
  /** A read failed — figures below may be incomplete. */
  incomplete?: boolean;
}

export default function SetPartsSection({ template, parts, thumbs, incomplete = false }: Props) {
  const { pricing, availability } = summarizeSet(parts);
  const sets = setsAvailableText(availability.sets);
  const limit = limitText(availability, parts.length);
  const inactive = parts.filter((p) => !p.active);

  return (
    <section className="space-y-3" aria-label="Parts of this set">
      <h2 className="text-section text-t1">Parts</h2>
      {incomplete && (
        <p className="rounded-md border border-warn/20 bg-warnS px-3 py-2 text-caption font-semibold text-warn">
          Some part details did not load — refresh to retry.
        </p>
      )}
      {inactive.length > 0 && (
        <p className="rounded-md border border-warn/20 bg-warnS px-3 py-2 text-caption font-semibold text-warn">
          Inactive part{inactive.length === 1 ? "" : "s"}: {inactive.map((p) => p.name).join(", ")}. This set cannot be quoted until
          {inactive.length === 1 ? " it is" : " they are"} active again.
        </p>
      )}
      {parts.length === 0 ? (
        <p className="rounded-card border border-ln bg-sf p-4 text-caption text-t3">This set has no parts yet — edit it to add them.</p>
      ) : (
        <>
          {(pricing.total !== null || sets) && (
            <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-card border border-ln bg-ln">
              {pricing.total !== null && <Metric label="Set total (before GST)" value={formatINR(pricing.total)} />}
              {sets && <Metric label="Availability" value={sets} sub={limit} warn={availability.sets === 0} />}
            </dl>
          )}
          <ul className="space-y-3">
            {parts.map((part, i) => (
              <PartCard key={`${part.childId}-${part.role}`} template={template} part={part} lineTotal={pricing.lineTotals[i]} thumb={part.primaryMediaId ? thumbs[part.primaryMediaId] : undefined} />
            ))}
          </ul>
        </>
      )}
    </section>
  );
}

function PartCard({ template, part, lineTotal, thumb }: { template: SetTemplate | null; part: SetPart; lineTotal: number | null; thumb?: string }) {
  return (
    <li className="space-y-3 rounded-card border border-ln bg-sf p-3 shadow-sh">
      <div className="flex items-start gap-3">
        <span className="flex h-16 w-16 shrink-0 items-center justify-center overflow-hidden rounded-md border border-ln bg-sf2">
          {thumb ? (
            // eslint-disable-next-line @next/next/no-img-element -- short-lived signed URL
            <img src={thumb} alt="" loading="lazy" className="h-full w-full object-cover" />
          ) : (
            <ImageOff className="h-4 w-4 text-t3" strokeWidth={1.7} />
          )}
        </span>
        <div className="min-w-0 flex-1 space-y-1">
          <p className="text-label-sm uppercase text-t3">
            {partLabel(template, part.role)}
            {part.quantity > 1 && <span className="font-mono tabular-nums"> × {part.quantity}</span>}
          </p>
          <Link href={`/dashboard/products/${part.childId}`} className="block break-words text-body font-semibold leading-snug text-t1 hover:underline">
            {part.name}
          </Link>
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <Pill tone="neutral" dot={false}>{PRODUCT_KIND_LABEL[part.kind]}</Pill>
            {part.sku && <span className="font-mono text-caption font-semibold tabular-nums text-t2">{part.sku}</span>}
            {!part.active && <Pill tone="warn" dot={false}>Inactive</Pill>}
          </div>
        </div>
        <div className="shrink-0 text-right font-mono tabular-nums">
          {part.price !== null && (
            <p className="text-ui font-semibold text-t1">
              {formatINR(part.price)}
              {part.quantity > 1 && lineTotal !== null && <span className="block text-meta font-normal text-t3">{formatINR(lineTotal)} total</span>}
            </p>
          )}
          {part.stock !== null && <p className="text-meta text-t3">{part.stock} in stock</p>}
        </div>
      </div>
      <ProductSpecs product={part} />
    </li>
  );
}

function Metric({ label, value, sub, warn = false }: { label: string; value: string; sub?: string | null; warn?: boolean }) {
  return (
    <div className="bg-sf px-3 py-2.5">
      <dt className="text-label-sm uppercase text-t3">{label}</dt>
      <dd className={`mt-0.5 font-mono text-section tabular-nums ${warn ? "text-warn" : "text-t1"}`}>{value}</dd>
      {sub && <p className="text-meta text-t3">{sub}</p>}
    </div>
  );
}
