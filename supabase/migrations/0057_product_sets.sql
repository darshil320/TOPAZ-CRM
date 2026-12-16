-- Topaz CRM — 0057 · product sets (a parent product made of other products)
--
-- Client request (2026-12-16): add a parent product that lists the products already in
-- the catalog as its parts, so a "dining set" shows the top and the base — each with its
-- own price and details — and so the idea generalises beyond dining (a sofa + ottoman
-- set, a bedroom set, …). Editing a product must never change its QR sticker.
--
-- ─── DESIGN ──────────────────────────────────────────────────────────────────
-- 1. A set is an ordinary `products` row with kind = 'set'. It keeps what every product
--    has — name, photos, description, QR code, audit — and owns neither price nor stock:
--    price is the sum of its parts' prices and availability is the scarcest part, both
--    derived from the live part rows, so they can never drift out of date.
-- 2. `set_template` names the shape. 'dining' = exactly a top and a base (quoted as the
--    0056 combo); NULL = a custom set of any parts (quoted as plain lines). New shapes
--    need no schema change.
-- 3. Parts live in `product_components`: ANY existing non-set product, with a free-text
--    role and a quantity. No nesting (a part is never a set) so price/availability is
--    one level deep and cannot loop.
-- 4. The QR code is untouched: it is assigned once on insert and products_assign_qr_code
--    (0053) refuses any change. Converting a product to a set, editing it, or adding
--    parts keeps the sticker that is already on the shelf.
-- 5. Written by the API only (one transaction with the product row and the audit entry);
--    the browser may read it and nothing else.
-- ════════════════════════════════════════════════════════════════════════════

-- Fail fast rather than stall readers behind a long transaction (ACCESS EXCLUSIVE on
-- products below). On timeout just re-run: every statement is idempotent. Apply BEFORE
-- restarting the API.
set lock_timeout = '3s';

-- ─── 1. products: the 'set' kind + its template ──────────────────────────────
alter table products add column if not exists set_template text;

alter table products drop constraint if exists products_kind_check;
alter table products add constraint products_kind_check
    check (kind in ('standard', 'dining_base', 'dining_top', 'set'));

-- A template only makes sense on a set; a slug so it is safe to key code on.
alter table products drop constraint if exists products_set_template_check;
alter table products add constraint products_set_template_check
    check (set_template is null or (kind = 'set' and set_template ~ '^[a-z][a-z_]{1,30}$'));

-- A set's price is derived from its parts, never stored: no browser or script can park a
-- stale price on one (the API also writes NULL). NOTE what the database does NOT enforce:
-- that a 'dining' set is exactly a top + a base, that a set has >= 2 parts, or that
-- set_template is a template the API knows — those live in the API (services/product_sets.py).
-- The browser can still UPDATE `products` columns (0055), so a client that bypasses the API
-- can store such a set; the quote builder refuses to expand a malformed one.
alter table products drop constraint if exists products_set_no_price;
alter table products add constraint products_set_no_price
    check (kind <> 'set' or base_price is null);

-- A set is identified by its name and QR code; only the dining PARTS need a SKU.
alter table products drop constraint if exists products_component_needs_sku;
alter table products add constraint products_component_needs_sku
    check (kind in ('standard', 'set') or sku is not null);

-- ─── 2. product_components: the parts of a set ───────────────────────────────
create table if not exists product_components (
    parent_id uuid not null references products(id) on delete cascade,
    -- A product that is some set's part cannot be hard-deleted (deactivate it instead).
    child_id  uuid not null references products(id) on delete restrict,
    role      text not null constraint product_components_role_check
                           check (char_length(role) between 1 and 40),
    quantity  int  not null default 1 constraint product_components_quantity_check
                           check (quantity between 1 and 1000),
    sort      int  not null default 0,
    primary key (parent_id, child_id),
    constraint product_components_not_self check (parent_id <> child_id)
);

-- "Which sets is this product a part of" (the product page, the kind guard below).
create index if not exists product_components_child_idx on product_components (child_id);

-- The shape rules a CHECK cannot express (they read another table's row): the parent is
-- a set, the part is not. Enforced here, not only in the API, so no future writer can
-- build a nested or non-set parent. Both rows are read FOR SHARE: a concurrent change of
-- either product's kind (products_guard_kind below) must wait for this insert to commit
-- and then sees the new component — without the lock, two transactions could each pass
-- their check and leave a set inside a set.
create or replace function product_components_guard()
returns trigger language plpgsql security definer set search_path = public as $$
begin
    if (select kind from products where id = new.parent_id for share) is distinct from 'set' then
        raise exception 'Parts can only be added to a set — this product is not a set'
            using errcode = 'check_violation';
    end if;
    if (select kind from products where id = new.child_id for share) = 'set' then
        raise exception 'A part cannot itself be a set — sets do not nest'
            using errcode = 'check_violation';
    end if;
    return new;
end;
$$;

drop trigger if exists product_components_guard on product_components;
create trigger product_components_guard before insert or update on product_components
    for each row execute function product_components_guard();
revoke execute on function product_components_guard() from public, anon, authenticated;

-- ─── 3. Kind transitions ─────────────────────────────────────────────────────
-- Superset of the 0056 rule (a product on a dining-combo line keeps its kind) plus the
-- two ways a change of kind could break a set: a part becoming a set (nesting) and a set
-- that still has parts becoming something else (orphaned parts).
create or replace function products_guard_kind()
returns trigger language plpgsql security definer set search_path = public as $$
begin
    if new.kind is distinct from old.kind and exists (
        select 1 from quotation_items where product_id = old.id and bundle_id is not null
        union all
        select 1 from order_items where product_id = old.id and bundle_id is not null
    ) then
        raise exception 'This product is used in dining-table quotations or orders'
                        ' — its type cannot be changed (deactivate it and add a new part instead)'
                        using errcode = 'check_violation';
    end if;
    if new.kind = 'set' and old.kind <> 'set'
       and exists (select 1 from product_components where child_id = old.id) then
        raise exception 'This product is a part of a set — remove it from the set before'
                        ' turning it into a set itself' using errcode = 'check_violation';
    end if;
    if old.kind = 'set' and new.kind <> 'set'
       and exists (select 1 from product_components where parent_id = old.id) then
        raise exception 'This set has parts — remove its parts before changing its type'
            using errcode = 'check_violation';
    end if;
    return new;
end;
$$;
-- (the trigger and its revoke already exist from 0056; the function body is replaced)

-- ─── 4. Browser access: staff read, nobody writes ────────────────────────────
alter table product_components enable row level security;
revoke all on product_components from anon, authenticated;
grant select on product_components to authenticated;
drop policy if exists product_components_select on product_components;
create policy product_components_select on product_components for select to authenticated
    using ((select can_view_stock()));          -- same audience as products_select (0053)

-- ─── 5. product_prices: the picker needs to know a set from a part ───────────
-- New column goes LAST (create or replace view cannot reorder). Same owner-rights,
-- price-gated, security_barrier definition as 0056.
create or replace view product_prices with (security_barrier = true) as
    select id as product_id, hsn, gst_rate, base_price, name, unit, active,
           kind, sku, dimensions, material, finish, set_template
    from products
    where (select can_view_prices());

reset lock_timeout;
