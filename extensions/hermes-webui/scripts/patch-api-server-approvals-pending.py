#!/usr/bin/env python3
"""Patch the gateway Runs API: add GET /v1/approvals/pending.

Why: the global approval banner (issue #136) needs to surface approvals from
sessions the WebUI has NOT streamed — delegated child/subagent runs live in the
GATEWAY process and their approvals never reach the WebUI's per-session mirror.
The WebUI's `_collect_cross_session_pending_approvals()` polls this endpoint
(``HttpRunnerClient.list_pending_approvals``) and answers by
``approval_id``/``run_id``.

v0.9.0 context: this endpoint used to be added by
``patch-api-server-runs-steer.py``, whose steer half became native upstream and
was retired. Only the approval listing is restored here, and it is rebuilt
against the v0.9.0 run-status model: every live run that is parked in
``waiting_for_approval`` carries its rendered ``approval`` event in
``self._run_statuses[run_id]`` (stamped by ``_make_approval_notify``), and the
gate stamps a per-prompt ``request_id`` on the entry payload. The WebUI contract
keys on ``approval_id``, so ``request_id`` is mirrored onto it when absent.

Rules (fail-loud / idempotent, matching the other patchers):
  - exit 1 when an anchor is absent or appears more than once;
  - re-run prints "already patched" and exits 0.

v0.9.0 context: the runs handlers moved to module level in
``api_server_runs.py``; the adapter exposes them via
``_run_route_delegate("<name>")`` assignments in ``api_server.py``. The route
added above calls ``self._handle_approvals_pending``, so the adapter needs the
matching delegate line too — otherwise the platform fails to start with
``'APIServerAdapter' object has no attribute '_handle_approvals_pending'``.

Usage:
  python3 patch-api-server-approvals-pending.py \
      /path/to/gateway/platforms/api_server_runs.py \
      [/path/to/gateway/platforms/api_server.py]
"""

import sys

MARK = "vulpy-approvals-pending"

ROUTE_OLD = '        ("POST", "/v1/runs/{run_id}/stop", self._handle_stop_run)]'
ROUTE_NEW = (
    '        ("POST", "/v1/runs/{run_id}/stop", self._handle_stop_run),\n'
    '        # ' + MARK + ': cross-session approval listing for the global banner.\n'
    '        ("GET", "/v1/approvals/pending", self._handle_approvals_pending)]'
)

HANDLER_ANCHOR = (
    'async def _handle_get_run(self, request: web.Request, *, _api_server) -> web.Response:\n'
)

DELEGATE_LINE = '    _handle_approvals_pending = _run_route_delegate("_handle_approvals_pending")'
DELEGATE_ANCHOR = '    _handle_stop_run = _run_route_delegate("_handle_stop_run")\n'
DELEGATE_NEW = DELEGATE_ANCHOR + DELEGATE_LINE + '\n'

HANDLER = '''async def _handle_approvals_pending(self, request: web.Request, *, _api_server) -> web.Response:
    """GET /v1/approvals/pending — pending approvals across EVERY live run.

    Cross-session attention (issue #136): approvals in delegated child sessions
    never reach the WebUI's per-session mirror, so the global banner polls this
    listing and answers by approval_id + run_id. Only runs parked in
    ``waiting_for_approval`` carry an approval payload.
    """
    auth_err = self._check_run_auth(request, permission="status")
    if auth_err:
        return auth_err
    entries: list[dict[str, Any]] = []
    for run_id, status in list(self._run_statuses.items()):
        if not isinstance(status, dict) or status.get("status") != "waiting_for_approval":
            continue
        approval = status.get("approval")
        if not isinstance(approval, dict):
            continue
        entry = dict(approval)
        entry.setdefault("run_id", run_id)
        if not entry.get("session_id"):
            sid = status.get("session_id")
            if isinstance(sid, str) and sid:
                entry["session_id"] = sid
        # The gate stamps a per-prompt `request_id`; the WebUI approval contract
        # keys on `approval_id`.
        if not entry.get("approval_id"):
            rid = entry.get("request_id")
            if isinstance(rid, str) and rid:
                entry["approval_id"] = rid
        entries.append(entry)
    return web.json_response({"data": entries})


'''


def _patch_runs(path: str) -> int:
    src = open(path, encoding="utf-8").read()

    if MARK in src:
        print(f"already patched — approvals-pending endpoint present ({path})")
        return 0

    if src.count(ROUTE_OLD) != 1:
        print(
            f"ERROR: anchor for '_http_routes stop entry' found {src.count(ROUTE_OLD)}x "
            f"(expected 1) in {path}\n"
            "  Hermes changed shape — update "
            "extensions/hermes-webui/scripts/patch-api-server-approvals-pending.py",
            file=sys.stderr,
        )
        return 1
    if src.count(HANDLER_ANCHOR) != 1:
        print(
            f"ERROR: anchor for '_handle_get_run' found {src.count(HANDLER_ANCHOR)}x "
            f"(expected 1) in {path}\n"
            "  Hermes changed shape — update "
            "extensions/hermes-webui/scripts/patch-api-server-approvals-pending.py",
            file=sys.stderr,
        )
        return 1

    src = src.replace(ROUTE_OLD, ROUTE_NEW, 1)
    src = src.replace(HANDLER_ANCHOR, HANDLER + HANDLER_ANCHOR, 1)

    try:
        compile(src, path, "exec")
    except SyntaxError as exc:
        print(f"ERROR: patched source does not compile: {exc}", file=sys.stderr)
        return 1

    open(path, "w", encoding="utf-8").write(src)
    print(f"  applied: GET /v1/approvals/pending route + handler ({path})")
    return 0


def _patch_adapter(path: str) -> int:
    """Bind the module-level handler onto the adapter via _run_route_delegate."""
    src = open(path, encoding="utf-8").read()

    if DELEGATE_LINE in src:
        print(f"already patched — adapter delegate present ({path})")
        return 0

    if src.count(DELEGATE_ANCHOR) != 1:
        print(
            f"ERROR: anchor for '_handle_stop_run delegate' found {src.count(DELEGATE_ANCHOR)}x "
            f"(expected 1) in {path}\n"
            "  Hermes changed shape — update "
            "extensions/hermes-webui/scripts/patch-api-server-approvals-pending.py",
            file=sys.stderr,
        )
        return 1

    src = src.replace(DELEGATE_ANCHOR, DELEGATE_NEW, 1)

    try:
        compile(src, path, "exec")
    except SyntaxError as exc:
        print(f"ERROR: patched adapter source does not compile: {exc}", file=sys.stderr)
        return 1

    open(path, "w", encoding="utf-8").write(src)
    print(f"  applied: _handle_approvals_pending delegate ({path})")
    return 0


def main() -> int:
    if len(sys.argv) not in (2, 3):
        print(
            f"usage: {sys.argv[0]} /path/to/gateway/platforms/api_server_runs.py "
            "[/path/to/gateway/platforms/api_server.py]",
            file=sys.stderr,
        )
        return 2

    rc = _patch_runs(sys.argv[1])
    if rc != 0:
        return rc
    if len(sys.argv) == 3:
        return _patch_adapter(sys.argv[2])
    print(
        "WARN: adapter path not given — remember to patch api_server.py with the "
        "_run_route_delegate line, or the API server platform will fail to start",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
