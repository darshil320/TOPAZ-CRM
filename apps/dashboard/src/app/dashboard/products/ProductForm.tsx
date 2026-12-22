"use client";

/**
 * Create / edit a product from a phone: photos, details, sizes, price + GST, stock at
 * every location, status. One Save writes the product and all its stock in one API
 * transaction; the QR code is assigned by the database and never changes.
 *
 * Create mode collects photos BEFORE the product exists and uploads them right after
 * Save returns its id — the admin photographs the piece while filling the form, as the
 * client asked, instead of saving first and coming back for photos.
 */
import { useEffect, useState, useTransition } from "react";
import { useRouter } from "next/navigation";
import { Loader2 } from "lucide-react";
import Button from "@/components/ui/Button";
import { saveProduct, setProductCover } from "@/lib/products/actions";
import { CATALOG_PHOTO, uploadImage } from "@/lib/media/uploadImage";
import {
  componentsForType,
  isSet,
  typeById,
  typeOf,
  validateSetInput,
  type ProductTypeId,
} from "@/lib/products/sets";
import type { PartCandidate } from "@/lib/products/setReads";
import {
  isDiningComponent,
  stockLevel,
  type ProductInput,
  type ProductKind,
  type StockLocation,
  type StockStatus,
} from "@/lib/products/types";
import { Field, INPUT, Section } from "./formParts";
import { OfferSection, PriceSection, StockSection } from "./ProductFormSections";
import PendingPhotos, { toPending, type PendingPhoto } from "./PendingPhotos";
import SetPartsEditor from "./SetPartsEditor";
import TypePicker from "./TypePicker";

// Parallel photo uploads after Save. 3 saturates a phone uplink without starving it.
const UPLOAD_CONCURRENCY = 3;

/** Category a dining part is filed under unless the user typed their own. */
const KIND_CATEGORY: Record<ProductKind, string> = {
  standard: "",
  dining_base: "Dining Base",
  dining_top: "Dining Top",
  set: "",
};

function suggestedStatus(stock: Record<string, string>, current: StockStatus, kind: ProductKind): StockStatus {
  if (current === "made_to_order") return current;
  const total = Object.values(stock).reduce((sum, v) => sum + (Number.parseInt(v || "0", 10) || 0), 0);
  if (isDiningComponent(kind)) {
    const level = stockLevel(total);
    return level === "out" ? "out_of_stock" : level === "low" ? "low_stock" : "in_stock";
  }
  return total > 0 ? "in_stock" : "out_of_stock";
}

export default function ProductForm({
  productId,
  initial,
  locations,
  categories,
  partCandidates,
  candidatesCapped = false,
  showPrices,
  qrCode = null,
}: {
  /** Null ⇒ create. */
  productId: string | null;
  initial: ProductInput;
  locations: StockLocation[];
  categories: string[];
  /** Everything a part of a set can be (active, non-set). */
  partCandidates: PartCandidate[];
  candidatesCapped?: boolean;
  /** Whether the caller's role may see prices (part prices + the set total). */
  showPrices: boolean;
  /** Edit only: the sticker code — shown read-only, it never changes. */
  qrCode?: string | null;
}) {
  const router = useRouter();
  const [form, setForm] = useState<ProductInput>(initial);
  const [statusTouched, setStatusTouched] = useState(productId !== null);
  const [photos, setPhotos] = useState<PendingPhoto[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [phase, setPhase] = useState<"idle" | "saving" | "uploading">("idle");
  const [, startTransition] = useTransition();
  const busy = phase !== "idle";

  // Edit: warm the product page now, so the jump back after Save is instant.
  useEffect(() => {
    if (productId) router.prefetch(`/dashboard/products/${productId}`);
  }, [productId, router]);

  const set = <K extends keyof ProductInput>(key: K, value: ProductInput[K]) =>
    setForm((prev) => ({ ...prev, [key]: value }));

  const setQty = (locationId: string, value: string) =>
    setForm((prev) => {
      const stock = { ...prev.stock, [locationId]: value };
      const stock_status = statusTouched ? prev.stock_status : suggestedStatus(stock, prev.stock_status, prev.kind);
      return { ...prev, stock, stock_status };
    });

  // Switching type files the part under its own category unless the user typed one, and
  // carries a set's chosen parts across layouts where that makes sense.
  const setType = (type: ProductTypeId) =>
    setForm((prev) => {
      const next = typeById(type);
      const untouched = prev.category === "" || prev.category === KIND_CATEGORY[prev.kind];
      const stock_status = statusTouched ? prev.stock_status : suggestedStatus(prev.stock, prev.stock_status, next.kind);
      return {
        ...prev,
        kind: next.kind,
        set_template: next.set_template,
        components: next.kind === "set" ? componentsForType(prev.components, prev.set_template, next.set_template) : [],
        category: untouched ? KIND_CATEGORY[next.kind] : prev.category,
        stock_status,
      };
    });

  const isComponent = isDiningComponent(form.kind);
  const isSetType = isSet(form.kind);
  const type = typeOf(form.kind, form.set_template);
  const originalType = typeOf(initial.kind, initial.set_template);

  const patchPhoto = (key: string, patch: Partial<PendingPhoto>) =>
    setPhotos((prev) => prev.map((p) => (p.key === key ? { ...p, ...patch } : p)));

  /**
   * Upload every picked photo, UPLOAD_CONCURRENCY at a time (sequential uploads made a
   * 5-photo product wait for five round-trips back to back). The cover is the first
   * photo in the order the user took them, not whichever finished first.
   */
  async function uploadPending(id: string): Promise<number> {
    const results: (string | null)[] = new Array(photos.length).fill(null);
    let next = 0;
    const worker = async () => {
      while (next < photos.length) {
        const i = next++;
        const photo = photos[i];
        patchPhoto(photo.key, { state: "uploading", progress: 0 });
        const outcome = await uploadImage(
          photo.file,
          { entityType: "product", entityId: id, kind: "reference" },
          (_s, pct) => patchPhoto(photo.key, { progress: pct }),
          CATALOG_PHOTO,
        );
        const ok = !outcome.error && outcome.mediaId;
        patchPhoto(photo.key, ok ? { state: "done", progress: 100 } : { state: "failed" });
        results[i] = ok ? outcome.mediaId : null;
      }
    };
    await Promise.all(Array.from({ length: Math.min(UPLOAD_CONCURRENCY, photos.length) }, worker));
    const cover = results.find((m) => m !== null);
    if (cover) await setProductCover(id, cover);
    return results.filter((m) => m === null).length;
  }

  const submit = () => {
    setError(null);
    const setProblem = validateSetInput(form, productId);
    if (setProblem) {
      setError(setProblem);
      return;
    }
    setPhase("saving");
    startTransition(async () => {
      // Edit: send the stock this form opened with, so a concurrent change is refused
      // (409) rather than overwritten.
      const saved = await saveProduct(productId, form, productId ? initial.stock : undefined);
      if (saved.error || !saved.data) {
        setError(saved.error ?? "Could not save");
        setPhase("idle");
        return;
      }
      const id = saved.data.id;
      let failed = 0;
      if (!productId && photos.length > 0) {
        setPhase("uploading");
        failed = await uploadPending(id);
      }
      const query = productId ? "?saved=1" : failed > 0 ? `?created=1&photos_failed=${failed}` : "?created=1";
      router.replace(`/dashboard/products/${id}${query}`);
    });
  };

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        submit();
      }}
      className="space-y-5"
    >
      {!productId && (
        <Section>
          <PendingPhotos
            photos={photos}
            locked={busy}
            onAdd={(files) => setPhotos((prev) => [...prev, ...toPending(files, prev.length)])}
            onRemove={(key) => setPhotos((prev) => prev.filter((p) => p.key !== key))}
          />
        </Section>
      )}

      <Section title="Type & code" note="Dining parts are stocked separately; a set is made of other products">
        <TypePicker value={type} onChange={setType} disabled={busy} />
        {productId && type !== originalType && <TypeChangeNote from={originalType} to={type} />}
        <Field label={isComponent ? "SKU / product code *" : "SKU / product code"}>
          <input
            className={`${INPUT} font-mono tabular-nums uppercase`}
            value={form.sku}
            onChange={(e) => set("sku", e.target.value)}
            placeholder={form.kind === "dining_top" ? "DT-201" : "DB-101"}
            maxLength={40}
            required={isComponent}
            aria-describedby="sku-hint"
          />
          <span id="sku-hint" className="block text-meta text-t3">
            {isComponent
              ? "Unique. Printed on quotations and orders, so staff can tell similar parts apart."
              : "Optional. Letters, digits and . _ / - only."}
          </span>
        </Field>
        {productId && qrCode && (
          <div className="rounded-md border border-ln bg-sf2 px-3 py-2">
            <p className="text-label-sm uppercase text-t3">QR sticker</p>
            <p className="font-mono text-ui font-semibold tabular-nums text-t1">{qrCode}</p>
            <p className="text-meta text-t3">The QR code stays the same — printed stickers keep working.</p>
          </div>
        )}
      </Section>

      {isSetType && (
        <Section
          title="Parts"
          note={form.set_template ? "Pick any product for each part — price and stock come from the parts" : "Add the products that make up this set"}
        >
          <SetPartsEditor
            template={form.set_template}
            components={form.components}
            candidates={partCandidates}
            selfId={productId}
            showPrices={showPrices}
            capped={candidatesCapped}
            disabled={busy}
            onChange={(components) => set("components", components)}
          />
        </Section>
      )}

      <Section title="Details">
        <Field label="Product name *">
          <input className={INPUT} value={form.name} onChange={(e) => set("name", e.target.value)} placeholder="e.g. Royal 3-seater sofa" maxLength={200} required />
        </Field>
        <Field label="Category">
          <input className={INPUT} value={form.category} onChange={(e) => set("category", e.target.value)} list="product-categories" placeholder="Sofa, Bed, Dining…" maxLength={80} />
          <datalist id="product-categories">
            {categories.map((c) => (
              <option key={c} value={c} />
            ))}
          </datalist>
        </Field>
        <Field label="Description">
          <textarea className={`${INPUT} min-h-[88px]`} value={form.description} onChange={(e) => set("description", e.target.value)} maxLength={4000} placeholder="What a customer should know about this piece" />
        </Field>
      </Section>

      <Section title="Sizes & build">
        <Field label="Sizes">
          <input className={INPUT} value={form.sizes} onChange={(e) => set("sizes", e.target.value)} placeholder="e.g. King, Queen" maxLength={300} />
        </Field>
        <Field label="Dimensions">
          <input className={INPUT} value={form.dimensions} onChange={(e) => set("dimensions", e.target.value)} placeholder='e.g. 84" W × 36" D × 32" H' maxLength={300} />
        </Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Material">
            <input className={INPUT} value={form.material} onChange={(e) => set("material", e.target.value)} placeholder="Teak, MDF…" maxLength={200} />
          </Field>
          <Field label="Finish / colour">
            <input className={INPUT} value={form.finish} onChange={(e) => set("finish", e.target.value)} placeholder="Walnut matte" maxLength={200} />
          </Field>
        </div>
      </Section>

      {!isSetType && <PriceSection form={form} set={set} />}
      <OfferSection form={form} set={set} isSet={isSetType} />
      {!isSetType && (
        <StockSection
          form={form}
          set={set}
          locations={locations}
          busy={busy}
          onQty={setQty}
          onStatus={(status) => {
            setStatusTouched(true);
            set("stock_status", status);
          }}
        />
      )}

      <div>
        {error && <p className="mb-2 text-caption font-semibold text-warn">{error}</p>}
        <Button type="submit" disabled={busy || !form.name.trim() || (isComponent && !form.sku.trim())} className="w-full justify-center md:w-auto">
          {busy && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
          {phase === "saving" ? "Saving…" : phase === "uploading" ? "Uploading photos…" : productId ? "Save changes" : "Save & create QR"}
        </Button>
      </div>
    </form>
  );
}

/** What changing a saved product's type does to its price, stock and parts. */
function TypeChangeNote({ from, to }: { from: ProductTypeId; to: ProductTypeId }) {
  const toSet = to === "dining_set" || to === "custom_set";
  const fromSet = from === "dining_set" || from === "custom_set";
  const text =
    toSet && !fromSet
      ? "A set has no price or stock of its own — both come from its parts. Its current stock is set to 0 (kept in stock history). Pick the parts below."
      : fromSet && !toSet
        ? "This product will stop being a set and will need its own price and stock below."
        : "The sticker, photos and history stay with this product.";
  return <p className="rounded-md border border-ln bg-sf2 px-3 py-2 text-meta text-t2">{text}</p>;
}
