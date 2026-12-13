#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Check the exact Python pin (07-build-ci-and-security.md section 1.2).

* ``.python-version`` is an exact ``3.14.x``.
* Where they exist, the Dockerfile base-image tag, the Lambda ``Runtime`` and
  ``--python-version``, and the CI workflow agree with its minor. CI must read the pin from
  ``.python-version`` (``python-version-file``) or name the same minor; it may not name another.
* With ``--image-python-version X.Y.Z`` (passed by the ``image`` job from ``python -V`` in the
  built image), the patch equals ``.python-version``.

Files that do not exist yet (the Dockerfile and SAM template arrive with the adapters) are skipped.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PIN_MINOR = "3.14"
PIN_RE = re.compile(r"^3\.14\.\d+$")

# (relative file, regexes whose group 1 must be the pin's X.Y)
MINOR_CHECKS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("deploy/docker/Dockerfile", (r"^\s*FROM\s+(?:\S+/)?python:(\d+\.\d+)",)),
    (
        "deploy/aws/template.yaml",
        (r"Runtime:\s*python(\d+\.\d+)", r"--python-version\s+(\d+\.\d+)"),
    ),
)


def read_pin(root: Path) -> str:
    """Return the contents of ``.python-version``, validated as an exact 3.14.x."""
    pin = (root / ".python-version").read_text(encoding="utf-8").strip()
    if not PIN_RE.match(pin):
        raise SystemExit(f".python-version is {pin!r}; expected an exact 3.14.x")
    return pin


def check(root: Path, image_version: str | None) -> list[str]:
    """Return the list of problems found (empty when the pin is consistent)."""
    problems: list[str] = []
    try:
        pin = read_pin(root)
    except SystemExit as exc:
        return [str(exc)]
    minor = ".".join(pin.split(".")[:2])
    for rel, patterns in MINOR_CHECKS:
        path = root / rel
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        for pattern in patterns:
            for found in re.findall(pattern, text, flags=re.MULTILINE):
                if found != minor:
                    problems.append(f"{rel}: names Python {found}, the pin is {minor}")
    ci = root / ".github/workflows/ci.yml"
    if ci.is_file() and not any(
        ".python-version" in line
        for line in ci.read_text(encoding="utf-8").splitlines()
        if not line.lstrip().startswith("#")
    ):
        problems.append(".github/workflows/ci.yml: does not read the pin from .python-version")
    if image_version is not None and image_version != pin:
        problems.append(f"base image reports Python {image_version}, .python-version is {pin}")
    return problems


def main(argv: list[str] | None = None) -> int:
    """Run the check; return the process exit code."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--image-python-version", help="X.Y.Z reported by the built base image")
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args(argv)
    problems = check(args.root, args.image_python_version)
    for problem in problems:
        print(f"check_python_pin: {problem}")
    if not problems:
        print(f"check_python_pin: ok ({read_pin(args.root)})")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
