/**
 * Staff role groups — the dashboard's copy of apps/api/src/services/roles.py and the
 * SQL helpers of migration 0052. One place per "who counts as …" decision, so a page
 * never re-derives it from string comparisons.
 *
 *   owner-level  owner, super_admin                  ⇔ is_owner()
 *   view-all     + admin: sees/edits everything, removes nothing ⇔ can_view_all()
 *   dispatcher   + front_desk: assigns walk-ins, quotes on behalf ⇔ is_dispatcher()
 *
 * Presentation only. The API (authz.py) and RLS enforce every one of these; hiding a
 * button here is convenience, never security.
 */

type MaybeRole = string | null | undefined;

const OWNER_LEVEL: readonly string[] = ["owner", "super_admin"];
const VIEW_ALL: readonly string[] = [...OWNER_LEVEL, "admin"];
const DISPATCH: readonly string[] = [...VIEW_ALL, "front_desk"];
const NO_REMOVAL: readonly string[] = ["admin"];
/** Product price/GST/HSN ⇔ can_view_prices() (0053). Not workshop_manager/delivery. */
const PRICE_VIEW: readonly string[] = [...VIEW_ALL, "salesperson", "front_desk", "telecaller", "accounts"];
/** Stock quantities + locations ⇔ can_view_stock() (0053): every staff role. */
const STOCK_VIEW: readonly string[] = [...PRICE_VIEW, "workshop_manager", "delivery"];
/** Create/edit products, set stock, upload photos, print QR stickers (api/products.py, 0055). */
const PRODUCT_MANAGE: readonly string[] = [...VIEW_ALL, "front_desk"];

export const isOwnerLevel = (role: MaybeRole) => OWNER_LEVEL.includes(role ?? "");
export const canViewAll = (role: MaybeRole) => VIEW_ALL.includes(role ?? "");
export const isDispatcher = (role: MaybeRole) => DISPATCH.includes(role ?? "");
/** False for roles that may never delete, deactivate, retire or cancel (admin). */
export const canRemove = (role: MaybeRole) => !NO_REMOVAL.includes(role ?? "");
export const isFrontDesk = (role: MaybeRole) => role === "front_desk";
export const canViewPrices = (role: MaybeRole) => PRICE_VIEW.includes(role ?? "");
export const canViewStock = (role: MaybeRole) => STOCK_VIEW.includes(role ?? "");
export const canManageProducts = (role: MaybeRole) => PRODUCT_MANAGE.includes(role ?? "");
/** Who may start a quotation (api/quotations.py): owner-level, admin, the front desk, and salespersons. */
export const canCreateQuote = (role: MaybeRole) => isDispatcher(role) || role === "salesperson";
/**
 * The per-product sales list. Presentation only: orders RLS scopes a salesperson to their own
 * customers, so for them the list would be silently partial — it is offered to the roles that
 * read every order.
 */
export const canViewProductSales = (role: MaybeRole) => canViewAll(role) || role === "accounts";
