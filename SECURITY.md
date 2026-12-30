# Security

## Reporting a vulnerability

Do not open a public issue. Email the maintainers (see `COMMERCIAL-LICENSE.md`)
with a description, the affected version, and reproduction steps. We aim to
acknowledge within three business days.

## Signing secrets have no default

**No signing secret in this repository has a default value, and a production
process refuses to start without one.** `JWT_SECRET`, `COOKIE_SECRET` and
`PAYLOAD_SECRET` are read through `requireSecret()` (see
`apps/medusa-backend/src/lib/require-secret.ts` and
`apps/storefront/src/lib/require-secret.ts`), which treats `supersecret*`,
`change-me*`, `dev-*` and empty values as "not set": production throws, and
development uses a random per-boot value. The seeded Payload admin password
behaves the same way (`PAYLOAD_SEED_PASSWORD`), so an install can never come up
with a credential that is published here.

## Release boundary

The public Core edition is produced by `scripts/lib/release-export.mjs`, which
starts from an empty destination and, before copying anything, scans the exact
bytes it would publish (`scripts/lib/leak-scan.mjs` + `release/leak-rules.json`)
for host/IP/credential shapes. Any finding blocks the export. See
`.github/SECURITY-NOTES.md` for the CI trust rules that keep that gate honest.
