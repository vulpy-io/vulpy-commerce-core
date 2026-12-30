---
name: vulpy-storefront-development
description: Use when Hermes must change storefront code, Payload schema, Medusa integration, checkout behavior, search, customer accounts, or other application functionality.
---

# Vulpy Storefront Development

Hermes may perform coding work in this repository, but must follow the existing architecture and validate changes in `dev` first.

## Repository boundaries

- Storefront app: `apps/storefront`.
- Medusa backend: `apps/medusa-backend` (in-process Orama product search via `productSearch`).
- Payload is embedded in the storefront, not a separate app.
- Shared data helpers: `apps/storefront/src/lib/data.ts` and `src/lib/medusa/`.
- Cart state: `CartContext` and server actions, not Redux.
- Redux is retained only for wishlist, quick view, and related legacy client state.

## Required coding skills

Load the relevant curated coding skill before implementation:

- `building-storefronts` for storefront/API integration.
- `building-with-medusa` for Medusa modules, workflows, routes, models, and business logic.
- `building-admin-dashboard-customizations` for Medusa Admin widgets and custom pages.

These coding skills supplement this project-specific skill; they do not override Vulpy environment and ownership rules.

## Standard coding workflow

1. Read `.agent/generated-context.md`.
2. Work in `dev` by default.
3. Locate and reuse the current project pattern before creating a new abstraction.
4. Keep the change focused.
5. Run the narrowest relevant test or typecheck.
6. Run broader checks when practical:

```bash
pnpm check
pnpm typecheck
pnpm test
pnpm build
```

7. Verify the affected route or API behavior.
8. List changed files and any migration or rebuild requirement.

## Critical project rules

- Use Medusa JS SDK for Medusa API requests; do not replace it with unauthenticated raw fetch calls.
- Prices are major units in this project; never divide them by 100.
- Always pass `region_id` where Medusa pricing requires it.
- Cart line items use variant IDs.
- Keep server-only cookie and SDK work in server components, server actions, or server data helpers.
- Preserve serialisable client-component boundaries.
- Medusa mutations belong in workflows, not directly in API routes.
- Payload production schema changes require committed `.js` migrations.
- Seed scripts must remain idempotent.
- Do not reintroduce mock product data.

## Live changes

Do not edit live runtime files as the primary development workflow. Implement and verify in source/dev, then use the approved deployment process. Never deploy to live without explicit approval.
