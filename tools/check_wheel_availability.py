#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Fail if a dependency would need a source build on a supported interpreter and platform.

02 section 8.2 ("wheel availability"): the guarantee that riders and the Lambda zip install wheels
only is a CI check, not a one-off observation. For every interpreter version V and platform P the
tool resolves ``pyproject.toml`` with all extras, wheels only:

  uv pip compile --only-binary :all: --python-version V --python-platform P pyproject.toml \
      --extra server --extra aws

and fails if any resolution fails (a dependency that has no wheel for that pair). The ``build`` job
runs it for 3.12 and 3.14; ``--next`` adds 3.15 (the non-blocking weekly leg).

Usage: check_wheel_availability.py [--next] [--python-version V ...] [--platform P ...]
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

ROOT = Path(__file__).resolve().parent.parent

PYTHON_VERSIONS = ("3.12", "3.14")
NEXT_VERSION = "3.15"
PLATFORMS = (
    "aarch64-apple-darwin",
    "x86_64-apple-darwin",
    "x86_64-unknown-linux-gnu",
    "aarch64-unknown-linux-gnu",
    "x86_64-pc-windows-msvc",
    "aarch64-manylinux_2_34",  # the Lambda arm64 runtime
    "x86_64-manylinux_2_34",  # the Lambda x86_64 runtime
)
EXTRAS = ("server", "aws")


def command(uv: str, version: str, platform: str) -> list[str]:
    """The ``uv pip compile`` invocation for one interpreter version and platform."""
    cmd = [
        uv,
        "pip",
        "compile",
        "--quiet",
        "--no-header",
        "--only-binary",
        ":all:",
        "--python-version",
        version,
        "--python-platform",
        platform,
        "pyproject.toml",
    ]
    for extra in EXTRAS:
        cmd += ["--extra", extra]
    return cmd


def check_one(uv: str, version: str, platform: str) -> str | None:
    """A problem description for one pair, or None when every dependency has a wheel."""
    done = subprocess.run(  # noqa: S603 - fixed argv built above
        command(uv, version, platform),
        cwd=ROOT,
        capture_output=True,
        encoding="utf-8",
        check=False,
    )
    if done.returncode == 0:
        return None
    detail = " ".join(done.stderr.split())[:400]
    return f"python {version} on {platform}: {detail}"


def main(argv: Sequence[str] | None = None) -> int:
    """Resolve every pair; return the exit code."""
    parser = argparse.ArgumentParser(description="Wheel availability for every dependency")
    parser.add_argument("--next", action="store_true", help=f"also check {NEXT_VERSION}")
    parser.add_argument("--python-version", action="append", help="override the versions")
    parser.add_argument("--platform", action="append", help="override the platforms")
    args = parser.parse_args(argv)
    uv = shutil.which("uv")
    if uv is None:
        print("check_wheel_availability: uv is not installed", file=sys.stderr)
        return 2
    versions = tuple(args.python_version or PYTHON_VERSIONS)
    if args.next:
        versions += (NEXT_VERSION,)
    platforms = tuple(args.platform or PLATFORMS)
    pairs = [(v, p) for v in versions for p in platforms]
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda pair: check_one(uv, *pair), pairs))
    problems = [r for r in results if r]
    for problem in problems:
        print(f"NO WHEEL: {problem}")
    if not problems:
        print(f"check_wheel_availability: ok ({len(pairs)} interpreter/platform pairs)")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
