# CLAUDE.md — Topaz Showroom Intelligence & Sales Conversion System

Project instructions for Claude Code (and any AI implementation agent) working in this
monorepo. **These instructions override default behaviour. Follow them exactly.**

---

## What this project is

A custom **Sales Conversion Engine** for Topaz Furniture (a Surat showroom), built by
**DMC Digital** (Darshil). It recognises customers at the door (with consent), remembers
every visit, answers them on WhatsApp with an AI assistant grounded on real catalog +
history, captures leads from Instagram/Facebook/Google, assigns salespeople, and surfaces
the pipeline on one dashboard.

We are currently in the **prototype phase** ([`apps/prototype/`](apps/prototype/)) — a
laptop-only face-recognition → WhatsApp-alert demo whose job is to **close the deal**. The
full phased build follows once signed.

## Document hierarchy (authoritative order)

When scope/price/design questions arise, defer in this order. The build documents live in
the sibling prospecting repo (`dmc-orchestrator/prospects/`):

1. **SOW** (`topaz-sow-v1.md`) — contractual scope. Wins on scope conflicts.
2. **Quote** (`topaz-quote-v1.md`) — binding pricing.
3. **PRD** (`topaz-prd-v2.md`) — technical spec / FR source of truth.
4. **Master Implementation Plan** (`topaz-master-implementation-plan.md`) — build order, epics, acceptance gates.
5. **Feasibility Report** — binding technical/legal constraints.

**The PRD may not expand scope beyond the SOW without a written Change Request** (SOW §11,
₹8,000/day T&M). If a task implies out-of-scope work, flag it — don't silently build it.

## Monorepo layout & phase mapping

Status here is a coarse snapshot — **`docs/DEPLOYMENT.md` is the authoritative,
currently-maintained status doc** (checkpoints, Hetzner/Vercel state, what's live vs
placeholder). Update both when a track completes.

| Folder | Phase | Status |
|---|---|---|
| `apps/prototype` | Pre-sales deal-closer | **Active** |
| `apps/edge` | 1A · M1 (entrance camera → ArcFace, USB/RTSP, no Jetson) | Built — code complete, no autostart service yet |
| `apps/api` | 1A M2/M6A · 1B M3/M4/M5 (FastAPI) | Built — deployed on Hetzner (see below) |
| `apps/dashboard` | 1A M6A · 1B M6B (Next.js) | Built — deployed on Vercel |
| `packages/shared` | shared contracts | Built |
| `infra` | Docker/deploy/Jetson provisioning | Partial — `infra/hetzner/` prod stack; no Jetson/on-prem provisioning scripts |

### Where things run (production)

- **Backend (api + Celery worker + beat + Redis) → our own Hetzner VPS** (CX22,
  Docker Compose behind Caddy TLS). Railway (`cooperative-wisdom`,
  `api-production-c6189.up.railway.app`) is **retired** — any doc still naming it
  is stale. Tooling + runbook: [`infra/hetzner/README.md`](infra/hetzner/README.md).
- **Dashboard → Vercel**, auto-deploys on push to `main` (project `topaz-crm`).
  Its `TOPAZ_API_URL` env must point at the Hetzner API domain.
- **Postgres + Auth + Storage → Supabase** (not migrated).
- **Deploying backend code:** push to `main`, then on the VPS
  `cd /opt/topaz && git pull && systemctl reload topaz` (rebuild + recreate,
  a few seconds of 502), then `bash infra/hetzner/smoke.sh`. Pushing alone does
  NOT deploy the API.
- New migrations in `supabase/migrations/` are applied separately
  (`supabase db push`) — never promote `migrations_pending/` without its README.

See [`docs/MONOREPO.md`](docs/MONOREPO.md) for the prototype→production reuse map.

### Known gaps (fix or make a deliberate call before go-live)

- `customer_assignments` claim/collaborator UI now exists (`/dashboard/walkins`,
  `/frontdesk` + the kiosk's front-desk "Assign to salesperson", and the "Assigned Team"
  section on a customer page). Adding a collaborator is owner-level or admin
  (`ca_insert`, §19-A.2). A primary salesperson still cannot self-serve a handoff.
- `coverage_requests` (primary-on-leave coverage) is schema + RLS only — no repo, task,
  or UI. Build before relying on it.
- **`supabase/migrations_pending/` holds two finished migrations that must NOT be pushed
  yet** (`0041`, `0042` — the tail of the 0040 multi-order-delivery rollout). They are
  outside `supabase/migrations/` because `supabase db push` applies everything in that
  directory and `0042` drops `deliveries.order_id`. Read that directory's README before
  promoting either; the deploy order is in `docs/DEPLOYMENT.md`.
- `conversations` table (meeting notes) is defined, RLS'd, indexed, but has **zero**
  reads/writes anywhere in the app. Either build the meeting-notes feature that was
  presumably intended, or drop the table in a migration — don't leave it silently dead.
  Dropping a table is a destructive schema change: get explicit sign-off before doing it.
- QR product tags + stock (0053): stock locations are seeded rows with no admin UI (add
  one with SQL), and stock history is the `audit_log` (`product_created/updated` with a
  per-location delta) — there is no movement ledger or transfer flow. `0054` (staff price
  column lockdown) is still in `migrations_pending/`. Stickers freeze
  `PRODUCT_QR_BASE_URL` — settle the permanent domain before printing.
- Dining table parts (0056): a combo is two linked quote/order lines and each part has its
  own SKU, price, stock and `stock_movements` ledger. **Selling does NOT deduct stock** —
  the ledger records manual counts only (`initial`/`adjustment`); per-part sales history is
  `order_items` by `product_id`. Auto-deduction needs a business call (which location, at
  order confirm vs delivery, reversal on cancel) and is a Change Request under SOW §11.
  There is also **no standalone invoice PDF** — `documents.kind='invoice_pdf'` is reserved
  but nothing renders it; "invoice" today is the order page's items card.
- Product sets (0057): a set is a `products` row with `kind='set'` whose parts are rows in
  `product_components` — any existing non-set product, no nesting. A set owns no price or
  stock (price = sum of parts, availability = scarcest part, derived live). A product's QR
  code never changes on edit or on conversion to a set (DB trigger + not an editable
  column, both tested). Sets have no standalone stock, so nothing is deducted for them
  either; quoting a dining set expands to the 0056 combo, a custom set to plain lines.
  Browser writes to `products` are narrowed by `0059`: `authenticated` may update only `active` and
  `primary_media_id` and cannot insert — everything else goes through the API (service role), so the
  API's shape rules (dining = top + base, ≥ 2 parts, template allowlist) cannot be bypassed from
  PostgREST. A new `products` column is NOT browser-writable until a migration grants it.
  Customer QR page (`0058`, 2026-12-22 client decision): customers now see price incl. GST, the
  GST breakdown and a "View offer" pop-up (`products.offer_price`, GST-inclusive, optional; a set may
  have one). They still never see HSN, SKU, stock, location or photos (API allowlist + tests).
  `0054` is still pending; when promoted it must be numbered **`0060`** (it also grants `set_template`).
- WhatsApp inbox (0061): `customers.wa_id` is normalised by a DB trigger (`normalize_wa_id`,
  Indian mobiles as `91XXXXXXXXXX`) — never compare it raw. Unknown senders become leads with a
  `lead_messages` thread, moved to `messages` on convert; every reply shows in the bell
  (`wa_threads`, cleared per person). Failed sends keep Meta's `error_code`/`error_detail`.
  Media arrives as a label only (`[Photo]`) — no download yet. The business number is
  `WA_PHONE_NUMBER_ID`; moving to 9687831000 with the phone app kept (coexistence) needs a Meta
  Solution Partner/Tech Provider, plus handling of `smb_message_echoes` (replies typed in the app).
- Consent withdrawal has no UI/API path yet; the DB cascade trigger
  (`cascade_on_consent_withdrawal`) purges `face_embeddings` but the Storage face-crop
  files are not purged by any app code — finish this before go-live (DPDPA risk).
  **Phase 2B widens this:** `media` rows with `entity_type='customer'` (migration 0025)
  are personal data too. Upload is gated on active `personal_data` consent
  (`api/media.py`), but withdrawal purges neither the rows nor the `media` bucket
  objects. Deliberately NOT solved with a DB cascade — SQL cannot delete Storage
  objects, and dropping the row destroys the only record of the key, leaving the
  object permanently unpurgeable. The withdrawal task must list keys →
  `storage.remove()` → delete rows, for BOTH buckets.

---

## Non-negotiable domain constraints

These come from the feasibility report and are **binding** — violating them is a defect:

1. **DPDPA consent-first (highest legal risk).** No face embedding, capture photo, or
   match may exist for anyone without prior, explicit `face_tracking` consent. In the real
   build this is a hard gate (DB FK + service check). Passive/ambient capture is unlawful.
2. **WhatsApp 24-hour window.** Free-form rich replies only inside an open customer-service
   window; outside it, only pre-approved templates. Every outbound message must route
   through one send chokepoint that branches on the window.
3. **Price/stock from live DB tool calls, never embeddings.** Embeddings discover; the DB
   answers price/stock/availability.
4. ~~**Build WhatsApp on a BSP (AiSensy), not raw Meta Cloud API**~~ — **superseded.**
   The shipped `apps/api` sends via the raw Meta Cloud API (`WA_TOKEN` System User
   token), not AiSensy. This was a deliberate pivot recorded in
   `docs/EXECUTION_PLAN.md` ADR-06 (full control over templates/webhooks; accepted the
   cost of Meta Business Verification + App Review instead of a BSP). The AiSensy
   adapter (`apps/prototype/src/notify/aisensy.py`) is kept only as a documented
   fallback if Meta verification stalls — it is not wired into `apps/api`. If this
   constraint resurfaces (e.g. a client contract requirement), it's a scope
   conversation, not a silent revert.
5. **Face recognition is a staff-assist insight tool, not an access gate** (85–95% field
   accuracy). Always expose a NEW/REPEAT/**UNCERTAIN** band; never auto-assert identity.

---

## Coding standards (this repo)

Aligned with the team's global rules. Enforce them:

- **Immutability.** Never mutate inputs in place; return new objects (see
  `Gallery.with_person`). No hidden side effects.
- **Many small, focused files.** ~200–400 lines typical, 800 max. Functions < 50 lines.
  Organise by feature/domain.
- **Explicit error handling at every boundary.** No silent failures. User-facing messages
  must be actionable (see the notifier constructors).
- **Validate external input** (webhooks, env, API responses, file content) at the boundary.
- **No hardcoded values at decision points.** Thresholds, templates, paths, recipients,
  ports → config/env, never literals in logic.
- **Import-light packages.** Heavy deps (InsightFace, OpenCV, Twilio, requests) are imported
  *lazily inside the function/branch that needs them*, never at module top of a shared
  package. This keeps the pure-logic core testable without ML deps installed. **Preserve
  this discipline** — it's why `pytest` runs anywhere.
- **Pure core, isolated from I/O.** Decision logic (matching, message copy, media URLs, web
  rendering) lives in pure functions with unit tests; I/O (camera, network, files) wraps them.

## Testing (mandatory)

- **TDD:** write the failing test first, then the minimal implementation, then refactor.
- **Target 80%+ coverage** on the logic core. Every pure module has a `tests/test_*.py`.
- The prototype's pure-logic suite must pass **without** InsightFace/OpenCV/Twilio installed:
  ```bash
  cd apps/prototype && python -m pytest tests/ -q
  ```
- Camera/ML/network paths are integration-tested manually (documented in the app README),
  not in the unit suite.
- Fix the implementation, not the test — unless the test is demonstrably wrong.

## Git & commits

- Conventional commits: `feat: …`, `fix: …`, `refactor: …`, `docs: …`, `test: …`, `chore: …`, `perf: …`, `ci: …`.
- Branch off the default branch for changes; **commit/push only when asked.**
- Never commit secrets, `.env`, the gallery, captures, or `visits.jsonl` (see `.gitignore`).
  **Biometric data must never enter version control.**

## Security

- Secrets via environment only; validate presence at startup; fail fast if missing.
- Webhooks authenticated (shared secret / signature).
- Encryption at rest for embeddings + PII in the production build; face data on-prem by default.
- Sanitise any path derived from a request (see `web._safe_capture_path`).

---

## How to run the prototype

```bash
cd apps/prototype
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python -m src.enroll --webcam --name "Hemant" --interest "7-seater sofa"
python -m src.demo        # live recognition → WhatsApp alert
python -m src.web         # live visit-log view on http://localhost:8077
python -m pytest tests/ -q
```

## When building the next phase

1. Read this file → the PRD (§6–14, your FR source) → the SOW (§3/§7, scope ceiling + acceptance).
2. Work epic-by-epic in the master plan's dependency order. One epic = migration → API →
   service → UI → tests.
3. Reuse the prototype core (`faces/matching.py`, `faces/recognizer.py`, `notify/*`, `web.py`)
   rather than re-deriving it (see `docs/MONOREPO.md`).
4. Compliance is code: the consent gate, the 24h-window branch, and "price only via tool call"
   ship as enforced checks, not afterthoughts.
5. "Done" = FRs satisfied + tests green + the relevant master-plan acceptance gate demonstrably passes.
