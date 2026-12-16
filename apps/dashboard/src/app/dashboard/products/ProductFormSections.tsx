"use client";

/** The price and stock sections of the product form — the parts a set does not have. */
import { STOCK_STATUSES, STOCK_STATUS_LABEL, type ProductInput, type StockLocation, type StockStatus } from "@/lib/products/types";
import { Field, INPUT, Section } from "./formParts";
import StockInputs from "./StockInputs";

const GST_SUGGESTIONS = ["0", "5", "12", "18", "28", "40"];

type Setter = <K extends keyof ProductInput>(key: K, value: ProductInput[K]) => void;

export function PriceSection({ form, set }: { form: ProductInput; set: Setter }) {
  return (
    <Section title="Price & GST" note="Staff only — never shown to customers">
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
