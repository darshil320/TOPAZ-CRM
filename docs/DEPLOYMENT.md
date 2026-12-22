# Topaz CRM Phase 1 — Production Deployment Map

Single source of truth for going live. Work one track at a time, in order.
Legend: **YOU** = only Darshil can do (portals, hardware, people) · **AI** = paste the prompt from §Prompts into Claude Code · **PAIR** = you drive, AI guides live.

## Status snapshot (2026-07-07)

DONE: all Phase 1 code built + empirically verified · repo on GitHub (darshil320/TOPAZ-CRM) · Railway project `cooperative-wisdom`: api + worker + beat + Redis all Online · api public domain `api-production-c6189.up.railway.app` · Meta webhook configured + verified (GET challenge green) · WhatsApp number +91 63563 20206 REGISTERED on WABA **1506116721198796**, live phone ID **1189429440922862** (both verified against Meta Graph API 2026-07-10; old phone ID 1261681507021925 and old WABA 27846807084905593 are dead/empty). Templates on live WABA: `topaz_welcome` APPROVED, lang `en`, **NAMED params** `{{customer_name}}`/`{{advisor_name}}` + URL button; `topaz_followup` **NOT YET CREATED** (send fails until created — spec: NAMED param `{{customer_name}}`, MARKETING, lang `en`) · payment method step showed green.

REMAINING: Tracks A–G below.

> **Phase 2 / 2B status lives in [`docs/phase2/STATE.md`](phase2/STATE.md), not here.** This
> file covers the Phase-1 go-live tracks only. Current cross-phase deployment facts worth
> having in one place (2026-07-27): the repo's migration head is **`0033`** while prod and
> UAT are still at **`0020`**, so migrations `0021`–`0033` (quotes/orders/payments RLS,
> workshops, production, media, job cards, module 14's workshop staff + routing +
> transit, and `0033`'s deliveries write path) all need pushing before any Phase-2B
> feature works against a real database.
> Module 14 also adds two unsubmitted Meta templates (`transfer_assigned`, `leg_overdue`).
>
> **`0033` is a live-bug fix, not a new feature:** on any database already at `0031`,
> scheduling a delivery fails with *"new row violates row-level security policy for
> table deliveries"* and the driver PWA's "mark delivered" silently no-ops. `0031`
> removed 0026's write policies expecting a service-role delivery API that was never
> built; `0033` restores scoped browser writes (owner/admin/assigned salesperson can
> schedule, the assigned driver can complete) and moves the order-status flip + audit
> row into a SECURITY DEFINER trigger. Apply it before using the dispatch board.

### Multi-order deliveries (`0040`) — a THREE-STEP rollout, in this order

A delivery can now carry finished pieces from several orders and several customers (one
lorry, the Central Table off ORD-1 and the Sofa off ORD-2). The order of these steps is
load-bearing — doing them out of order breaks the dispatch board in production.

1. **Push `0040_multi_order_deliveries.sql`.** Purely additive and safe to apply on its
   own: `deliveries.order_id` stays NOT NULL and trigger-derived, and
   `delivery_items.received` defaults to TRUE, so the currently deployed API and dashboard
   keep working unchanged. Nothing about their behaviour changes until step 2.
2. **Deploy the API, then the dashboard.** The challan moved from the delivery to a new
   `delivery_consignments` row — one per (delivery, customer), i.e. one per challan — so
   `/api/documents/challan/{id}` now takes a **consignment** id. The GET falls back to the
   pre-0040 document key, so challans already rendered stay downloadable. API first: the
   new dashboard calls the new routes.
3. **Promote `supabase/migrations_pending/0041`, then (after a release of soak) `0042`.**
   These retire the old single-order write path and drop `deliveries.order_id`. They live
   outside `supabase/migrations/` on purpose — `supabase db push` applies everything in that
   directory, and pushing `0042` before step 2 is live would drop a column the deployed code
   still reads. See `supabase/migrations_pending/README.md` for each one's gate.

New in `0040` and worth knowing before UAT: `orders.fulfillment_status`
(`not_delivered` / `partially_delivered` / `fully_delivered`) plus the `order_fulfillment`
view. It is a SEPARATE column from `orders.status` — an order sits at `ready` while it is
part-shipped, and the pipeline enum is deliberately untouched. The dispatch board's order
picker filters on it, so a part-delivered order stays schedulable.

### Performance pass — one deploy-order rule: API before dashboard

The dashboard now calls three new routes: **`POST /api/media/urls`** (batched image signing,
`lib/media/actions.ts::getMediaUrls`), **`GET /api/workshops/staff`** (every workshop's
roster in one call, replacing one call per workshop on the admin tab) and
**`GET /api/job-cards/{source}/{id}/share`** (the Share button). Deploy the **API
first**. A dashboard live against an older API gets 404s from these and degrades visibly but
harmlessly — placeholder tiles instead of line-item/production photos, a "could not load"
banner on the admin page's staff card, and "No job card yet" from Share. Nothing breaks
permanently, no data is at risk, and it self-heals the moment the API is up.

**Job card sharing** (`JOB_CARD_SHARE_TTL_SECONDS`, default 7 days) hands out an
unauthenticated signed Storage link so the card can go to anyone — a designer, a
carpenter, the customer's family — not only to the customer and the allocated workshops.
The artifact is already designed for this (no prices, no totals — migration 0027), but it
does carry the customer's name and photos of their furniture, so the link expires, the
caller still needs write access to that customer, and **every share writes an
`audit_log` row** (`action = 'job_card_shared'`). Shorten the TTL if the client wants a
tighter window.

The other changes in that pass need no coordination: HTTP routes now share one pooled DB
connection instead of opening (and discarding) a TLS connection per request — see
`apps/api/src/database.py` and the `DB_POOL_*` settings, which have working defaults, so
there is nothing to set. If `DATABASE_URL` is ever repointed at Supabase's **transaction**
pooler (port 6543), set `DB_DISABLE_PREPARED_STATEMENT_CACHE=true` at the same time; the
deployed URL is the session pooler (5432), where the default is both safe and faster.

### Latency pass 2 (2026-12-17) — measured, not guessed

Where the time was going: the VPS (Falkenstein) is **~128ms** from the Supabase pooler
(Mumbai) and every statement is a round trip. On the VPS, a one-query API request took
**772ms**: `pool_pre_ping` (3 round trips on every checkout) + `BEGIN` + the query +
`ROLLBACK`. The dashboard's Vercel functions ran in **`iad1` (Washington)**, so every
Supabase query a page made crossed the planet to Mumbai and back.

What changed (all independent — no migration, no coordination between them):

- **`apps/dashboard/vercel.json` pins functions to `bom1`** (Mumbai, next to Supabase).
  This is the biggest dashboard win. It takes effect on the next Vercel deploy; confirm
  with `x-vercel-id: bom1::bom1::…` on a dynamic route (it was `bom1::iad1::…`). If the
  Vercel project's *Settings → Functions → Function Region* is set, that wins over the file.
- **`pool_pre_ping` removed**, replaced by an idle-gated ping: a pooled connection idle
  for `DB_PING_IDLE_SECONDS` (default 60) is health-checked with ONE round trip before
  reuse; a recently used one is handed out untouched. A dead socket is replaced
  transparently (tested against the real pooler).
- **`get_api_read_session()`** (AUTOCOMMIT, one round trip per statement) now backs the
  28 read-only routes — media URL signing, the workshop queue, transfers, stage plan,
  leads/lead notifications reads, challan/receipt/job-card URLs. Measured one-query
  request: 772ms → 144ms. `tests/test_read_session_invariant.py` fails the build if any
  of those routes ever gains a write. **A route that writes anything uses `get_api_session`.**
- **`resolve_caller` is cached** per auth uid for `CALLER_CACHE_TTL_SECONDS` (default 30,
  `0` disables). Trade-off, stated plainly: deactivating a staff member or changing their
  role takes effect on API routes within that many seconds, not instantly. The JWT is still
  verified on every call and a 403 is never cached.
- **N+1s removed**: `GET /transfers/my` loaded each run's items with its own query, and
  `GET /production/my-queue` loaded incoming transfers once per workshop (an owner has all
  of them). Both are now one query.
- **Dashboard auth**: middleware and `getSessionUser()` use `auth.getClaims()` (local
  signature check against the cached ES256 JWKS) instead of `auth.getUser()` (a network
  call to Supabase Auth on every request, including every link prefetch).
- JWKS key-set cache lifetime 300s → 3600s (a refetch was a blocking cross-continent call).

Deploy: API → `git pull && systemctl reload topaz` on the VPS (+ `smoke.sh`); dashboard →
push to `main`. Neither needs the other. New optional env vars: `DB_PING_IDLE_SECONDS`,
`CALLER_CACHE_TTL_SECONDS`.

**Caching layers (same pass, all bounded, all expiring, all with an off switch):**

| Layer | Where | Default | What it saves |
|---|---|---|---|
| Signed media URLs | API, `services/media_cache.py` | 1800s (`MEDIA_URL_CACHE_SECONDS`, clamped to half of `MEDIA_URL_TTL_SECONDS`) | A Storage sign round trip — and, because the URL is now **stable across page loads**, the phone's HTTP cache / the CDN can serve photos it already has (Storage sends ETag + Last-Modified but no Cache-Control; a fresh token per call made every URL unique, so every thumbnail was re-downloaded on every load) |
| Media rows | API, same module | 60s (`MEDIA_ROW_CACHE_SECONDS`) | The rows query. **Only settled rows** (ready + thumbnail present) — the Celery thumbnail task writes from another process and cannot invalidate this one. Role checks run on every request against the cached row |
| Production stage table | API, `production_repo.stage_defs` | 120s (`STAGE_DEFS_CACHE_SECONDS`) | One round trip on every stage write, the workshop queue and routing. Static config; changes by migration |
| Caller (auth uid → role) | API, `authz.resolve_caller` | 30s (`CALLER_CACHE_TTL_SECONDS`) | One round trip per API request |
| Per-user media URLs | Dashboard, `lib/media/urlCache.ts` | 10 min, 2000 entries | The whole Vercel → API hop on repeat views. **Keyed by user** so one person's answer is never served to another |

Measured on the VPS against production data, 25 product photos through the real
`/media/urls` route: **1841ms cold → 1ms warm**, 630ms with only the caller cached.

Deliberately **not** cached: the public product page behind the QR stickers (its contract
is "edits show on the very next scan", and a browser can flip `products.active` without
touching the API, so the API cannot invalidate it) — it only got the cheap read session.
Next's client router cache (`experimental.staleTimes.dynamic`) is also left at its default:
several mutation paths (`quotes/shareActions`, lead audio, media) do not `revalidatePath`,
so a non-zero value could show stale state after navigating back.

All API caches are per process (one uvicorn worker today); if the API is ever run with
`--workers N`, each worker holds its own and the TTL is the only invalidation.

New skeletons (`loading.tsx`) for `/workshop`, `/delivery`, `/transit`, `/frontdesk` — they
wait on the API/database and previously showed nothing on tap. The always-on Realtime
websocket the shell opens on every screen now waits for browser idle instead of
competing with first paint. (Aside, not changed: it subscribes to `public.visits`, which
is not in the `supabase_realtime` publication, so visit alerts never arrive on it.)

**Still on the table (infra, not code):** the API's floor is the 128ms-per-statement
distance to Mumbai. A host in Singapore or India would cut every API call by half or
more. Hetzner Cloud has a Singapore location; that is a server move + DNS + the Meta
webhook URL staying the same domain — a deliberate call, not a drive-by change.

### Order cancellation mid-production — API before dashboard, no migration

Cancelling was legal **only from `confirmed`**, and the `0024` denorm trigger flips an
order to `in_production` on its first production event — so once a workshop touched the
job, cancellation was locked out permanently and a customer who pulled out mid-build
could not be recorded at all. `ALLOWED_TRANSITIONS` now permits `cancelled` from
**`confirmed`, `in_production` and `ready`** (`services/order_status.py`).

It deliberately stops at `delivered`. Undoing a delivered sale is a **return** — goods
coming back, a credit note, a restocking decision — and nothing in this schema models
that; flipping the status would assert the furniture is not with the customer when it is.
If the client needs returns, that is a scope conversation (SOW §11), not a status value.

Three behaviours to know before UAT:

- **Cancelling stands production down in the same transaction**: open route legs →
  `cancelled`, active workshop assignments → inactive, unfinished `order_item_stage_plan`
  rows → `skipped` (with `planned_days`/`due_at` cleared, which is what actually silences
  the reminder scan). Without this the workshop keeps getting WhatsApp stage reminders for
  a cancelled piece.
- **Two hard blockers, both returning 409 with the action that clears them**: items in
  transit between workshops, and items loaded on a delivery run that has not completed.
  There is no honest way to cancel an order whose custody is in the air.
- **Money is reported, never erased.** Payments are immutable by trigger (0016), so
  cancelling cannot delete a receipt. The new `GET /api/orders/{id}/cancellation-preview`
  returns the amount already collected so the confirm dialog can say a refund is owed
  *before* the operator commits; record the refund as a `kind='refund'` payment as usual.

New route, so **API before dashboard** — an older API 404s the preview and the dialog
shows the error instead of the figures. No migration and no schema change.

### Read-path indexes (`0043`) — push any time, no deploy coupling

`0043_read_path_indexes.sql` is pure performance: `create extension pg_trgm` plus indexes,
every statement `if not exists`. No schema, policy or data change, nothing in the app
depends on it having run, and re-running it is a no-op. Safe to push on its own, before or
after any of the steps above.

What it fixes, all of it measured off the actual read paths:

- `audit_log` had **no index at all**, so the "Order Timeline" card sequentially scanned an
  append-only table that only grows.
- The orders and quotations lists sort by `created_at desc` with no index — every page,
  including page 1, sorted the whole table to return 25 rows.
- The list search box does `ilike '%term%'`, which no btree index can serve. `pg_trgm` GIN
  indexes on `customers.name/phone/wa_id`, `orders.order_no` and `quotations.quote_no`
  replace three sequential scans per search.
- Photo reads filter on `status = 'ready'`, which the existing `media_entity_idx` (0025)
  does not cover.

It lands **ahead of** `migrations_pending/0041`/`0042`, so promoting those later is an
out-of-order push (`supabase db push` may need `--include-all`). That is inherent to
holding them back and nothing in `0043` touches what they change.

### RLS InitPlan hoisting (`0044`) — push any time, but read this first

`0044_rls_initplan_hoisting.sql` rewrites the RLS policies on the customer / quote /
order / payment read surface so the helper functions are evaluated **once per statement**
instead of **once per row**. `is_owner()` and `is_role(...)` become `(select is_owner())`,
and `is_assigned_to_customer(col)` becomes
`col in (select my_assigned_customer_ids())` — a new parameterless helper added by the
same migration. Measured on a 2 000-order table with the caller assigned to 300 of them:
**36.8 ms → 0.9 ms, same 300 rows** (~39x). Every list in the dashboard was paying this.

**It must not change who can see what, and that is tested, not asserted.**
`apps/api/tests/test_rls_initplan_equivalence.py` evaluates the old predicate and the new
one over every row of every rewritten table, for seven personas (owner, assigned
salesperson, unrelated salesperson, accounts, workshop_manager, a JWT with no staff row,
and no claims at all) and requires the admitted id sets to be **identical** — 115 cases.
It also asserts the plan really does hoist, and that the fixture contains rows the
assigned salesperson cannot see, so the equivalence checks cannot pass vacuously. If any
of that goes red, the migration is wrong. The pre-existing `test_rls.py` /
`test_rls_phase2a.py` suites are unchanged, by design.

Only scanned tables were rewritten. The workshop, routing, stage-plan, transfer and
**delivery** policies are deliberately untouched: they are read by primary key, and the
delivery ones are already being rewritten by the pending `0041`/`0042`. So
`is_assigned_to_customer()` still exists and is still used — do not delete it.

Safe to push before or after the API/dashboard deploy: no application code references
`my_assigned_customer_ids()`, and the policies keep their names and their meaning.

**Ops step, unchanged from `0037`:** sync the challan counter with their paper book before
the first challan is generated, or the app starts at `T.F 1` and duplicates numbers they
have already issued by hand:

```sql
insert into doc_series (series, fiscal_year, last_no) values ('CHL', 'ALL', 66)
on conflict (series, fiscal_year) do update set last_no = excluded.last_no;
```

### Prod catch-up + `0041` promoted (2026-10-25)

Prod was found behind the repo: `0040` applied but unrecorded, `0043`/`0044`/`0045` never
applied (deployed code already read `0045`'s `reminder_count`, so stage reminders were
failing). All were applied (`psql -1`, then `supabase migration repair`), followed by
`0051`, `0052` and the promoted `0041` (old per-order `schedule_delivery` signature, the
`deliveries_insert`/`delivery_items_insert` policies and the browser INSERT grants are
gone; `test_deliveries_0041.py`). Prod head: 0052 with 0041 recorded out of order.
**`0042` is still held** — irreversible; give 0041 at least one release to soak.

### Telecaller role (`0051`) — migration first, then API + dashboard

`0051_telecaller_role.sql` only adds `telecaller` to `salespersons_role_check`. A
telecaller may edit any lead's fields and add call recordings to any lead, but delete
no lead and no recording — not even on a lead they captured. That rule lives in the
API alone (`authz.assert_can_edit_lead` / `assert_can_delete_lead`); `leads_update`
is deliberately **not** widened, since the dashboard never writes `leads` directly and
a wider policy would let a telecaller's JWT rewrite `created_by`/`status` on any lead
through PostgREST. Proven by `apps/api/tests/test_rls_telecaller.py` (RLS stays narrow)
and the lead route tests (API gate).

Order: **push `0051` before** the API/dashboard deploy — the dashboard's "Add staff" form
offers the role, and an insert without the widened check constraint fails. Additive,
safe to push early: no existing row or policy meaning changes for any other role.

### Super admin / admin / front desk (`0052`) — migration first, then API, then dashboard

`0052_super_admin_front_desk.sql` changes who may do what:

- **`super_admin`** — every owner power. `is_owner()` now means owner-LEVEL (owner or
  super_admin), so every existing owner rule covers it. Only a super_admin may add,
  change or remove a super_admin row (trigger `salespersons_protect_super_admin`).
- **`admin`** — sees and searches everything an owner sees (new `can_view_all()` on the
  customer surface: customers, visits, threads, pipeline, alerts, audit log, staff list)
  and may edit, but removes nothing: a RESTRICTIVE "admin never deletes" policy per table,
  and the API refuses admin every delete / deactivate / retire / cancel
  (`authz.assert_may_remove`). Soft deletes done as UPDATEs (quote → expired, order →
  cancelled, product/workshop/roster/route template → inactive) are refused to an admin
  JWT by the `refuse_admin_removal` trigger. Staff management, consent withdrawal,
  assignment deactivation, the AI/mute toggles and `customers.consent_id` stay
  owner-level; a staff JWT can no longer insert a `face_tracking` consent.
- **`front_desk`** — assigns walk-ins and prepares quotations:
  - **Kiosk:** when a front desk manager (or owner/admin) is signed in on the kiosk
    device, the form offers "Assign to salesperson"; the new walk-in goes straight to that
    salesperson (primary assignment). Left blank — or with nobody signed in — it lands in
    every salesperson's walk-in queue exactly as before.
  - **`/frontdesk` board:** every unclaimed walk-in with an "Assign to…" picker
    (`POST /api/frontdesk/walkins/{id}/assign`; refuses claimed customers and withdrawn
    consent), plus a shortcut to New Quotation.
  - **Quotations on behalf:** `quotations.prepared_by` = desk, `created_by` = the
    salesperson, who is added to the customer (primary if unclaimed, else collaborator)
    so they can see it. Afterwards the desk may edit/revise/send/delete only quotations it
    prepared. It never claims, never sees WhatsApp threads or customer photos, and cannot
    create orders. Known: like accounts/admin it can read `quotations.approval_token`.
- **Walk-in queue — unchanged.** Every unclaimed walk-in is in every salesperson's queue
  and any of them may claim it (0007). Only the front desk is refused a claim (it assigns
  instead). Side fixes: a customer who withdrew consent can no longer be claimed,
  assigned or quoted-for (DPDPA), and a salesperson can re-claim a customer that was
  released back to the queue (their old inactive row is reactivated instead of failing as
  "already claimed"). The queue page now reads the `unclaimed_walkins` view, so owners
  and admins (who see every customer) no longer lose older walk-ins past 500.

Order matters: **push `0052` first** (the API reads `prepared_by` and the dashboard
embeds the new FK and the `unclaimed_walkins` view), then deploy the API
(`systemctl reload topaz`), then let Vercel deploy the dashboard. No backfill needed.

Proven by `test_rls_roles_0052.py` (RLS), `test_authz_roles_0052.py`,
`test_frontdesk_route.py`, `test_quotations_on_behalf_route.py`,
`test_walkin_empirical.py`, and the updated lead/order tests.

### Quotation Share button — API (+ worker) before dashboard, no migration

The quote page's **Share** hands out the priced PDF through the phone's share sheet (file
attached; desktop gets "Open PDF" / "Copy link"). Deliberately the PDF, not the `/q/{token}`
link — that page can approve the quote. New routes `POST|GET /api/quotations/{id}/pdf`:
POST queues the render in the **worker** (Chromium must not run in the 1GB api container),
GET returns a signed URL valid `QUOTE_SHARE_URL_TTL_S` (default 7 days). Read access: owner/
admin/accounts any quote, salesperson/telecaller their assigned customers'.

Behaviour changes to know about: editing a draft now clears `quotations.pdf_key` (the next
Share/Send re-renders), and every render writes a new uniquely-named Storage object instead
of overwriting `quotes/{no}-r{rev}.pdf`. `systemctl reload topaz` rebuilds api + worker
together; deploy it **before** the dashboard, or Share 404s against the old API.

---

### QR product tags + stock (`0053`) — migration, then API (+ worker), then dashboard; `0054` last

Products get a permanent QR sticker (8-char code, assigned by the DB, never changes),
customer-facing details, a stock status and a quantity at each of the four locations
(Bhatar Showroom, Ichhapore Showroom, Godown, Workshop — seeded rows in
`stock_locations`). Staff scan with `/scan` (ZXing-C++ WebAssembly in a Web Worker) or
the phone camera; customers' cameras open `/p/<code>`, which shows only name,
description, sizes/dimensions, material and finish.

**The customer boundary** (client's strict requirement — no price/GST/location for
customers, even via page source or direct API calls) is held by three independent layers,
each tested: `anon` has no privilege on any catalog table/view (0053 revokes Supabase's
blanket grant), the public route `GET /api/public/products/{code}` selects a column
allowlist and has a closed response model, and `/p/[code]` renders server-side
(`force-dynamic`, never cached — a cached staff render served to a customer would be the
leak). Tests: `test_rls_products_0053.py`, `test_product_public.py`,
`test_products_repo_empirical.py`.

0053 also tightens `products_select` from 0013's `using (true)` to active staff:
phone-OTP login (`signInWithOtp`, default `shouldCreateUser`) creates an auth user for
ANY number, so "authenticated" is not "staff". Other tables still on `using (true)`
(workshops, route templates, …) remain readable by such an account — turning off
Supabase Auth signups in prod (staff are provisioned by script) closes that class.

Order:
1. **Push `0053_product_qr_stock.sql`.** Additive: new columns/tables/views, existing
   products get a QR code backfilled. The deployed dashboard keeps working.
2. **Deploy the API** (`systemctl reload topaz` — rebuilds api **and worker**; the new
   `segno` dependency comes from `pyproject.toml`). Sticker PDFs render in the **worker**
   (Chromium, ~1GB) and are stored under `documents/stickers/<job>.pdf` — disposable,
   purge freely. Then **the dashboard** (Vercel). Dashboard against an old API: Products
   saves and Print 404.
3. **Before the first sticker print run, fix the QR domain.** Stickers encode
   `PRODUCT_QR_BASE_URL` (default `${DASHBOARD_URL}/p`). Printed stickers freeze it:
   moving the dashboard to another host later breaks every sticker already on furniture.
   A short permanent host (e.g. `https://tpz.in/p`) also makes a smaller, faster QR.
4. **Promote `migrations_pending/0054`** once step 2's dashboard is live — it stops
   workshop/delivery JWTs reading `products.base_price` directly (gate in that README).

The scanner self-hosts its WebAssembly decoder: `scripts/copy-zxing-wasm.mjs` copies it
to `public/zxing/` on `postinstall` and before `next build` (gitignored, cached
`immutable` via `next.config.ts`). If `/zxing/zxing_reader-<version>.wasm` 404s in
production, the build skipped that script.

### Dining table components (`0056`) — migration, then API, then dashboard

Dining bases and tops are `products` rows with a `kind` + mandatory `sku`; a combo is two
linked quote/order lines (`bundle_id`/`bundle_role`) — no combination table. Stock changes
also write an append-only ledger (`stock_movements`); `product_stock_totals` and the
`product_prices` view (new columns `kind, sku, dimensions, material, finish`) feed the
lists and the quote builder. Everything is additive and backward compatible.

1. **Push `0056_dining_components.sql`** first — the dashboard selects `products.kind/sku`
   and the API writes `stock_movements`; both fail against the old schema. Backfills one
   `initial` ledger row per non-zero stock row. Idempotent (re-run safely; proven by
   `test_the_migration_can_be_applied_twice`). It takes brief ACCESS EXCLUSIVE locks on
   `products`/`quotation_items`/`order_items` and starts with `set lock_timeout = '3s'`: if
   it times out (a quote save in flight), just run it again — off-hours is better.
2. **Deploy the API** (`git pull && systemctl reload topaz`, then `smoke.sh`). Old dashboard
   builds keep working: `kind` defaults to `standard`, `sku` is optional for standard products.
3. **Deploy the dashboard** (push to `main`).
4. **`0054` (still pending) now also grants `kind, sku, set_template`** to `authenticated`, so
   it requires 0056 + 0057 and must be promoted as **`0060_…`** (0058/0059 took the next numbers; see its header +
   the pending README). Its test
   (`test_0054_every_non_price_column_stays_readable`) fails if a products column is ever
   missing from that grant. Promote it only per its own gate.

5. **`0059_products_browser_writes_narrowed.sql`** — the browser (`authenticated`) may now UPDATE only
   `products.active` and `products.primary_media_id` and cannot INSERT; every other write goes through
   the API, which bypasses these grants (it connects as the table owner). Closes the gap where an
   owner/admin/front-desk JWT could PATCH `kind`, prices or set shape straight from PostgREST. Apply
   it BEFORE or AFTER the API/dashboard — neither depends on it, and the dashboard's only direct
   writes are those two columns. Idempotent. DELETE is deliberately untouched.

**LIVE in prod since 2026-12-22:** `0058` + `0059` applied through the API container (dry-run first, `schema_migrations`
rows in the same transaction; 245 products, none with an offer yet), API reloaded (`c75fecf`), Vercel `topaz-crm`
deployed. Verified live: public route returns price/GST/offer, no HSN/SKU/stock/location/photo keys; a set with a
deactivated part shows "Price on request"; in-container public read ~180 ms (was ~280 ms).

6. **`0058_products_offer_price.sql`** — adds `products.offer_price` (GST-inclusive, optional, > 0; a set
   may carry one) and appends it to `product_prices`. Ship order: **0058 → API → dashboard** (the new API
   selects `offer_price`, so it 500s on the public QR route without the column; the dashboard reads it
   through `product_prices`). From this release customers who scan a sticker see the price incl. GST,
   the `₹base + n% GST` breakdown and a "View offer" sheet (offer price + saving, or "ask the nearest
   salesperson" when none is set). Still never HSN, SKU, stock, location or photos. The public read is
   now ONE SQL statement (product + parts via `json_agg`) instead of two (~130 ms less per scan).

Guarantees worth knowing: a part cannot change type while a combo line uses it
(`products_guard_kind`, also checked in the API); the ledger is append-only
(`stock_movements_append_only` trigger), keeps history when a product is deactivated
(`on delete restrict` — products with history cannot be hard-deleted) and snapshots the
actor's name so history survives a staff removal; a PUT that omits `kind`/`sku` (old tab)
keeps the part's current values.

Config: `DINING_LOW_STOCK_THRESHOLD` (API, default 2) — a dining part's stock status follows
its total quantity (`made_to_order` is never overridden). Mirror: `LOW_STOCK_THRESHOLD`
in `apps/dashboard/src/lib/products/types.ts` (colour cues only).
Tests: `test_bundles.py`, `test_stock_ledger.py`, `test_products_route.py`,
`test_quotations_bundles_route.py`, `test_quote_html_bundles.py`, `test_dining_0056_empirical.py`.

**Not in 0056 (deliberate — see CLAUDE.md "Known gaps"):** selling a combo does NOT yet
deduct stock; there is no standalone invoice PDF (the quotation PDF and the order page's
items card show the base / top / combined breakdown).

---

## TRACK A — Railway env vars: replace every placeholder (YOU · ~30 min)

Placeholders still live: `DATABASE_URL`, `WA_TOKEN`, `WA_APP_SECRET` (missing), `SUPABASE_SERVICE_ROLE_KEY`, `DASHBOARD_API_KEY`, `EDGE_API_KEY`, `DASHBOARD_URL`. Nothing works until these are real.

### A1. Generate the two internal keys (2 min)
Terminal on your Mac:
```bash
openssl rand -hex 32   # run once → this is DASHBOARD_API_KEY
openssl rand -hex 32   # run again → this is EDGE_API_KEY
```
Save both in your password manager. Never paste into any chat.

### A2. Get the real DATABASE_URL (5 min)
1. supabase.com → your Topaz project → **Settings → Database**
2. Section **Connection string** → tab **URI** → dropdown **Session pooler** (NOT direct, NOT transaction pooler)
3. Copy. It looks like: `postgresql://postgres.abcdefgh:[PASSWORD]@aws-0-ap-south-1.pooler.supabase.com:5432/postgres`
4. Replace `[PASSWORD]` with your DB password (Settings → Database → Reset database password if lost)
5. **Change prefix** `postgresql://` → `postgresql+asyncpg://` (asyncpg driver requirement)

### A3. Get the permanent WA_TOKEN (10 min) — CRITICAL
If your current token came from the App Dashboard "temporary access token" box, it dies in 24h. You need a **System User permanent token**:
1. business.facebook.com → **Settings (gear) → Users → System users**
2. **Add** → name `topaz-crm-server` → role **Admin** → create
3. **Add assets** → Apps → select your app → Full control; also assign the "Topaz furniture" WABA if listed
4. **Generate new token** → select your app → expiry **Never** → permissions: check `whatsapp_business_messaging` + `whatsapp_business_management` → Generate
5. Copy once (never shown again) → password manager

### A4. Get WA_APP_SECRET (2 min)
developers.facebook.com → your app → **App settings → Basic** → **App secret → Show**. Without this, webhook POSTs return 503 (fail-closed by design).

### A5. Get SUPABASE_SERVICE_ROLE_KEY (1 min)
Supabase → **Settings → API** → `service_role` key (the secret one, not anon).

### A6. Fill variables in Railway (10 min)
For EACH of api / worker / beat → **Variables** tab (or use Railway "Shared Variables" at environment level once, then reference):
```
DATABASE_URL                = postgresql+asyncpg://... (from A2)
WA_TOKEN                    = (from A3)
WA_APP_SECRET               = (from A4)
WA_PHONE_NUMBER_ID          = 1189429440922862
WA_WEBHOOK_VERIFY_TOKEN     = (rotate: new random string — old one was exposed in screenshots)
SUPABASE_SERVICE_ROLE_KEY   = (from A5)
DASHBOARD_API_KEY           = (first key from A1)
EDGE_API_KEY                = (second key from A1)
DASHBOARD_URL               = http://localhost:3000 for now — real value after Track D
```
Keep the already-correct ones: `REDIS_URL=${{Redis.REDIS_URL}}`, MATCH_THRESHOLD 0.45, NEW_THRESHOLD 0.30, HNSW_EF_SEARCH 40, ENROLLMENT_PENDING_WINDOW_SECONDS 120, FOLLOWUP_BATCH_SIZE 25, FOLLOWUP_STALE_DAYS 3.

**`WELCOME_FOLLOWUP_DELAY_MINUTES` must be changed to `10`** (was 120). This variable is
set explicitly in the Railway service, so it OVERRIDES the code default — editing
`config.py` alone does not change production behaviour. The welcome now goes out while
the customer is still in the showroom; the beat's `*/5` cadence makes the real delay
10–15 min.

### A7. Redeploy + verify (5 min)
1. Redeploy all three services
2. api → Deploy Logs: must show `Application startup complete`
3. worker logs: Celery banner + 7 tasks listed, no traceback
4. Because you rotated the verify token, **update Meta webhook config** (App Dashboard → WhatsApp → Configuration → Edit) with the new token, re-verify
5. Terminal:
```bash
curl "https://api-production-c6189.up.railway.app/api/whatsapp/webhook?hub.mode=subscribe&hub.verify_token=NEW_TOKEN&hub.challenge=cp1"
```
Must return `cp1`.

**✅ CHECKPOINT 1: api boots clean + webhook challenge echoes.** Stuck? → Prompt P2.

---

## TRACK B — Apply migration 0006 (YOU 10 min, or AI-assisted)

Prod DB has migrations 0001–0005; `0006_visits_captured_at.sql` never pushed.

Easiest path (SQL editor):
1. Open `supabase/migrations/0006_visits_captured_at.sql` in your editor, copy contents
2. Supabase → **SQL Editor** → New query → paste → **Run**
3. Verify: Table editor → `visits` → column `captured_at` exists

CLI alternative: `supabase link --project-ref <ref>` then `supabase db push` (pushes any unapplied). AI help → Prompt P1.

**✅ CHECKPOINT 2: `visits.captured_at` column exists in prod.**

---

## TRACK C — WhatsApp: from registered to messaging (YOU · ~45 min + template approval wait)

### C1. Subscribe webhooks toggle (2 min)
App Dashboard → the Production setup screen where you registered → "Topaz furniture" card → **Subscribe webhooks** toggle ON (it was OFF in your screenshot). Without it, inbound messages never reach the server.

### C2. Two-step PIN (2 min)
WhatsApp Manager → Phone numbers → +91 63563 20206 → Settings → **Two-step verification** → set 6-digit PIN → save in password manager. (If registration already forced one, just record it.)

### C3. Inbound test (5 min) — proves the whole receive path
1. From your personal phone, WhatsApp a message ("test inbound") to +91 63563 20206
2. Railway → api → Deploy Logs: expect a webhook POST line, no 401/503
3. worker logs: inbound processing (customer created / message stored)
4. Supabase → Table editor → `messages`: your text is there
Fail modes: 503 = WA_APP_SECRET wrong · nothing arrives = C1 toggle off or webhook fields missing `messages`.

### C4. Outbound + status test (5 min)
Reply from the system (via API or once dashboard is live). Confirm: message arrives on your phone; `statuses` webhook updates the row sent→delivered→read. Guided version → Prompt P5.

### C5. Message templates (15 min to submit; approval minutes–48h)
WhatsApp Manager → **Message templates** → Create:
- Name `topaz_welcome` · Category **Utility** · Language English (create Gujarati twin later)
- Body: `Hello {{1}}, thank you for visiting Topaz Furniture! We're delighted to help you furnish your space. Your advisor {{2}} will assist you personally. Reply here anytime.`
- Submit. Repeat for a follow-up template if you want cadence messages outside the 24h window from day one.
- Register the approved names/text in `apps/api/src/services/templates.py` → Prompt P6.

### C6. Business verification (start now, runs in background — days)
business.facebook.com → Security Centre → **Start verification** (GST certificate / registration docs). Unverified = display-name limits + low messaging tier; verification unlocks scale. Not blocking for pilot.

**✅ CHECKPOINT 3: inbound message lands in `messages` table + outbound reaches your phone with status updates.**

---

## TRACK D — Dashboard deploy to Vercel (YOU · ~45 min)

### D1. Import (5 min)
vercel.com → **Add New → Project** → Import `darshil320/TOPAZ-CRM` → **Root Directory: `apps/dashboard`** → Framework auto-detects Next.js.

### D2. Env vars (5 min) — before first deploy
```
NEXT_PUBLIC_SUPABASE_URL      = https://<ref>.supabase.co        (Supabase → Settings → API)
NEXT_PUBLIC_SUPABASE_ANON_KEY = (anon public key, same page)
TOPAZ_API_URL                 = https://api-production-c6189.up.railway.app
DASHBOARD_API_KEY             = (same value as Railway A1)
```

### D3. Deploy → note the URL (e.g. `topaz-crm.vercel.app`). Custom domain like `topaz.dmcdigital.in` optional: Vercel → Domains → add + CNAME.

### D4. Close the loop (5 min)
- Railway (all 3 services): `DASHBOARD_URL` = the Vercel URL → redeploy
- Supabase → **Auth → URL Configuration**: Site URL = Vercel URL; add it to Redirect URLs

### D5. Phone-OTP login needs an SMS provider (15 min)
Supabase → **Auth → Providers → Phone** → enable → choose Twilio (Account SID, Auth token, From/Messaging Service SID — twilio.com signup, ~₹0.5–1/SMS) → save.
No Twilio yet? **Auth → Phone → Test OTPs**: add your + Hemant's numbers with a fixed code — works for pilot, replace before real staff onboarding.

### D6. Smoke test
Open Vercel URL on your phone → login via OTP → customers list renders → open a customer → thread loads. Errors → Prompt P3 with the exact message.

**✅ CHECKPOINT 4: login from a phone works, data renders.**

---

## TRACK E — Hardware: camera + kiosk on-site (YOU physical · AI configs · ~half day)

### E1. Shopping list (buy once)
| Item | Spec | ~Cost |
|---|---|---|
| Mini-PC (edge host) | i5 8th-gen+ / Ryzen 5, 8GB RAM, SSD, Ubuntu or Windows; refurb fine | ₹15–25K |
| Camera | Logitech C920/C925e/C930e USB (simplest) — or reuse existing CCTV if RTSP stream accessible | ₹5–8K / ₹0 |
| Kiosk tablet | Any Android 10+, 8–10", on Wi-Fi | ₹10–15K |
| UPS (recommended) | keeps mini-PC + router alive through cuts | ₹3–5K |

### E2. Bench test at YOUR office first (1–2h) — never debug on-site
1. Mini-PC: install Python 3.11+, `git clone` the repo
2. `cd apps/edge && pip install -e .` (deps incl. insightface/onnxruntime pull ~500MB first run)
3. Create `apps/edge/.env`:
```
API_URL=https://api-production-c6189.up.railway.app
API_KEY=<EDGE_API_KEY from A1>
CAMERA_SOURCE=0
CAMERA_ID=entrance-1
CONSENT_MODE=open          # bench only — attaches test token to every detection
SUPABASE_URL=https://<ref>.supabase.co
SUPABASE_SERVICE_ROLE_KEY=<from A5>
```
4. Run worker, sit in front of webcam → expect `202 accepted` POSTs in edge logs, visit rows in Supabase, salesperson alert on WhatsApp
5. Autostart service (survives reboot) → Prompt P4 generates it

**✅ CHECKPOINT 5: bench detection → visit row → WhatsApp alert, end-to-end.**

### E3. On-site install (half day at showroom)
1. Camera at entrance: height ~1.8–2.2m, facing incoming faces, avoid strong backlight from the door (face toward interior light); test angle with live preview
2. Mini-PC near it (LAN > Wi-Fi), autostart verified after a reboot
3. **Flip `CONSENT_MODE=open` → `kiosk`** — production consent seam (§19-E): camera only enrolls faces that came through kiosk consent
4. Kiosk tablet: open dashboard kiosk URL in Chrome → Add to Home screen → Android **app pinning** (Settings → Security → Pin app) so staff can't wander off
5. Walk-through with staff: enroll yourself at kiosk → walk out, walk in → REPEAT alert fires

---

## TRACK F — End-to-end integration test (PAIR · 1–2h before go-live)

Run all five flows with me live (Prompt P5): tell me "start F, flow 1" and paste log lines as they happen.

| # | Flow | Pass when |
|---|---|---|
| 1 | New walk-in | face → visit row (NEW) → salesperson WhatsApp alert < 30s |
| 2 | Kiosk enrollment | consent + customer row → face linked on next detection → welcome followup scheduled (+120 min) |
| 3 | Repeat visit | same face → REPEAT alert with name + last-visit context |
| 4 | Cadence | due followup sent by beat (free-form inside 24h window; template outside) |
| 5 | Inbound reply | customer msg → stored → AI draft → salesperson alerted |

**✅ CHECKPOINT 6: 5/5 pass → cleared for go-live.**

---

## TRACK G — Go-live & handover (YOU)

1. Training session 1: Hemant + sales staff — kiosk enrollment, reading alerts, replying from dashboard
2. Week-1 monitoring: Railway logs daily; `messages` + `visits` tables sanity; watch for template rejections
3. Backups: Supabase → Database → Backups — confirm daily backups on (PITR needs Pro plan; recommended)
4. Rotate any secret that ever appeared in a screenshot/chat (verify token done in A6; audit WA token, keys)
5. Handover sheet to Hemant: what the system does, who to call, what staff must do daily
6. Sign-off → invoice per SOW → collect the 1–2 referral names agreed at signing

---

## PROMPTS LIBRARY — paste into Claude Code (this project)

Efficiency rules: **one track per ask** · paste the exact error line, not whole logs · say the step ID (e.g. "A7 failing") · screenshots only when a UI is the problem.

**P1 — migration push**
> Track B: guide me through applying supabase/migrations/0006 to prod. I'll use [SQL editor | CLI]. Verify with me that visits.captured_at exists after.

**P2 — Railway boot debug**
> Track A step A7: api failing to start. Error line: `<paste exact line>`. Env vars set: <list names only, no values>. Diagnose + exact fix.

**P3 — Vercel deploy debug**
> Track D: dashboard deploy issue at step <D1–D6>. Error: `<exact message>`. Fix it.

**P4 — edge autostart service**
> Track E step E2.5: generate the autostart service for apps/edge on <Ubuntu systemd | Windows>. Include restart-on-crash and log file location, and tell me exactly where to put it and how to enable + verify after reboot.

**P5 — guided E2E test session**
> Track F: run me through the 5 integration flows one at a time. For each: tell me exactly what to do physically, what log/table to watch, and confirm pass/fail before the next. I'll paste what I see.

**P6 — register approved templates**
> Track C step C5: template `<name>` approved by Meta with body: `<paste final approved text>`. Register it in services/templates.py so the cadence engine can use it, and confirm which followups will use it.

**P7 — checkpoint audit**
> Verify Checkpoint <n> for me: list the exact checks, I'll run them and paste outputs, you confirm green or tell me what's broken.

---

## Dependency map

```
A (env) ──► B (migration) ──► C (WhatsApp live) ──► F (E2E) ──► G (go-live)
   │                              ▲
   └──► D (dashboard) ────────────┤
   └──► E (hardware bench ► on-site) ─┘
```
A blocks everything. B, C, D can run same day. E is independent until F needs it. F needs C + D + E-bench. Go-live needs all.

### Product sets (`0057`) — migration, then API, then dashboard

**Status: LIVE in prod since 2026-12-16** (commit `089a8bd`). `0057` was applied through the API container (dry-run first, `schema_migrations` row in the same transaction; 181 products, all `standard`, untouched), the API was reloaded and `smoke.sh` passed (the two Celery lines are the known post-reload false-negatives — `celery inspect ping` answered), and Vercel `topaz-crm` deployed the dashboard. The authenticated create/edit-a-set path was not exercised against prod.

A **set** is a parent product (`products.kind = 'set'`) made of other catalog products,
listed in `product_components (parent_id, child_id, role, quantity, sort)`. A part is ANY
existing non-set product (no nesting). `set_template` names the shape: `'dining'` = exactly a
top and a base (quoted as the 0056 combo); `NULL` = a custom set of any parts (quoted as
plain lines). A set has no price or stock of its own — price is the sum of its parts, and
availability the scarcest part, derived live. Additive and backward compatible.

1. **Push `0057_product_sets.sql`** first (the API writes `product_components`; the dashboard
   selects `products.set_template`). Idempotent (proven by `test_the_migration_can_be_applied_twice`);
   starts with `set lock_timeout = '3s'` — if it times out, run it again. It redefines
   `products_guard_kind()` as a superset of 0056's rule and appends `set_template` to
   `product_prices`. Existing products are untouched (`kind` stays `standard`).
2. **Deploy the API**, then `smoke.sh`. Old dashboard builds keep working.
3. **Deploy the dashboard** (push to `main`).

Guarantees: **a product's QR code never changes** — not on edit, not when converted to a
set (the DB trigger from 0053 refuses it; `qr_code` is not an editable column; both are
tested). A product that is a part of a set cannot become a set, and a set with parts
cannot change type until the parts are removed (the API drops them first when you change
a set back to a standard product). Browsers can read `product_components` (staff) and
write nothing; the public QR page shows each part's details only — never price, SKU,
stock or photo. Converting a stocked product to a set zeroes its stock through the
ledger. A combo line (quote/order) may now use any non-set product as its base or top.
