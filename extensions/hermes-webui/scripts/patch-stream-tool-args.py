#!/usr/bin/env python3
"""Patch tool-arg streaming so frontend tools (charts) render during a run.

Problem: while a tool is RUNNING, the assistant-ui pane showed "No data
provided" for frontend tools; only after the run settled (session poll) did
the chart appear.  Root cause is two layers both losing the args:

1. The runs-events `tool.started` payload carries tool/preview/call-id but no
   args, so the WebUI pane never sees chart data until the settled poll.
2. `gateway_chat.py` `_gateway_tool_progress_event` only accepts a dict under
   `payload["args"]`; a JSON-string `args`/`arguments` (how some paths
   serialize it) becomes `{}` at the WebUI boundary.

Fix:
- api_server_runs.py — carry raw `args` (dict or string) into the
  `tool.started` runs event that the WebUI pane consumes.
- gateway_chat.py — normalize `args`/`arguments` (dict passthrough, JSON-string
  parse, else `{}`) before building the WebUI `tool` event.

v0.9.0 re-anchor: the run-event machinery moved out of `api_server.py` into
`gateway/platforms/api_server_runs.py`, and `tool.started` fields are built by
the `_FIXED_EVENT_FIELDS` table inside `_callback`. The old `__tool_progress__`
start-payload patch is retired — that sink no longer exists.

Rules (patch-api-server-runs-heartbeat.py pattern):
  - Fail LOUDLY (exit 1) when an anchor is absent or appears more than once.
  - Idempotent: safe to run repeatedly on an already-patched file.
  - Applies to copies — callers pass the real paths at build/live-apply time.

Usage: python3 patch-stream-tool-args.py /path/to/api_server_runs.py /path/to/gateway_chat.py
"""

import sys

RUNS_CALLBACK_MARK = "args if isinstance(args, (dict, str))"
GATEWAY_CHAT_MARK = 'raw_args = payload.get("args")'

RUNS_CALLBACK_PATCH = {
    "anchor": (
        "        fields = _FIXED_EVENT_FIELDS.get(event_type)\n"
        "        if fields is not None:\n"
        "            event_fields = fields(tool_name, preview, kwargs)\n"
    ),
    "old": (
        "        fields = _FIXED_EVENT_FIELDS.get(event_type)\n"
        "        if fields is not None:\n"
        "            event_fields = fields(tool_name, preview, kwargs)\n"
    ),
    "new": (
        "        fields = _FIXED_EVENT_FIELDS.get(event_type)\n"
        "        if fields is not None:\n"
        "            event_fields = fields(tool_name, preview, kwargs)\n"
        "            # [vulpy-stream-tool-args] the pane consumes this runs-events\n"
        "            # stream — carry raw args (dict or JSON string) so frontend\n"
        "            # tools render while running.\n"
        "            if event_type == \"tool.started\" and isinstance(args, (dict, str)):\n"
        "                event_fields[\"args\"] = args if isinstance(args, (dict, str)) else None\n"
    ),
    "description": "runs-events tool.started payload now carries raw args",
}

GATEWAY_CHAT_PATCH = {
    "anchor": (
        "    event_payload = {\n"
        "        \"event_type\": \"tool.completed\" if is_complete else \"tool.started\",\n"
        "        \"name\": name,\n"
        "        \"preview\": payload.get(\"label\") or payload.get(\"preview\"),\n"
        "        \"args\": bound_run_journal_snapshot_args(payload.get(\"args\"))\n"
        "        if isinstance(payload.get(\"args\"), dict)\n"
        "        else {},\n"
        "        \"is_error\": bool(payload.get(\"error\")) or status in {\"error\", \"failed\"},\n"
        "    }\n"
    ),
    "old": (
        "    event_payload = {\n"
        "        \"event_type\": \"tool.completed\" if is_complete else \"tool.started\",\n"
        "        \"name\": name,\n"
        "        \"preview\": payload.get(\"label\") or payload.get(\"preview\"),\n"
        "        \"args\": bound_run_journal_snapshot_args(payload.get(\"args\"))\n"
        "        if isinstance(payload.get(\"args\"), dict)\n"
        "        else {},\n"
        "        \"is_error\": bool(payload.get(\"error\")) or status in {\"error\", \"failed\"},\n"
        "    }\n"
    ),
    "new": (
        "    raw_args = payload.get(\"args\")\n"
        "    if raw_args is None:\n"
        "        raw_args = payload.get(\"arguments\")\n"
        "    if isinstance(raw_args, str) and raw_args.strip():\n"
        "        try:\n"
        "            raw_args = json.loads(raw_args)\n"
        "        except Exception:\n"
        "            raw_args = {}\n"
        "    if not isinstance(raw_args, dict):\n"
        "        raw_args = {}\n"
        "    event_payload = {\n"
        "        \"event_type\": \"tool.completed\" if is_complete else \"tool.started\",\n"
        "        \"name\": name,\n"
        "        \"preview\": payload.get(\"label\") or payload.get(\"preview\"),\n"
        "        \"args\": bound_run_journal_snapshot_args(raw_args),\n"
        "        \"is_error\": bool(payload.get(\"error\")) or status in {\"error\", \"failed\"},\n"
        "    }\n"
    ),
    "description": "tool args normalized (args/arguments, dict or JSON string) at the WebUI boundary",
}


def _apply_one(path: str, patch: dict, marks: list[str], label: str) -> None:
    with open(path) as f:
        src = f.read()
    if any(mark in src for mark in marks):
        print(f"already patched — {label} ({patch['description']})")
        return
    count = src.count(patch["anchor"])
    if count != 1:
        raise SystemExit(
            f"patch-stream-tool-args: anchor for {label} appears {count} times "
            f"(expected 1) in {path} — refusing to patch"
        )
    if patch["old"] not in src:
        raise SystemExit(f"patch-stream-tool-args: old text not found for {label} in {path}")
    with open(path, "w") as f:
        f.write(src.replace(patch["old"], patch["new"], 1))
    print(f"patched {label}: {patch['description']}")


def main() -> None:
    if len(sys.argv) != 3:
        raise SystemExit("usage: patch-stream-tool-args.py <api_server_runs.py> <gateway_chat.py>")
    _apply_one(sys.argv[1], RUNS_CALLBACK_PATCH, [RUNS_CALLBACK_MARK], "api_server_runs.py (runs callback)")
    _apply_one(sys.argv[2], GATEWAY_CHAT_PATCH, [GATEWAY_CHAT_MARK], "gateway_chat.py")


if __name__ == "__main__":
    main()
