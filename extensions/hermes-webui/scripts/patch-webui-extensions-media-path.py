#!/usr/bin/env python3
"""Patch static/ui.js: serve /extensions/ + /static/ MEDIA refs same-origin.

Why: ``MEDIA:<path>`` tokens for assets under the WebUI extension root
(``/app/fox-overlay/webui_static`` → served at ``/extensions/...``) and the
WebUI's own ``/static/...`` assets were routed through ``api/media?path=...``.
That route resolves against a fixed allow-list (hermes home, /tmp, the active
workspace, ``MEDIA_ALLOWED_ROOTS``) — the extension root is NOT in it, so every
such ref 404s. These paths are already served same-origin directly by the
WebUI, so there is no reason to bounce them through /api/media.

v0.9.0 re-anchor: the renderer was rewritten (the per-token stash moved to
``_mediaTokenParts`` and the local-file branch now builds ``apiUrl`` and
dispatches on ``_mediaKindForName``). Instead of duplicating the renderer (the
v0.7.x patch returned early with its own HTML), this patch now just points
``apiUrl`` at the same-origin path and derives the ``&inline=1`` /
``&download=1`` query suffixes accordingly, so the existing renderer handles
kind / preview / player exactly as it does for local files.

Idempotent: re-applying is a no-op (guarded by marker). Fails LOUDLY on drift.
"""

import sys

TARGET = sys.argv[1] if len(sys.argv) > 1 else "/app/hermes-webui/static/ui.js"

OLD = """  const apiUrl='api/media?path='+encodeURIComponent(ref)+(sid?'&session_id='+encodeURIComponent(sid):'');
  const localKind=_mediaKindForName(ref);"""

NEW = """  // VULPY PATCH MARK: vulpy-extensions-media-path — virtual static assets
  // (/extensions/…, /static/…) are served same-origin directly by the WebUI;
  // routing them through /api/media 404s because they are outside its allowed
  // roots. Serve the same-origin path directly and let the renderer below
  // handle kind/preview/player exactly as it does for local files.
  const _directStatic=ref.startsWith('/extensions/')||ref.startsWith('/static/');
  const apiUrl=_directStatic
    ? ref
    : 'api/media?path='+encodeURIComponent(ref)+(sid?'&session_id='+encodeURIComponent(sid):'');
  const _inlineUrl=_directStatic?apiUrl:apiUrl+'&inline=1';
  const _downloadUrl=_directStatic?apiUrl:apiUrl+'&download=1';
  // END VULPY PATCH MARK: vulpy-extensions-media-path
  const localKind=_mediaKindForName(ref);"""

OLD_PLAYER = """    return _mediaPlayerHtml(localKind,apiUrl+'&inline=1',ref.split('/').pop()||ref);"""
NEW_PLAYER = """    return _mediaPlayerHtml(localKind,_inlineUrl,ref.split('/').pop()||ref);"""

OLD_LINK = """  return `<a class="msg-media-link" href="${esc(apiUrl+'&download=1')}" download="${fname}">📎 ${fname}</a>`;"""
NEW_LINK = """  return `<a class="msg-media-link" href="${esc(_downloadUrl)}" download="${fname}">📎 ${fname}</a>`;"""


def apply_patch() -> int:
    src = open(TARGET, encoding="utf-8").read()

    if "vulpy-extensions-media-path" in src:
        print(f"{TARGET}: already patched (extensions media path)")
        return 0

    for label, old, new in (
        ("apiUrl block", OLD, NEW),
        ("player inline url", OLD_PLAYER, NEW_PLAYER),
        ("fallback download link", OLD_LINK, NEW_LINK),
    ):
        count = src.count(old)
        if count != 1:
            print(
                f"{TARGET}: anchor for {label} found {count}x (expected 1)",
                file=sys.stderr,
            )
            return 2
        src = src.replace(old, new, 1)

    open(TARGET, "w", encoding="utf-8").write(src)

    checks = (
        "VULPY PATCH MARK: vulpy-extensions-media-path" in src,
        "ref.startsWith('/extensions/')||ref.startsWith('/static/')" in src,
        "const _inlineUrl=" in src,
        "const _downloadUrl=" in src,
    )
    if not all(checks):
        print(f"{TARGET}: post-write verification failed", file=sys.stderr)
        return 2
    print(f"{TARGET}: patched extensions media path (direct same-origin serve)")
    return 0


if __name__ == "__main__":
    sys.exit(apply_patch())
