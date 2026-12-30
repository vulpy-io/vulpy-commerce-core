# Medusa → Payload editorial mirror (verified 2026-09-16)

The only cross-system write path in the stack. Verified by reading the code, not
from docs — no ownership map is published as of this date (see `docs/app-contract.md`
for the *platform* contract, which is a different thing).

Use this when asked how catalog changes propagate, who owns what, what the
idempotency/upgrade guarantees are, or before touching any sync code.

## Ownership boundary

| Domain | Owner | Path |
|---|---|---|
| Commerce truth: products, variants, prices, inventory, carts, orders, customers, regions | Medusa | `apps/medusa-backend` |
| Editorial: `productContent`, `categoryContent`, pages, globals, posts, media | Payload | `apps/storefront/src/collections`, `src/globals` |
| UI / behaviour | Storefront | `apps/storefront/src` |
| Agent actions | Hermes/Fox | skills; env lifecycle commands refuse inside the container |

**Field-level split inside the shared `productContent` record**
(`apps/storefront/src/collections/ProductContent.ts`):

- Medusa-owned, `admin: { readOnly: true }`: `medusaProductId`, `handle`, `title`
  (all `required`, `unique`, `index`)
- Payload-owned (editorial): `shortDescription`, `longDescription`,
  `productPageBlocksField`, `seoFields`
- Virtual/computed: `storefrontUrl`, `medusaAdminUrl` (`afterRead` hooks)
- Sync bookkeeping: `lastSyncedAt`, `lastSyncStatus`, `lastSyncSource`

⚠️ **The field split is a UI convention, not an API constraint.** `readOnly` only
grips the Payload admin panel. Nothing at the schema/API layer stops a PATCH with
the sync key from overwriting `title`. Never describe this boundary as enforced.

## Authentication is three planes, not one

1. Medusa admin auth
2. Payload admin auth (`publicRead` / `adminOnly` in `apps/storefront/src/access`)
3. Customer auth on Medusa (Medusa v2 paths: `/auth/{actor_type}/{provider}`, NOT `/store/auth/...`)
4. Cross-system writes: `PAYLOAD_SYNC_API_KEY`, handled in
   `modules/payloadSync/service.ts` `getAuthorizationValue()` — auto-detects a
   `JWT ` prefix, a `users API-Key ` prefix, or a 3-segment JWT, else assumes API key

Any "authentication" column that treats this as one plane is wrong.

## Propagation trace (product)

```
Medusa emits product.created | product.updated | product.deleted
  → subscribers/products.ts
      · isPayloadSyncSuppressed() → skip, reason=deferred_bulk_sync
  → workflows/sync-product-content.ts  (step "sync-product-content")
      · no PAYLOAD_SYNC_API_KEY → status=skip, returns { status: "missing" }
      · no handle or title      → status=skip, reason=missing_product_fields
      · product.deleted         → deleteByMedusaProductId()
  → modules/payloadSync/service.ts upsertProductContent()
      · findByMedusaProductId → fallback findByHandle → PATCH else POST
      · retryAttempts=3 (PAYLOAD_SYNC_RETRY_ATTEMPTS), delay = 500ms × attempt
      · NON_RETRYABLE_STATUSES = 400,401,403,404,409,422
  → Payload afterChange → hooks/revalidateCollection.ts revalidateProductContent
      · revalidatePath(`/products/${handle}`)
  → storefront products/[handle]/page.tsx
      · Promise.all([getProductByHandle (Medusa HTTP), getProductContentByHandle (Payload local API)])
      · overlays shortDescription / longDescription / blocks
```

**Category path** is the same shape: `subscribers/categories.ts` →
`syncCategoryContentWorkflow`. Guard: `medusaCategoryId` values prefixed `pseudo:`
or `selection:` are **refused** in both directions — synthetic/synthetic-derived
`categoryContent` must never be overwritten by Medusa sync.

**Bulk path:** `modules/payloadSync/bulk-sync.ts`, `PAGE_SIZE = 100`, paginated,
per-ID try/catch so one failure doesn't abort the sweep. Entry points:
`scripts/sync-products-to-payload.ts`, `scripts/sync-categories-to-payload.ts`;
`pnpm db:reseed` runs it unless `--skip-payload-sync`.

## Idempotency & recovery (state honestly)

**Holds:** upserts are keyed and find-then-write (`medusaProductId`, handle
fallback), so re-running converges. Bulk helpers dedupe IDs via `new Set(...)`.
Safe to re-run.

**Does not hold — say so:**
- Recovery is **catch-up, not replay**: nothing records which events were dropped,
  so the recovery path is a full-catalog backfill
- No dead-letter queue, no failure ledger
- No referential integrity across the boundary — the join is by ID/handle
  convention across two separate databases, so drift cannot surface as a
  constraint violation
- No reconciliation/drift-detection pass exists

## Edition gating — the mirror is Pro-only

Core ships stubs where `isPayloadSyncSuppressed()` returns `true` unconditionally
and `suppress`/`resume` are no-ops:
`release/stubs/core/medusa-backend/modules/payloadSync/`.

`scripts/vulpy-install.sh` runs `seed:demo` then the Pro editorial sync, which is
a documented no-op on Core. **Any ownership statement is edition-dependent** —
always state which edition you're describing.

## Upgrades

`docs/app-contract.md`: `upgrade` = `pnpm vulpy install` (no separate upgrade
script; install is idempotent). `environments.independentVersions = false` — all
environments share one checkout. Per-edition file substitution is driven by
`release/release-map.json`.

## Known defects (filed 2026-09-16 in the internal tracker, #212–#216)

1. **`lastSyncStatus` can never record a failure** — hardcoded `"success"` at
   `service.ts:168` (product) and `:268` (category); the `error` select option is
   unreachable. On failure the workflow logs, increments, rethrows — never writes
   back. `lastSyncedAt` only moves on success, so the record reads green during
   exactly the incident it was meant to diagnose.
2. **Failure alert is process-local** — `let consecutiveSyncFailures = 0` at
   module scope in `sync-product-content.ts:29`. Failures spread across workers
   never reach `PAYLOAD_SYNC_ALERT_THRESHOLD` (default 5); within one process it
   never resets after an outage and re-logs forever.
3. **No reconciliation path** — see recovery section.
4. **Pro with no `PAYLOAD_SYNC_API_KEY` fails silently** — returns `status:
   "missing"` as a success-shaped `StepResponse`, and bulk helpers return
   `{ processed: 0, errors: 0 }`, indistinguishable from "nothing to do".
5. **Ownership map unpublished** — `TESTING.md §3.4` only smoke-tests whether the
   *agent* knows the split; it is not a document an evaluator can read.
