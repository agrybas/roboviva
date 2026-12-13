# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The core never imports an adapter (import-linter contract 1 stand-in).

Contract 1 of 07 section 1.1 forbids `roboviva.adapters` from the core, but import-linter fails on
a package that does not exist yet and the adapters are a separate track. Until the first adapter
package lands (and contract 1 is added to pyproject.toml), this test scans the source instead.
"""

import ast
from pathlib import Path

import roboviva

SRC = Path(roboviva.__path__[0])


def _imported_modules(tree: ast.AST) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.add(node.module)
            names |= {f"{node.module}.{alias.name}" for alias in node.names}
        elif (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and node.value.startswith("roboviva.adapters")
        ):
            names.add(node.value)  # importlib.import_module("roboviva.adapters...")
    return names


def test_nothing_outside_adapters_imports_an_adapter() -> None:
    offenders = []
    for path in SRC.rglob("*.py"):
        relative = path.relative_to(SRC)
        if relative.parts[0] == "adapters" or relative.name == "__main__.py":
            continue  # __main__ is the one core-side file that names the CLI adapter
        tree = ast.parse(path.read_text(encoding="utf-8"))
        offenders += [
            f"{relative}: {name}"
            for name in sorted(_imported_modules(tree))
            if name == "roboviva.adapters" or name.startswith("roboviva.adapters.")
        ]
    assert offenders == []
