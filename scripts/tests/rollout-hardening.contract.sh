#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ROLLOUT="${ROOT_DIR}/deploy/cloud/cloud-store-rollout.sh"
DATA_HELPER="${ROOT_DIR}/scripts/lib/prepare-rollout-data-dirs.sh"


fail() { printf 'rollout-hardening: FAIL: %s\n' "$1" >&2; exit 1; }
for file in "${ROLLOUT}" "${DATA_HELPER}"; do
  [ -f "${file}" ] || fail "missing ${file}"
done

grep -Fq 'prepare-rollout-data-dirs.sh' "${ROLLOUT}" || fail "rollout does not prepare data roots"
grep -Fq 'vulpy_prepare_rollout_data_dirs' "${ROLLOUT}" || fail "rollout helper call missing"

for directory in postgres redis matomo-db matomo caddy caddy-config medusa-static payload-media storefront-cache; do
  grep -Fq "${directory}" "${DATA_HELPER}" || fail "data root missing: ${directory}"
done
# Only forbid recursive chown/chmod on tenant DATA roots (postgres/redis/.data),
# never the archive staging chown/chmod (STAGE) which is a legitimate new-release copy.
if grep -E 'chown[^[:cntrl:]]*-R.*(/data|\.data[^A-Za-z0-9_-]|postgres|redis|\.data/)' \
  "${ROLLOUT}" "${DATA_HELPER}" \
  && ! grep -E 'chown[^[:cntrl:]]*-R.*\$\{STAGE\}' "${ROLLOUT}" "${DATA_HELPER}" \
  || grep -E '(chown|chmod)[[:space:]]+-R[[:space:]]+.*(/data|\.data[^A-Za-z0-9_-]|postgres|redis|\.data/).*\$\{STAGE\}' \
  "${ROLLOUT}" "${DATA_HELPER}" \
  && ! grep -E '\$\{STAGE\}' "${ROLLOUT}" | grep -q chmod; then
  fail "recursive data-directory chown/chmod is forbidden"
fi
# Whitelist the only permitted recursive operations: archive STAGE initialization
# (new-release copy) — any other recursive chown/chmod in the rollout/helper is
# forbidden.
recursive_matches="$(grep -E '(chown|chmod)[[:space:]]+-R' "${ROLLOUT}" "${DATA_HELPER}" || true)"
allowed="$(printf '%s\n' "${recursive_matches}" | grep -E '\$\{STAGE\}|a\+rX "\$\{STAGE\}' || true)"
if [ "$(printf '%s\n' "${recursive_matches}" | grep -cvFf <(printf '%s\n' "${allowed}") || true)" -gt 0 ]; then
  fail "unexpected recursive chown/chmod outside archive staging"
fi
grep -Fq 'umask 0002' "${DATA_HELPER}" || fail "shared umask is not preserved"
grep -Fq 'setfacl' "${DATA_HELPER}" || fail "existing ACL support is absent"

printf 'rollout-hardening: PASS\n'
