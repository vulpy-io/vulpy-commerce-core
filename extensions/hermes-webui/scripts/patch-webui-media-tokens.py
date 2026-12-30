#!/usr/bin/env python3
"""Patch the native WebUI renderer to only treat STANDALONE MEDIA:<abs-path> as media.

Problem (2026-08-29): `static/ui.js`'s `renderMd` stashed ANY `MEDIA:` occurrence
with the regex `MEDIA:([^\\s)\\]]+)`. Prose and inline-code mentions of the token
-- e.g. `` `MEDIA:` `` or `` `MEDIA:/app/x.png` `` in a sentence -- were therefore
rewritten into a placeholder and re-rendered as a broken `📎` attachment link.

Fix: match only a standalone token, exactly like the island renderer
(`extensions/hermes-webui/src/message-renderer-island.tsx`, `preprocessMediaTokens`):

    (^|[\\s([{:,*_])MEDIA:(/[^\\s)\\]]+|https?://[^\\s)\\]]+)

- Preceded by start-of-string / whitespace / ( [ { : , — or an emphasis marker
  (`*`/`_`) that upstream's `_mediaTokenParts` then detaches from the ref.
- Payload is an absolute path (`/…`) or `http(s)://…`. A bare `MEDIA:` (no path)
  or a backticked / mid-word mention never matches (a backtick or word char is
  deliberately NOT in the boundary class, so inline-code mentions stay literal).
- The leading character is preserved (only the `MEDIA:<ref>` part is stashed).

v0.9.0 re-anchor: upstream now runs the match through `_mediaTokenParts()`,
which already detaches quotes / trailing punctuation / markdown emphasis
delimiters — so the v0.7.x patch's three explicit `**MEDIA:` / `*MEDIA:` /
`MEDIA:` regexes collapse to the single boundary-anchored regex below.

This is the durable host-side patcher: the repo does NOT ship `static/ui.js`
(it's baked into the upstream webui), so the fix is applied at image build time
via `Dockerfile.hermes`, mirroring `patch-webui-event-bus.py`.

Rules (patch-approval.py pattern):
  - Fail LOUDLY (exit 1) when an anchor is absent or appears more than once.
  - Idempotent: re-run prints "already patched", exit 0.

Usage:
  python3 patch-webui-media-tokens.py /app/hermes-webui/static/ui.js
"""

import sys

MARK = "vulpy-media-token-boundary"

OLD = (
    "  const media_stash=[];\n"
    "  s=s.replace(/MEDIA:([^\\s\\)\\]]+)/g,(token,raw_ref,offset)=>{\n"
    "    const parts=_mediaTokenParts(s,offset,raw_ref);\n"
    "    if(!parts) return token;\n"
    "    media_stash.push(parts[0]);\n"
    "    return '\\x00D'+(media_stash.length-1)+'\\x00'+parts[1];\n"
    "  });"
)

NEW = (
    "  const media_stash=[];\n"
    "  // vulpy-media-token-boundary: only a STANDALONE MEDIA:<abs-path|url> is\n"
    "  // media. A bare/prose/inline-code mention (e.g. `MEDIA:`) stays literal.\n"
    "  // Boundary = start, whitespace, ( [ { : , or an emphasis marker (* _) that\n"
    "  // _mediaTokenParts then detaches; a backtick or word char before MEDIA:\n"
    "  // does not match, so inline-code mentions never become attachments.\n"
    "  s=s.replace(/(^|[\\s([{:,*_])MEDIA:([^\\s\\)\\]]+)/g,(token,lead,raw_ref,offset)=>{\n"
    "    const parts=_mediaTokenParts(s,offset+lead.length,raw_ref);\n"
    "    if(!parts) return token;\n"
    "    media_stash.push(parts[0]);\n"
    "    return lead+'\\x00D'+(media_stash.length-1)+'\\x00'+parts[1];\n"
    "  });"
)


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(f"usage: {argv[0]} /app/hermes-webui/static/ui.js", file=sys.stderr)
        return 2
    path = argv[1]
    with open(path) as f:
        src = f.read()
    if MARK in src:
        print(f"already patched — MEDIA token boundary present ({path})")
        return 0
    n = src.count(OLD)
    if n != 1:
        print(
            f"ERROR: anchor for 'ui.js MEDIA stash' appears {n} times (expected 1):\n"
            f"  anchor: {OLD[:120]!r}\n"
            f"  File: {path}\n"
            f"  Hermes changed shape — update "
            f"extensions/hermes-webui/scripts/patch-webui-media-tokens.py",
            file=sys.stderr,
        )
        return 1
    src = src.replace(OLD, NEW, 1)
    with open(path, "w") as f:
        f.write(src)
    print(f"  applied: MEDIA token boundary ({path})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
