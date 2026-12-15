/**
 * Per-product stock history and sales (0056). Server-only reads under the caller's RLS:
 * stock_movements follows can_view_stock(); order lines follow the orders policy, which
 * scopes a salesperson to their own customers — so the page only offers the sales list
 * to roles that can read every order (see canViewProductSales), never a partial one.
 */
import type { SupabaseClient } from "@supabase/supabase-js";
import type { Database } from "@/lib/supabase/types";

type Client = SupabaseClient<Database>;

export const HISTORY_LIMIT = 50;

export const MOVEMENT_REASON_LABEL: Record<string, string> = {
  initial: "Opening stock",
  adjustment: "Stock adjusted",
};

export interface StockMovementRow {
  id: string;
  delta: number;
  quantityAfter: number;
  reason: string;
  note: string | null;
  createdAt: string;
  locationName: string;
  actorName: string | null;
}

export interface ProductSaleRow {
  /** order_items.id — a product may sit on one order more than once. */
  lineId: string;
  orderId: string;
  orderNo: string;
  status: string;
  createdAt: string;
  customerName: string | null;
  qty: number;
  unitPrice: number;
  lineTotal: number;
}

/** PostgREST returns a to-one embed as an object, but older typings call it an array. */
function one<T>(value: T | T[] | null | undefined): T | null {
  return Array.isArray(value) ? (value[0] ?? null) : (value ?? null);
}

export async function listStockMovements(
  supabase: Client,
  productId: string,
): Promise<{ rows: StockMovementRow[]; error: boolean }> {
  const { data, error } = await supabase
    .from("stock_movements")
    .select("id, delta, quantity_after, reason, note, created_at, actor_name, stock_locations(name), salespersons(name)")
    .eq("product_id", productId)
    // seq, not created_at: now() is the transaction START, so two saves serialised by the
    // product lock can commit out of timestamp order (the top row must be the current balance).
    .order("seq", { ascending: false })
    .limit(HISTORY_LIMIT);
  if (error) console.error("stock_movements read failed", error);
  const raw = (data ?? []) as unknown as Array<{
    id: string;
    delta: number;
    quantity_after: number;
    reason: string;
    note: string | null;
    created_at: string;
    actor_name: string | null;
    stock_locations: { name: string } | { name: string }[] | null;
    salespersons: { name: string | null } | { name: string | null }[] | null;
  }>;
  return {
    error: Boolean(error),
    rows: raw.map((m) => ({
      id: m.id,
      delta: m.delta,
      quantityAfter: m.quantity_after,
      reason: m.reason,
      note: m.note,
      createdAt: m.created_at,
      locationName: one(m.stock_locations)?.name ?? "Unknown location",
      // The snapshot survives the staff row being deleted; the live name covers rows
      // written before the snapshot existed.
      actorName: m.actor_name ?? one(m.salespersons)?.name ?? null,
    })),
  };
}

export async function listProductSales(
  supabase: Client,
  productId: string,
): Promise<{ rows: ProductSaleRow[]; error: boolean }> {
  // Parent = orders (so the newest ORDERS come first); the inner embed keeps only the
  // orders that contain this product, and only that product's lines.
  const { data, error } = await supabase
    .from("orders")
    .select(
      "id, order_no, status, created_at, customers(name), order_items!inner(id, product_id, qty, unit_price, line_total)",
    )
    .eq("order_items.product_id", productId)
    .neq("status", "cancelled")
    .order("created_at", { ascending: false })
    .limit(HISTORY_LIMIT);
  if (error) console.error("product sales read failed", error);
  const raw = (data ?? []) as unknown as Array<{
    id: string;
    order_no: string;
    status: string;
    created_at: string;
    customers: { name: string | null } | { name: string | null }[] | null;
    order_items: Array<{ id: string; qty: number; unit_price: number; line_total: number }>;
  }>;
  return {
    error: Boolean(error),
    rows: raw.flatMap((o) =>
      o.order_items.map((line) => ({
        lineId: line.id,
        orderId: o.id,
        orderNo: o.order_no,
        status: o.status,
        createdAt: o.created_at,
        customerName: one(o.customers)?.name ?? null,
        qty: Number(line.qty),
        unitPrice: Number(line.unit_price),
        lineTotal: Number(line.line_total),
      })),
    ),
  };
}

/** Units across the listed lines (exact when fewer than HISTORY_LIMIT orders matched). */
export function unitsSold(rows: readonly ProductSaleRow[]): number {
  return rows.reduce((sum, r) => sum + r.qty, 0);
}
