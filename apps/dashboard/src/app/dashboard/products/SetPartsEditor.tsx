"use client";

/**
 * The parts of a set. A dining set has two fixed slots (Top, Base); a custom set is a list
 * of rows you add to and remove from. Every part is picked from ALL active non-set
 * products — kind is shown as a hint, never a filter, so a bench or a glass panel can be a
 * Dining Top. Rows are plain `SetPartInput`s owned by the form; this component never
 * mutates them, it hands back a new array.
 */
import { useMemo } from "react";
import { Plus, X } from "lucide-react";
import SearchableSelect, { type SelectOption } from "@/components/ui/SearchableSelect";
import Pill from "@/components/ui/Pill";
import { formatINR } from "@/lib/format";
import { MAX_ROLE_LENGTH, MAX_SET_PARTS, SET_TEMPLATES, partLabel } from "@/lib/products/sets";
import type { PartCandidate } from "@/lib/products/setReads";
import { PRODUCT_KIND_LABEL, type SetPartInput, type SetTemplate } from "@/lib/products/types";
import { INPUT } from "./formParts";
import SetPreview from "./SetPreview";

interface Props {
  template: SetTemplate | null;
  components: SetPartInput[];
  candidates: PartCandidate[];
  /** The product being edited — it can never be its own part. Null on create. */
  selfId: string | null;
  showPrices: boolean;
  capped: boolean;
  disabled?: boolean;
  onChange: (next: SetPartInput[]) => void;
}

function toOption(c: PartCandidate, showPrices: boolean): SelectOption {
  const price = showPrices && c.price != null ? formatINR(c.price) : null;
  return {
    id: c.id,
    label: c.name,
    sublabel: [PRODUCT_KIND_LABEL[c.kind], c.sku, c.dimensions, price, c.active ? null : "inactive"]
      .filter(Boolean)
      .join(" · "),
    keywords: [c.sku, c.material, c.finish, c.dimensions, PRODUCT_KIND_LABEL[c.kind]].filter(Boolean).join(" "),
  };
}

export default function SetPartsEditor({ template, components, candidates, selfId, showPrices, capped, disabled, onChange }: Props) {
  const pickable = useMemo(() => candidates.filter((c) => c.id !== selfId), [candidates, selfId]);
  const options = useMemo(() => pickable.map((c) => toOption(c, showPrices)), [pickable, showPrices]);
  const byId = useMemo(() => new Map(pickable.map((c) => [c.id, c])), [pickable]);

  const patch = (index: number, change: Partial<SetPartInput>) =>
    onChange(components.map((row, i) => (i === index ? { ...row, ...change } : row)));

  // Choosing a product for a custom row names the part after it, unless already named.
  // (A dining slot's role is fixed and never empty, so it is always kept.)
  const pick = (index: number, id: string) => {
    const named = components[index].role.trim() !== "";
    patch(index, { child_id: id, role: named ? components[index].role : (byId.get(id)?.name ?? "").slice(0, MAX_ROLE_LENGTH) });
  };

  const picker = (index: number, label: string) => (
    <SearchableSelect
      options={options}
      value={components[index].child_id}
      placeholder={`Choose ${label.toLowerCase()}…`}
      searchPlaceholder="Search name, SKU, material…"
      emptyLabel="No matching product"
      disabled={disabled}
      onChange={(id) => pick(index, id)}
    />
  );

  return (
    <div className="space-y-3">
      {capped && (
        <p className="rounded-md border border-ln bg-sf2 px-3 py-2 text-meta text-t2">
          Very long catalog — only the first part is listed. Search by name or SKU to narrow it.
        </p>
      )}

      {template ? (
        <div className="space-y-3">
          {SET_TEMPLATES[template].slots.map((slot) => {
            const index = components.findIndex((c) => c.role === slot.role);
            return index < 0 ? null : (
              <div key={slot.role} className="space-y-2 rounded-md border border-ln bg-sf2 p-3">
                <span className="block text-caption font-semibold text-t2">{slot.label} *</span>
                {picker(index, slot.label)}
                <PartMeta part={byId.get(components[index].child_id)} showPrices={showPrices} />
              </div>
            );
          })}
        </div>
      ) : (
        <ul className="space-y-3">
          {components.map((row, index) => (
            <li key={index} className="space-y-2 rounded-md border border-ln bg-sf2 p-3">
              <div className="flex items-start gap-2">
                <div className="min-w-0 flex-1">{picker(index, partLabel(null, row.role) || `part ${index + 1}`)}</div>
                <button
                  type="button"
                  disabled={disabled || components.length <= 2}
                  onClick={() => onChange(components.filter((_, i) => i !== index))}
                  aria-label={`Remove part ${index + 1}`}
                  className="flex h-9 w-9 shrink-0 items-center justify-center rounded-md border border-ln bg-sf text-t2 hover:text-warn disabled:opacity-40"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
              <div className="grid grid-cols-[minmax(0,1fr)_5rem] gap-2">
                <input
                  className={INPUT}
                  value={row.role}
                  onChange={(e) => patch(index, { role: e.target.value })}
                  placeholder="Part name, e.g. Sofa"
                  aria-label={`Name of part ${index + 1}`}
                  maxLength={MAX_ROLE_LENGTH}
                  disabled={disabled}
                />
                <input
                  className={`${INPUT} text-center font-mono tabular-nums`}
                  value={row.quantity}
                  onChange={(e) => patch(index, { quantity: e.target.value.replace(/\D/g, "").slice(0, 4) })}
                  inputMode="numeric"
                  aria-label={`Quantity of part ${index + 1}`}
                  disabled={disabled}
                />
              </div>
              <PartMeta part={byId.get(row.child_id)} showPrices={showPrices} />
            </li>
          ))}
          <li>
            <button
              type="button"
              disabled={disabled || components.length >= MAX_SET_PARTS}
              onClick={() => onChange([...components, { child_id: "", role: "", quantity: "1" }])}
              className="inline-flex items-center gap-1.5 rounded-md border border-dashed border-ln px-3 py-2 text-caption font-semibold text-t2 hover:border-acc hover:text-t1 disabled:opacity-40"
            >
              <Plus className="h-3.5 w-3.5" strokeWidth={2} /> Add part
            </button>
          </li>
        </ul>
      )}

      <SetPreview components={components} candidates={byId} showPrices={showPrices} template={template} />
    </div>
  );
}

/** Kind · SKU · price · stock of the chosen product, so similar parts are told apart. */
function PartMeta({ part, showPrices }: { part: PartCandidate | undefined; showPrices: boolean }) {
  if (!part) return null;
  return (
    <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-meta text-t3">
      <Pill tone="neutral" dot={false}>
        {PRODUCT_KIND_LABEL[part.kind]}
      </Pill>
      {part.sku && <span className="font-mono font-semibold tabular-nums text-t2">{part.sku}</span>}
      {showPrices && <span className="font-mono tabular-nums">{part.price == null ? "No price" : formatINR(part.price)}</span>}
      {part.stock !== null && <span className="font-mono tabular-nums">{part.stock} in stock</span>}
      {!part.active && <Pill tone="warn" dot={false}>Inactive</Pill>}
    </div>
  );
}
