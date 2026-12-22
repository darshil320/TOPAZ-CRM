"use client";

/** The price, offer and stock sections of the product form. */
import { formatINR } from "@/lib/format";
import { inclGst } from "@/lib/products/customerPrice";
import { STOCK_STATUSES, STOCK_STATUS_LABEL, type ProductInput, type StockLocation, type StockStatus } from "@/lib/products/types";
import { Field, INPUT, Section } from "./formParts";
import StockInputs from "./StockInputs";

const GST_SUGGESTIONS = ["0", "5", "12", "18", "28", "40"];

type Setter = <K extends keyof ProductInput>(key: K, value: ProductInput[K]) => void;

export function PriceSection({ form, set }: { form: ProductInput; set: Setter }) {
  return (
    <Section title="Price & GST" note="Customers see the price incl. GST when they scan the QR — HSN stays staff-only">
      <div className="grid grid-cols-2 gap-3">
        <Field label="Price (₹, excl. GST)">
          <input className={`${INPUT} font-mono tabular-nums`} value={form.base_price} onChange={(e) => set("base_price", e.target.value)} inputMode="decimal" placeholder="42000" />
        </Field>
        <Field label="GST %">
          <input className={`${INPUT} font-mono tabular-nums`} value={form.gst_rate} onChange={(e) => set("gst_rate", e.target.value)} inputMode="decimal" list="gst-rates" />
          <datalist id="gst-rates">
            {GST_SUGGESTIONS.map((r) => (
              <option key={r} value={r} />
            ))}
          </datalist>
        </Field>
        <Field label="HSN">
          <input className={`${INPUT} font-mono tabular-nums`} value={form.hsn} onChange={(e) => set("hsn", e.target.value)} inputMode="numeric" maxLength={8} />
        </Field>
        <Field label="Unit">
          <input className={INPUT} value={form.unit} onChange={(e) => set("unit", e.target.value)} maxLength={20} />
        </Field>
      </div>
    </Section>
  );
}

/**
 * The GST-inclusive offer customers see behind "View offer" on the QR page (0058). Every
 * type has one — a set too, offered as a whole. Empty = the pop-up asks the customer to
 * see a salesperson for today's offer.
 */
export function OfferSection({ form, set, isSet }: { form: ProductInput; set: Setter; isSet: boolean }) {
  return (
    <Section title="Customer offer" note="Shown when a customer taps “View offer” after scanning">
      <Field label="Offer price (₹, incl. GST)">
        <input
          className={`${INPUT} font-mono tabular-nums`}
          value={form.offer_price}
          onChange={(e) => set("offer_price", e.target.value)}
          inputMode="decimal"
          placeholder="Leave empty to ask a salesperson"
        />
      </Field>
      <OfferHint form={form} isSet={isSet} />
    </Section>
  );
}

function OfferHint({ form, isSet }: { form: ProductInput; isSet: boolean }) {
  const offer = Number(form.offer_price);
  if (form.offer_price.trim() === "" || !Number.isFinite(offer) || offer <= 0) {
    return <p className="text-meta text-t3">No offer set — customers are asked to contact the nearest salesperson.</p>;
  }
  if (isSet) {
    return <p className="text-meta text-t3">Customers see it against the parts total incl. GST shown above.</p>;
  }
  const regular = inclGst(form.base_price.trim() === "" ? null : Number(form.base_price), Number(form.gst_rate));
  if (regular == null) return null;
  if (offer >= regular) {
    return (
      <p className="text-meta font-semibold text-warn">
        Must be lower than the regular price incl. GST (<span className="font-mono tabular-nums">{formatINR(regular)}</span>).
      </p>
    );
  }
  const saving = regular - offer;
  return (
    <p className="text-meta text-t2">
      Customer saves <span className="font-mono font-semibold tabular-nums text-pos">{formatINR(saving)}</span>
      {" "}on <span className="font-mono tabular-nums">{formatINR(regular)}</span>
      {" "}(<span className="font-mono tabular-nums">{Math.floor((saving / regular) * 100)}%</span>).
    </p>
  );
}

interface StockProps {
  form: ProductInput;
  set: Setter;
  locations: StockLocation[];
  busy: boolean;
  onQty: (locationId: string, value: string) => void;
  onStatus: (status: StockStatus) => void;
}

export function StockSection({ form, set, locations, busy, onQty, onStatus }: StockProps) {
  return (
    <Section title="Stock" note="Staff only — locations are never shown to customers">
      <StockInputs locations={locations} values={form.stock} onChange={onQty} disabled={busy} />
      <Field label="Note for stock history (optional)">
        <input
          className={INPUT}
          value={form.stock_note}
          onChange={(e) => set("stock_note", e.target.value)}
          placeholder="e.g. Received from vendor, recount"
          maxLength={200}
        />
      </Field>
      <Field label="Stock status">
        <select className={INPUT} value={form.stock_status} onChange={(e) => onStatus(e.target.value as StockStatus)}>
          {STOCK_STATUSES.map((s) => (
            <option key={s} value={s}>
              {STOCK_STATUS_LABEL[s]}
            </option>
          ))}
        </select>
      </Field>
    </Section>
  );
}
