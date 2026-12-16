/**
 * Reads for sets (0057) — the parts of a set, the products a set could be made of, and
 * the sets a product belongs to. Server-only, under the caller's own RLS session.
 *
 * Costs are flat, not per set: `getSetParts` is one query for the links, then one wave of
 * up to three (part details · prices · stock) however many sets are asked about — the
 * product list calls it once per page. Prices come from the `product_prices` view and
 * stock from `product_stock`, each only for a role that may see them (never selected from
 * `products`, see lib/products/reads.ts), so a hidden figure is absent, not just hidden.
 */
import type { SupabaseClient } from "@supabase/supabase-js";
import type { Database } from "@/lib/supabase/types";
import { selectInChunks } from "@/lib/supabase/inChunks";
import { getMediaUrls } from "@/lib/media/actions";
import { canViewPrices, canViewStock } from "@/lib/roles";
import { templateOf, type SetPart } from "./sets";
import { isProductKind, type ProductKind, type SetTemplate } from "./types";

type Client = SupabaseClient<Database>;

const PART_COLUMNS =
  "id, name, kind, sku, category, description, sizes, dimensions, material, finish, active, primary_media_id";

/** Candidate list bound — a safety cap, not a page size. */
export const PART_CANDIDATE_LIMIT = 2000;

export interface SetPartsResult {
  /** set id → its parts in display order. A set with no links has no entry. */
  bySet: Map<string, SetPart[]>;
  /** True when any query failed — figures derived from `bySet` may then be incomplete. */
  error: boolean;
}

const EMPTY_CHUNKED: { data: never[]; error: null } = { data: [], error: null };

export async function getSetParts(
  supabase: Client,
  role: string | null | undefined,
  setIds: string[],
): Promise<SetPartsResult> {
  const links = await selectInChunks(setIds, (chunk) =>
    supabase.from("product_components").select("parent_id, child_id, role, quantity, sort").in("parent_id", chunk),
  );
  if (links.error) console.error("product_components read failed", links.error);
  const childIds = Array.from(new Set(links.data.map((l) => l.child_id)));

  const [products, prices, stock] = await Promise.all([
    selectInChunks(childIds, (chunk) => supabase.from("products").select(PART_COLUMNS).in("id", chunk)),
    canViewPrices(role)
      ? selectInChunks(childIds, (chunk) =>
          supabase.from("product_prices").select("product_id, base_price").in("product_id", chunk),
        )
      : Promise.resolve(EMPTY_CHUNKED),
    canViewStock(role)
      ? selectInChunks(childIds, (chunk) =>
          supabase.from("product_stock_totals").select("product_id, total_quantity").in("product_id", chunk),
        )
      : Promise.resolve(EMPTY_CHUNKED),
  ]);
  for (const [what, result] of [["parts", products], ["part prices", prices], ["part stock", stock]] as const) {
    if (result.error) console.error(`set ${what} read failed`, result.error);
  }

  const productById = new Map(products.data.map((p) => [p.id, p]));
  const priceById = new Map(prices.data.map((p) => [p.product_id, p.base_price]));
  const stockById = new Map(stock.data.map((r) => [r.product_id ?? "", r.total_quantity ?? 0]));
  const seeStock = canViewStock(role);

  const bySet = new Map<string, SetPart[]>();
  const ordered = [...links.data].sort((a, b) => a.sort - b.sort || a.role.localeCompare(b.role));
  for (const link of ordered) {
    const product = productById.get(link.child_id);
    const part: SetPart = {
      childId: link.child_id,
      role: link.role,
      quantity: link.quantity,
      sort: link.sort,
      // A part we cannot read (deleted, or hidden by RLS) must not vanish and understate
      // the set: it stays as an inactive placeholder so price and availability go wrong
      // loudly (no price, zero stock) instead of quietly.
      name: product?.name ?? "Unavailable product",
      kind: product && isProductKind(product.kind) ? product.kind : "standard",
      sku: product?.sku ?? null,
      category: product?.category ?? null,
      description: product?.description ?? null,
      sizes: product?.sizes ?? null,
      dimensions: product?.dimensions ?? null,
      material: product?.material ?? null,
      finish: product?.finish ?? null,
      active: product?.active ?? false,
      primaryMediaId: product?.primary_media_id ?? null,
      price: priceById.get(link.child_id) ?? null,
      stock: seeStock ? (stockById.get(link.child_id) ?? 0) : null,
    };
    bySet.set(link.parent_id, [...(bySet.get(link.parent_id) ?? []), part]);
  }
  return { bySet, error: Boolean(links.error || products.error || prices.error || stock.error) };
}

// ─── Part candidates (the form's pickers) ────────────────────────────────────

export interface PartCandidate {
  id: string;
  name: string;
  sku: string | null;
  kind: ProductKind;
  dimensions: string | null;
  material: string | null;
  finish: string | null;
  /** Unit price excl. GST; null when the role may not see prices or none is set. */
  price: number | null;
  /** Total pieces; null when the role may not see stock. */
  stock: number | null;
  active: boolean;
}

export interface PartCandidates {
  candidates: PartCandidate[];
  /** True when the catalog is longer than PART_CANDIDATE_LIMIT — search will not find the rest. */
  capped: boolean;
  error: boolean;
}

/** PostgREST caps one response (Supabase default 1000 rows), so a long catalog is read in pages. */
const PAGE_SIZE = 1000;

interface CandidateRow {
  id?: string;
  product_id?: string;
  name: string;
  kind: string;
  sku: string | null;
  dimensions: string | null;
  material: string | null;
  finish: string | null;
  base_price?: number | null;
}

type Page = PromiseLike<{ data: unknown[] | null; error: { message: string } | null }>;

async function readPages(page: (from: number, to: number) => Page): Promise<{ rows: unknown[]; error: boolean }> {
  const rows: unknown[] = [];
  for (let from = 0; from < PART_CANDIDATE_LIMIT; from += PAGE_SIZE) {
    const { data, error } = await page(from, Math.min(from + PAGE_SIZE, PART_CANDIDATE_LIMIT) - 1);
    if (error) {
      console.error("set part candidates read failed", error);
      return { rows, error: true };
    }
    rows.push(...(data ?? []));
    if ((data?.length ?? 0) < PAGE_SIZE) break;
  }
  return { rows, error: false };
}

/**
 * Every active non-set product, by name — what a part of a set can be. Prices ride on the
 * same query (product_prices, price-gated); stock totals are one parallel aggregate read.
 */
export async function listAllPartCandidates(supabase: Client, role: string | null | undefined): Promise<PartCandidates> {
  const withPrices = canViewPrices(role);
  const withStock = canViewStock(role);
  const [main, totals] = await Promise.all([
    readPages((from, to) =>
      withPrices
        ? supabase
            .from("product_prices")
            .select("product_id, name, kind, sku, dimensions, material, finish, base_price")
            .eq("active", true)
            .neq("kind", "set")
            .order("name")
            .range(from, to)
        : supabase
            .from("products")
            .select("id, name, kind, sku, dimensions, material, finish")
            .eq("active", true)
            .neq("kind", "set")
            .order("name")
            .range(from, to),
    ),
    withStock
      ? readPages((from, to) =>
          supabase.from("product_stock_totals").select("product_id, total_quantity").order("product_id").range(from, to),
        )
      : Promise.resolve({ rows: [], error: false }),
  ]);

  const stockById = new Map(
    (totals.rows as { product_id: string | null; total_quantity: number | null }[]).map((r) => [r.product_id ?? "", r.total_quantity ?? 0]),
  );
  const candidates = (main.rows as CandidateRow[]).flatMap((r): PartCandidate[] => {
    const id = r.product_id ?? r.id;
    if (!id) return [];
    return [
      {
        id,
        name: r.name,
        sku: r.sku,
        kind: isProductKind(r.kind) ? r.kind : "standard",
        dimensions: r.dimensions,
        material: r.material,
        finish: r.finish,
        price: r.base_price ?? null,
        stock: withStock ? (stockById.get(id) ?? 0) : null,
        active: true,
      },
    ];
  });
  return { candidates, capped: main.rows.length >= PART_CANDIDATE_LIMIT, error: main.error || totals.error };
}

/** A part already in a set that is not a pickable candidate (inactive) — keeps the edit form faithful. */
export function candidateFromPart(part: SetPart): PartCandidate {
  return {
    id: part.childId,
    name: part.name,
    sku: part.sku,
    kind: part.kind,
    dimensions: part.dimensions,
    material: part.material,
    finish: part.finish,
    price: part.price,
    stock: part.stock,
    active: part.active,
  };
}

// ─── Reverse lookup ──────────────────────────────────────────────────────────

export interface UsedInSet {
  id: string;
  name: string;
  setTemplate: SetTemplate | null;
  active: boolean;
  role: string;
  quantity: number;
}

/** The sets a product is a part of — one query on product_components by child. */
export async function listSetsUsing(supabase: Client, productId: string): Promise<UsedInSet[]> {
  const { data, error } = await supabase
    .from("product_components")
    .select("role, quantity, parent:products!parent_id(id, name, set_template, active)")
    .eq("child_id", productId);
  if (error) console.error("sets-using read failed", error);
  const rows = (data ?? []) as unknown as Array<{
    role: string;
    quantity: number;
    parent: { id: string; name: string; set_template: string | null; active: boolean } | null;
  }>;
  return rows.flatMap((r) =>
    r.parent
      ? [{ id: r.parent.id, name: r.parent.name, setTemplate: templateOf(r.parent.set_template), active: r.parent.active, role: r.role, quantity: r.quantity }]
      : [],
  );
}

// ─── The staff product page / scan view ──────────────────────────────────────

export interface SetView {
  parts: SetPart[];
  /** media id → signed thumbnail URL for each part's cover photo. */
  thumbs: Record<string, string>;
  error: boolean;
}

export interface StaffSetExtras {
  /** Present only for a set. */
  view: SetView | null;
  /** Sets this (non-set) product is a part of. */
  usedIn: UsedInSet[];
}

/**
 * Everything the staff page adds for sets, in one call: a set's parts (+ thumbnails), or
 * for any other product the sets it belongs to. Photos are signed by the API in one batch.
 */
export async function getStaffSetExtras(
  supabase: Client,
  role: string | null | undefined,
  product: { id: string; kind: string },
): Promise<StaffSetExtras> {
  if (product.kind !== "set") return { view: null, usedIn: await listSetsUsing(supabase, product.id) };
  const { bySet, error } = await getSetParts(supabase, role, [product.id]);
  const parts = bySet.get(product.id) ?? [];
  const mediaIds = parts.map((p) => p.primaryMediaId).filter((m): m is string => Boolean(m));
  const signed = await getMediaUrls(mediaIds, true);
  const thumbs = Object.fromEntries(Object.entries(signed.data ?? {}).map(([id, m]) => [id, m.url]));
  return { view: { parts, thumbs, error }, usedIn: [] };
}
