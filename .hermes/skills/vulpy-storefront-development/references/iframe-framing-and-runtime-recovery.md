# Storefront and Payload iframe framing recovery

## Scope
Use this for a storefront or embedded Payload admin that renders directly but fails or appears blank inside the Fox UI/WebUI iframe. Treat the two routes as separate CSP surfaces: the storefront rule and `/admin` rule can each have independent `frame-ancestors` and `X-Frame-Options` headers.

## Diagnostic sequence
1. Probe the actual target route from the agent-accessible host endpoint; record HTTP status/body size and response `Content-Security-Policy` and `X-Frame-Options` headers. A 200 only proves the app answered, not that the iframe can embed it.
2. If the route returns 500, inspect the app logs and dependencies first (e.g. Medusa API key/config); repair that app failure before diagnosing iframe policy.
3. For embedding failure, inspect both headers. `frame-ancestors 'self'` blocks a different Fox origin. `X-Frame-Options: SAMEORIGIN` also blocks cross-origin framing and can defeat the CSP allowlist.
4. Keep self-only framing as the default. Add only explicit trusted parent origins via an environment-configured comma-separated list; reject wildcards and malformed/non-origin values. Do not relax unrelated CSP directives.
5. Apply the allowlist consistently to every required route, including `/admin` when Payload is embedded. If external ancestors are allowed, omit X-Frame-Options for that scoped route; it cannot express a multi-origin allowlist. Retain SAMEORIGIN when no external origin is configured.
6. Add focused tests for default self-only behavior, one/multiple origins, wildcard and malformed-input rejection, and omission of XFO when an external allowlist is valid. Run focused tests, typecheck, formatting, and diff checks.
7. Restart only the named dev instance through the supported lifecycle bridge, then re-fetch storefront and `/admin` headers and body. Verify the actual configured Fox origin is present and XFO absent, while the page itself remains healthy. Do not claim visual iframe success unless browser verification was possible.

## Incident pattern
A storefront can recover from a 500 after its publishable key is synchronized while Payload `/admin` remains unframeable because the admin route has a separately authored CSP and shared XFO rule. Fixing the storefront CSP alone does not fix Payload admin. After editing Next security headers, inspect both route responses after restart; Next compiles config-time environment into the active dev process.

## Safety
- Never copy or print the publishable key; verify API acceptance without exposing it.
- Treat dev-only allowlisting as scoped to dev. Do not mutate live/staging without explicit authorization.
- Preserve unrelated dirty work and do not commit/push without explicit request.
