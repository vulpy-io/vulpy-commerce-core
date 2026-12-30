#!/usr/bin/env bash
# dev-watchdog-cron.sh — in-container dev stack watchdog (no_agent cron script).
#
# Installed to /data/data/hermes/scripts/dev-watchdog.sh by the entrypoint on
# every container boot. The cron job is registered as:
#   hermes cron create "every 10m" --name dev-storefront-watchdog \
#     --no-agent --script dev-watchdog.sh --deliver local
#
# Behaviour:
#   - Silent exit 0 unless the stack should be running AND the health probe
#     fails (empty stdout = Hermes delivers nothing to the operator).
#     "Should be running" comes from .tmp/dev/desired-state (the operator's
#     last explicit decision, which survives a crash). status.json is NOT an
#     intent signal: a crashed dev server stops rewriting it, so a stale
#     status file is the crash symptom this watchdog exists to catch.
#     Installs without desired-state keep the legacy status=running gate.
#   - Probes host.docker.internal:<shop_port> — dev servers run on the HOST;
#     container-local 127.0.0.1 is always unreachable (different network ns).
#   - On dead stack: logs to .tmp/dev/watchdog-cron.log, fires dev.wake via
#     vulpy-agent-cmd.py (agent-cmd daemon detaches properly and holds).
#   - exit 0 on successful wake; exit 1 only if recovery fails (operator alert).
#
# Env overrides (for testing — safe against a live stack):
#   STATUS_FILE         path to dev status JSON   (default: .tmp/dev/status.json)
#   DESIRED_FILE        path to desired-state     (default: .tmp/dev/desired-state)
#   PROBE_URL           HTTP URL to health-check   (default: host.docker.internal:<port>/health)
#   STALE_AFTER_SECONDS boot grace: a running stack younger than this is left
#                       alone (default: 300)
#   AGENT_CMD           path to agent-cmd script   (default: scripts/vulpy-agent-cmd.py)
#   LOG_FILE            watchdog log              (default: .tmp/dev/watchdog-cron.log)
#
# Architecture note: this is Layer 2 of a two-layer watchdog:
#   Layer 1: host systemd timer (vulpy-watchdog.timer) — probes + wakes via
#            pnpm vulpy dev wake. Known weakness: wake subprocess can die
#            ~70s after start (detachment hypothesis, unconfirmed — see
#            .hermes/skills/vulpy-environment-operations references).
#   Layer 2: this cron — uses agent-cmd file-drop path which detaches reliably.

set -euo pipefail

WORKSPACE="/app/workspace"
cd "${WORKSPACE}" || exit 0

# ── Config (overridable for testing) ──────────────────────────────────────────
STATUS_FILE="${STATUS_FILE:-.tmp/dev/status.json}"
DESIRED_FILE="${DESIRED_FILE:-.tmp/dev/desired-state}"
STALE_AFTER_SECONDS="${STALE_AFTER_SECONDS:-300}"
AGENT_CMD="${AGENT_CMD:-scripts/vulpy-agent-cmd.py}"
LOG_FILE="${LOG_FILE:-.tmp/dev/watchdog-cron.log}"

# Derive shop port from status.json or fall back to 3000.
SHOP_PORT="$(python3 -c "
import json, sys
try:
    d = json.load(open('${STATUS_FILE}'))
    print(d.get('shop_port', 3000))
except Exception:
    print(3000)
" 2>/dev/null || echo 3000)"

PROBE_URL="${PROBE_URL:-http://host.docker.internal:${SHOP_PORT}/health}"

# ── Guard: operator intent × status freshness ─────────────────────────────────
# desired-state records the operator's last explicit decision and survives a
# crash. status.json does not: a dead dev server stops rewriting it, so a stale
# status file is a crash symptom, not operator intent. Act when intent=running
# and the stack is not merely still booting.
DESIRED_STATE="$(head -c 32 "${DESIRED_FILE}" 2>/dev/null | tr -d '[:space:]' || true)"
case "${DESIRED_STATE}" in running|stopped) ;; *) DESIRED_STATE="" ;; esac

STATE_INFO="$(python3 -c "
import datetime, json, sys, time
try:
    d = json.load(open('${STATUS_FILE}'))
except Exception:
    print('missing 999999'); sys.exit(0)
state = d.get('state', '') or 'missing'
age = 999999
ts = d.get('updated_at', '')
if ts:
    try:
        age = int(time.time() - datetime.datetime.fromisoformat(ts.replace('Z','+00:00')).timestamp())
    except Exception:
        pass
print(state, age)
" 2>/dev/null || echo "missing 999999")"
STATE="${STATE_INFO%% *}"
AGE="${STATE_INFO##* }"

# Explicit operator stop wins over everything.
if [ "${DESIRED_STATE}" = "stopped" ]; then
  exit 0
fi
# Legacy installs (no desired-state file): act only on a live state=running
# stack, as before.
if [ -z "${DESIRED_STATE}" ]; then
  [ "${STATE}" != "running" ] && exit 0
  [ "${AGE}" -gt "${STALE_AFTER_SECONDS}" ] && exit 0
fi
# Freshly stamped running state = still booting (Next dev cold compile can take
# minutes on a small host) — give it time before intervening.
if [ "${STATE}" = "running" ] && [ "${AGE}" -le "${STALE_AFTER_SECONDS}" ]; then
  exit 0
fi

# ── Health probe ──────────────────────────────────────────────────────────────
HTTP_CODE="$(curl -s -o /dev/null -w '%{http_code}' --max-time 8 "${PROBE_URL}" 2>/dev/null || echo "000")"
[ "${HTTP_CODE}" = "200" ] && exit 0   # healthy — stay silent

# ── Stack is dead — intervene ─────────────────────────────────────────────────
TS="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
mkdir -p "$(dirname "${LOG_FILE}")"
echo "[watchdog] ${TS} storefront down (desired=${DESIRED_STATE:-unset} state=${STATE} age=${AGE}s, ${PROBE_URL} -> ${HTTP_CODE}) — firing dev.wake via agent-cmd" | tee -a "${LOG_FILE}"

if python3 "${AGENT_CMD}" dev.wake 2>&1 | tee -a "${LOG_FILE}"; then
    echo "[watchdog] dev.wake dispatched — exit 0 (recovery in progress)" | tee -a "${LOG_FILE}"
    exit 0
else
    echo "[watchdog] ERROR: dev.wake failed — operator intervention required" | tee -a "${LOG_FILE}" >&2
    exit 1
fi
