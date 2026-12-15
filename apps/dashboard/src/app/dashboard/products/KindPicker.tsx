"use client";

/**
 * Product type chooser — three radio cards (standard / dining base / dining top).
 * A local composition of native radios in the house tokens, not a new design-system
 * primitive: the selection is the radio's own `checked`, so it is keyboard-operable
 * and announced as a group by default.
 */
import { PRODUCT_KINDS, PRODUCT_KIND_LABEL, type ProductKind } from "@/lib/products/types";

const HINT: Record<ProductKind, string> = {
  standard: "Sofa, bed, chair…",
  dining_base: "Sold with any dining top",
  dining_top: "Sold with any dining base",
};

export default function KindPicker({
  value,
  onChange,
  disabled,
}: {
  value: ProductKind;
  onChange: (kind: ProductKind) => void;
  disabled?: boolean;
}) {
  return (
    <div role="radiogroup" aria-label="Product type" className="grid grid-cols-1 gap-2 sm:grid-cols-3">
      {PRODUCT_KINDS.map((kind) => {
        const active = kind === value;
        return (
          <label
            key={kind}
            className={`flex cursor-pointer flex-col gap-0.5 rounded-md border px-3 py-2.5 transition-colors ${
              active ? "border-acc bg-sf shadow-sh" : "border-ln bg-sf2 hover:bg-sf focus-within:border-acc"
            } ${disabled ? "pointer-events-none opacity-60" : ""}`}
          >
            <input
              type="radio"
              name="product-kind"
              value={kind}
              checked={active}
              disabled={disabled}
              onChange={() => onChange(kind)}
              className="sr-only"
            />
            <span className={`text-ui font-semibold ${active ? "text-t1" : "text-t2"}`}>{PRODUCT_KIND_LABEL[kind]}</span>
            <span className="text-meta text-t3">{HINT[kind]}</span>
          </label>
        );
      })}
    </div>
  );
}
