# Demo site-settings prank-edit — diagnosis & restore (2026-09-17)

## Symptom

Operator: "Why the fuck our demo at https://commerce-demo.vulpy.io/ has weird meta title??"
Site `<title>` was `Tiitties`; `og:title` / `twitter:title` were `Tiitties`; the top bar
read `are Cool`.

## Root cause

The root title is NOT code — it renders from the Payload **`site-settings` global →
`siteName`** in `apps/storefront/src/app/(site)/layout.tsx` (`generateMetadata`:
`siteName.trim() || "Vulpy Commerce"`; fallback `"Vulpy Commerce"` on failures). Same
field feeds `og:title`, `twitter:title`, and the top-bar text comes from `topBarText`.

The demo box (EC2 `<demo-box-ip>`, Cloudflare → Caddy → storefront; public Pro demo,
read-only Fox but **deliberately auth-open Payload admin** with well-known shell creds)
had the global edited by a visitor/prank:
- `siteName: "Tiitties"`
- `topBarText: "are Cool"`

`updatedAt` was 2026-09-17T04:46:34Z (vs `createdAt` 2026-09-14T21:44:28Z from the
Sep-16 seed) → a post-seed edit, not a seed artifact.

## Diagnosis steps (fast)

```bash
# 1. Confirm title from public HTML
curl -s https://commerce-demo.vulpy.io/ | grep -oiE '<title>[^<]*</title>'

# 2. Read the global — public, no auth; note siteName + updatedAt
curl -s https://commerce-demo.vulpy.io/api/globals/site-settings | python3 -m json.tool

# 3. Confirm it's the shared origin, and that the string is NOT in the repo
grep -rn "Tiitties" /app/workspace   # → 0 hits = runtime data, not code
```

## Restore (Payload REST only — complies with the write-path rule; never SQL-write editorial)

Restore values from `apps/storefront/src/lib/cms/defaults.ts`
(`defaultSiteSettings`):
- `siteName: "Vulpy Commerce"`
- `topBarText: "Small-batch objects, delivered worldwide"`

```bash
# 1. Login as the demo/seed admin (creds in target box apps/storefront/.env
#    PAYLOAD_SEED_EMAIL / PAYLOAD_SEED_PASSWORD; demo shell = admin@example.com)
TOKEN=$(curl -s -X POST https://commerce-demo.vulpy.io/api/users/login \
  -H 'Content-Type: application/json' \
  -d '{"email":"admin@example.com","password":"<pwd>"}' \
  | python3 -c "import json,sys; print(json.load(sys.stdin)['token'])")

# 2. Update globals — NOTE: POST, not PATCH/PUT (PATCH → 404 "Route not found")
#    Merge semantics: send ONLY the changed fields; unspecified fields are kept.
curl -s -X POST https://commerce-demo.vulpy.io/api/globals/site-settings \
  -H "Authorization: JWT $TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"siteName":"Vulpy Commerce","topBarText":"Small-batch objects, delivered worldwide"}'
# Response: {"message":"Updated successfully.","result":{...}} — parse `result`, not `doc`.

# 3. Verify live
curl -s https://commerce-demo.vulpy.io/ | grep -oiE '<title>[^<]*</title>'
curl -s https://commerce-demo.vulpy.io/ | grep -oiE '<meta (property|name)="(og:title|twitter:title)"[^>]*>'
curl -s https://commerce-demo.vulpy.io/ | grep -oE 'Small-batch objects, delivered worldwide|Tiitties|are Cool' | sort -u
```

## Security posture (demo-specific)

- The demo Payload admin is intentionally unauthenticated-ish (well-known shell creds),
  page is `noindex` — content edits by visitors are EXPECTED surface, not a breach.
- Remediation options if it recurs / bothers the operator:
  1. Rotate the demo admin password (`admin@example.com`) — breaks the public creds.
  2. HTTP-basic-auth or Cloudflare Access just the `/admin` path in the demo Caddy
     block (keep the storefront public).
  3. Rate-limit `/api/users/login` / `/api/globals/*` writes on the demo edge.
- Don't chase "who did it" — there is no audit trail on an open demo without extra
  setup; `updatedAt` tells you WHEN, which is enough to rule out the seed.