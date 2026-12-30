---
name: vulpy-medusa-core
description: Help Fox operate the customer's local Medusa commerce backend safely.
---

# Vulpy Medusa Core

Use this skill for the customer's own local Medusa backend and catalog.

- Inspect the local backend and database without exposing secrets.
- Manage products, categories, options, regions, inventory, and basic orders.
- Prefer the application's existing services, workflows, and APIs.
- Use parameterized queries and existing migrations; never edit production data
  directly when a supported workflow exists.
- Run the backend unit tests and typecheck after backend changes.
- Explain migrations, resets, deletes, and seed changes before applying them.
- Keep all host, cloud, gateway, SSH, and private infrastructure details out of
  customer-facing output.

Core is local/dev operation. Production environment lifecycle belongs to the
customer-safe Pro surface, not this skill.

## Admin credential recovery

For a reported Medusa admin login problem, target `dev` unless the operator explicitly names another instance. First probe `POST /auth/user/emailpass` with the supplied credentials and record only the HTTP status plus whether a token was returned; never print the token or password. If authentication fails, use the supported shared-admin workflow from the checkout:

```bash
VULPY_ADMIN_EMAIL=... VULPY_ADMIN_PASSWORD=... NON_INTERACTIVE=1 pnpm vulpy user reset dev
```

This updates the shared admin credentials across the supported services and is the source of truth for the operation.

The reset script is intentionally host-only. Fox must not bypass its guard with direct database edits or claim the reset completed after merely changing an env file. If the host bridge/SSH path cannot execute the reset, report the exact blocker and give the operator the one-line host command; distinguish clearly between “config updated”, “reset executed”, and “login verified”. After a successful reset, repeat the same auth probe and require `200` plus a token before declaring success. Keep the response brief when the operator is frustrated: status, blocker/action, next command or verified result.
