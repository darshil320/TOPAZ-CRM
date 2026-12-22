/**
 * The staff-only half of a product: status, price + GST, stock by location.
 *
 * Renders only what the caller's role was GIVEN — `price`/`stock` are null when the
 * reads in lib/products/reads.ts were skipped or the database refused them. Hiding
 * here is presentation; the product_prices gate and product_stock RLS are the rule.
 */
import Pill from "@/components/ui/Pill";
import { formatINR } from "@/lib/format";
import { round2 } from "@/lib/gst";
import { isSet, typeLabel } from "@/lib/products/sets";
import {
  PRODUCT_KIND_LABEL,
  STOCK_STATUS_TONE,
  isDiningComponent,
  isStockStatus,
  stockStatusLabel,
  totalQuantity,
  type StaffProduct,
} from "@/lib/products/types";

export default function StaffProductPanel({ product }: { product: StaffProduct }) {
  // A set has no price or stock of its own: both are derived from its parts and shown by
  // SetPartsSection, so its own (empty) price/stock rows and status are not rendered.
  const set = isSet(product.kind);
  const status = !set && isStockStatus(product.stock_status) ? product.stock_status : null;
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        {status && <Pill tone={STOCK_STATUS_TONE[status]}>{stockStatusLabel(status)}</Pill>}
        {!product.active && <Pill tone="warn">Inactive</Pill>}
        {isDiningComponent(product.kind) && <Pill tone="neutral" dot={false}>{PRODUCT_KIND_LABEL[product.kind]}</Pill>}
        {set && <Pill tone="neutral" dot={false}>{typeLabel(product.kind, product.set_template)}</Pill>}
        {product.sku && <span className="font-mono text-caption font-semibold tabular-nums text-t2">{product.sku}</span>}
        <span className="font-mono text-caption tabular-nums text-t3">#{product.code}</span>
      </div>

      {!set && product.price && <PriceBlock price={product.price} unit={product.unit} />}
      {product.price?.offer_price != null && <OfferLine offer={product.price.offer_price} />}
      {!set && product.stock && <StockBlock product={product} />}
    </div>
  );
}

function PriceBlock({ price, unit }: { price: NonNullable<StaffProduct["price"]>; unit: string | null }) {
  const base = price.base_price;
  const withGst = base == null ? null : round2(base * (1 + price.gst_rate / 100));
  return (
    <div className="grid grid-cols-3 gap-px overflow-hidden rounded-card border border-ln bg-ln">
      <Metric label={`Price${unit ? ` / ${unit}` : ""}`} value={base == null ? "On request" : formatINR(base)} />
      <Metric label="GST" value={`${price.gst_rate}%`} sub={`HSN ${price.hsn}`} />
      <Metric label="Incl. GST" value={withGst == null ? "—" : formatINR(withGst)} />
    </div>
  );
}

/** The GST-inclusive offer customers see behind "View offer" on the QR page (0058). */
function OfferLine({ offer }: { offer: number }) {
  return (
    <div className="flex items-center justify-between rounded-card border border-ln bg-sf px-3 py-2.5">
      <span className="text-label-sm uppercase text-t3">Customer offer · incl. GST</span>
      <span className="font-mono text-section font-semibold tabular-nums text-pos">{formatINR(offer)}</span>
    </div>
  );
}

function Metric({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="bg-sf px-3 py-2.5">
      <p className="text-label-sm uppercase text-t3">{label}</p>
      <p className="mt-0.5 font-mono text-section tabular-nums text-t1">{value}</p>
      {sub && <p className="font-mono text-meta tabular-nums text-t3">{sub}</p>}
    </div>
  );
}

function StockBlock({ product }: { product: StaffProduct }) {
  const stock = product.stock ?? [];
  return (
    <div className="rounded-card border border-ln bg-sf">
      <div className="flex items-center justify-between border-b border-ln2 px-3 py-2">
        <span className="text-label uppercase text-t3">Stock by location</span>
        <span className="font-mono text-ui font-semibold tabular-nums text-t1">
          {totalQuantity(stock)} total
        </span>
      </div>
      <ul className="grid grid-cols-2 gap-px bg-ln2">
        {stock.map(({ location, quantity }) => (
          <li key={location.id} className="flex items-center justify-between bg-sf px-3 py-2">
            <span className="text-caption text-t2">{location.name}</span>
            <span
              className={`font-mono text-ui font-semibold tabular-nums ${quantity > 0 ? "text-t1" : "text-t3"}`}
            >
              {quantity}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}
