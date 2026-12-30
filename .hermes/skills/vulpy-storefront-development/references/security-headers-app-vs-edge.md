# Storefront security headers — app-level vs Caddy edge, and Core portability

Audited 2026-09-25 on dev (`curl -s -D - -o /dev/null http://host.docker.internal:3000/`).

## Current state (after the withPayload client-hint fix)

- Storefront `/` sends: `Vary: rsc, next-router-state-tree, next-router-prefetch,
  next-router-segment-prefetch, Accept-Encoding`, `Cache-Control: no-cache,
  must-revalidate` (Next default for dynamic routes), `Link` preloads. No
  `X-Powered-By`, no `Accept-CH`/`Critical-CH` on storefront (`/admin` keeps
  the trio by design — see `payload-next-withpayload-headers.md`).
- **No security headers at all** on `/` or `/admin`: CSP, `X-Frame-Options`,
  `Referrer-Policy`, `X-Content-Type-Options`, `Strict-Transport-Security`,
  `Permissions-Policy` are all ABSENT on dev.
- `deploy/Caddyfile` (live) sets only `X-Robots-Tag`; `Caddyfile.dev` /
  `Caddyfile.internal` likewise only `X-Robots-Tag`.
- `X-Robots-Tag` is driven both at the edge AND at the app layer
  (`src/lib/seo/site-noindex` via `isSiteNoindex()`).

## Core portability decision (operator: "core users should benefit too")

- `deploy/` does NOT ship to Core customers as-is: `scripts/lib/release-export.mjs`
  **rewrites** `deploy/Caddyfile.*` at export time and the files are
  checksum-gated install infra. A Caddy-only fix protects only OUR hosted
  instances — Core users never see it.
- Therefore product-facing header/security fixes belong in the **app**:
  `next.config.mjs` `headers()` (the same file/mechanism as the withPayload
  client-hint fix) or per-route `metadata.other`. That is the single portable
  home that ships in Core.
- Caddy remains the edge-hardening layer for hosted instances only.
  `deploy/Caddyfile.demo` already has the delete+re-add pattern (Caddy v2:
  a header directive with no value DELETES the header; leading `+` APPENDS):
  ```
  header X-Frame-Options
  header Content-Security-Policy
  header +Content-Security-Policy "frame-ancestors {env.DEMO_PARENT_ORIGIN}"
  ```
- **Recommended split (2026-09-25, not yet implemented — held for operator):
  add security headers in `next.config.mjs` FIRST (Core-portable), plus
  Caddy `frame-ancestors`/CSP extras per environment for hosted instances.**

## Verification notes

- Probe real headers with `curl -s -D - -o /dev/null` on the running instance
  (dev from the container: `http://host.docker.internal:3000`).
- Next's `Header[]` config type supports SET only, no DELETE — security
  headers at the app layer are additive `headers()` rules; edge delete+re-add
  lives in Caddy.
- The dev `/` HTTP 500 during this audit was a pre-existing Medusa
  publishable-key wedge (`A valid publishable key is required` in
  storefront log), NOT a header/config regression — `/health` returns 200.