-- Topaz CRM — 0056 · dining table components (base + top), combos, stock ledger
--
-- Client request (2026-12-15): a dining table is sold as two independently stocked
-- parts — a DINING BASE and a DINING TOP — and any base may be combined with any top.
-- Each part keeps its own SKU, price, stock and sales; a quotation/order shows each
-- part's price and the combined total.
--
-- ─── DESIGN ──────────────────────────────────────────────────────────────────
-- 1. Components are ordinary `products` rows with a `kind` and a mandatory `sku`. They
--    inherit everything the catalog already does — photos, QR sticker, per-location
--    stock, audit, RLS, price gate — with no second catalog to keep in sync.
-- 2. A "combination" is NOT stored. N bases x M tops is N*M possible tables; persisting
--    them would be a combinatorial table to maintain. A combo exists only as two LINKED
--    LINES on a quotation/order (`bundle_id` + `bundle_role`). Because each part stays
--    its own line, everything downstream works unchanged and per part: GST uses each
--    part's own HSN/rate, the discount pro-rates by line, the production board, job
--    cards and deliveries see two items (a base and a top are commonly built by
--    different workshops), and sales history per part is simply order_items by
--    product_id. Documents group the two lines back into one "Dining Table".
-- 3. Stock history is a ledger (`stock_movements`): one row per quantity change with the
--    delta, the resulting balance, who and why. `audit_log` still records the edit; the
--    ledger is the queryable per-product/per-location history. Written by the API only.
-- ════════════════════════════════════════════════════════════════════════════

-- Fail fast rather than queue behind (and stall every reader behind) a long-running
-- transaction: this file takes ACCESS EXCLUSIVE locks on products / quotation_items /
-- order_items for the duration of the transaction. If it times out, just re-run it
-- (every statement is idempotent). Apply BEFORE restarting the API.
set lock_timeout = '3s';

-- ─── 1. products: kind + SKU ─────────────────────────────────────────────────
alter table products
    add column if not exists kind text not null default 'standard',
    add column if not exists sku  text;

alter table products drop constraint if exists products_kind_check;
alter table products add constraint products_kind_check
    check (kind in ('standard', 'dining_base', 'dining_top'));

-- Product code: printable, no spaces, no quoting hazards. Mirrors api/products.py.
alter table products drop constraint if exists products_sku_format;
alter table products add constraint products_sku_format
    check (sku is null or sku ~ '^[A-Za-z0-9][A-Za-z0-9._/-]{0,39}$');

-- A dining component without a SKU cannot be told apart from its siblings.
alter table products drop constraint if exists products_component_needs_sku;
alter table products add constraint products_component_needs_sku
    check (kind = 'standard' or sku is not null);

-- Unique regardless of case ("db-101" and "DB-101" are the same code on a shelf).
create unique index if not exists products_sku_key on products (lower(sku)) where sku is not null;

-- The dining workspace lists the active parts of a kind, by name.
create index if not exists products_kind_idx on products (kind, name) where active;

-- A part's kind may not change while a combo line points at it: documents would then
-- name a "Dining Base" that the catalog calls something else, and every draft quote
-- using it would fail validation. Enforced here (not only in the API) because the
-- front desk's products_update policy (0055) also lets a browser write the row. The
-- API pre-checks the same rule to give a readable message.
create or replace function products_guard_kind()
returns trigger language plpgsql security definer set search_path = public as $$
begin
    if new.kind is distinct from old.kind and exists (
        select 1 from quotation_items where product_id = old.id and bundle_id is not null
        union all
        select 1 from order_items where product_id = old.id and bundle_id is not null
    ) then
        raise exception 'This product is used in dining-table quotations or orders as a %'
                        ' — its type cannot be changed (deactivate it and add a new part instead)',
                        old.kind using errcode = 'check_violation';
    end if;
    return new;
end;
$$;

drop trigger if exists products_guard_kind on products;
create trigger products_guard_kind before update of kind on products
    for each row execute function products_guard_kind();
revoke execute on function products_guard_kind() from public, anon, authenticated;

-- ─── 2. Quote / order lines: the base+top link ───────────────────────────────
alter table quotation_items
    add column if not exists bundle_id   uuid,
    add column if not exists bundle_role text;
alter table order_items
    add column if not exists bundle_id   uuid,
    add column if not exists bundle_role text;

alter table quotation_items drop constraint if exists quotation_items_bundle_check;
alter table quotation_items add constraint quotation_items_bundle_check check (
    (bundle_id is null and bundle_role is null)
    or (bundle_id is not null and coalesce(bundle_role in ('dining_base', 'dining_top'), false))
);
alter table order_items drop constraint if exists order_items_bundle_check;
alter table order_items add constraint order_items_bundle_check check (
    (bundle_id is null and bundle_role is null)
    or (bundle_id is not null and coalesce(bundle_role in ('dining_base', 'dining_top'), false))
);

-- At most one base and one top per combo, per document — the database refuses a
-- malformed bundle even if a client skipped the API's validation.
create unique index if not exists quotation_items_bundle_role_key
    on quotation_items (quotation_id, bundle_id, bundle_role) where bundle_id is not null;
create unique index if not exists order_items_bundle_role_key
    on order_items (order_id, bundle_id, bundle_role) where bundle_id is not null;

-- "Sales of this part" (order lines by product) and "is this part on any combo" (the
-- kind guard above). Partial — most lines are free-text. quotation_items never had one.
create index if not exists order_items_product_idx on order_items (product_id) where product_id is not null;
create index if not exists quotation_items_product_idx on quotation_items (product_id) where product_id is not null;

-- ─── 3. Stock ledger ─────────────────────────────────────────────────────────
-- Append-only history, one row per quantity change. Properties that matter:
--   * `seq` orders rows, not created_at: now() is the TRANSACTION start, so two saves
--     serialised by the product row lock can commit out of timestamp order.
--   * product_id is ON DELETE RESTRICT — a product with history is deactivated, never
--     deleted, so its history cannot vanish with it.
--   * actor_name snapshots who made the change; created_by is an FK that goes NULL when
--     a staff row is hard-deleted ("remove number" deletes the salespersons row), and
--     the name must outlive that.
--   * the trigger below refuses every UPDATE/DELETE except that FK action.
create table if not exists stock_movements (
    id             uuid primary key default gen_random_uuid(),
    seq            bigint generated always as identity,
    product_id     uuid not null references products(id) on delete restrict,
    location_id    uuid not null references stock_locations(id) on delete restrict,
    delta          int  not null check (delta <> 0),
    quantity_after int  not null check (quantity_after between 0 and 100000),
    reason         text not null check (reason in ('initial', 'adjustment')),
    note           text check (note is null or char_length(note) <= 200),
    created_by     uuid references salespersons(id) on delete set null,
    actor_name     text,
    created_at     timestamptz not null default now(),
    -- The balance before this change (quantity_after - delta) was a real quantity.
    constraint stock_movements_balance_check check (quantity_after - delta between 0 and 100000)
);

-- The history panel: newest first for one product.
create index if not exists stock_movements_product_idx on stock_movements (product_id, seq desc);

-- History starts consistent with today's counts: one 'initial' row per non-zero stock row.
insert into stock_movements (product_id, location_id, delta, quantity_after, reason,
                             created_by, actor_name, created_at)
select ps.product_id, ps.location_id, ps.quantity, ps.quantity, 'initial',
       ps.updated_by, sp.name, ps.updated_at
from product_stock ps
left join salespersons sp on sp.id = ps.updated_by
where ps.quantity > 0
  and not exists (select 1 from stock_movements)
order by ps.updated_at, ps.product_id;

create or replace function stock_movements_append_only()
returns trigger language plpgsql as $$
begin
    -- The single permitted change: the `on delete set null` FK action on created_by.
    if tg_op = 'UPDATE' and new.created_by is null and
       (new.id, new.seq, new.product_id, new.location_id, new.delta, new.quantity_after,
        new.reason, new.note, new.actor_name, new.created_at)
       is not distinct from
       (old.id, old.seq, old.product_id, old.location_id, old.delta, old.quantity_after,
        old.reason, old.note, old.actor_name, old.created_at) then
        return new;
    end if;
    raise exception 'stock_movements is append-only' using errcode = 'check_violation';
end;
$$;

drop trigger if exists stock_movements_append_only on stock_movements;
create trigger stock_movements_append_only before update or delete on stock_movements
    for each row execute function stock_movements_append_only();
revoke execute on function stock_movements_append_only() from public, anon, authenticated;

-- Written by the API only; readable by whoever may read stock.
alter table stock_movements enable row level security;
revoke all on stock_movements from anon, authenticated;
grant select on stock_movements to authenticated;
drop policy if exists stock_movements_select on stock_movements;
create policy stock_movements_select on stock_movements for select to authenticated
    using ((select can_view_stock()));

-- ─── 4. Totals for lists and the combo builder ───────────────────────────────
-- One row per product with the sum across locations — so a list of 200 parts reads one
-- aggregate instead of 200 x 4 stock rows. security_invoker: product_stock's own RLS.
create or replace view product_stock_totals with (security_invoker = true) as
    select product_id, sum(quantity)::int as total_quantity
    from product_stock
    group by product_id;

revoke all on product_stock_totals from anon, authenticated;
grant select on product_stock_totals to authenticated;

-- ─── 5. product_prices: the quote builder's picker needs kind/sku/specs ──────
-- New columns go LAST (create or replace view cannot reorder). Same owner-rights,
-- price-gated, security_barrier definition as 0053.
create or replace view product_prices with (security_barrier = true) as
    select id as product_id, hsn, gst_rate, base_price, name, unit, active,
           kind, sku, dimensions, material, finish
    from products
    where (select can_view_prices());

reset lock_timeout;
