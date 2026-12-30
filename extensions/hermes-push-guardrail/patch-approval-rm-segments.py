#!/usr/bin/env python3
"""Make the "delete in root path" approval STRUCTURAL instead of a regex tweak.

Stock behaviour: upstream flags ANY `rm` whose path is absolute
(``\\brm\\s+(-[^\\s]*\\s+)*["\\']?(?:[a-z]:)?/``), so routine temp cleanup
(``rm /tmp/page.html``) pops an approval every time. The retired
``patch-approval-tmp-rm.py`` silenced that with a negative lookahead appended to
the pattern itself — and a lookahead can only ever inspect ONE position, so
``rm /tmp/x /etc/passwd`` stopped being flagged at all (documented residual edge
case in that patcher, and exactly the class of bug this replaces).

This patcher injects a structural evaluation instead:

  1. the stock pattern list stays UNMODIFIED (no lookahead, no exclusions);
  2. when the ``delete in root path`` rule is evaluated, the command is split
     into shell segments (``;``, ``&&``, ``||``, ``|``, newlines and ``$(...)``
     boundaries) and every segment that is PROVABLY a single-file delete under
     /tmp is removed;
  3. the stock pattern then runs over what is left, so a /tmp delete in one
     segment can never exempt an absolute delete in another:

       rm /tmp/x                     -> allow  (only a /tmp file segment)
       rm /tmp/x /etc/passwd         -> deny   (/etc/passwd survives)
       rm /tmp/a && rm /etc/passwd   -> deny
       echo hi; rm /etc/shadow       -> deny
       $(rm /etc/passwd)             -> deny   ($(...) is its own segment)
       rm -rf /tmp/x                 -> deny   (recursive flag, untouched rule)
       rm /tmp/*                     -> deny   (glob, untouched rule)
       rm /tmp/../etc/passwd         -> deny   (path traversal)
       bash -c 'rm /etc/passwd'      -> deny   (not a pure /tmp rm segment)

A segment is only removed when ALL of these hold: it is exactly
``rm [-flags] /tmp/<path>...`` with no other words; every operand is a real
path under /tmp (nested paths allowed, no ``..``); no glob/quote/redirection
metacharacter appears; and no recursive flag (``-r``/``-R``/``--recursive``) is
present. Anything else is left for the stock patterns to judge.

Idempotent and fail-loud: safe to re-run (a second run is a no-op), and a
Hermes upgrade that moves the anchor, the ``delete in root path`` description or
the ``elif pattern_re.search(command_lower):`` branch aborts the build instead of
silently dropping the guardrail. It also REFUSES to run against a tree that
still carries the retired lookahead exemption.

Usage: python3 patch-approval-rm-segments.py /path/to/approval/detection/patterns.py
"""

import re
import sys

ANCHOR = "DANGEROUS_PATTERNS = ["
DESCRIPTION = "delete in root path"
# The evaluation branch the injected rule hooks into (upstream v0.9.0 shape).
BRANCH_ANCHOR = (
    "            elif pattern_re.search(command_lower):\n"
    "                yield description\n"
)
MARK = "_strip_safe_tmp_rm_segments"
# Artifact of the RETIRED patcher. If it is present the tree is not pristine:
# the structural rule and the old lookahead must never be combined.
RETIRED_MARK = "(?!/tmp/"

# ---------------------------------------------------------------------------
# Injected helper source. Kept as a string so the SAME text is written into
# patterns.py at build time and executed here for the tests — one source of
# truth, no drift between the patcher and the guardrail it installs.
# ---------------------------------------------------------------------------
HELPERS_SOURCE = r'''
# ==== Vulpy guardrail: structural `rm` evaluation ====
# The stock `delete in root path` pattern cannot tell a safe temp-file delete
# from an absolute delete of a system path when both appear in one command. This
# block splits a command into shell segments and removes the ones that are
# provably single-file deletes under /tmp BEFORE the stock pattern runs, so a
# /tmp delete can never mask a second target (`rm /tmp/x /etc/passwd`).
_RM_ROOT_PATH_DESCRIPTION = "delete in root path"
# `$(...)` is a segment boundary too: `$(rm /etc/passwd)` must be judged as the
# command it runs, not as an opaque word inside the outer command.
_RM_SEGMENT_SPLIT_RE = re.compile(r";|&&|\|\||\||\n|\$\(|\)")
# One operand: a non-glob path under /tmp (nested directories allowed).
_RM_TMP_OPERAND = r"/tmp/(?:[A-Za-z0-9._~-]+/)*[A-Za-z0-9._~-]+"
_RM_SAFE_TMP_SEGMENT_RE = re.compile(
    r"\Arm(?:\s+-[A-Za-z]+)*\s+" + _RM_TMP_OPERAND + r"(?:\s+" + _RM_TMP_OPERAND + r")*\s*\Z"
)
_RM_RECURSIVE_RE = re.compile(r"(?:^|\s)-[A-Za-z]*[rR]")
_RM_SEGMENT_METACHARS = set("*?[]{}`$<>|;&\"'\\")


def _is_safe_tmp_rm_segment(segment):
    """True when SEGMENT is exactly `rm [-flags] /tmp/<file>...` — nothing else.

    Deliberately strict: no recursion, no glob, no quoting, no redirection, no
    path traversal, no extra commands. A false negative here only costs an
    approval prompt; a false positive would silently allow a real delete.
    """
    text = segment.strip()
    if not text:
        return False
    if ".." in text:
        return False
    if any(char in _RM_SEGMENT_METACHARS for char in text):
        return False
    if _RM_RECURSIVE_RE.search(text) or "--recursive" in text or "--no-preserve-root" in text:
        return False
    return _RM_SAFE_TMP_SEGMENT_RE.match(text) is not None


def _strip_safe_tmp_rm_segments(command):
    """Drop every provably-safe single-file /tmp `rm` segment from COMMAND.

    Everything that is not provably safe is kept verbatim, so the unmodified
    stock patterns still see it. Removal can only ever ADD matches elsewhere,
    never hide one: each dropped segment is independently a /tmp file delete.
    """
    kept = []
    for segment in _RM_SEGMENT_SPLIT_RE.split(command):
        if not segment or not segment.strip():
            continue
        if _is_safe_tmp_rm_segment(segment):
            continue
        kept.append(segment)
    return "\n".join(kept)
# ==== end Vulpy guardrail ====
'''

# The stock rm rules, verbatim from upstream approval/detection/patterns.py.
# Only used to answer "would the UNMODIFIED rules flag this command?" in tests;
# the patched module evaluates the real compiled patterns it already holds.
STOCK_RM_PATTERNS = (
    r"""\brm\s+(-[^\s]*\s+)*["\']?(?:[a-z]:)?/""",
    r"\brm\s+-[^\s]*r",
    r"\brm\s+--recursive\b",
)

# Drift markers: the same rules WITHOUT the trailing slash of the root-path
# alternative, so the check also holds on a tree that still carries the retired
# lookahead exemption (the patcher refuses that tree, but the drift check must
# not report a false drift because of it).
STOCK_RM_MARKERS = (
    r"""\brm\s+(-[^\s]*\s+)*["\']?(?:[a-z]:)?""",
    r"\brm\s+-[^\s]*r",
    r"\brm\s+--recursive\b",
)

PATCHED_BRANCH = (
    "            elif description == _RM_ROOT_PATH_DESCRIPTION:\n"
    "                # Vulpy guardrail: structural, per-segment evaluation. A\n"
    "                # /tmp file delete in one segment must never exempt an\n"
    "                # absolute delete in another (`rm /tmp/x /etc/passwd`,\n"
    "                # `rm /tmp/a && rm /etc/passwd`, `$(rm /etc/passwd)`).\n"
    "                if pattern_re.search(_strip_safe_tmp_rm_segments(command_lower)):\n"
    "                    yield description\n"
) + BRANCH_ANCHOR


def _execute_helpers(namespace):
    """Execute HELPERS_SOURCE into NAMESPACE (the patcher's own globals, or a
    test's) so the exact text written into patterns.py is exercised here."""
    exec(compile(HELPERS_SOURCE, "<patch-approval-rm-segments helpers>", "exec"), namespace)
    return namespace


_execute_helpers(globals())

# Executed by _execute_helpers above; bound explicitly so static checkers see
# module-level names (the real definitions live in HELPERS_SOURCE).
_is_safe_tmp_rm_segment = globals()["_is_safe_tmp_rm_segment"]
_strip_safe_tmp_rm_segments = globals()["_strip_safe_tmp_rm_segments"]


def stock_rm_would_flag(command):
    """Would the STOCK rm rules flag COMMAND after the structural strip?

    This mirrors the patched runtime for rm-shaped commands: the three stock rm
    rules are evaluated against the command with its safe /tmp segments removed.
    """
    remaining = _strip_safe_tmp_rm_segments(command)
    for pattern in STOCK_RM_PATTERNS:
        if re.search(pattern, remaining):
            return True
    return False


def _fail(message):
    print("ERROR: " + message, file=sys.stderr)
    return 1


def main(argv):
    if len(argv) != 2:
        return _fail("usage: patch-approval-rm-segments.py /path/to/approval/detection/patterns.py")
    path = argv[1]
    with open(path) as handle:
        src = handle.read()

    if ANCHOR not in src:
        return _fail(
            "anchor '" + ANCHOR + "' not found in " + path + "\n"
            "Hermes approval patterns changed shape — update "
            "extensions/hermes-push-guardrail/patch-approval-rm-segments.py"
        )
    if DESCRIPTION not in src:
        return _fail(
            "'" + DESCRIPTION + "' rule not found in " + path + "\n"
            "Hermes approval patterns changed shape — update "
            "extensions/hermes-push-guardrail/patch-approval-rm-segments.py"
        )
    if src.count(BRANCH_ANCHOR) != 1:
        return _fail(
            "the pattern-evaluation branch was not found exactly once in " + path + "\n"
            "Expected:\n" + BRANCH_ANCHOR + "\n"
            "Upstream restructured the detection loop — re-anchor "
            "extensions/hermes-push-guardrail/patch-approval-rm-segments.py "
            "on the new evaluation site (the structural rule must hook the "
            "'delete in root path' description)."
        )
    if RETIRED_MARK in src:
        return _fail(
            "the retired regex exemption ('" + RETIRED_MARK + "') is present in " + path + "\n"
            "Refusing to combine it with the structural rule. Build from a "
            "pristine approval/detection/patterns.py (the old "
            "patch-approval-tmp-rm.py has been retired)."
        )

    if MARK in src:
        print("already patched — structural rm-segment evaluation present")
        return 0

    patched = src.replace(ANCHOR, HELPERS_SOURCE.strip("\n") + "\n\n" + ANCHOR, 1)
    patched = patched.replace(BRANCH_ANCHOR, PATCHED_BRANCH, 1)

    # Refuse to write a file that does not compile: the guardrail must never
    # turn a build failure into a broken approval engine.
    try:
        compile(patched, path, "exec")
    except SyntaxError as exc:  # pragma: no cover - defensive
        return _fail("patched file would not compile (" + str(exc) + ") — nothing written")

    with open(path, "w") as handle:
        handle.write(patched)
    print(
        "patched: `delete in root path` is evaluated per shell segment; "
        "single-file /tmp deletes no longer prompt, every other rm still does"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
