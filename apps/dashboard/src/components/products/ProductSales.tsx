/**
 * Sales of one product (0056): the order lines it appears on, cancelled orders left out.
 * For a dining base or top this is that part's own sales record — each part is its own
 * line on an order, whichever table it was sold in. Offered only to roles that read
 * every order (canViewProductSales); a server component that streams in behind Suspense.
 */
import Link from "next/link";
import { createServerSupabaseClient } from "@/lib/supabase/server";
import { formatDate, formatINR } from "@/lib/format";
import { HISTORY_LIMIT, listProductSales, unitsSold } from "@/lib/products/history";

export default async function ProductSales({ productId }: { productId: string }) {
  const supabase = await createServerSupabaseClient();
  const { rows, error } = await listProductSales(supabase, productId);
  const capped = rows.length >= HISTORY_LIMIT;

  return (
    <section className="rounded-card border border-ln bg-sf shadow-sh">
      <div className="flex items-center justify-between border-b border-ln2 px-4 py-2.5">
        <h2 className="text-section text-t1">Sales</h2>
        {rows.length > 0 && (
          <span className="font-mono text-caption font-semibold tabular-nums text-t2">
            {unitsSold(rows)} sold{capped ? ` · latest ${HISTORY_LIMIT} orders` : ""}
          </span>
        )}
      </div>
      {error ? (
        <p className="px-4 py-6 text-caption font-semibold text-warn">Could not load the sales — refresh to retry.</p>
      ) : rows.length === 0 ? (
        <p className="px-4 py-6 text-caption text-t3">Not sold yet. Orders that include this product appear here.</p>
      ) : (
        <ul className="divide-y divide-ln2">
          {rows.map((r) => (
            <li key={r.lineId} className="flex items-start justify-between gap-3 px-4 py-2.5">
              <div className="min-w-0">
                <Link href={`/dashboard/orders/${r.orderId}`} className="font-mono text-ui font-semibold tabular-nums text-acc hover:underline">
                  {r.orderNo}
                </Link>
                <p className="truncate text-meta text-t3">
                  {[r.customerName, formatDate(r.createdAt)].filter(Boolean).join(" · ")}
                </p>
              </div>
              <div className="shrink-0 text-right font-mono tabular-nums">
                <p className="text-ui font-semibold text-t1">{formatINR(r.lineTotal)}</p>
                <p className="text-meta text-t3">
                  {r.qty} × {formatINR(r.unitPrice)}
                </p>
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
