# Local commerce studio runtime: architecture decision guidance

## Evidence boundary

The October 2026 discussion explored desktop packaging; no desktop prototype or container-dev migration was implemented or benchmarked. The inspected architecture described Fox in Docker, PostgreSQL/Redis in Docker, and host Next.js/Medusa development processes. `scripts/vulpy-agent-cmd-server.py` brokered allowlisted lifecycle commands through request/response files and guarded approval for sensitive operations. Reinspect current files before proposing changes. Prior clean Linux-server install rehearsals are useful installation evidence, not Windows/macOS desktop validation. Earlier effort estimates were speculative, not audited commitments.

## FITB reuse source map

Source inspection of `fox-in-the-box-ai/fox-in-the-box` established a Docker
Desktop-based launcher, not a custom appliance VM. Recheck current source before
using these findings as implementation facts:

- `packages/electron/src/startup-orchestrator.js`: phased Docker discovery,
  installation/start, image pull, container startup and health/network readiness.
- `src/startup.js`: Windows Docker/WSL diagnostics and recovery, winget setup.
- `src/main.js`: macOS Docker discovery/install and reboot-resume wiring. Audit
  the whole prerequisite chain on a clean machine; do not infer current behavior
  from an older successful installer test.
- `src/docker-manager.js`: Dockerode access, persistent `/data` and workspace
  mounts, container reuse/recreation after image changes. Its inspected design
  manages one named Fox container, not an existing Commerce Compose stack.
- `src/tray-manager.js`, `src/updater.js`, `src/diagnostic-report.js`: lifecycle
  controls, desktop updates and support diagnostics worth reusing.
- `electron-builder.yml`: Windows NSIS and macOS x64/arm64 packaging with
  notarisation configuration. Configuration is not proof of a current release
  passing signing or fresh-machine tests.

Extend proven setup/recovery machinery rather than replacing it. Commerce needs
multi-service orchestration, project provisioning, migrations/seeds and backups.
Do not blindly inherit single-container AutoRemove/reset/update behavior for
valuable store data. Separate desktop shell updates, runtime image updates and
customised project-code upgrades, with independent persistence and rollback.

## Production distinction

The inspected Commerce `docker-compose.prod.yml` already defined Medusa and
storefront production containers with production environment and restart policy.
The host Next/Medusa processes described in the architecture file were the dev
path, not evidence of production host daemons. Production runs built application
servers without development watchers; code changes require build/deploy, while
ordinary database-backed catalog/CMS changes do not rebuild images. Reinspect
Compose and Dockerfile commands before asserting the current production path.

## Recommended direction discussed

Use a shared containerised development runtime behind Electron and CLI entry points, rather than maintaining native and container lifecycle implementations for a small user base. Docker is already required by Fox. Desktop users should not need host Git/Node/pnpm knowledge; internal use of those tools remains possible. This direction still requires scoped operator approval and platform tests before implementation.

- Prebuilt development images provide runtime and system dependencies.
- Share editable source with Fox and run Next.js/Medusa development servers for hot reload; Payload remains embedded in the storefront.
- Use Linux volumes for node_modules and build caches. Evaluate keeping the workspace on the VM's Linux filesystem for desktop users, with an explicit host editing/export strategy.
- Source changes should not rebuild images. Dependency changes normally require package installation and potentially a restart; native modules and runtime changes need separate validation. Never mask updated dependencies behind stale prebuilt node_modules.
- Persist databases, uploads, source customisations and agent state independently of disposable containers. App updates must not overwrite customised stores.

## Daemon boundary

Electron provides setup/progress/status controls; a lifecycle controller manages services, health, logs, backups, migrations and rebuilds. Reuse the current command/approval contract where practical, but do not assume the host-oriented Python/system-service implementation is portable unchanged. Keep Docker access out of Fox and out of the Electron renderer. Preserve allowlisted actions and operator approval for destructive operations. Define tray/quit, restart and recovery behaviour explicitly.

## VM versus containers

On Windows/macOS, Linux containers generally already run in a Linux VM (including WSL2 on Windows). Containers share that VM's kernel; each service does not require a separate VM. Electron would control a hypervisor/runtime, not itself provide virtualisation.

A dedicated appliance VM can improve Linux-filesystem consistency, but does not inherently reduce application memory. Replacing Docker Desktop's VM introduces provisioning, networking, signing/distribution, updates and recovery responsibilities. Running a separate appliance alongside the existing Docker VM, or nesting virtualisation, may increase overhead. Compare measured resource use before claiming either model is lighter. Linux Docker Engine need not use a VM.

## Validation before committing to the architecture

1. Profile service RSS and aggregate VM/container memory at startup, idle, active chat and frontend recompilation; separate page cache from application memory.
2. Verify Fox edits trigger hot reload on Windows/macOS, including create/delete/rename and polling overhead.
3. Exercise dependency changes, restarts and cache invalidation without rebuilding images for ordinary source edits.
4. Verify file ownership, agent/CLI access and persistence after restart, desktop update and recovery.
5. Test port conflicts, localhost-only exposure, secret handling and the approval boundary.
6. Test sleep/resume, explicit idle suspension and crash recovery; avoid suspending active work.
7. Start with one local development environment and optional services disabled where unnecessary. Local studio builds/previews stores; it is not a claim that a laptop is suitable production hosting.
