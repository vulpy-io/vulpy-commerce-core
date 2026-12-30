#!/usr/bin/env bash
set -Eeuo pipefail
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
cd "$ROOT"

line_of() { grep -nF "$2" "$1" | head -1 | cut -d: -f1; }
INSTALL=scripts/vulpy-install.sh
ROLLOUT=deploy/cloud/cloud-store-rollout.sh
INIT=apps/storefront/src/scripts/init-payload-schema.ts
CORE=apps/storefront/src/scripts/init-payload-schema-core.ts
MIGRATE=apps/storefront/scripts/run-payload-migrate.mjs

bash -n "$INSTALL" "$ROLLOUT"
node --check "$MIGRATE"

for path in "$INIT" "$CORE" "$MIGRATE"; do
  [[ -s "$path" ]] || { echo "missing Payload setup component: $path" >&2; exit 1; }
done

grep -q 'pushSchema' "$CORE"
grep -q 'existingTables.length > 0' "$CORE"
grep -q 'Refusing non-interactive Payload schema initialization' "$CORE"
grep -q 'hasDataLoss' "$CORE"

line_of() { grep -nF "$2" "$1" | head -1 | cut -d: -f1; }
DB=$(line_of "$INSTALL" 'scripts/init-payload-db.sh')
SCHEMA=$(line_of "$INSTALL" 'init-payload-schema.ts')
MIGRATE_LINE=$(line_of "$INSTALL" 'payload:migrate')
MEDUSA=$(line_of "$INSTALL" 'medusa db:migrate')
SEED=$(line_of "$INSTALL" 'seed:demo')
DEV_UP=$(line_of "$INSTALL" 'scripts/vulpy.sh" dev up')
ROLLOUT_PREFLIGHT=$(line_of "$ROLLOUT" 'Pro source lacks non-interactive Payload schema initialization')
ROLLOUT_BOOTSTRAP=$(line_of "$ROLLOUT" 'bash "${CODE_DIR}/scripts/vulpy-bootstrap-host.sh"')
for value in "$DB" "$SCHEMA" "$MIGRATE_LINE" "$MEDUSA" "$SEED" "$DEV_UP" "$ROLLOUT_PREFLIGHT" "$ROLLOUT_BOOTSTRAP"; do
  [[ "$value" =~ ^[0-9]+$ ]] || { echo 'installer/rollout is missing a required Payload/Medusa setup step' >&2; exit 1; }
done
(( DB < SCHEMA && SCHEMA < MIGRATE_LINE && MIGRATE_LINE < MEDUSA && MEDUSA < SEED && SEED < DEV_UP )) || {
  echo 'Payload baseline/migrations must precede Medusa seeds and dev server startup' >&2
  exit 1
}
(( ROLLOUT_PREFLIGHT < ROLLOUT_BOOTSTRAP )) || {
  echo 'cloud rollout must reject stale Pro exports before bootstrap' >&2
  exit 1
}

grep -Fq 'createRequire(require.resolve("@payloadcms/db-postgres"))("pg")' "$MIGRATE"
grep -Fq 'cannot load pg from the storefront or Payload adapter' "$MIGRATE"
grep -Fq 'failed to clear batch=-1 dev-push markers' "$MIGRATE"
grep -q 'batch: -1' "$CORE"
grep -q 'process.exit(0)' "$INIT"
! grep -q 'payload.destroy' "$INIT"
grep -q 'storefrontRoot, ".env"' "$MIGRATE"

echo 'payload-schema-init contract: PASS'
