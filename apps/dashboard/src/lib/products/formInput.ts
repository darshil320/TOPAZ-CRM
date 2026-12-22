/** Form state for ProductForm — blank for create, prefilled for edit. Pure. */
import { blankComponents, componentsFromParts, typeById, type ProductTypeId, type SetPart } from "./sets";
import { isStockStatus, type ProductInput, type SetPartInput, type StaffProduct, type StockLocation } from "./types";

export { typeFromParams } from "./sets";

const DEFAULT_HSN = "9403";
const DEFAULT_GST = "18";
const DEFAULT_UNIT = "nos";

/** A blank form of the given type. `components` pre-fills a set's parts (e.g. from the dining workspace). */
export function blankProductInput(
  locations: StockLocation[],
  type: ProductTypeId = "standard",
  components?: SetPartInput[],
): ProductInput {
  const { kind, set_template } = typeById(type);
  return {
    kind,
    set_template,
    components: kind === "set" ? (components ?? blankComponents(set_template)) : [],
    sku: "",
    name: "",
    category: "",
    description: "",
    sizes: "",
    dimensions: "",
    material: "",
    finish: "",
    base_price: "",
    gst_rate: DEFAULT_GST,
    offer_price: "",
    hsn: DEFAULT_HSN,
    unit: DEFAULT_UNIT,
    stock_status: "out_of_stock",
    stock: Object.fromEntries(locations.map((l) => [l.id, "0"])),
    stock_note: "",
  };
}

/** `parts` are the saved parts of a set (lib/products/setReads.getSetParts); ignored otherwise. */
export function productInputFrom(
  product: StaffProduct,
  locations: StockLocation[],
  parts: readonly SetPart[] = [],
): ProductInput {
  const byLocation = new Map((product.stock ?? []).map((s) => [s.location.id, s.quantity]));
  return {
    kind: product.kind,
    set_template: product.kind === "set" ? product.set_template : null,
    components: product.kind === "set" ? componentsFromParts(product.set_template, parts) : [],
    sku: product.sku ?? "",
    name: product.name,
    category: product.category ?? "",
    description: product.description ?? "",
    sizes: product.sizes ?? "",
    dimensions: product.dimensions ?? "",
    material: product.material ?? "",
    finish: product.finish ?? "",
    base_price: product.price?.base_price != null ? String(product.price.base_price) : "",
    gst_rate: product.price ? String(product.price.gst_rate) : DEFAULT_GST,
    offer_price: product.price?.offer_price != null ? String(product.price.offer_price) : "",
    hsn: product.price?.hsn ?? DEFAULT_HSN,
    unit: product.unit ?? DEFAULT_UNIT,
    stock_status: isStockStatus(product.stock_status) ? product.stock_status : "in_stock",
    stock: Object.fromEntries(locations.map((l) => [l.id, String(byLocation.get(l.id) ?? 0)])),
    stock_note: "",
  };
}
