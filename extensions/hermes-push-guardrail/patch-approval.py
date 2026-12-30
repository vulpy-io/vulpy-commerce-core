#!/usr/bin/env python3
"""Insert the git-push approval pattern into Hermes' DANGEROUS_PATTERNS (issue #93).

Makes ANY `git push` trigger the dangerous-command approval popup, so the
operator approves every push in the UI. Covers the plain form (`git push`),
the worktree/global-option forms (`git -C <path> push`, `git --no-pager push`,
`git -c k=v push`) and force pushes, matching the 4-form coverage of the
subagent approvals.deny set (`git -C* push*`).

Upstream context (v0.9.0): the approval engine moved from a flat list in
``tools/approval.py`` (now a 34-line shim forwarding to ``approval.gate``) into
``approval/detection/patterns.py``, where the same ``(regex, description)``
tuples live under ``DANGEROUS_PATTERNS``. Upstream gates *force* push only
(``git force push (rewrites remote history)``); a plain `git push` is NOT
gated, so this guardrail is still required — it is re-anchored rather than
retired.

The entry reuses upstream's own ``_GIT_PUSH`` (built from ``_GIT`` in
``approval/detection/git_options.py``, which parses git's global options before
the subcommand). Hand-rolling a second `git -C … push` regex would duplicate
that grammar and drift the moment upstream extends it.

Idempotent: safe to run repeatedly. FAILS LOUDLY (exit 1) when the anchor
`DANGEROUS_PATTERNS = [` is missing, or when upstream has started gating plain
`git push` itself — a Hermes upgrade that restructures the pattern list must be
caught at build time, not silently lose the guardrail.

Usage: python3 patch-approval.py /path/to/approval/detection/patterns.py
"""

import sys

ANCHOR = "DANGEROUS_PATTERNS = ["
DESC = "git push (requires operator approval - issue #93)"
DESC_C = "git push via -C (requires operator approval - issue #93)"
# Two entries on purpose:
#   * `_GIT_PUSH` (imported at the top of patterns.py) is upstream's grammar for
#     `git` + global options + `push`. It covers `git push`, `git --no-pager
#     push`, `git -c k=v push`.
#   * `_GIT`'s generic option branch requires a `-flag` AFTER the option's value
#     (`git -C <dir> reset --hard`), so `git -C <dir> push origin` is NOT
#     matched — it has no flag after the subcommand. The explicit `-C` entry
#     closes that gap (same form the pre-v0.9.0 guardrail used).
ENTRIES = (
    '    (_GIT_PUSH, "%s"),\n' % DESC,
    "    (r'\\bgit\\s+-C\\s+\\S+(?:\\s+-{1,2}[\\w-]+)*\\s+push\\b', \"%s\"),\n" % DESC_C,
)
MARKS = (DESC, DESC_C)


def main() -> int:
    path = sys.argv[1]
    with open(path) as f:
        src = f.read()

    if ANCHOR not in src:
        print(
            "ERROR: anchor '" + ANCHOR + "' not found in " + path + "\n"
            "Hermes approval patterns changed shape — update "
            "extensions/hermes-push-guardrail/patch-approval.py",
            file=sys.stderr,
        )
        return 1

    if all(m in src for m in MARKS):
        print("already patched — git-push guardrails present")
        return 0

    if "_GIT_PUSH" not in src:
        print(
            "ERROR: patterns.py no longer imports/references '_GIT_PUSH' in "
            + path + "\n"
            "Upstream refactored the git grammar — either re-import it as "
            "_GIT_PUSH or substitute the new symbol in "
            "extensions/hermes-push-guardrail/patch-approval.py.",
            file=sys.stderr,
        )
        return 1

    # Insert only the entries that are missing, so a partially-applied file is
    # repaired without duplicating the present one.
    block = "".join(
        entry for entry, mark in zip(ENTRIES, MARKS) if mark not in src
    ).rstrip("\n")
    src = src.replace(ANCHOR, ANCHOR + "\n" + block, 1)
    with open(path, "w") as f:
        f.write(src)
    print(
        "patched: `git push`, `git -C <path> push` and global-option forms now "
        f"require operator approval ({path})"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
