# Medusa → Payload `productContent` sync — verified contract

Verified 2026-09-16 by reading the code, not the docs. Load this before changing
sync behavior, answering ownership/due-diligence questions, or debugging
"editorial didn't update on the PDP".

## Component map (all paths in `apps/medusa-backend/src`)

| Piece | Path | Role |
|---|---|---|
| Module service | `modules/payloadSync/service.ts` | HTTP client + find/upsert/delete |
| Bulk fallback | `modules/payloadSync/bulk-sync.ts` | paginated all-products / all-categories |
| Suppression guard | `modules/payloadSync/suppress.ts` | module-level boolean flag |
| Workflows | `workflows/sync-product-content.ts`, `sync-category-content.ts` | event → step |
| Subscribers | `subscribers/products.ts`, `subscribers/categories.ts` | Medusa events → workflow |
| CLI entry | `scripts/sync-products-to-payload.ts`, `sync-categories-to-payload.ts` | `medusa exec` |

Subscribed events: `product.created|updated|deleted`,
`product-category.created|updated|deleted`.

## End-to-end propagation trace

1. Medusa emits a product/category event.
2. Subscriber checks `isPayloadSyncSuppressed()` → if set, logs
   `status=skip reason=deferred_bulk_sync` and returns.
3. Subscriber runs the workflow with `source: "product-subscriber"` /
   `"category-subscriber"` (bulk path uses `bulk-sync` / `bulk-sync-script`).
4. Workflow step guards, then for deletes calls `deleteByMedusaProductId`; for
   upserts `retrieveProduct(id, { withDeleted: true })` and requires **both**
   `handle` and `title` (else `status=skip reason=missing_product_fields`).
5. `upsertProductContent` resolves the existing doc by `medusaProductId` first,
   falling back to `handle`. **PATCH** if found, **POST** if not. Writes
   `medusaProductId`, `handle`, `title`, `lastSyncedAt`, `lastSyncStatus`,
   `lastSyncSource`. Payload owns the rest of the record.
6. Payload `afterChange` → `revalidateProductContent` →
   `revalidatePath('/products/<handle>')` (see
   `apps/storefront/src/hooks/revalidateCollection.ts`).
7. PDP fetches both stores in parallel —
   `Promise.all([getProductByHandle(handle, region.id), getProductContentByHandle(handle)])`
   — and overlays `shortDescriptionOverride` / `longDescriptionOverride` /
   `blocks` on the Medusa product.

Category variant: `revalidateCategoryContent` uses
`getCategoryContentPath(handle, kind, route)`; `kind === "selection"` also
`revalidateTag("selection-routes")` + `/selection/<handle>`.

## Field-level ownership inside the shared record

`apps/storefront/src/collections/ProductContent.ts`:

- **Medusa-owned**: `medusaProductId` (required/unique/index/readOnly),
  `handle` (required/unique/index/readOnly), `title` (required/readOnly).
- **Payload-owned**: `shortDescription`, `longDescription`, `productPageBlocksField`, `seoFields`.
- **Audit**: `lastSyncedAt`, `lastSyncStatus`, `lastSyncSource` (all readOnly).
- `versions: { drafts: true }`; `access` = `publicRead` / `adminOnly` for CUD.

**Critical nuance — ownership is a UI convention, not a schema constraint.**
`readOnly` is an *admin-panel* affordance. Nothing at the API layer prevents a
PATCH (with the sync key or an admin token) from overwriting `title` or
`handle`. `handle` is `unique` and is the storefront's lookup key, so a bad
write there silently 404s the PDP. Do not claim the boundary is enforced — say
it is convention-enforced in admin and API-open.

## Retry + failure semantics

- Auth header auto-detect: keeps an existing `JWT ` or `users API-Key ` prefix;
  a 3-dot value is treated as a JWT (`JWT <token>`); anything else becomes
  `users API-Key <key>`. Key from `PAYLOAD_SYNC_API_KEY`.
- `PAYLOAD_URL` defaults to `http://localhost:3000` (override required from Fox).
- `PAYLOAD_SYNC_RETRY_ATTEMPTS` default **3**, `PAYLOAD_SYNC_RETRY_DELAY_MS`
  default **500**, backoff is **linear** (`delay * attempt`).
- `NON_RETRYABLE_STATUSES = {400,401,403,404,409,422}`, also matched against the
  error message via regex. Non-retryable throws straight through.
- `PAYLOAD_SYNC_ALERT_THRESHOLD` default **5** consecutive failures → logs
  `status=alert reason=consecutive_failures`.

### Fail-quiet paths (know these before claiming a sync "succeeded")

- **No API key → skip, not error.** Workflow logs `status=skip
  reason=missing_api_key` and returns `{ status: "missing" }` **without
  throwing**. Bulk sync returns `{ processed: 0, errors: 0 }`. A green run can
  mean nothing was synced.
- **Subscribers swallow failures.** `subscribers/products.ts` and
  `categories.ts` wrap the workflow in try/catch and only `logger.error(...)` —
  they never rethrow. A failed sync does not surface as an event-bus error.
- **`lastSyncStatus` can never record a failure.** The select offers
  `success|error`, but every write path hardcodes `"success"`. `"error"` is
  unreachable — the field cannot distinguish healthy from broken.
- **Alert counter is process-local.** `consecutiveSyncFailures` is module-scope
  in `workflows/sync-product-content.ts`, so it resets per process and is not
  shared across workers. Threshold alerting is unreliable by construction.

## Recovery model

- **No DLQ, no event replay, no drift/reconciliation job** (searched:
  `reconcile|replay|backfill|drift` finds nothing in the sync path). Dropped
  events are simply lost.
- Recovery is **catch-up by full backfill**:
  `medusa exec ./src/scripts/sync-products-to-payload.ts` (paginated,
  `PAGE_SIZE = 100`, per-id try/catch counting `processed`/`errors`).
- Upserts are **idempotent** — keyed find-then-write, so re-running converges.
  This is the honest answer to "is it idempotent": yes for re-run convergence,
  no for exactly-once event delivery.

## Edition gating — the whole mirror is Pro

`release/stubs/core/medusa-backend/modules/payloadSync/suppress.ts` returns
`isPayloadSyncSuppressed(): true` **unconditionally** on Core, and the other
stub files neuter the service. `scripts/vulpy-install.sh` comments the seed step
as "Pro editorial sync … the commands are no-ops on Core where the module is
stubbed". **State the edition before describing this feature** — any ownership
answer is edition-dependent.

## Open question (verify before asserting)

`suppressPayloadSync()` / `resumePayloadSync()` have **no caller in the app
tree** — a repo-wide grep matches only the definitions and the Core stub. The
guard is wired into both subscribers, but nothing visible calls it, so the
`deferred_bulk_sync` branch may be unreachable outside Pro-only files. Confirm
in the Pro tree before calling it live behavior.

## Upgrade strategy (answers the "will this stay maintainable" question)

- `vulpy-application.json` maps `upgrade` → `pnpm vulpy install` — "No separate
  upgrade script; install is idempotent" (`docs/app-contract.md`).
- `environments.independentVersions = false`, `independentPlacement = false` —
  all environments share one checkout; they cannot diverge in version.
- Per-edition divergence is file **stubbing** driven by
  `release/release-map.json` (+ `release/stubs/**`), not branching logic.
