#!/usr/bin/env python3
"""Regression test for the extensions-media-path image patch gate."""
import importlib.util
import tempfile
from pathlib import Path

SCRIPT = Path(__file__).with_name("patch-webui-extensions-media-path.py")
spec = importlib.util.spec_from_file_location("media_path_patch", SCRIPT)
assert spec and spec.loader
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

with tempfile.TemporaryDirectory() as directory:
    target = Path(directory) / "ui.js"
    target.write_text("function render(ref) {\n" + module.OLD + "\n}\n", encoding="utf-8")
    setattr(module, "TARGET", str(target))
    assert module.apply_patch() == 0
    patched = target.read_text(encoding="utf-8")
    assert patched.count("// VULPY PATCH MARK: vulpy-extensions-media-path") == 1
    assert "if(ref.startsWith('/extensions/')||ref.startsWith('/static/'))" in patched
    assert "mediaKindForName(ref.split('?')[0])" in patched
    assert module.apply_patch() == 0
    assert target.read_text(encoding="utf-8").count("// VULPY PATCH MARK: vulpy-extensions-media-path") == 1

print("patch-webui-extensions-media-path: PASS")
