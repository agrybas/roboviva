#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Fail if a roboviva wheel is larger than the fixed ceiling (02 section 8.3, D41, H6).

The ceiling is ONE constant, changed only in a reviewed pull request; there is no baseline file
and no ratchet. The wheel holds the code, Liberation Sans (four faces), the symbol font and the
licence texts. Compiled dependencies (pydantic-core, Pillow) are separate distributions.

Usage: check_wheel_size.py WHEEL [WHEEL ...]
"""

from __future__ import annotations

import sys
from pathlib import Path

MAX_WHEEL_BYTES = 4 * 1024 * 1024


def check(wheel: Path, ceiling: int = MAX_WHEEL_BYTES) -> str | None:
    """A problem description if ``wheel`` is over ``ceiling``, else None."""
    size = wheel.stat().st_size
    if size > ceiling:
        return f"{wheel}: {size} bytes is over the {ceiling} byte ceiling"
    return None


def main(argv: list[str] | None = None) -> int:
    """Check every wheel named on the command line; return the exit code."""
    args = sys.argv[1:] if argv is None else argv
    if not args:
        print("usage: check_wheel_size.py WHEEL [WHEEL ...]", file=sys.stderr)
        return 2
    problems = [p for p in (check(Path(a)) for a in args) if p]
    for problem in problems:
        print(problem)
    if not problems:
        sizes = ", ".join(f"{Path(a).name} {Path(a).stat().st_size}" for a in args)
        print(f"check_wheel_size: ok ({sizes}; ceiling {MAX_WHEEL_BYTES})")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
