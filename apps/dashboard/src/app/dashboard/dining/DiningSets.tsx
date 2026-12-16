/**
 * Saved dining sets: each is a named top + base pair kept as a product (with its own QR).
 * Price and availability are derived from the two parts on every read, so this list can
 * never drift from the parts' own prices and stock.
 */
import Link from "next/link";
import { Card } from "@/components/ui/Card";
import SectionHeader from "@/components/ui/SectionHeader";
import Pill from "@/components/ui/Pill";
import { formatINR } from "@/lib/format";
import type { DiningSet } from "@/lib/products/dining";

export default function DiningSets({ sets }: { sets: DiningSet[] }) {
  return (
    <Card className="space-y-2">
      <SectionHeader label="Existing dining sets" total={sets.length} />
      {sets.length === 0 ? (
        <p className="text-caption text-t3">
          No saved sets yet. Choose a base and a top above, then &ldquo;Save as set&rdquo; to give the pair a name, a QR code and a place in the catalog.
        </p>
      ) : (
        <ul className="divide-y divide-ln2">
          {sets.map((s) => (
            <li key={s.id}>
              <Link href={`/dashboard/products/${s.id}`} className="flex items-center justify-between gap-3 py-2.5 hover:bg-sf2">
                <span className="min-w-0">
                  <span className="block truncate text-body font-semibold text-t1">{s.name}</span>
                  <span className="block truncate text-caption text-t3">
                    {s.topName ?? "—"} + {s.baseName ?? "—"}
                  </span>
                </span>
                <span className="flex shrink-0 flex-col items-end gap-0.5">
                  {s.inactivePart && <Pill tone="warn" dot={false}>Inactive part</Pill>}
                  {s.price !== null && <span className="font-mono text-ui font-semibold tabular-nums text-t1">{formatINR(s.price)}</span>}
                  {s.available && (
                    <span className={`font-mono text-meta tabular-nums ${s.unavailable ? "text-warn" : "text-t2"}`}>{s.available}</span>
                  )}
                  {s.limit && <span className="text-meta text-t3">{s.limit}</span>}
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
