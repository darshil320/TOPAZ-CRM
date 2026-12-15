/**
 * Stock history for one product (0056): every quantity change with who, when and why,
 * newest first. A server component — it fetches its own rows so the product page can
 * stream it in behind a Suspense boundary instead of blocking the photos and price.
 */
import { createServerSupabaseClient } from "@/lib/supabase/server";
import { formatDateTime } from "@/lib/format";
import { HISTORY_LIMIT, MOVEMENT_REASON_LABEL, listStockMovements } from "@/lib/products/history";

export default async function StockHistory({ productId }: { productId: string }) {
  const supabase = await createServerSupabaseClient();
  const { rows, error } = await listStockMovements(supabase, productId);

  return (
    <section className="rounded-card border border-ln bg-sf shadow-sh">
      <div className="flex items-center justify-between border-b border-ln2 px-4 py-2.5">
        <h2 className="text-section text-t1">Stock history</h2>
        {rows.length >= HISTORY_LIMIT && <span className="text-meta text-t3">Latest {HISTORY_LIMIT} changes</span>}
      </div>
      {error ? (
        <p className="px-4 py-6 text-caption font-semibold text-warn">Could not load the stock history — refresh to retry.</p>
      ) : rows.length === 0 ? (
        <p className="px-4 py-6 text-caption text-t3">No stock changes recorded yet. Every count you save appears here.</p>
      ) : (
        <ul className="divide-y divide-ln2">
          {rows.map((m) => (
            <li key={m.id} className="flex items-start justify-between gap-3 px-4 py-2.5">
              <div className="min-w-0">
                <p className="truncate text-ui font-semibold text-t1">
                  {m.locationName} <span className="font-normal text-t3">· {MOVEMENT_REASON_LABEL[m.reason] ?? m.reason}</span>
                </p>
                <p className="truncate text-meta text-t3">
                  {[m.actorName, formatDateTime(m.createdAt)].filter(Boolean).join(" · ")}
                </p>
                {m.note && <p className="mt-0.5 text-caption text-t2">{m.note}</p>}
              </div>
              <div className="shrink-0 text-right font-mono tabular-nums">
                <p className={`text-ui font-semibold ${m.delta > 0 ? "text-pos" : "text-warn"}`}>
                  {m.delta > 0 ? `+${m.delta}` : m.delta}
                </p>
                <p className="text-meta text-t3">now {m.quantityAfter}</p>
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
