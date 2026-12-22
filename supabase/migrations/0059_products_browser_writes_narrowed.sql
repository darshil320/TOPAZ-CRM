-- Topaz CRM — 0059 · the browser may only flip `active` and pick the cover photo on products
--
-- Products are created and edited through the API (api/products.py), which connects as the
-- table owner and so is untouched by anything below. The API enforces the rules RLS cannot
-- express: a Dining set is exactly one top + one base, a set has at least two parts, `kind`
-- and `set_template` come from an allowlist, a product's QR never changes. The database
-- itself enforces only some of these (0056 / 0057 note which).
--
-- Until now `authenticated` held table-level INSERT and UPDATE on products, gated only by
-- row-level policies (0013, widened to the front desk by 0055). RLS decides WHICH ROWS a
-- caller may write, never which COLUMNS — so any owner / admin / front-desk JWT could PATCH
-- products straight from PostgREST and skip every API rule above (for example set
-- kind = 'set' on a plain product, or rewrite a price that quotations read).
--
-- The dashboard makes exactly two direct browser writes to this table
-- (lib/products/actions.ts): the active toggle and the cover photo
-- (products.primary_media_id). Nothing else in the repo writes products as `authenticated`
-- (checked: dashboard server actions, SQL functions and triggers, the edge/prototype apps).
-- So the grant shrinks to those two columns and INSERT goes away.
--
-- Properties:
--   * RLS is unchanged and still decides which rows those two columns may touch (owner,
--     admin, front desk; "admin removes nothing" stays enforced by refuse_admin_removal).
--   * Trigger-set columns need no grant: updated_at is still stamped on an active toggle,
--     and the QR guard (0053) is untouched.
--   * A column added to products LATER is not browser-writable until a migration grants it —
--     the safe default for a table that holds prices and shape rules.
--   * Reads are untouched. The pending price-column lockdown (migrations_pending/0054, to be
--     promoted after this) revokes SELECT only, so the two compose in either order.
--   * Idempotent: re-running revokes and re-grants the same privileges.
--
-- Deliberately NOT changed here: DELETE. The dashboard never deletes a product; the
-- products_delete / products_admin_no_delete policies already limit it to the owner, and
-- product_components.child_id / order_items keep a used product from vanishing. Narrowing it
-- is a separate decision.
-- ════════════════════════════════════════════════════════════════════════════

set lock_timeout = '3s';

revoke insert, update on products from authenticated;
grant update (active, primary_media_id) on products to authenticated;

reset lock_timeout;
