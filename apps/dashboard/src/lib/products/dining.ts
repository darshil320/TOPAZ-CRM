/**
 * Reads for the dining workspace (0056): every active dining base and top, with price,
 * stock by location and a cover thumbnail, in one parallel wave of at most five queries
 * (parts · prices · stock · locations · thumbnails), however many parts there are.
 *
 * Runs under the caller's own RLS. A role that may not see prices gets `price: null`
 * for every part (the product_prices gate returns nothing), never a hidden-in-the-UI
 * number — the figure is simply not in the payload.
 */
import type { SupabaseClient } from "@supabase/supabase-js";
import type { Database } from "@/lib/supabase/types";
import { selectInChunks } from "@/lib/supabase/inChunks";
import { getMediaUrls } from "@/lib/media/actions";
import { canViewPrices } from "@/lib/roles";
import type { BundleRole } from "@/lib/bundles";
import { listLocations } from "./reads";
import { getSetParts } from "./setReads";
import { limitText, setsAvailableText, summarizeSet } from "./sets";
import { isDiningComponent } from "./types";

type Client = SupabaseClient<Database>;

/** Per kind. A showroom stocks tens of bases and tops; this is a safety bound, not a page size. */
export const DINING_PART_LIMIT = 500;

export interface DiningStockAt {
  locationName: string;
  quantity: number;
}

export interface DiningPart {
  id: string;
  kind: BundleRole;
  name: string;
  sku: string | null;
  dimensions: string | null;
  material: string | null;
  finish: string | null;
  /** Null when the caller's role may not see prices, or none is set. */
  price: number | null;
  /** Total pieces across all locations. */
  quantity: number;
  /** Locations holding at least one piece, in location order. */
  stock: DiningStockAt[];
  thumbUrl: string | null;
}

export interface DiningParts {
  bases: DiningPart[];
  tops: DiningPart[];
  /** True when a kind hit DINING_PART_LIMIT — the lists are then incomplete. */
  capped: boolean;
  error: boolean;
}

const PART_COLUMNS = "id, name, kind, sku, dimensions, material, finish, primary_media_id";

export async function listDiningParts(supabase: Client, role: string | null | undefined): Promise<DiningParts> {
  const { data, error } = await supabase
    .from("products")
    .select(PART_COLUMNS)
    .in("kind", ["dining_base", "dining_top"])
    .eq("active", true)
    .order("name")
    .limit(DINING_PART_LIMIT * 2);
  if (error) console.error("dining parts read failed", error);
  const parts = data ?? [];
  const ids = parts.map((p) => p.id);
  const mediaIds = parts.map((p) => p.primary_media_id).filter((m): m is string => Boolean(m));

  const [prices, stock, locations, thumbs] = await Promise.all([
    canViewPrices(role)
      ? selectInChunks(ids, (chunk) =>
          supabase.from("product_prices").select("product_id, base_price").in("product_id", chunk),
        )
      : Promise.resolve({ data: [], error: null }),
    selectInChunks(ids, (chunk) =>
      supabase.from("product_stock").select("product_id, location_id, quantity").in("product_id", chunk).gt("quantity", 0),
    ),
    listLocations(supabase),
    getMediaUrls(mediaIds, true),
  ]);
  if (prices.error) console.error("dining prices read failed", prices.error);
  if (stock.error) console.error("dining stock read failed", stock.error);

  const priceById = new Map(prices.data.map((p) => [p.product_id, p.base_price]));
  const stockById = new Map<string, Map<string, number>>();
  for (const row of stock.data) {
    stockById.set(row.product_id, new Map(stockById.get(row.product_id) ?? []).set(row.location_id, row.quantity));
  }

  const all: DiningPart[] = parts.flatMap((p) => {
    if (!isDiningComponent(p.kind)) return [];
    const held = stockById.get(p.id) ?? new Map<string, number>();
    const at = locations.flatMap((l) => (held.get(l.id) ? [{ locationName: l.name, quantity: held.get(l.id) ?? 0 }] : []));
    return [
      {
        id: p.id,
        kind: p.kind,
        name: p.name,
        sku: p.sku,
        dimensions: p.dimensions,
        material: p.material,
        finish: p.finish,
        price: priceById.get(p.id) ?? null,
        quantity: at.reduce((sum, s) => sum + s.quantity, 0),
        stock: at,
        thumbUrl: p.primary_media_id ? (thumbs.data?.[p.primary_media_id]?.url ?? null) : null,
      },
    ];
  });

  const bases = all.filter((p) => p.kind === "dining_base");
  const tops = all.filter((p) => p.kind === "dining_top");
  return {
    bases,
    tops,
    capped: bases.length >= DINING_PART_LIMIT || tops.length >= DINING_PART_LIMIT,
    error: Boolean(error || stock.error),
  };
}

// ─── Saved dining sets ───────────────────────────────────────────────────────

/** Saved dining sets listed on the workspace; a showroom has tens, this is a safety bound. */
export const DINING_SET_LIMIT = 200;

export interface DiningSet {
  id: string;
  name: string;
  /** Part names by slot; null when the set has no part in that slot. */
  topName: string | null;
  baseName: string | null;
  /** Σ part prices; null when hidden from this role or a part is unpriced. */
  price: number | null;
  /** "3 sets available"; null when stock is hidden from this role. */
  available: string | null;
  unavailable: boolean;
  limit: string | null;
  inactivePart: boolean;
}

/** Active dining sets with derived price and availability: one list query + one batched parts read. */
export async function listDiningSets(
  supabase: Client,
  role: string | null | undefined,
): Promise<{ sets: DiningSet[]; error: boolean }> {
  const { data, error } = await supabase
    .from("products")
    .select("id, name")
    .eq("kind", "set")
    .eq("set_template", "dining")
    .eq("active", true)
    .order("name")
    .limit(DINING_SET_LIMIT);
  if (error) console.error("dining sets read failed", error);
  const rows = data ?? [];
  const { bySet, error: partsError } = await getSetParts(
    supabase,
    role,
    rows.map((r) => r.id),
  );

  const sets = rows.map((r): DiningSet => {
    const parts = bySet.get(r.id) ?? [];
    const { pricing, availability } = summarizeSet(parts);
    return {
      id: r.id,
      name: r.name,
      topName: parts.find((p) => p.role === "top")?.name ?? null,
      baseName: parts.find((p) => p.role === "base")?.name ?? null,
      price: pricing.total,
      available: setsAvailableText(availability.sets),
      unavailable: availability.sets === 0,
      limit: limitText(availability, parts.length),
      inactivePart: parts.some((p) => !p.active),
    };
  });
  return { sets, error: Boolean(error || partsError) };
}
