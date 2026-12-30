# Storefront render and iframe triage

Use when the storefront is blank/500 in Fox UI or works in a direct tab but not embedded.

1. Probe the target instance's storefront root and inspect body content, not only HTTP status. A Next.js 500 may be the root cause of a blank iframe.
2. For “valid publishable key required,” test the configured `MEDUSA_PUBLISHABLE_KEY` against Medusa `/store/regions` using `x-publishable-api-key`; never print the key. If rejected, use the supported Medusa `print-publishable-key.ts write-env` script to sync a valid linked key, then restart only the named non-live instance and verify rendered storefront content.
3. Separately inspect the response CSP `frame-ancestors` and `X-Frame-Options`. `'self'` plus `SAMEORIGIN` blocks a different-origin Fox UI even when the storefront returns 200.
4. Preserve `'self'` and add only exact, explicit parent origins (scheme/host/optional port); reject wildcards and malformed origins. When an external origin is allowed by CSP `frame-ancestors`, omit `X-Frame-Options: SAMEORIGIN` on that storefront response because it conflicts with the allowlist. Keep SAMEORIGIN when no external origin is configured; leave unrelated CSP directives unchanged.
5. Set the allowlist only for the intended instance and actual Fox UI origin. Restart/recreate that instance, then verify content, exact framing headers, and running status. A key repair and an iframe-policy repair are separate gates; verify each. Never modify live unless explicitly named and approved.
