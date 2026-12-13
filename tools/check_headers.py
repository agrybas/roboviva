#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Fail unless every first-party ``.py`` file carries the AGPL-3.0-or-later header (D22).

The header is an SPDX line and a copyright line within the first lines of the file (after an
optional shebang). Empty files (a bare ``__init__.py``) are exempt. Legacy code and the existing
harness files are frozen and not checked; the harness files this project adds are listed below.

Usage: check_headers.py [PATH ...]   (default: the roots below, relative to the repository)
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPDX = "# SPDX-License-Identifier: AGPL-3.0-or-later"
COPYRIGHT_PREFIX = "# Copyright (C)"
HEADER_LINES = 5

# Directories scanned recursively, and individual files in the otherwise frozen harness.
SCAN_DIRS = ("src", "tests", "tools", "deploy")
HARNESS_FILES = (
    "harness/tests/new_backend.py",
    "harness/tests/new_backend_http.py",
    "harness/tests/new_backend_cli.py",
    "harness/tests/divergences.py",
)


def has_header(path: Path) -> bool:
    """Return True if ``path`` is empty or starts with the SPDX and copyright lines."""
    text = path.read_text(encoding="utf-8")
    if not text.strip():
        return True
    head = text.splitlines()[:HEADER_LINES]
    return SPDX in head and any(line.startswith(COPYRIGHT_PREFIX) for line in head)


def collect(root: Path) -> list[Path]:
    """Return every file the check covers under ``root``."""
    found: list[Path] = []
    for name in SCAN_DIRS:
        base = root / name
        if base.is_dir():
            found.extend(p for p in sorted(base.rglob("*.py")) if ".venv" not in p.parts)
    found.extend(root / rel for rel in HARNESS_FILES if (root / rel).is_file())
    return found


def main(argv: list[str] | None = None) -> int:
    """Check the given paths (or the default set); return the process exit code."""
    args = sys.argv[1:] if argv is None else argv
    files = [Path(a) for a in args] if args else collect(ROOT)
    missing = [p for p in files if not has_header(p)]
    for path in missing:
        print(f"{path}: missing the AGPL-3.0-or-later SPDX/copyright header")
    if missing:
        return 1
    print(f"check_headers: {len(files)} files ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
