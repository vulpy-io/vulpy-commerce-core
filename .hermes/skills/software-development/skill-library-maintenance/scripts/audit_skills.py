#!/usr/bin/env python3
"""Strict, read-only audit of a Hermes skill tree.

Usage:
    python3 audit_skills.py [ROOT] [--include-archive] [--json]

Exits 1 on a hard error: unparseable frontmatter, missing name or description,
duplicate names, name/directory mismatch, description over 1024 characters, or
an empty body. A missing license is reported as a warning only.
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import sys

try:
    import yaml
except ImportError:  # pragma: no cover
    sys.exit("PyYAML is required: install it in the agent environment first")


def iter_skill_files(root: str, include_archive: bool):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in {".git", "node_modules"}]
        if not include_archive:
            dirnames[:] = [d for d in dirnames if d != ".archive"]
        if "SKILL.md" in filenames:
            yield os.path.join(dirpath, "SKILL.md")


def parse_frontmatter(path: str):
    with open(path, encoding="utf-8", errors="replace") as handle:
        text = handle.read().lstrip("\ufeff")
    if not text.startswith("---"):
        return None, text, "missing frontmatter"
    end = text.find("\n---", 3)
    if end < 0:
        return None, text, "unterminated frontmatter"
    try:
        meta = yaml.safe_load(text[3:end])
    except yaml.YAMLError as exc:
        return None, text[end + 4 :], "yaml: " + " ".join(str(exc).split())
    if not isinstance(meta, dict):
        return None, text[end + 4 :], "frontmatter is not a mapping"
    return meta, text[end + 4 :], None


def main() -> int:
    parser = argparse.ArgumentParser()
    hermes_home = os.environ.get("HERMES_HOME") or os.path.expanduser("~/.hermes")
    parser.add_argument("root", nargs="?", default=os.path.join(hermes_home, "skills"))
    parser.add_argument("--include-archive", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    root = os.path.abspath(args.root)
    paths = sorted(iter_skill_files(root, args.include_archive))
    errors: list[dict] = []
    warnings: list[dict] = []
    names: collections.Counter = collections.Counter()

    for path in paths:
        rel = os.path.relpath(path, root)
        directory = os.path.basename(os.path.dirname(path))
        meta, body, problem = parse_frontmatter(path)
        if problem:
            errors.append({"path": rel, "problem": problem})
            continue
        name = meta.get("name")
        description = meta.get("description") or ""
        if not name:
            errors.append({"path": rel, "problem": "missing name"})
        else:
            names[str(name)] += 1
            if str(name) != directory:
                errors.append({
                    "path": rel,
                    "problem": f"name {name!r} != directory {directory!r}",
                })
        if not description:
            errors.append({"path": rel, "problem": "missing description"})
        elif len(description) > 1024:
            errors.append({
                "path": rel,
                "problem": f"description {len(description)} > 1024",
            })
        if not body.strip():
            errors.append({"path": rel, "problem": "empty body"})
        if not meta.get("license"):
            warnings.append({"path": rel, "problem": "missing license"})

    for name, count in names.items():
        if count > 1:
            errors.append({"path": "*", "problem": f"duplicate skill name {name!r} x{count}"})

    report = {
        "root": root,
        "skills": len(paths),
        "unique_names": len(names),
        "errors": errors,
        "warnings": warnings,
    }
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(f"root: {root}")
        print(f"skills: {len(paths)}  unique names: {len(names)}")
        print(f"errors: {len(errors)}  warnings: {len(warnings)}")
        for item in errors:
            print(f"  ERROR {item['path']}: {item['problem']}")
        for item in warnings:
            print(f"  WARN  {item['path']}: {item['problem']}")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
