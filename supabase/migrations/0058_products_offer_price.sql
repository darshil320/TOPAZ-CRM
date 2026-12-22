-- Topaz CRM — 0058 · offer price, and prices on the customer QR page
--
-- Client decision (2026-12-22): a customer who scans a product sticker now sees its price
-- and GST rate, plus a "View offer" pop-up. This migration adds the one thing that needs
-- storage — the offer price. Showing prices is an API/page change (api/public_products.py
-- reads through the API's own connection; `anon` still holds NO privilege on products).
-- Customers still never see HSN, SKU, stock, location or photos.
--
-- offer_price is GST-INCLUSIVE: the final number the customer pays. That keeps it one
-- number for a set too — a set has no base price (0057) and its parts may carry different
-- GST rates, but the owner can still offer the whole set at one price. NULL = no offer set;
-- the pop-up then asks the customer to see a salesperson for today's offer.
--
-- "Lower than the regular price" is checked by the API (it needs the GST maths and, for a
-- set, the parts); the database guarantees only that an offer is a positive amount.
--
-- Writes: through the API only (0059 narrows browser writes to active/primary_media_id).
-- Reads for staff: product_prices (price-gated) now carries offer_price. The pending price
-- column lockdown (migrations_pending/0054, promote as 0060) leaves offer_price out of its
-- grant on purpose — it is a price column; staff read it through the view.
-- Idempotent.
-- ════════════════════════════════════════════════════════════════════════════

set lock_timeout = '3s';

alter table products add column if not exists offer_price numeric(12, 2);

alter table products drop constraint if exists products_offer_price_check;
alter table products add constraint products_offer_price_check
    check (offer_price is null or offer_price > 0);

comment on column products.offer_price is
    'GST-inclusive offer price shown to customers behind "View offer" on the QR page (0058). NULL = ask a salesperson.';

-- New column goes LAST (create or replace view cannot reorder). Same owner-rights,
-- price-gated, security_barrier definition as 0053/0056/0057.
create or replace view product_prices with (security_barrier = true) as
    select id as product_id, hsn, gst_rate, base_price, name, unit, active,
           kind, sku, dimensions, material, finish, set_template, offer_price
    from products
    where (select can_view_prices());

reset lock_timeout;
