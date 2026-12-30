#!/usr/bin/env python3
"""Patch the gateway Runs API: keep the opt-out assistant-ui sidecar pagination working.

Context: the island's ``sessionMessagesUrl()`` defaults to the same-origin
WebUI endpoint, but a multi-container deployment can opt into the sidecar path
(``window.__HERMES_AUI_USE_SIDECAR__ = true``), which calls the gateway's
``GET /api/sessions/{session_id}/messages?limit=N&offset=K``.

v0.9.0 changed that handler's contract in two ways the island never followed:
  * ``order`` is now required to get the tail window — with a ``limit`` and no
    ``order`` the handler defaults to ``oldest``, so the island's first page is
    the OLDEST messages instead of the newest (the pre-0.9.0 handler always
    tail-windowed).
  * the response no longer carries a top-level ``total`` (it grew a
    ``pagination`` object instead). The island indexes its rows with
    ``base = total - offset - list.length`` and uses that index for
    truncate/branch ``keep_count`` — an undefined total silently makes every
    index 0.

Fix (small, server-side — the 1.3 MB minified island bundle is left untouched):
  1. default to the latest (tail) page when ``order`` is omitted;
  2. report the same order field and add a top-level ``total`` counted from
     the active transcript the page was sliced from.

Only the WebUI island calls this endpoint in our deployment, so the default
change is contained.

Rules (fail-loud / idempotent): exit 1 on anchor drift, re-run is a no-op.

Usage:
  python3 patch-api-server-session-messages-compat.py /path/to/gateway/platforms/api_server.py
"""

import sys

MARK = "vulpy-session-messages-compat"

LATEST_OLD = '        latest_page = order == "latest" or (order is None and default_page)\n'
LATEST_NEW = (
    "        # " + MARK + ": the island's opt-out sidecar mode calls this with\n"
    "        # limit/offset and NO `order`, expecting the pre-0.9.0 tail window.\n"
    "        latest_page = order == \"latest\" or order is None\n"
)

ORDER_OLD = '                "order": order or ("latest" if default_page else "oldest"),\n'
ORDER_NEW = '                "order": order or "latest",\n'

RETURN_OLD = (
    '        return web.json_response({\n'
    '            "object": "list", "session_id": resolved_id,\n'
    '            "data": [self._message_response(m.as_wire_row()) for m in messages],\n'
)
RETURN_NEW = (
    "        # " + MARK + ": the island indexes rows by a top-level `total`\n"
    "        # (truncate/branch keep_count), which the v0.9.0 handler dropped.\n"
    "        try:\n"
    "            _vulpy_rev = await store.aio.messages.conversation_revision(resolved_id, include_lineage=True)\n"
    "            _vulpy_total = int(getattr(_vulpy_rev, \"active_count\", None) or 0)\n"
    "        except Exception:\n"
    "            try:\n"
    "                _vulpy_total = int(await store.aio.messages.display_count(resolved_id))\n"
    "            except Exception:\n"
    "                _vulpy_total = len(messages)\n"
    '        return web.json_response({\n'
    '            "object": "list", "session_id": resolved_id,\n'
    '            "total": _vulpy_total,\n'
    '            "data": [self._message_response(m.as_wire_row()) for m in messages],\n'
)


def main() -> int:
    if len(sys.argv) != 2:
        print(f"usage: {sys.argv[0]} /path/to/gateway/platforms/api_server.py", file=sys.stderr)
        return 2
    path = sys.argv[1]
    src = open(path, encoding="utf-8").read()

    if MARK in src:
        print(f"already patched — session-messages compat present ({path})")
        return 0

    for label, old, new in (
        ("latest_page default", LATEST_OLD, LATEST_NEW),
        ("pagination order field", ORDER_OLD, ORDER_NEW),
        ("messages response total", RETURN_OLD, RETURN_NEW),
    ):
        n = src.count(old)
        if n != 1:
            print(
                f"ERROR: anchor for {label} appears {n} times (expected 1) in {path}\n"
                "  Hermes changed shape — update "
                "extensions/hermes-webui/scripts/patch-api-server-session-messages-compat.py",
                file=sys.stderr,
            )
            return 1
        src = src.replace(old, new, 1)

    try:
        compile(src, path, "exec")
    except SyntaxError as exc:
        print(f"ERROR: patched source does not compile: {exc}", file=sys.stderr)
        return 1

    open(path, "w", encoding="utf-8").write(src)
    print(f"  applied: session-messages sidecar compat ({path})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
