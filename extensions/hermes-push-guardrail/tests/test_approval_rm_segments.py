"""Adversarial tests for the structural `rm` approval guardrail (B2).

The retired ``patch-approval-tmp-rm.py`` appended a negative lookahead to the
stock ``delete in root path`` pattern. A lookahead only inspects one position,
so ``rm /tmp/x /etc/passwd`` stopped tripping the rule entirely. The replacement
(``patch-approval-rm-segments.py``) keeps the stock patterns untouched and
evaluates the command per shell segment instead.

Every case below asserts allow/deny EXPLICITLY. "allow" means the operator is
not prompted (no stock rule fires); "deny" means the stock patterns still flag
the command and the approval popup appears.

Run directly (``python3 extensions/hermes-push-guardrail/tests/test_approval_rm_segments.py``)
or with ``python3 -m unittest discover -s extensions/hermes-push-guardrail/tests``.
"""

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

GUARDRAIL_DIR = Path(__file__).resolve().parents[1]
PATCHER_PATH = GUARDRAIL_DIR / "patch-approval-rm-segments.py"
# Absolute path to the assembled Hermes tree (present in the built image and on
# the Fox host, absent on a bare CI runner — the checks that need it skip).
UPSTREAM_PATTERNS = Path("/app/hermes-agent/approval/detection/patterns.py")


def load_patcher():
    """Import the patcher module (hyphenated filename → importlib)."""
    spec = importlib.util.spec_from_file_location("patch_approval_rm_segments", PATCHER_PATH)
    assert spec is not None, f"cannot build an import spec for {PATCHER_PATH}"
    assert spec.loader is not None, f"cannot load {PATCHER_PATH}"
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


patcher = load_patcher()


class RmSegmentPolicyTests(unittest.TestCase):
    """One explicit case per row of the brief's table."""

    def assertAllowed(self, command):
        self.assertFalse(
            patcher.stock_rm_would_flag(command),
            f"{command!r} must NOT require approval",
        )

    def assertDenied(self, command):
        self.assertTrue(
            patcher.stock_rm_would_flag(command),
            f"{command!r} must still require approval",
        )

    # --- allowed: single, non-recursive file deletes under /tmp -------------
    def test_rm_tmp_x_is_allowed(self):
        self.assertAllowed("rm /tmp/x")

    def test_rm_f_multiple_tmp_files_is_allowed(self):
        self.assertAllowed("rm -f /tmp/a /tmp/b")

    def test_rm_nested_tmp_file_is_allowed(self):
        self.assertAllowed("rm /tmp/foo/bar")

    # --- denied: a second absolute target, or anything not provably safe ----
    def test_rm_tmp_then_etc_passwd_is_denied(self):
        self.assertDenied("rm /tmp/x /etc/passwd")

    def test_rm_etc_passwd_is_denied(self):
        self.assertDenied("rm /etc/passwd")

    def test_rm_recursive_tmp_is_denied(self):
        self.assertDenied("rm -rf /tmp/x")

    def test_rm_recursive_root_is_denied(self):
        self.assertDenied("rm -rf /")

    def test_rm_tmp_glob_is_denied(self):
        self.assertDenied("rm /tmp/*")

    def test_rm_tmp_traversal_is_denied(self):
        self.assertDenied("rm /tmp/../etc/passwd")

    def test_rm_after_semicolon_is_denied(self):
        self.assertDenied("echo hi; rm /etc/shadow")

    def test_rm_in_second_and_chain_is_denied(self):
        self.assertDenied("rm /tmp/a && rm /etc/passwd")

    def test_rm_inside_bash_c_is_denied(self):
        self.assertDenied("bash -c 'rm /etc/passwd'")

    def test_rm_inside_command_substitution_is_denied(self):
        self.assertDenied("$(rm /etc/passwd)")


class SegmentSafetyUnitTests(unittest.TestCase):
    """The predicate itself: permissive only for real /tmp file deletes."""

    def test_safe_segments(self):
        for segment in ["rm /tmp/x", "rm -f /tmp/a /tmp/b", "rm /tmp/foo/bar", "  rm -v /tmp/.cache-1  "]:
            with self.subTest(segment=segment):
                self.assertTrue(patcher._is_safe_tmp_rm_segment(segment), segment)

    def test_unsafe_segments(self):
        for segment in [
            "rm -rf /tmp/x",
            "rm -r /tmp/x",
            "rm -R /tmp/x",
            "rm --recursive /tmp/x",
            "rm /tmp/*",
            "rm /tmp/../etc/passwd",
            "rm /etc/passwd",
            "rm /tmp/x /etc/passwd",
            "rm /tmp",
            "rm /tmp/",
            "rm /tmp/x; rm /etc/passwd",
            "echo hi; rm /tmp/x",
            "bash -c 'rm /tmp/x'",
            "rm /tmp/x > /tmp/y",
            "",
            "   ",
        ]:
            with self.subTest(segment=segment):
                self.assertFalse(patcher._is_safe_tmp_rm_segment(segment), segment)

    def test_strip_keeps_unsafe_segments_only(self):
        self.assertEqual(patcher._strip_safe_tmp_rm_segments("rm /tmp/x").strip(), "")
        remaining = patcher._strip_safe_tmp_rm_segments("rm /tmp/x && rm /etc/passwd")
        self.assertIn("/etc/passwd", remaining)
        self.assertNotIn("/tmp/x", remaining)
        # a pipe keeps the launcher side: it is not an rm segment
        self.assertIn("echo", patcher._strip_safe_tmp_rm_segments("echo hi | rm /tmp/x"))


FAKE_PATTERNS = '''import re

DANGEROUS_PATTERNS = [
    (r'\\brm\\s+(-[^\\s]*\\s+)*["\\']?(?:[a-z]:)?/', "delete in root path"),
    (r'\\brm\\s+-[^\\s]*r', "recursive delete"),
    (r'\\brm\\s+--recursive\\b', "recursive delete (long flag)"),
]

DANGEROUS_PATTERNS_COMPILED = [(re.compile(p), d) for p, d in DANGEROUS_PATTERNS]


def _iter_dangerous_descriptions(command):
    # Mirrors the upstream evaluation loop: the generic `elif` is the last branch
    # and the `delete in root path` rule has NO special case (that is what the
    # patcher adds).
    masked_lower = None
    for command_variant in [command.lower()]:
        command_lower = command_variant
        for pattern_re, description in DANGEROUS_PATTERNS_COMPILED:
            if description == "recursive delete (long flag)" and masked_lower is not None:
                if pattern_re.search(masked_lower):
                    yield description
            elif pattern_re.search(command_lower):
                yield description
'''


class PatcherBehaviourTests(unittest.TestCase):
    """The patcher must wire the rule in, be idempotent, and fail loudly."""

    def _write(self, text):
        handle = tempfile.NamedTemporaryFile("w", suffix=".py", delete=False)
        handle.write(text)
        handle.close()
        self.addCleanup(Path(handle.name).unlink)
        return Path(handle.name)

    def test_patched_module_uses_the_structural_rule(self):
        target = self._write(FAKE_PATTERNS)
        self.assertEqual(patcher.main(["patch", str(target)]), 0)
        source = target.read_text()
        self.assertIn("_strip_safe_tmp_rm_segments", source)
        self.assertIn("_RM_ROOT_PATH_DESCRIPTION", source)

        namespace = {}
        exec(compile(source, str(target), "exec"), namespace)  # noqa: S102 - patched fixture
        evaluate = lambda command: list(namespace["_iter_dangerous_descriptions"](command))  # noqa: E731
        self.assertEqual(evaluate("rm /tmp/x"), [])
        self.assertEqual(evaluate("rm -f /tmp/a /tmp/b"), [])
        self.assertEqual(evaluate("rm /tmp/foo/bar"), [])
        for command in [
            "rm /tmp/x /etc/passwd",
            "rm /etc/passwd",
            "rm -rf /tmp/x",
            "rm -rf /",
            "rm /tmp/*",
            "rm /tmp/../etc/passwd",
            "echo hi; rm /etc/shadow",
            "rm /tmp/a && rm /etc/passwd",
            "bash -c 'rm /etc/passwd'",
            "$(rm /etc/passwd)",
        ]:
            with self.subTest(command=command):
                self.assertIn("delete in root path", evaluate(command), command)

    def test_second_run_is_a_noop(self):
        target = self._write(FAKE_PATTERNS)
        self.assertEqual(patcher.main(["patch", str(target)]), 0)
        once = target.read_text()
        self.assertEqual(patcher.main(["patch", str(target)]), 0)
        self.assertEqual(target.read_text(), once)

    def test_missing_anchor_fails_loudly(self):
        target = self._write("import re\n\nSOMETHING_ELSE = []\n")
        self.assertEqual(patcher.main(["patch", str(target)]), 1)

    def test_drifted_branch_fails_loudly(self):
        drifted = FAKE_PATTERNS.replace(
            "            elif pattern_re.search(command_lower):\n                yield description\n",
            "            elif pattern_re.findall(command_lower):\n                yield description\n",
        )
        self.assertNotEqual(drifted, FAKE_PATTERNS, "fixture must actually drift")
        target = self._write(drifted)
        self.assertEqual(patcher.main(["patch", str(target)]), 1)
        self.assertEqual(target.read_text(), drifted, "a failed patch must not touch the file")

    def test_retired_lookahead_is_refused(self):
        retired = FAKE_PATTERNS.replace(
            "(?:[a-z]:)?/'",
            "(?:[a-z]:)?(?!/tmp/(?:[^\\s]+/)*[^\\s]+(?=$|\\s|[;&|]))/'",
        )
        self.assertNotEqual(retired, FAKE_PATTERNS, "fixture must carry the retired exemption")
        target = self._write(retired)
        self.assertEqual(patcher.main(["patch", str(target)]), 1)
        self.assertEqual(target.read_text(), retired)

    def test_usage_error(self):
        self.assertEqual(patcher.main([]), 1)


@unittest.skipUnless(UPSTREAM_PATTERNS.exists(), "assembled /app/hermes-agent tree not present")
class UpstreamDriftTests(unittest.TestCase):
    """The stock pattern strings the tests rely on must still be upstream's."""

    def test_stock_patterns_still_present_upstream(self):
        upstream = UPSTREAM_PATTERNS.read_text()
        for marker in patcher.STOCK_RM_MARKERS:
            with self.subTest(marker=marker):
                self.assertIn(marker, upstream, "stock rm pattern drifted upstream")

    def test_description_still_present_upstream(self):
        self.assertIn(patcher.DESCRIPTION, UPSTREAM_PATTERNS.read_text())

    def test_evaluation_branch_still_present_upstream(self):
        self.assertIn(patcher.BRANCH_ANCHOR, UPSTREAM_PATTERNS.read_text())


if __name__ == "__main__":
    unittest.main(verbosity=2)
