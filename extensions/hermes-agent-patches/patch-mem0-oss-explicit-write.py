#!/usr/bin/env python3
"""Patch the mem0_oss plugin so memory writes cannot report success without
persisting anything.

Why: mem0's ``Memory.add(..., infer=True)`` runs LLM fact extraction first. When
the extraction LLM returns no facts (weak/absent model, a reasoning alias that
answers in prose, a truncated response), ``add`` returns an empty result and the
plugin still replies "Memory stored successfully." — the user believes a memory
was saved and it silently is not there. Explicit ``mem0_oss_add`` calls are the
worst case: the operator handed over the exact text, so extraction must not be
the thing that decides whether it persists.

What: three exact-anchor substitutions.

  1. ``_memory_write_succeeded(result)`` helper next to the module logger.
  2. ``_do_sync`` — after the automatic ``infer=True`` extraction, if nothing
     was persisted, retry once as an explicit write (``infer=False``) and raise
     when that also returns nothing, so the failure reaches the circuit breaker
     instead of being swallowed.
  3. ``_handle_add`` — an explicit tool call stores the given content verbatim
     (``infer=False``) and validates the result.

Target history: through v0.7.x this lived in
``patch-mem0-oss-vulpy-gateway.py``, which ALSO registered a bespoke ``vulpy``
mem0 provider (extraction -> ``vulpy-default``, embedder -> ``vulpy-embed``).
That provider half is obsolete in v0.9.0: mem0_oss now resolves fact extraction
from the user's MAIN chat provider (``resolve_provider_full`` + env/.env keys +
credential pool) — on Vulpy that IS the gateway, with the gateway's own
credentials — and the embedder is pinned to a local llama.cpp
nomic-embed-text server by design (memory content never leaves the machine).
Re-registering a `vulpy` provider would now fight that resolution, so only the
write-durability behaviour is kept.

Fail-closed: every anchor must match exactly once, else exit 1. Idempotent: a
second run prints "already patched" and exits 0.

Usage: python3 patch-mem0-oss-explicit-write.py <path-to-plugins/memory/mem0_oss/__init__.py>
"""
import sys

IDEMPOTENCY_MARK = "mem0_oss: explicit write fallback (vulpy patch)"

HELPER_ANCHOR = "logger = logging.getLogger(__name__)\n"
HELPER_REPLACEMENT = """logger = logging.getLogger(__name__)
# mem0_oss: explicit write fallback (vulpy patch)


def _memory_write_succeeded(result: Any) -> bool:
    \"\"\"Return whether mem0 confirmed at least one persisted result.\"\"\"
    if isinstance(result, dict):
        result = result.get("results")
    return bool(result)
"""

# _do_sync (automatic per-turn extraction) — v0.9.0 shape.
SYNC_ANCHOR = """            mem = self._get_memory()
            mem.add(messages=messages, user_id=self._user_id, infer=True)
            del mem  # release Qdrant lock ASAP
            self._record_success()
"""
SYNC_REPLACEMENT = """            mem = self._get_memory()
            result = mem.add(messages=messages, user_id=self._user_id, infer=True)
            if not _memory_write_succeeded(result):
                logger.debug("mem0_oss: extraction returned no facts; retrying as explicit write")
                result = mem.add(messages=messages, user_id=self._user_id, infer=False)
            del mem  # release Qdrant lock ASAP
            if not _memory_write_succeeded(result):
                raise RuntimeError("mem0_oss write did not persist any results")
            self._record_success()
"""

# _handle_add (explicit mem0_oss_add tool call) — v0.9.0 shape.
ADD_ANCHOR = """            mem = self._get_memory()
            mem.add(
                messages=[{"role": "user", "content": content}],
                user_id=self._user_id,
                infer=True,
            )
            del mem  # release Qdrant lock ASAP
            self._record_success()
            return json.dumps({"result": "Memory stored successfully."})
"""
ADD_REPLACEMENT = """            mem = self._get_memory()
            result = mem.add(
                messages=[{"role": "user", "content": content}],
                user_id=self._user_id,
                infer=False,
            )
            del mem  # release Qdrant lock ASAP
            if not _memory_write_succeeded(result):
                raise RuntimeError("mem0_oss write did not persist any results")
            self._record_success()
            return json.dumps({"result": "Memory stored successfully."})
"""


def apply(path: str) -> int:
    src = open(path).read()
    if IDEMPOTENCY_MARK in src:
        print(f"Already patched ({IDEMPOTENCY_MARK} found in {path})")
        return 0

    for label, old, new in (
        ("helper", HELPER_ANCHOR, HELPER_REPLACEMENT),
        ("_do_sync", SYNC_ANCHOR, SYNC_REPLACEMENT),
        ("_handle_add", ADD_ANCHOR, ADD_REPLACEMENT),
    ):
        count = src.count(old)
        if count != 1:
            print(
                f"ERROR: anchor mismatch ({count} found, 1 expected) for {label}: "
                f"{old[:80]!r}\n"
                "  mem0_oss __init__.py changed shape -- update "
                "extensions/hermes-agent-patches/patch-mem0-oss-explicit-write.py",
                file=sys.stderr,
            )
            return 1
        src = src.replace(old, new, 1)

    try:
        compile(src, path, "exec")
    except SyntaxError as exc:
        print(f"FATAL: patched source does not compile: {exc}", file=sys.stderr)
        return 1

    open(path, "w").write(src)
    print(f"OK: explicit-write durability patch applied to {path}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        sys.exit(2)
    sys.exit(apply(sys.argv[1]))
