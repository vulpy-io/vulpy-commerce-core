#!/usr/bin/env bash
# Dev app launcher must pin URLs to the selected environment / app env before turbo.
set -Eeuo pipefail
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
cd "$ROOT"
DEV_SERVER=scripts/dev-app-server.sh

bash -n "$DEV_SERVER"
grep -Fq 'STOREFRONT_ENV_FILE="${ROOT_DIR}/apps/storefront/.env"' "$DEV_SERVER"
grep -Fq 'MEDUSA_ENV_FILE="${ROOT_DIR}/apps/medusa-backend/.env"' "$DEV_SERVER"
grep -Fq 'export DATABASE_URI="${PAYLOAD_DATABASE_URL}"' "$DEV_SERVER"
! grep -Fq 'DATABASE_URI="${DATABASE_URI:-${PAYLOAD_DATABASE_URL}}"' "$DEV_SERVER"
grep -Fq 'export PORT="${SHOP_PORT}" MEDUSA_PORT="${API_PORT}" PORT_MEDUSA="${API_PORT}"' "$DEV_SERVER"

printf 'dev-app-server-env contract: PASS\n'
