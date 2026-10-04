"""
Every frontend module must parse as an ES module.

`node --check file.js` parses a .js file as CommonJS-or-module by sniffing,
and it accepted main.js while browsers refused it: a binding imported twice is
a SyntaxError only under module semantics, and the whole app rendered as a
blank page. Copying each file to .mjs forces module parsing, which is what the
browser does with <script type="module">.
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

FRONTEND_SRC = Path(__file__).resolve().parents[1] / "frontend" / "src"
NODE = shutil.which("node")
MODULES = sorted(p for p in FRONTEND_SRC.rglob("*.js"))


@pytest.mark.skipif(NODE is None, reason="node is not installed")
@pytest.mark.parametrize("module", MODULES, ids=lambda p: p.relative_to(FRONTEND_SRC).as_posix())
def test_module_parses_as_es_module(module: Path, tmp_path: Path):
    copy = tmp_path / (module.stem + ".mjs")
    copy.write_text(module.read_text(encoding="utf-8"), encoding="utf-8")
    result = subprocess.run([NODE, "--check", str(copy)], capture_output=True, text=True)
    assert result.returncode == 0, f"{module.name} is not a valid ES module:\n{result.stderr}"
