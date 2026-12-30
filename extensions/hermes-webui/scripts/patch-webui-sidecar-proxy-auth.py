#!/usr/bin/env python3
"""Patch WebUI sidecar proxy: re-inject API-server Bearer auth into upstream calls.

Why: the custom message-renderer pane loads transcripts through the extension
sidecar proxy → 127.0.0.1:8642 (the Hermes OpenAI-compatible API server). That
server refuses unauthenticated requests when API_SERVER_KEY is set (it is —
``vulpy_ensure_api_server`` in the Fox entrypoint generates and persists one).
The browser must never hold that key, so the WebUI has to forward it
server-side.

Originally patched 2026-08-14 for a regression where a parallel rewrite of the
extension sidecar proxy dropped the server-side Bearer injection and every
pane call came back 401. Re-anchored for the v0.9.0 base, which rewrote the
proxy again (consent-gated loopback proxy, credential isolation, optional
``token-v1`` per-extension secret).

What this patch does — two substitutions:

  1. ``api/extensions.py`` — ``resolve_extension_sidecar_proxy_target()``
     returns an extra ``api_server_auth`` field when the sidecar origin is the
     loopback API server, backed by a new ``_api_server_bearer_for_origin()``
     helper that resolves the gateway key exactly as the gateway chat bridge
     does (so the key always matches the running gateway).

  2. ``api/routes.py`` — the sidecar proxy copies that field into the upstream
     ``Authorization`` header, right after upstream's own ``token-v1``
     ``X-Hermes-Sidecar-Token`` injection.

This does NOT conflict with upstream's credential isolation: upstream STRIPS
client-supplied ``authorization``/``cookie``/``x-csrf*``/``x-hermes-*`` from the
inbound browser request (so an extension cannot smuggle the operator's session
to a loopback backend). We ADD a server-side credential after that strip, in a
separate field name, so the two never fight.

Rules (patch-approval.py pattern):
  - Fail LOUDLY (exit 1) when an anchor is absent or appears more than once
    (upgrade drift → caught at build time, never silently skipped).
  - Idempotent: safe to run repeatedly on an already-patched file.

Usage: python3 patch-webui-sidecar-proxy-auth.py /path/to/extensions.py /path/to/routes.py
"""

import sys

IDEMPOTENCY_MARK = "Sidecar proxy api-server auth injection"
# extensions.py injects a different comment than routes.py, so it needs its
# own idempotency mark matching the injected text exactly.
IDEMPOTENCY_MARK_EXTENSIONS = "Server-side auth injection for the Hermes OpenAI-compatible API server"


def _count(haystack: str, needle: str) -> int:
    return haystack.count(needle)


def _apply_extensions(path: str) -> None:
    with open(path) as f:
        src = f.read()

    if IDEMPOTENCY_MARK_EXTENSIONS in src:
        print("already patched — extensions.py auth injection present")
        return

    old_a = (
        "    return {\n"
        '        "extension_id": ext_id,\n'
        '        "origin": sidecar["origin"],\n'
        '        "proxy_path": proxy["path"],\n'
        '        "upstream_url": upstream_url,\n'
        '        "proxy_auth": proxy_auth,\n'
        '        "auth_token": inject_token,\n'
        "    }\n"
    )
    n = _count(src, old_a)
    if n != 1:
        print(
            f"ERROR: anchor for 'sidecar target return' appears {n} times (expected 1):\n"
            f"  anchor: {old_a!r}\n"
            f"  File: {path}\n"
            f"  hermes-webui extensions.py changed shape — update "
            f"extensions/hermes-webui/scripts/patch-webui-sidecar-proxy-auth.py",
            file=sys.stderr,
        )
        sys.exit(1)

    new_a = (
        "    result = {\n"
        '        "extension_id": ext_id,\n'
        '        "origin": sidecar["origin"],\n'
        '        "proxy_path": proxy["path"],\n'
        '        "upstream_url": upstream_url,\n'
        '        "proxy_auth": proxy_auth,\n'
        '        "auth_token": inject_token,\n'
        "    }\n"
        "    # Server-side auth injection for the Hermes OpenAI-compatible API server.\n"
        "    # The browser extension must never hold API_SERVER_KEY; when the sidecar\n"
        "    # origin is the loopback API server, the WebUI forwards the Bearer token\n"
        "    # itself. (Regression 2026-08-14: a proxy rewrite dropped this and every\n"
        "    # /api/sessions/… call through the proxy came back 401.)\n"
        '    _api_server_auth = _api_server_bearer_for_origin(sidecar["origin"])\n'
        "    if _api_server_auth:\n"
        '        result["api_server_auth"] = _api_server_auth\n'
        "    return result\n"
        "\n"
        "\n"
        "def _api_server_bearer_for_origin(origin: str) -> str:\n"
        '    """Return ``Bearer <key>`` when ``origin`` is the Hermes API server.\n'
        "\n"
        "    The browser extension must never hold API_SERVER_KEY; the WebUI forwards\n"
        "    the token server-side for the loopback API server origin. Reuses the same\n"
        "    env resolution as the gateway chat bridge so the key always matches the\n"
        "    running gateway.\n"
        '    """\n'
        "    try:\n"
        "        from api.gateway_chat import _gateway_api_key\n"
        "        key = _gateway_api_key()\n"
        "    except Exception:\n"
        '        key = str(os.environ.get("API_SERVER_KEY") or "").strip()\n'
        "    if not key:\n"
        '        return ""\n'
        '    origin_host = (str(origin or "").split("://")[-1].split("/")[0].split(":")[0]).lower()\n'
        '    if origin_host not in ("127.0.0.1", "localhost", "::1"):\n'
        '        return ""\n'
        '    return f"Bearer {key}"\n'
    )

    src = src.replace(old_a, new_a, 1)
    print("  applied: extensions.py api_server_auth field + _api_server_bearer_for_origin helper")

    with open(path, "w") as f:
        f.write(src)
    print(f"patched: extensions.py -> {path}")


def _apply_routes(path: str) -> None:
    with open(path) as f:
        src = f.read()

    if IDEMPOTENCY_MARK in src:
        print("already patched — routes.py auth injection present")
        return

    old_b = (
        "        proxied_headers = _extension_sidecar_proxy_request_headers(handler)\n"
        "        # token-v1: inject the per-extension shared secret core minted. The\n"
        "        # inbound x-hermes-* strip above guarantees the client cannot have\n"
        "        # forged this header.\n"
        '        _auth_token = target.get("auth_token")\n'
        "        if _auth_token:\n"
        '            proxied_headers["X-Hermes-Sidecar-Token"] = _auth_token\n'
    )
    n = _count(src, old_b)
    if n != 1:
        print(
            f"ERROR: anchor for 'routes.py auth injection' appears {n} times (expected 1):\n"
            f"  anchor: {old_b[:120]!r}\n"
            f"  File: {path}\n"
            f"  hermes-webui routes.py changed shape — update "
            f"extensions/hermes-webui/scripts/patch-webui-sidecar-proxy-auth.py",
            file=sys.stderr,
        )
        sys.exit(1)

    new_b = old_b + (
        "        # Sidecar proxy api-server auth injection: the resolved target may\n"
        "        # carry `api_server_auth` (Bearer token for the Hermes API server)\n"
        "        # that the WebUI forwards server-side — the browser extension never\n"
        "        # holds API_SERVER_KEY. Upstream strips the CLIENT's authorization\n"
        "        # header above; this adds the SERVER's credential after that strip.\n"
        '        _api_server_auth = target.get("api_server_auth")\n'
        "        if _api_server_auth:\n"
        '            proxied_headers["Authorization"] = _api_server_auth\n'
    )

    src = src.replace(old_b, new_b, 1)
    print("  applied: routes.py Bearer injection in sidecar proxy")

    with open(path, "w") as f:
        f.write(src)
    print(f"patched: routes.py -> {path}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(f"Usage: {sys.argv[0]} /path/to/extensions.py /path/to/routes.py", file=sys.stderr)
        sys.exit(1)
    _apply_extensions(sys.argv[1])
    _apply_routes(sys.argv[2])
