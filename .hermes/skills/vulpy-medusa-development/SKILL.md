---
name: vulpy-medusa-development
description: Use when Hermes must implement or modify Vulpy Commerce backend logic, Medusa workflows, API routes, modules, authentication, integrations, or Admin extensions.
---

# Vulpy Medusa Development

Develop against the existing Vulpy Commerce Medusa architecture rather than treating Medusa as a generic Node application.

## Repository map

- Backend: `apps/medusa-backend`
- API routes: `apps/medusa-backend/src/api`
- Workflows: `apps/medusa-backend/src/workflows`
- Modules: `apps/medusa-backend/src/modules`
- Admin extensions: `apps/medusa-backend/src/admin`
- Configuration: `apps/medusa-backend/medusa-config.ts`

## Required architecture

Use:

`module/service -> workflow -> API route -> SDK consumer`

Do not place mutation business logic directly inside API handlers. Use Medusa workflows and compensating steps for multi-stage mutations.

## Project rules

- Medusa owns products, variants, pricing, inventory, customers, orders, promotions, payments, and fulfillment.
- Payload owns editorial extensions and page content; do not duplicate editorial ownership in Medusa.
- Prices are represented in major units in this project. Never divide values by 100 for display.
- Cart lines require variant IDs, not product IDs.
- Use the Medusa JS SDK for storefront and Admin requests instead of ad hoc `fetch` calls.
- Keep seed operations idempotent.
- Preserve existing payment, search, synchronization, and B2B gating behavior unless the user explicitly requests a change.

## Workflow

1. Default to `dev` and read `.agent/generated-context.md`.
2. Inspect existing modules, workflows, routes, tests, and SDK consumers before adding code.
3. Implement the smallest coherent change.
4. Add or update focused tests.
5. Run the narrowest relevant test and typecheck commands.
6. Verify the consuming storefront or Admin behavior when applicable.

Never deploy or mutate live data without explicit approval.
