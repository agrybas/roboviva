#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Enforce the ``__lazy_modules__`` rules of 02-core-library.md section 8.4.

* The list is declared only in the modules the specification names (ALLOWED), and never in a
  model module (FORBIDDEN gets a sharper message).
* Every listed name is also imported by a plain module-level ``import``/``from`` statement,
  outside ``try``/``with``, in the same file (otherwise it is dead or silently eager).
* The ``lazy import`` soft keyword (PEP 810, a SyntaxError before 3.15) appears nowhere.

Usage: check_lazy_modules.py [PATH ...]   (default: every .py under src, tests and tools)
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"

# Modules (relative to src/) that may declare __lazy_modules__.
ALLOWED = frozenset({"roboviva/api.py"})
# Modules (relative to src/) that must never declare it: annotations force reification.
FORBIDDEN = frozenset(
    {
        "roboviva/_base.py",
        "roboviva/contract.py",
        "roboviva/problem.py",
        "roboviva/settings.py",
        "roboviva/events.py",
        "roboviva/ports.py",
        "roboviva/templates/base.py",
        "roboviva/sheet/model.py",
    }
) | frozenset(f"roboviva/model/{n}.py" for n in ("__init__", "enums", "entry", "route", "text"))

LAZY_KEYWORD = re.compile(r"^\s*lazy\s+(?:import|from)\b", re.MULTILINE)


def _declared(tree: ast.Module) -> tuple[list[str], int] | None:
    """Return (names, line) of the module-level ``__lazy_modules__`` assignment, if any."""
    for node in tree.body:
        targets: list[ast.expr] = []
        value: ast.expr | None = None
        if isinstance(node, ast.Assign):
            targets, value = list(node.targets), node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets, value = [node.target], node.value
        if any(isinstance(t, ast.Name) and t.id == "__lazy_modules__" for t in targets):
            names: list[str] = []
            if isinstance(value, ast.List | ast.Tuple):
                names = [
                    e.value
                    for e in value.elts
                    if isinstance(e, ast.Constant) and isinstance(e.value, str)
                ]
            return names, node.lineno
    return None


def _plain_imports(tree: ast.Module) -> set[str]:
    """Names imported by module-level statements that are not inside try/with/if blocks."""
    found: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found.add(node.module)
            found.update(f"{node.module}.{alias.name}" for alias in node.names)
    return found


def check_file(path: Path, rel_to_src: str | None) -> list[str]:
    """Return the problems found in one file."""
    text = path.read_text(encoding="utf-8")
    problems = [
        f"{path}:{text.count(chr(10), 0, m.start()) + 1}: the 'lazy import' keyword is not allowed"
        for m in LAZY_KEYWORD.finditer(text)
    ]
    try:
        tree = ast.parse(text)
    except SyntaxError as exc:
        return [*problems, f"{path}: cannot parse: {exc}"]
    declared = _declared(tree)
    if declared is None:
        return problems
    names, line = declared
    where = f"{path}:{line}"
    if rel_to_src in FORBIDDEN:
        problems.append(f"{where}: model modules must not declare __lazy_modules__")
    elif rel_to_src not in ALLOWED:
        problems.append(f"{where}: __lazy_modules__ is not allowed in this module")
    imported = _plain_imports(tree)
    problems.extend(
        f"{where}: {name!r} is listed but not imported by a plain module-level import"
        for name in names
        if name not in imported
    )
    return problems


def collect() -> list[Path]:
    """Return every Python file under src, tests and tools (excluding this script)."""
    self_path = Path(__file__).resolve()
    files: list[Path] = []
    for name in ("src", "tests", "tools"):
        base = ROOT / name
        if base.is_dir():
            files.extend(p for p in sorted(base.rglob("*.py")) if p.resolve() != self_path)
    return files


def main(argv: list[str] | None = None) -> int:
    """Check the given paths (or the default set); return the process exit code."""
    args = sys.argv[1:] if argv is None else argv
    files = [Path(a) for a in args] if args else collect()
    problems: list[str] = []
    for path in files:
        try:
            rel = path.resolve().relative_to(SRC).as_posix()
        except ValueError:
            rel = None
        problems.extend(check_file(path, rel))
    for problem in problems:
        print(problem)
    if not problems:
        print(f"check_lazy_modules: {len(files)} files ok")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
