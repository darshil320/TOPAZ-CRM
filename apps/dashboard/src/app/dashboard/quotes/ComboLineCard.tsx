"use client";

/**
 * One dining table on a quotation: a Dining Base + a Dining Top, edited as a single card.
 * Underneath it is still two ordinary lines (same `bundle_id`), so the tax, discount and
 * totals preview — and everything the server does with a line — is untouched. This card
 * only presents the pair: shared quantity, one picker per part, each part's own price,
 * and a live breakup that always adds up (lib/bundles.ts works in whole paise).
 */
import { useMemo } from "react";
import SearchableSelect, { type SelectOption } from "@/components/ui/SearchableSelect";
import { formatINR } from "@/lib/format";
import { BUNDLE_ROLE_LABEL, BUNDLE_TITLE, bundleTotals, type BundleRole } from "@/lib/bundles";
import { PRODUCT_KIND_LABEL } from "@/lib/products/types";
import { FIELD, LABEL } from "./fieldStyles";
import type { LineDraft, ProductOption } from "./types";

interface Props {
  index: number;
  base: LineDraft;
  top: LineDraft;
  bases: ProductOption[];
  tops: ProductOption[];
  /** The whole catalog: a part picked by a dining SET may not be a dining base/top by kind. */
  catalog: ProductOption[];
  onSetProduct: (key: string, role: BundleRole, product: ProductOption | null) => void;
  onUpdate: (key: string, patch: Partial<LineDraft>) => void;
  onSetQty: (bundleId: string, qty: string) => void;
  onRemove: (bundleId: string) => void;
}

/**
 * The choices for one slot: every product of the slot's kind, plus the product currently
 * chosen even when its kind differs (a dining set may be made of ordinary products). It is
 * looked up in the whole catalog, so it stays selectable instead of silently disappearing.
 */
function withCurrent(products: ProductOption[], currentId: string | null, catalog: ProductOption[]): ProductOption[] {
  if (!currentId || products.some((p) => p.id === currentId)) return products;
  const current = catalog.find((p) => p.id === currentId);
  return current ? [current, ...products] : products;
}

/** Picker rows for one kind; a saved part that is no longer active stays selectable as itself. */
function pickerOptions(
  products: ProductOption[],
  role: BundleRole,
  currentId: string | null,
  currentLabel: string,
): SelectOption[] {
  const rows: SelectOption[] = products.map((p) => ({
    id: p.id,
    label: p.name,
    sublabel: [
      p.kind === role ? null : PRODUCT_KIND_LABEL[p.kind],
      p.sku,
      p.dimensions,
      p.finish,
      p.base_price == null ? null : formatINR(p.base_price),
    ]
      .filter(Boolean)
      .join(" · "),
    keywords: [p.sku, p.material, p.finish, p.dimensions].filter(Boolean).join(" "),
  }));
  if (currentId && !products.some((p) => p.id === currentId)) {
    rows.unshift({ id: currentId, label: currentLabel, sublabel: "no longer in the catalog" });
  }
  return rows;
}

export default function ComboLineCard({ index, base, top, bases, tops, catalog, onSetProduct, onUpdate, onSetQty, onRemove }: Props) {
  const bundleId = base.bundle_id ?? "";
  // Keyed on the chosen product, not the line: typing a price must not rebuild a catalog-sized list.
  const baseChoices = useMemo(() => withCurrent(bases, base.product_id, catalog), [bases, base.product_id, catalog]);
  const topChoices = useMemo(() => withCurrent(tops, top.product_id, catalog), [tops, top.product_id, catalog]);
  const baseOptions = useMemo(
    () => pickerOptions(baseChoices, "dining_base", base.product_id, base.description),
    [baseChoices, base.product_id, base.description],
  );
  const topOptions = useMemo(
    () => pickerOptions(topChoices, "dining_top", top.product_id, top.description),
    [topChoices, top.product_id, top.description],
  );
  const qty = Number(base.qty) || 0;
  const totals = bundleTotals(
    { qty, unitPrice: Number(base.unit_price) || 0 },
    { qty, unitPrice: Number(top.unit_price) || 0 },
  );

  return (
    <div className="rounded-card border border-ln border-l-2 border-l-acc bg-sf2 p-3.5 space-y-3">
      <div className="flex items-center justify-between">
        <span className="text-caption font-semibold text-t1">
          Item {index} · {BUNDLE_TITLE}
        </span>
        <button
          type="button"
          onClick={() => onRemove(bundleId)}
          className="text-caption font-semibold text-warn hover:opacity-80 transition-opacity"
        >
          Remove table
        </button>
      </div>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <Part
          role="dining_base"
          line={base}
          options={baseOptions}
          products={baseChoices}
          emptyLabel="No dining bases in the catalog yet"
          onSetProduct={onSetProduct}
          onUpdate={onUpdate}
        />
        <Part
          role="dining_top"
          line={top}
          options={topOptions}
          products={topChoices}
          emptyLabel="No dining tops in the catalog yet"
          onSetProduct={onSetProduct}
          onUpdate={onUpdate}
        />
      </div>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-[8rem_minmax(0,1fr)] sm:items-end">
        <div>
          <label className={LABEL} htmlFor={`combo-qty-${bundleId}`}>
            Tables (qty)
          </label>
          <input
            id={`combo-qty-${bundleId}`}
            type="number"
            inputMode="decimal"
            min="0"
            step="any"
            value={base.qty}
            onChange={(e) => onSetQty(bundleId, e.target.value)}
            className={`${FIELD} font-mono tabular-nums`}
          />
        </div>
        <dl className="space-y-1 rounded-md border border-ln bg-sf px-3 py-2 text-ui">
          <Row label={`${BUNDLE_ROLE_LABEL.dining_base} — individual price`} value={formatINR(Number(base.unit_price) || 0)} />
          <Row label={`${BUNDLE_ROLE_LABEL.dining_top} — individual price`} value={formatINR(Number(top.unit_price) || 0)} />
          <div className="flex items-center justify-between border-t border-ln pt-1.5">
            <dt className="font-semibold text-t1">
              Combined total
              {qty > 1 && (
                <span className="ml-1 font-normal text-t3">
                  ({formatINR(totals.perSet)} × {qty})
                </span>
              )}
            </dt>
            <dd className="font-mono text-body font-bold tabular-nums text-t1">{formatINR(totals.combinedTotal)}</dd>
          </div>
        </dl>
      </div>
    </div>
  );
}

interface PartProps {
  role: BundleRole;
  line: LineDraft;
  options: SelectOption[];
  products: ProductOption[];
  emptyLabel: string;
  onSetProduct: Props["onSetProduct"];
  onUpdate: Props["onUpdate"];
}

function Part({ role, line, options, products, emptyLabel, onSetProduct, onUpdate }: PartProps) {
  const specs = [line.dimensions, line.material, line.polish].filter(Boolean).join(" · ");
  return (
    <div className="space-y-2 rounded-md border border-ln bg-sf p-3">
      <span className={LABEL}>{BUNDLE_ROLE_LABEL[role]}</span>
      <SearchableSelect
        options={options}
        value={line.product_id ?? ""}
        placeholder={`Choose a ${BUNDLE_ROLE_LABEL[role].toLowerCase()}…`}
        searchPlaceholder="Search name, SKU, material…"
        emptyLabel={emptyLabel}
        onChange={(id) => onSetProduct(line.key, role, products.find((p) => p.id === id) ?? null)}
      />
      {line.product_id && (
        <>
          {specs && <p className="text-meta text-t3">{specs}</p>}
          <div className="grid grid-cols-[minmax(0,1fr)_auto] items-end gap-2">
            <div>
              <label className={LABEL} htmlFor={`price-${line.key}`}>
                Unit price ₹
              </label>
              <input
                id={`price-${line.key}`}
                type="number"
                inputMode="decimal"
                min="0"
                step="any"
                value={line.unit_price}
                onChange={(e) => onUpdate(line.key, { unit_price: e.target.value })}
                className={`${FIELD} font-mono tabular-nums`}
              />
            </div>
            <p className="pb-2 font-mono text-meta tabular-nums text-t3">
              HSN {line.hsn} · GST {line.gst_rate}%
            </p>
          </div>
        </>
      )}
    </div>
  );
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-center justify-between gap-2">
      <dt className="text-t2">{label}</dt>
      <dd className="font-mono tabular-nums font-semibold text-t1">{value}</dd>
    </div>
  );
}
