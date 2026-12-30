#!/usr/bin/env python3
"""Durably allow Markdown MEDIA previews on the WebUI server.

Fixes two server-side gaps that made MEDIA:<path>.md previews 403:

1. api/config.py MIME_MAP: `.md` / `.markdown` / `.mdx` are served as
   `application/octet-stream` instead of `text/markdown`, so the session-media
   token allow-list (which only admits safe inline MIME types) rejects them.
2. api/routes.py `_SESSION_MEDIA_TOKEN_TYPES`: add `text/markdown`.

Both must be in place for `.md` previews to render; the client already fetches
`/api/media?...&session_id=...` for `.md` paths (patch-webui-markdown-media.py).

v0.9.0: the old third substitution (stripping a trailing `**`/`*` from the
captured MEDIA ref in `_session_media_token_allows_path`) is RETIRED —
upstream now runs every match through `helpers.split_media_token_ref()`, which
detaches quotes, trailing punctuation and markdown emphasis delimiters before
the allow-list comparison.

Fail-loud + idempotent, matching the patch-webui-*.py convention.
Usage: python3 patch-webui-markdown-media-server.py /app/hermes-webui/api
"""

import sys

MARK = "vulpy-markdown-media-server"

# --- routes.py ---
ROUTES_TYPES_OLD = '| {"text/html"}'
ROUTES_TYPES_NEW = '| {"text/html", "text/markdown"}'

# --- config.py ---
CONFIG_OLD = '    ".html": "text/html",\n'
CONFIG_NEW = (
    '    ".html": "text/html",\n'
    '    ".md": "text/markdown",\n'
    '    ".markdown": "text/markdown",\n'
    '    ".mdx": "text/markdown",\n'
)


def main(argv):
    if len(argv) != 2:
        print(f"usage: {argv[0]} /app/hermes-webui/api", file=sys.stderr)
        return 2
    api = argv[1].rstrip("/")
    routes = f"{api}/routes.py"
    config = f"{api}/config.py"

    ok = True
    for path, old, new, label in (
        (routes, ROUTES_TYPES_OLD, ROUTES_TYPES_NEW, "routes session-media types"),
        (config, CONFIG_OLD, CONFIG_NEW, "config MIME map"),
    ):
        try:
            src = open(path).read()
        except OSError as e:
            print(f"ERROR: cannot read {path}: {e}", file=sys.stderr)
            return 1
        if new in src:
            print(f"already patched — {label} ({path})")
            continue
        n = src.count(old)
        if n != 1:
            print(
                f"ERROR: {label} anchor count={n} (expected 1):\n  {old[:80]!r}\n"
                f"  File: {path}\n  update patch-webui-markdown-media-server.py",
                file=sys.stderr,
            )
            ok = False
            continue
        src = src.replace(old, new, 1)
        open(path, "w").write(src)
        print(f"  applied: {label} ({path})")

    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
