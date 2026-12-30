#!/usr/bin/env python3
"""Build-time patcher: carry the Vulpy gateway's reported ``usage.cost`` through
Hermes' session cost accounting so the WebUI shows REAL per-call spend.

Why: the Vulpy LLM gateway (``https://gateway.vulpy.io``) returns an exact
per-call cost in the chat-completions ``usage`` object (``usage.cost`` USD,
plus ``usage.cost_details``).  Hermes discards it:

  * ``agent/transports/types.py`` builds ``Usage`` from the OpenAI-shaped usage
    object — the SDK preserves ``cost`` in ``usage.model_extra`` but the
    transport drops it.
  * ``agent/usage_pricing.py::normalize_usage()`` only extracts token buckets,
    never cost.
  * ``agent/turn_usage.py`` then estimates cost from models.dev-style pricing,
    which is unknown for the ``vulpy-*`` aliases -> session cost stays $0 and
    the WebUI cost badge / insights charts show nothing.

What: six exact-anchor substitutions (fail-closed on any drift).

  1. ``agent/transports/types.py`` — ``Usage`` dataclass gains
     ``cost: Optional[float] = None`` (after the existing defaults so no
     positional callers break).
  2. ``agent/transports/types.py`` — a ``_usage_cost(u)`` helper, and
     ``Usage.from_openai`` threads ``cost=_usage_cost(u)`` in. Every
     OpenAI-shaped transport (chat_completions, bedrock) funnels through
     ``from_openai`` in the v0.9.0 base, so this one hook covers both — the old
     per-transport ``Usage(...)`` construction no longer exists.
  3. ``agent/usage_pricing.py`` — ``CanonicalUsage`` gains
     ``actual_cost_usd: Optional[float] = None`` and ``normalize_usage()`` reads
     the same ``cost`` field (from any OpenAI-compatible raw usage object)
     into it.
  4. ``agent/turn_usage.py`` — when ``actual_cost_usd`` is present on the
     canonical usage, prefer it over the models.dev-style estimate: build a
     ``CostResult(status="actual", source="provider_generation_api")`` and let
     the existing delta/MoA folding run on it.

Target history: the cost accumulation moved out of
``agent/conversation_loop.py`` (pre-v0.9.0) into ``agent/turn_usage.py``.

Explicitly NOT changed: gateway config, provider plugin, WebUI frontend — the
insights aggregation already prefers ``COALESCE(actual_cost_usd,
estimated_cost_usd)`` and the badge reads the session cost field.

Fail-closed: every anchor must match exactly once, else exit 1 (upstream drift
must break the image build, not silently regress to $0).  Idempotent: a second
run prints "already patched" and exits 0 without re-applying.

Usage: python3 patch-vulpy-usage-cost.py /app/hermes-agent  (repo root)
"""

from __future__ import annotations

import sys
from typing import List, Tuple

IDEMPOTENCY_MARK = "# Vulpy gateway usage.cost passthrough (vulpy patch)"

# ── 1. agent/transports/types.py — Usage dataclass gains cost ──────────────
TYPES_OLD = (
    "    prompt_tokens: int = 0\n"
    "    completion_tokens: int = 0\n"
    "    total_tokens: int = 0\n"
    "    cached_tokens: int = 0\n"
)
TYPES_NEW = TYPES_OLD + (
    "    # Vulpy gateway usage.cost passthrough (vulpy patch): the LiteLLM\n"
    "    # gateway returns exact per-call USD spend in usage.cost.  Stored here\n"
    "    # so the agent loop can record ACTUAL cost instead of a models.dev\n"
    "    # estimate.  None for providers that do not report cost.\n"
    "    cost: Optional[float] = None\n"
)

# ── 2. agent/transports/types.py — Optional import + cost helper ───────────
# One substitution covers both: the inserted block re-states the import line
# with `Optional` added, so a half-patched file (helper without the import)
# cannot happen.
TYPES_HELPER_OLD = "from typing import Any\n"
TYPES_HELPER_NEW = (
    "from typing import Any, Optional  # Vulpy usage.cost passthrough (vulpy patch)\n"
    "\n"
    "\n"
    "def _usage_cost(u: Any) -> Any:\n"
    "    \"\"\"Return the exact per-call USD cost reported by an OpenAI-compatible\n"
    "    gateway, or None when absent.\n"
    "\n"
    "    The LiteLLM gateway (Vulpy) returns ``cost`` inside the usage object;\n"
    "    the OpenAI SDK preserves unknown fields in ``model_extra`` (a.k.a.\n"
    "    ``__pydantic_extra__``).  Read those before falling back to a bare\n"
    "    attribute so the value survives response normalization.\n"
    "    \"\"\"\n"
    "    if u is None:\n"
    "        return None\n"
    "    for attr in (\"cost\",):\n"
    "        try:\n"
    "            val = getattr(u, attr, None)\n"
    "        except Exception:\n"
    "            val = None\n"
    "        if val is not None:\n"
    "            try:\n"
    "                return float(val)\n"
    "            except (TypeError, ValueError):\n"
    "                return None\n"
    "    for extra_attr in (\"model_extra\", \"__pydantic_extra__\"):\n"
    "        extra = getattr(u, extra_attr, None) or {}\n"
    "        if isinstance(extra, dict) and extra.get(\"cost\") is not None:\n"
    "            try:\n"
    "                return float(extra[\"cost\"])\n"
    "            except (TypeError, ValueError):\n"
    "                return None\n"
    "    return None\n"
)

# Usage.from_openai is the single funnel for OpenAI-shaped transports.
TYPES_FROM_OPENAI_OLD = (
    "        return cls(**{k: getattr(u, k, 0) or 0 for k in (\"prompt_tokens\", \"completion_tokens\", \"total_tokens\")})\n"
)
TYPES_FROM_OPENAI_NEW = (
    "        # Vulpy gateway usage.cost passthrough (vulpy patch)\n"
    "        return cls(cost=_usage_cost(u), **{k: getattr(u, k, 0) or 0 for k in (\"prompt_tokens\", \"completion_tokens\", \"total_tokens\")})\n"
)

# ── 3. agent/usage_pricing.py — CanonicalUsage.actual_cost_usd ─────────────
USAGE_PRICING_USAGE_OLD = (
    "    reasoning_tokens: int = 0\n"
    "    request_count: int = 1\n"
    "    raw_usage: Optional[dict[str, Any]] = None\n"
)
USAGE_PRICING_USAGE_NEW = USAGE_PRICING_USAGE_OLD + (
    "    # Vulpy gateway usage.cost passthrough (vulpy patch): exact per-call\n"
    "    # USD spend reported by the gateway (LiteLLM).  None when the provider\n"
    "    # does not report cost.\n"
    "    actual_cost_usd: Optional[float] = None\n"
)

USAGE_PRICING_NORM_OLD = (
    "    return CanonicalUsage(\n"
    "        input_tokens=input_tokens, output_tokens=output_tokens, cache_read_tokens=cache_read_tokens,\n"
    "        cache_write_tokens=cache_write_tokens, reasoning_tokens=reasoning_tokens,\n"
)
USAGE_PRICING_NORM_NEW = (
    "    return CanonicalUsage(\n"
    "        input_tokens=input_tokens, output_tokens=output_tokens, cache_read_tokens=cache_read_tokens,\n"
    "        cache_write_tokens=cache_write_tokens, reasoning_tokens=reasoning_tokens,\n"
    "        # Vulpy gateway usage.cost passthrough (vulpy patch): carry the\n"
    "        # exact per-call USD cost reported by the gateway.  Handles both\n"
    "        # the SDK attr and the model_extra dict the SDK preserves it in.\n"
    "        actual_cost_usd=_raw_usage_cost(u),\n"
)

USAGE_PRICING_HELPER_OLD = (
    "def _to_decimal(value: Any) -> Optional[Decimal]:\n"
)
USAGE_PRICING_HELPER_NEW = (
    "def _raw_usage_cost(response_usage: Any) -> Optional[float]:\n"
    "    \"\"\"Return exact per-call USD cost from a raw OpenAI-compatible usage\n"
    "    object, or None when absent.\"\"\"\n"
    "    if response_usage is None:\n"
    "        return None\n"
    "    for attr in (\"cost\",):\n"
    "        try:\n"
    "            val = getattr(response_usage, attr, None)\n"
    "        except Exception:\n"
    "            val = None\n"
    "        if val is not None:\n"
    "            try:\n"
    "                return float(val)\n"
    "            except (TypeError, ValueError):\n"
    "                return None\n"
    "    for extra_attr in (\"model_extra\", \"__pydantic_extra__\"):\n"
    "        extra = getattr(response_usage, extra_attr, None) or {}\n"
    "        if isinstance(extra, dict) and extra.get(\"cost\") is not None:\n"
    "            try:\n"
    "                return float(extra[\"cost\"])\n"
    "            except (TypeError, ValueError):\n"
    "                return None\n"
    "    return None\n"
    "\n"
    "\n"
    "def _to_decimal(value: Any) -> Optional[Decimal]:\n"
)

# ── 4. agent/turn_usage.py — prefer actual cost over estimate ──────────────
TURN_USAGE_IMPORT_OLD = (
    "from agent.usage_pricing import estimate_usage_cost, normalize_usage, with_served_service_tier\n"
)
TURN_USAGE_IMPORT_NEW = (
    "from agent.usage_pricing import estimate_usage_cost, normalize_usage, with_served_service_tier\n"
    "from agent.usage_pricing import CostResult  # Vulpy usage.cost passthrough (vulpy patch)\n"
    "from decimal import Decimal  # Vulpy usage.cost passthrough (vulpy patch)\n"
)

TURN_USAGE_OLD = (
    "    _cost_delta = float(cost_result.amount_usd) if cost_result.amount_usd is not None else None\n"
)
TURN_USAGE_NEW = (
    "    # Vulpy gateway usage.cost passthrough (vulpy patch): when the gateway\n"
    "    # reported an exact per-call cost, prefer it over the models.dev-style\n"
    "    # estimate (which is unknown for vulpy-* aliases and would zero out the\n"
    "    # session cost).  The MoA advisor folding below is unchanged.\n"
    "    _actual_cost = canonical_usage.actual_cost_usd\n"
    "    if _actual_cost is not None:\n"
    "        cost_result = CostResult(\n"
    "            amount_usd=Decimal(str(_actual_cost)),\n"
    "            status=\"actual\",\n"
    "            source=\"provider_generation_api\",\n"
    "            label=f\"${_actual_cost:.4f}\",\n"
    "        )\n"
    "    _cost_delta = float(cost_result.amount_usd) if cost_result.amount_usd is not None else None\n"
)

SUBSTITUTIONS: List[Tuple[str, str, str, str]] = [
    ("types.py Usage cost field", "agent/transports/types.py", TYPES_OLD, TYPES_NEW),
    ("types.py Optional import + helper", "agent/transports/types.py", TYPES_HELPER_OLD, TYPES_HELPER_NEW),
    ("types.py Usage.from_openai cost", "agent/transports/types.py", TYPES_FROM_OPENAI_OLD, TYPES_FROM_OPENAI_NEW),
    ("usage_pricing.py CanonicalUsage field", "agent/usage_pricing.py", USAGE_PRICING_USAGE_OLD, USAGE_PRICING_USAGE_NEW),
    ("usage_pricing.py _raw_usage_cost helper", "agent/usage_pricing.py", USAGE_PRICING_HELPER_OLD, USAGE_PRICING_HELPER_NEW),
    ("usage_pricing.py normalize_usage returns cost", "agent/usage_pricing.py", USAGE_PRICING_NORM_OLD, USAGE_PRICING_NORM_NEW),
    ("turn_usage.py imports", "agent/turn_usage.py", TURN_USAGE_IMPORT_OLD, TURN_USAGE_IMPORT_NEW),
    ("turn_usage.py prefer actual cost", "agent/turn_usage.py", TURN_USAGE_OLD, TURN_USAGE_NEW),
]


def apply_text(src: str, file_key: str) -> str:
    """Return the patched source; raise SystemExit on drift (fail-closed)."""
    if IDEMPOTENCY_MARK in src:
        return src
    for label, key, old, new in SUBSTITUTIONS:
        if key != file_key:
            continue
        count = src.count(old)
        if count != 1:
            raise SystemExit(
                "anchor mismatch (%d found, 1 expected) for %s: %r\n"
                "  File: %s\n"
                "  hermes-agent changed shape -- update\n"
                "  extensions/hermes-agent-patches/patch-vulpy-usage-cost.py"
                % (count, label, old[:80], file_key)
            )
        src = src.replace(old, new, 1)
    return src


# TYPES_HELPER_* also inserts the Optional import, so no separate entry.
def apply(root: str) -> int:
    """Patch the three files under ``root``.  0 = success/idempotent, 1 = drift."""
    targets = [
        "agent/transports/types.py",
        "agent/usage_pricing.py",
        "agent/turn_usage.py",
    ]
    for rel in targets:
        path = f"{root.rstrip('/')}/{rel}"
        try:
            with open(path, encoding="utf-8") as f:
                src = f.read()
        except OSError as exc:
            print(f"[vulpy-cost] FATAL: cannot read {path}: {exc}", file=sys.stderr)
            return 1

        if IDEMPOTENCY_MARK in src:
            print(f"[vulpy-cost] Already patched ({IDEMPOTENCY_MARK} found in {path})")
            continue

        for label, key, old, new in SUBSTITUTIONS:
            if key != rel:
                continue
            count = src.count(old)
            if count != 1:
                print(
                    "anchor mismatch (%d found, 1 expected) for %s: %r\n"
                    "  File: %s\n"
                    "  hermes-agent changed shape -- update\n"
                    "  extensions/hermes-agent-patches/patch-vulpy-usage-cost.py"
                    % (count, label, old[:80], path),
                    file=sys.stderr,
                )
                return 1
            src = src.replace(old, new, 1)

        try:
            compile(src, path, "exec")
        except SyntaxError as exc:
            print(f"[vulpy-cost] FATAL: patched source does not compile: {exc}", file=sys.stderr)
            return 1

        with open(path, "w", encoding="utf-8") as f:
            f.write(src)
        print(f"[vulpy-cost] patched {rel}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(f"Usage: {sys.argv[0]} /path/to/hermes-agent", file=sys.stderr)
        sys.exit(1)
    sys.exit(apply(sys.argv[1]))
