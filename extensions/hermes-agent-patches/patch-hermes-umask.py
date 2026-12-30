#!/usr/bin/env python3
"""Build-time umask hardening for the managed-home initializer.

``hermes_cli/config_home.py`` briefly flips umask to 0o007 around managed home
initialization. Any file written by an agent thread during that window lands
mode 600/660 — stripping group access. On Vulpy installs the workspace is
shared with the host deploy user via a shared GID, so those files become
unreadable/unwritable for git operations on the host ("Permission denied" /
"cannot hash" on pull, stash, commit — proven on the nicky install 2026-08-26).

Fix: replace the 0o007 flip with 0o002 so every agent-written file stays
group-readable AND group-writable regardless of when it is written. The
save/restore structure in upstream code is preserved — we only change the
constant, so the temporary window still restores the previous value.

Target history: the flip lived in ``hermes_cli/config.py`` through the v0.7.x
base and moved to ``hermes_cli/config_home.py`` (inside ``initialize_home``)
in the v0.9.0 base. Both spellings are probed so the patch survives the move
in either direction; exactly one must match.

Fails loudly (non-zero exit) if the anchor moves — upgrade drift must break
the build here, not silently regress to mode-600 files on customer installs.
Idempotent: skips cleanly when the patch is already present.
"""
from __future__ import annotations

import sys

# Current upstream location first, then the pre-v0.9.0 location.
# An optional argv path overrides the list (used by the CI patcher self-test,
# which runs against an extracted copy instead of the image's /app tree).
TARGETS = (
    "/app/hermes-agent/hermes_cli/config_home.py",
    "/app/hermes-agent/hermes_cli/config.py",
)

# The v0.9.0 form is guarded by the managed-home check; the older form was
# unconditional. Both share the same constant, so matching the call itself
# covers both spellings (`old_umask = os.umask(0o007) ...`).
ANCHOR = "os.umask(0o007)"
REPLACEMENT = "os.umask(0o002)"


def _patch(path: str, anchor: str, replacement: str) -> tuple[str, int]:
    """Return (status, anchor_count) for one target file."""
    try:
        src = open(path).read()
    except OSError:
        return ("missing", 0)
    if src.count(anchor) == 1:
        open(path, "w").write(src.replace(anchor, replacement, 1))
        return ("patched", 1)
    return ("anchor-count", src.count(anchor))


def main() -> int:
    targets = (sys.argv[1],) if len(sys.argv) > 1 else TARGETS
    # Treat "already patched" as success: the replacement present and the
    # anchor gone means a previous build (or upstream) already did this.
    touched = False
    counts: dict[str, int] = {}
    for path in targets:
        status, count = _patch(path, ANCHOR, REPLACEMENT)
        counts[path] = count
        if status == "patched":
            print(f"[umask-fix] patched {path}: umask 0o007 -> 0o002 (group-rw files)")
            touched = True
            break
        if status == "anchor-count" and count > 1:
            print(
                f"[umask-fix] FATAL: anchor expected at most once, found {count}x "
                f"in {path}. Upstream refactored the umask block — refresh "
                f"extensions/hermes-agent-patches/patch-hermes-umask.py.",
                file=sys.stderr,
            )
            return 1

    if touched:
        return 0

    # No anchor anywhere. Either already patched, or upstream removed the flip.
    for path in targets:
        try:
            src = open(path).read()
        except OSError:
            continue
        if REPLACEMENT in src and ANCHOR not in src:
            print(f"[umask-fix] already applied ({path})")
            return 0

    print(
        "[umask-fix] FATAL: the umask anchor is absent from every known target "
        f"({', '.join(targets)}). Upstream may have removed the managed-home "
        "umask flip — verify the operator's group-write expectation, then "
        "retire or re-anchor extensions/hermes-agent-patches/patch-hermes-umask.py.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
