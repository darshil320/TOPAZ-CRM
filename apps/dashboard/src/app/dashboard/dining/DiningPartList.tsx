"use client";

/**
 * One pane of the dining workspace — every active base (or top) with instant, in-memory
 * search and single selection. The parent owns the selection; this only renders it.
 */
import { useMemo, useState } from "react";
import { ImageOff, Search } from "lucide-react";
import Link from "next/link";
import Pill from "@/components/ui/Pill";
import { formatINR } from "@/lib/format";
import { haystack, matchesQuery } from "@/lib/textFilter";
import { BUNDLE_ROLE_LABEL, type BundleRole } from "@/lib/bundles";
import type { DiningPart } from "@/lib/products/dining";
import { stockLevel } from "@/lib/products/types";

interface Props {
  role: BundleRole;
  parts: DiningPart[];
  selectedId: string | null;
  onSelect: (id: string | null) => void;
  showPrices: boolean;
  /** Where "Add the first one" points; null when the role may not manage products. */
  addHref: string | null;
}

export function StockPill({ quantity }: { quantity: number }) {
  const level = stockLevel(quantity);
  if (level === "out") return <Pill tone="warn" dot={false}>Out of stock</Pill>;
  if (level === "low") return <Pill tone="warn" dot={false}>Low · {quantity}</Pill>;
  return <Pill tone="pos" dot={false}>{quantity} in stock</Pill>;
}

export default function DiningPartList({ role, parts, selectedId, onSelect, showPrices, addHref }: Props) {
  const [query, setQuery] = useState("");
  const label = BUNDLE_ROLE_LABEL[role];
  const visible = useMemo(
    () => parts.filter((p) => matchesQuery(haystack(p.name, p.sku, p.dimensions, p.material, p.finish), query)),
    [parts, query],
  );

  return (
    <section aria-label={`${label}s`} className="flex min-w-0 flex-col rounded-card border border-ln bg-sf shadow-sh">
      <div className="space-y-2 border-b border-ln2 p-3">
        <div className="flex items-baseline justify-between">
          <h2 className="text-section text-t1">{label}s</h2>
          <span className="font-mono text-meta tabular-nums text-t3">{parts.length}</span>
        </div>
        <div className="relative">
          <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-t3" strokeWidth={2} />
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search name, SKU, finish…"
            aria-label={`Search ${label.toLowerCase()}s`}
            className="w-full rounded-md border border-ln bg-sf2 py-1.5 pl-8 pr-3 text-ui text-t1 placeholder-t3 focus:border-acc focus:bg-sf focus:outline-none"
          />
        </div>
      </div>

      {parts.length === 0 ? (
        <Empty>
          <p className="text-body font-semibold text-t1">No {label.toLowerCase()}s yet</p>
          <p className="mt-1 text-caption text-t3">Each {label.toLowerCase()} is stocked and priced on its own.</p>
          {addHref && (
            <Link href={addHref} className="mt-2 inline-block text-caption font-semibold text-acc hover:underline">
              Add the first {label.toLowerCase()} →
            </Link>
          )}
        </Empty>
      ) : visible.length === 0 ? (
        <Empty>
          <p className="text-body font-semibold text-t1">Nothing matches “{query.trim()}”</p>
          <p className="mt-1 text-caption text-t3">Try a SKU, a finish or part of the name.</p>
        </Empty>
      ) : (
        <ul className="max-h-96 divide-y divide-ln2 overflow-y-auto">
          {visible.map((p) => (
            <li key={p.id}>
              <PartRow part={p} selected={p.id === selectedId} showPrices={showPrices} onSelect={onSelect} />
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function Empty({ children }: { children: React.ReactNode }) {
  return <div className="px-4 py-8 text-center">{children}</div>;
}

function PartRow({
  part,
  selected,
  showPrices,
  onSelect,
}: {
  part: DiningPart;
  selected: boolean;
  showPrices: boolean;
  onSelect: (id: string | null) => void;
}) {
  const specs = [part.dimensions, part.finish, part.material].filter(Boolean).join(" · ");
  return (
    <button
      type="button"
      aria-pressed={selected}
      onClick={() => onSelect(selected ? null : part.id)}
      className={`flex w-full items-center gap-3 border-l-2 px-3 py-2.5 text-left transition-colors ${
        selected ? "border-acc bg-sf2" : "border-transparent hover:bg-sf2"
      }`}
    >
      <span className="flex h-12 w-12 shrink-0 items-center justify-center overflow-hidden rounded-md border border-ln bg-sf2">
        {part.thumbUrl ? (
          // eslint-disable-next-line @next/next/no-img-element -- short-lived signed URL
          <img src={part.thumbUrl} alt="" loading="lazy" className="h-full w-full object-cover" />
        ) : (
          <ImageOff className="h-4 w-4 text-t3" strokeWidth={1.7} />
        )}
      </span>
      <span className="min-w-0 flex-1">
        <span className="block truncate text-body font-semibold text-t1">{part.name}</span>
        <span className="block truncate font-mono text-meta tabular-nums text-t2">{part.sku ?? "—"}</span>
        {specs && <span className="block truncate text-meta text-t3">{specs}</span>}
      </span>
      <span className="flex shrink-0 flex-col items-end gap-1">
        {showPrices && (
          <span className="font-mono text-ui font-semibold tabular-nums text-t1">
            {part.price == null ? "—" : formatINR(part.price)}
          </span>
        )}
        <StockPill quantity={part.quantity} />
      </span>
    </button>
  );
}
