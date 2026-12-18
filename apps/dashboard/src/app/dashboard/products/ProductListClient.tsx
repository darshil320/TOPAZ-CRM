"use client";

/**
 * The product list rows + bulk QR printing. Rows are server-computed (price/stock are
 * already null for roles that may not see them); this component only adds selection.
 */
import { useMemo, useState } from "react";
import Link from "next/link";
import { ImageOff, Pencil } from "lucide-react";
import Pill from "@/components/ui/Pill";
import StickerPrintForm from "@/components/products/StickerPrintForm";
import { formatINR } from "@/lib/format";
import { typeLabel } from "@/lib/products/sets";
import {
  STOCK_STATUS_TONE,
  isStockStatus,
  stockStatusLabel,
  totalQuantity,
  type ProductKind,
  type ProductPrice,
  type SetTemplate,
  type StockAt,
} from "@/lib/products/types";

/** What a set's row shows instead of a price and stock — all derived from its parts. */
export interface SetCardInfo {
  partsLine: string;
  /** Σ part price × quantity; null when hidden or any part is unpriced. */
  total: number | null;
  /** Prices are visible to this role but a part has none. */
  priceIncomplete: boolean;
  /** "3 sets available"; null when stock is hidden from this role. */
  available: string | null;
  unavailable: boolean;
  limit: string | null;
  inactivePart: boolean;
}

export interface ProductCard {
  id: string;
  name: string;
  kind: ProductKind;
  set_template: SetTemplate | null;
  sku: string | null;
  category: string | null;
  dimensions: string | null;
  stock_status: string;
  qr_code: string;
  active: boolean;
  thumbUrl: string | null;
  price: ProductPrice | null;
  stock: StockAt[] | null;
  /** Non-null for a set. */
  setInfo: SetCardInfo | null;
}

export default function ProductListClient({
  products,
  canPrint,
  canEdit,
}: {
  products: ProductCard[];
  canPrint: boolean;
  canEdit: boolean;
}) {
  const [selected, setSelected] = useState<ReadonlySet<string>>(new Set());
  const allSelected = products.length > 0 && products.every((p) => selected.has(p.id));
  const selectedIds = useMemo(() => products.filter((p) => selected.has(p.id)).map((p) => p.id), [products, selected]);

  const toggle = (id: string) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const toggleAll = () => setSelected(allSelected ? new Set() : new Set(products.map((p) => p.id)));

  return (
    <>
      {canPrint && (
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-ln bg-sf2 px-4 py-2.5">
          <label className="flex items-center gap-2 text-caption font-semibold text-t2">
            <input type="checkbox" checked={allSelected} onChange={toggleAll} className="h-5 w-5 rounded-kbd border-ln sm:h-4 sm:w-4" />
            {selectedIds.length > 0 ? `${selectedIds.length} selected` : "Select all on this page"}
          </label>
          {selectedIds.length > 0 && <StickerPrintForm productIds={selectedIds} label="Print stickers" />}
        </div>
      )}

      <ul className="divide-y divide-ln2">
        {products.map((p) => (
          <li key={p.id} className="flex items-start gap-3 px-4 py-3 hover:bg-sf2 transition-colors">
            {canPrint && (
              <input
                type="checkbox"
                checked={selected.has(p.id)}
                onChange={() => toggle(p.id)}
                aria-label={`Select ${p.name}`}
                className="mt-1 h-5 w-5 shrink-0 rounded-kbd border-ln sm:h-4 sm:w-4"
              />
            )}
            {/* Phone: the name gets the whole width and the price/stock figures drop onto
                their own row beneath it. From `sm` up the figures sit in a right-hand column,
                as before. The name is never truncated — it wraps. */}
            <Link
              href={`/dashboard/products/${p.id}`}
              className="flex min-w-0 flex-1 flex-col gap-2 sm:flex-row sm:items-center sm:gap-3"
            >
              <span className="flex min-w-0 flex-1 items-start gap-3">
                <span className="flex h-14 w-14 shrink-0 items-center justify-center overflow-hidden rounded-md border border-ln bg-sf2">
                  {p.thumbUrl ? (
                    // eslint-disable-next-line @next/next/no-img-element -- short-lived signed URL
                    <img src={p.thumbUrl} alt="" loading="lazy" decoding="async" className="h-full w-full object-cover" />
                  ) : (
                    <ImageOff className="h-4 w-4 text-t3" strokeWidth={1.7} />
                  )}
                </span>
                <span className="min-w-0 flex-1">
                  <span className={`block break-words text-body font-semibold leading-snug ${p.active ? "text-t1" : "text-t3 line-through"}`}>
                    {p.name}
                  </span>
                  <span className="block break-words text-caption text-t3">
                    {p.setInfo ? p.setInfo.partsLine : [p.category, p.dimensions].filter(Boolean).join(" · ") || "—"}
                  </span>
                  <span className="flex flex-wrap items-center gap-x-2 font-mono text-meta tabular-nums text-t3">
                    {p.sku && <span className="font-semibold text-t2">{p.sku}</span>}
                    <span>#{p.qr_code}</span>
                    {p.kind !== "standard" && (
                      <span className="font-sans text-t2">{typeLabel(p.kind, p.set_template)}</span>
                    )}
                  </span>
                </span>
              </span>
              <span className="flex flex-wrap items-center gap-x-3 gap-y-1 sm:shrink-0 sm:flex-col sm:items-end sm:gap-1">
                {p.setInfo && <SetFigures info={p.setInfo} />}
                {!p.setInfo && isStockStatus(p.stock_status) && (
                  <Pill tone={STOCK_STATUS_TONE[p.stock_status]} dot={false}>
                    {stockStatusLabel(p.stock_status)}
                  </Pill>
                )}
                {!p.setInfo && p.price && (
                  <span className="font-mono text-ui font-semibold tabular-nums text-t1">
                    {p.price.base_price == null ? "On request" : formatINR(p.price.base_price)}
                  </span>
                )}
                {!p.setInfo && p.stock && <StockSummary stock={p.stock} />}
              </span>
            </Link>
            {canEdit && (
              <Link
                href={`/dashboard/products/${p.id}/edit`}
                aria-label={`Edit ${p.name}`}
                title="Edit"
                className="flex h-11 w-11 shrink-0 items-center justify-center self-start rounded-md sm:h-9 sm:w-9 border border-ln bg-sf text-t2 hover:border-acc hover:text-t1 sm:self-center"
              >
                <Pencil className="h-3.5 w-3.5" strokeWidth={2} />
              </Link>
            )}
          </li>
        ))}
      </ul>
    </>
  );
}

/** "3 pcs · Godown 2 · Bhatar 1" — only locations that hold something. */
function StockSummary({ stock }: { stock: StockAt[] }) {
  const held = stock.filter((s) => s.quantity > 0);
  return (
    <span className="break-words font-mono text-meta tabular-nums text-t3 sm:max-w-[14rem] sm:text-right">
      {totalQuantity(stock)} pcs
      {held.length > 0 && ` · ${held.map((s) => `${s.location.name} ${s.quantity}`).join(" · ")}`}
    </span>
  );
}

/** A set's right-hand column: derived total, sets available and what limits them. */
function SetFigures({ info }: { info: SetCardInfo }) {
  return (
    <>
      {info.inactivePart && <Pill tone="warn" dot={false}>Inactive part</Pill>}
      {info.total !== null ? (
        <span className="font-mono text-ui font-semibold tabular-nums text-t1">{formatINR(info.total)}</span>
      ) : (
        info.priceIncomplete && <span className="text-meta text-warn">A part has no price</span>
      )}
      {info.available && (
        <span className={`font-mono text-meta tabular-nums ${info.unavailable ? "text-warn" : "text-t2"}`}>{info.available}</span>
      )}
      {info.limit && <span className="break-words text-meta text-t3 sm:max-w-[14rem] sm:text-right">{info.limit}</span>}
    </>
  );
}
