# Cart cookie & cross-site iframe embedding (verified 2026-09-15, demo box)

## How the cart persists

- Cookie: `_medusa_cart_id` — httpOnly, `SameSite=Lax`, `Secure` in prod, path `/`,
  7-day maxAge. Defined in `apps/storefront/src/lib/medusa/cookies.ts`
  (`setCartId` / `getCartId` / `removeCartId`).
- Set by the storefront's Next.js **server action**, NOT by Medusa. The flow:
  `src/app/actions/cart.ts` `addToCartAction` → if no cookie, `createCart(regionId)`
  POSTs to `/store/carts`, then `setCartId(cartResp.cart.id)` writes the cookie on the
  storefront response. `getEnrichedCart()` reads it back via `fetchCartAction`.
- The Medusa API never returns `Set-Cookie` on `/store/carts` — the cart id is purely
  client-state owned by the storefront response cookie.

## The cross-site iframe trap

The demo shell (`https://<tailnet-host>:4327/demo/`,
`/app/workspace/.work/fox-landing/src/pages/demo.astro` + `data/pages/vulpy/demoShell.ts`)
embeds `https://commerce-demo.vulpy.io/` in an `<iframe>` from a DIFFERENT origin.

Chrome/Safari treat a cross-site iframe's subresource POSTs as third-party. With
`SameSite=Lax`:
- The Set-Cookie on the cross-site iframe server-action POST is dropped, OR
- The cookie is not sent on subsequent cross-site requests.

So: Add-to-cart shows an optimistic +1 (client state), the real `createCart` runs and
Medusa creates a cart, but the cookie never sticks → the next `fetchCartAction` finds no
cart id → empty cart. Each visit orphans another Medusa cart.

## Fingerprint

- Top-level tab: cart persists across navigation (cookie works same-site).
- Demo iframe: +1 appears, then cart empties; Medusa `cart` table grows one orphan row
  per iframe visit with ~zero `completed_at`.

DB check on the demo box:
```bash
PGUSER=$(grep -E '^POSTGRES_USER=' /opt/vulpy/pro-demo-a19/deploy/.env | cut -d= -f2)
docker exec vulpy-demo-a18-postgres-1 psql -U "$PGUSER" -d medusa -c \
  "select count(*) filter (where completed_at is null) as open_carts, count(*) filter (where completed_at is not null) as completed from cart;"
```

## Fix

Set `SameSite=None; Secure` on the cart + auth cookies in `cookies.ts` so cross-site
iframes may send/store them (SameSite=None REQUIRES Secure — already true in prod).
Alternatives: serve the shell from the same origin as the storefront; or carry the cart
id via URL/storage for iframe contexts.

Verify inside the real iframe: add item → reload → count persists; Medusa cart rows stop
multiplying per visit.

## Notes

- The shell iframe has no `sandbox` attr and no `X-Frame-Options`/CSP frame gate on the
  storefront — embedding is not blocked at the header level, so this is purely the
  3PC/cookie behavior.
- `VULPY_WEBUI_IFRAMES` is a Hermes-WebUI concern (which surfaces Fox shows), unrelated
  to the storefront cart cookie.