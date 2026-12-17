/** "Used in sets" — the sets a plain product is a part of, each a link. Renders nothing when none. */
import Link from "next/link";
import Pill from "@/components/ui/Pill";
import { partLabel } from "@/lib/products/sets";
import type { UsedInSet } from "@/lib/products/setReads";

export default function UsedInSets({ sets }: { sets: UsedInSet[] }) {
  if (sets.length === 0) return null;
  return (
    <section className="space-y-2 rounded-card border border-ln bg-sf p-3" aria-label="Used in sets">
      <p className="text-label uppercase text-t3">Used in sets</p>
      <ul className="divide-y divide-ln2">
        {sets.map((s) => (
          <li key={`${s.id}-${s.role}`} className="flex items-start justify-between gap-2 py-1.5">
            <Link href={`/dashboard/products/${s.id}`} className="min-w-0 break-words text-ui font-semibold text-t1 hover:underline">
              {s.name}
            </Link>
            <span className="flex shrink-0 items-center gap-2 text-meta text-t3">
              {partLabel(s.setTemplate, s.role)}
              {s.quantity > 1 && <span className="font-mono tabular-nums">× {s.quantity}</span>}
              {!s.active && <Pill tone="warn" dot={false}>Inactive</Pill>}
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}
