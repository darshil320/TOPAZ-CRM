"use client";

/**
 * Product type chooser — one radio card per type (standard · dining base · dining top ·
 * dining set · custom set). A local composition of native radios in the house tokens, not
 * a new design-system primitive: the selection is the radio's own `checked`, so it is
 * keyboard-operable and announced as a group by default.
 */
import { PRODUCT_TYPES, type ProductTypeId } from "@/lib/products/sets";

export default function TypePicker({
  value,
  onChange,
  disabled,
}: {
  value: ProductTypeId;
  onChange: (type: ProductTypeId) => void;
  disabled?: boolean;
}) {
  return (
    <div role="radiogroup" aria-label="Product type" className="grid grid-cols-2 gap-2 sm:grid-cols-3">
      {PRODUCT_TYPES.map((type) => {
        const active = type.id === value;
        return (
          <label
            key={type.id}
            className={`flex cursor-pointer flex-col gap-0.5 rounded-md border px-3 py-2.5 transition-colors ${
              active ? "border-acc bg-sf shadow-sh" : "border-ln bg-sf2 hover:bg-sf focus-within:border-acc"
            } ${disabled ? "pointer-events-none opacity-60" : ""}`}
          >
            <input
              type="radio"
              name="product-type"
              value={type.id}
              checked={active}
              disabled={disabled}
              onChange={() => onChange(type.id)}
              className="sr-only"
            />
            <span className={`text-ui font-semibold ${active ? "text-t1" : "text-t2"}`}>{type.label}</span>
            <span className="text-meta text-t3">{type.hint}</span>
          </label>
        );
      })}
    </div>
  );
}
