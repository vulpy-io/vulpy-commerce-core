# Payload/Next header behavior + config-change verification loop

Verified against `@payloadcms/next 3.85.1` + `next 16.2.9` (2026-09-25).

## What withPayload injects globally

`withPayload(nextConfig)` in `apps/storefront/next.config.mjs` merges a
`headers()` function that hardcodes, on `source: '/:path*'` (EVERY route —
storefront, `/api/*`, `/admin`, media):

```
Accept-CH: Sec-CH-Prefers-Color-Scheme
Critical-CH: Sec-CH-Prefers-Color-Scheme
Vary: Sec-CH-Prefers-Color-Scheme
X-Powered-By: Next.js, Payload
```

Impact:
- `Vary: Sec-CH-Prefers-Color-Scheme` splits CDN cache by color-scheme hint on
  routes that never vary by theme → cache fragmentation across the whole shop.
- `X-Powered-By: Next.js, Payload` advertises the framework stack on every reply.
- These are default Payload behavior, NOT a bug in our config.

## What is removable via next.config and what is not

- `poweredByHeader: false` in `next.config.mjs` **does** remove
  `X-Powered-By` — verified live (see loop below). Add it with a comment
  explaining that withPayload re-adds the header unless opted out.
- `Accept-CH` / `Critical-CH` / `Vary: Sec-CH-…`: the **VERIFIED removal** is
  config-level post-processing — do NOT reach for a middleware strip or a
  package patch. `withPayload`'s returned config object is a plain object:
  wrap it, override `headers()`, call the merged `wrapped.headers()`, filter
  out the Payload client-hint rule (source `/:path*` containing the trio),
  and PREPEND an `/admin/:path*`-scoped rule re-adding the trio. Proven live
  on dev (2026-09-25): storefront `/` lost `Accept-CH`/`Critical-CH`/`Vary:
  Sec-CH-…`, `/admin` kept them. Config snippet:
  ```js
  const wrapped = withPayload(nextConfig);
  async function buildHeaders() {
    const merged = await wrapped.headers();
    const filtered = merged.filter((rule) => !isClientHintRule(rule));
    return [ADMIN_CLIENT_HINT_RULE, ...filtered];
  }
  export default { ...wrapped, headers: buildHeaders };
  ```
  Pitfalls that cost time this session:
  - `buildHeaders` MUST reference `wrapped` only after `wrapped` is
    initialized (TDZ) — define `wrapped` BEFORE the function.
  - Do NOT filter `nextConfig.headers()` (the user's own config) — filter
    the **merged** `wrapped.headers()` result, which is what Payload appends
    to.
  - Middleware strip is **empirically USELESS here** (2026-09-25): built a
    strip into the prod bundle (typecheck + build green, `ƒ Proxy
    (Middleware)` in route list) and `Accept-CH`/`Critical-CH` STILL appeared
    on the served `/` response — Next applies `headers()` config at the
    response layer AFTER middleware, re-adding them. Reverted; do not ship a
    middleware strip as the fix.
  - `poweredByHeader: false` removes the `X-Powered-By` from withPayload's
    own rule, which then carries ONLY the trio — so filtering the trio works
    without collateral.
  - `pnpm patch` the package remains the heavier alternative only if the
    hints must be gone even from `/admin`.

## Security headers in the same next.config.mjs post-processing (2026-09-25)

Security headers (CSP, X-Content-Type-Options, Referrer-Policy,
X-Frame-Options, Permissions-Policy) ship in the SAME `buildHeaders()`
post-processing — one rule per scope, obeying the same withPayload merge
semantics. Pattern (see `main@83ce5b37` for the client-hint version):

- One shared `SECURITY_HEADERS` array (nosniff, strict-origin-when-cross-origin,
  `X-Frame-Options: SAMEORIGIN`, a `Permissions-Policy` denying
  camera/mic/geolocation/fullscreen/payment).
- `STOREFRONT_SECURITY_RULE` (`source: '/:path*'`) and
  `ADMIN_SECURITY_RULE` (`source: '/admin/:path*'`) each carry a distinct CSP.
- Return order: `[ADMIN_CLIENT_HINT_RULE, ADMIN_SECURITY_RULE,
  STOREFRONT_SECURITY_RULE, ...filtered]`.

CSP design lessons that survived review:

- **Build CSP origins from the SAME env the app reads** — `NEXT_PUBLIC_MATOMO_URL`
  and `NEXT_PUBLIC_GTM_ID` must be parsed into `script-src`/`img-src`/`frame-src`
  or a configured analytics host breaks the storefront under CSP.
- **`upgrade-insecure-requests` is prod-only** — over plain-HTTP dev it
  upgrades every subresource to https and the storefront stops loading
  fonts/images. Gate on `NODE_ENV === 'production'` (and note next start
  evaluates config with NODE_ENV=production).
- **Admin CSP is deliberately looser** (inline scripts/styles, `'unsafe-eval'`
  for React runtime in dev, `blob:` for Payload media) — scoped to `/admin`
  so the shop can keep a tighter policy. Leave a `TODO(strict-csp)` note;
  tightening requires a real-browser probe of hydration + admin first.
- **`next/font/google` self-hosts woff2** (no external font CSP origin needed)
  but emits a tiny inline `<script>` → `'unsafe-inline'` in `script-src`
  until a nonce/hash pass replaces it.
- **Stripe is bundled** via `@stripe/stripe-js` (no external script src) but
  Stripe Elements loads embedded iframes → keep `https://js.stripe.com` in
  `frame-src` until verified otherwise.
- **`frame-ancestors 'self'` (CSP3) + `X-Frame-Options: SAMEORIGIN`** both —
  modern browsers honor frame-ancestors, older get XFO.
- When Fox must embed storefront or Payload admin cross-origin, configure explicit comma-separated parent origins for both route policies. Omit XFO on each allowlisted route (SAMEORIGIN conflicts); keep self-only plus SAMEORIGIN when no external origin is configured. Never wildcard. See `references/iframe-framing-and-runtime-recovery.md` for the full diagnostic and runtime verification sequence.
- Verify a CSP change with the full probe loop (below) on `/`, `/shop`,
  `/checkout`, `/admin` — a CSP that 500s the storefront is worse than no CSP.

**Edge vs app level (Core-shipping fact):** `deploy/Caddyfile.*` are
REWRITTEN at release export time (see `scripts/lib/release-export.mjs`) — the
Caddyfile is install infra, NOT a surface that deterministically ships Core
users the same bytes. For Core users to benefit from a fix, put it in
`next.config.mjs` (app code). Caddy is a defense-in-depth overlay for hosted
instances only. `deploy/Caddyfile.demo` already has the delete+re-add edge
pattern (`header X-Frame-Options` with no value DELETES, then
`+Content-Security-Policy "frame-ancestors {env...}"`).

**Scope rule for this class:** `poweredByHeader: false` is a one-line point
fix — direct lane, no factory dispatch. A full client-hint removal is NOT
point-fix territory (package patch or unproven middleware work): do the
cheap verified part, then escalate A/B to the operator before broadening.
(When the operator says "точкова зміна? можеш сам" they authorize the point
edit, not an unbounded redesign.)

## Baseline headers observed on dev

`curl` on `/` and `/admin` returned `Accept-CH`, `Critical-CH`,
`Vary: rsc, next-router-state-tree, …, Accept-Encoding`, `X-Powered-By`, and
`Cache-Control: no-cache, must-revalidate`. The `no-cache` is Next's default
for dynamic (`ƒ`) routes, not a Payload artifact — fixing cache headers is the
ISR/`s-maxage` work, separate from this.

## Verification loop — bridge restart FIRST, in-container as fallback

`pnpm vulpy dev --help` inside the assistant container exits 78
("Environments are managed by a person on the server") — but that only
guards the interactive `dev` command. The **agent-cmd bridge CAN restart
dev** and is the correct way to load a changed `next.config.mjs` on the
live host instance:

```bash
pnpm vulpy agent cmd dev.restart    # exits 1/ELIFECYCLE noise but works
```

The wrapper prints `[dev] another dev lifecycle op is in progress` and
finishes with `ELIFECYCLE Command failed with exit code 1` even on success —
ignore it and confirm via the storefront log: `.tmp/dev/storefront.log`
should end with `✓ Ready in …ms`. A changed Next config is NOT picked up by
dev hot-reload; restart dev to serve the new config. (No docker.sock in the
container — never attempt `docker` directly.)

In-container prod-bundle verification (when the host dev restart is not an
option, e.g. live must not be touched):

1. Background sessions do NOT inherit `pnpm` PATH — prefix:
   `export PATH="/tmp/pnpm-bin:$PATH"` (interactive terminal has it; bg
   procs don't).
2. `cd apps/storefront && pnpm build` — validates the config. Logs may show
   `ECONNREFUSED ::1:5432` (Postgres is host-side): EXPECTED, not a failure;
   build still exits 0 because storefront routes are dynamic (`ƒ`).
3. `PORT=3210 HOSTNAME=127.0.0.1 pnpm start` (background, silent — it's a
   server). This serves the freshly built bundle on an alt port.
4. `curl -s -o /dev/null -D - http://127.0.0.1:3210/` + `/admin`,
   `grep -iE '^(HTTP|cache-control|vary|accept-ch|critical-ch|x-powered-by)'`.
5. Kill the proc. NOTE: for a config change on the REAL dev instance, prefer
   `pnpm vulpy agent cmd dev.restart` (above) so dev serves the new config;
   the in-container `next start` probe proves the built artifact, and the
   bridge-restarted host proves the live process — do both when the change
   affects served headers.