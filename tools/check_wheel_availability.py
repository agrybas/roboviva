#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Fail if a dependency would need a source build on a supported interpreter and platform.

02 section 8.2 ("wheel availability"): the guarantee that riders and the Lambda zip install wheels
only is a CI check, not a one-off observation. For every interpreter version V and platform P the
tool resolves ``pyproject.toml`` with all extras three ways:

* **locked**, wheels only, constrained to the versions in ``uv.lock`` (``uv export`` as ``-c``):
  proves the set CI, the image and the Lambda zip really install has a wheel. **Always blocking.**
* **newest**, wheels only, and **newest**, sdists allowed: if they fail or differ, the newest
  release of some dependency is sdist-only (or has no wheel for the pair) and ``--only-binary``
  backed off to an older one, which is where a rider's install would try a source build. This
  depends on what PyPI shows today, not on the pull request, so it must not turn an unrelated pull
  request red: ``--newest warn`` (the default) prints a warning annotation and exits 0,
  ``--newest fail`` (the scheduled weekly job) fails, ``--newest skip`` leaves it out.

With no network it exits 2 ("could not reach the package index") instead of claiming a missing
wheel. The ``build`` job runs it for 3.12 and 3.14; ``--next`` adds 3.15 (the weekly leg).

Usage: check_wheel_availability.py [--newest warn|fail|skip] [--next] [--python-version V ...]
                                   [--platform P ...]
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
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


_OFFLINE = ("network", "dns error", "error sending request", "failed to fetch", "connection")


class Offline(Exception):
    """The package index could not be reached."""


def command(
    uv: str,
    version: str,
    platform: str,
    *,
    constraints: Path | None = None,
    only_binary: bool = True,
) -> list[str]:
    """The ``uv pip compile`` invocation for one interpreter version and platform."""
    cmd = [uv, "pip", "compile", "--quiet", "--no-header", "--no-annotate"]
    if only_binary:
        cmd += ["--only-binary", ":all:"]
    cmd += ["--python-version", version, "--python-platform", platform]
    if constraints is not None:
        cmd += ["-c", str(constraints)]
    cmd.append("pyproject.toml")
    for extra in EXTRAS:
        cmd += ["--extra", extra]
    return cmd


def export_constraints(uv: str, target: Path) -> None:
    """Write the locked runtime versions (every extra, no dev group) as a constraints file."""
    done = subprocess.run(  # noqa: S603 - fixed argv
        [
            uv,
            "export",
            "--frozen",
            "--no-dev",
            "--all-extras",
            "--no-emit-project",
            "--no-hashes",
            "--output-file",
            str(target),
        ],
        cwd=ROOT,
        capture_output=True,
        encoding="utf-8",
        check=False,
    )
    if done.returncode != 0:
        raise SystemExit(f"check_wheel_availability: uv export failed: {done.stderr.strip()[:300]}")


def _compile(cmd: list[str]) -> tuple[bool, str]:
    done = subprocess.run(  # noqa: S603 - argv built by command()
        cmd, cwd=ROOT, capture_output=True, encoding="utf-8", check=False
    )
    if done.returncode == 0:
        return True, done.stdout
    detail = " ".join(done.stderr.split())
    if any(marker in detail.lower() for marker in _OFFLINE):
        raise Offline(detail[:300])
    return False, detail[:400]


def check_one(
    uv: str,
    version: str,
    platform: str,
    constraints: Path | None = None,
    *,
    newest: bool = True,
) -> tuple[str | None, str | None]:
    """``(blocking, advisory)`` problem descriptions for one pair; None when there is none.

    The locked leg is blocking. The newest-release legs are advisory (see the module docstring).
    """
    where = f"python {version} on {platform}"
    if constraints is not None:
        ok, out = _compile(command(uv, version, platform, constraints=constraints))
        if not ok:
            return f"{where}, locked versions: {out}", None
    if not newest:
        return None, None
    ok, binary = _compile(command(uv, version, platform))
    if not ok:
        return None, f"{where}, newest releases: {binary}"
    ok, anything = _compile(command(uv, version, platform, only_binary=False))
    if ok and anything != binary:
        differing = sorted(set(anything.splitlines()) ^ set(binary.splitlines()))
        return None, f"{where}: the newest release of a dependency has no wheel: {differing[:4]}"
    return None, None


def main(argv: Sequence[str] | None = None) -> int:
    """Resolve every pair; return the exit code."""
    parser = argparse.ArgumentParser(description="Wheel availability for every dependency")
    parser.add_argument("--next", action="store_true", help=f"also check {NEXT_VERSION}")
    parser.add_argument("--python-version", action="append", help="override the versions")
    parser.add_argument("--platform", action="append", help="override the platforms")
    parser.add_argument("--no-lock", action="store_true", help="skip the locked-versions leg")
    parser.add_argument(
        "--newest",
        choices=("warn", "fail", "skip"),
        default="warn",
        help="the newest-release legs: warn (default; exit 0), fail (scheduled) or skip",
    )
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
    with tempfile.TemporaryDirectory() as folder:
        constraints: Path | None = None
        if not args.no_lock:
            constraints = Path(folder) / "locked.txt"
            export_constraints(uv, constraints)
        try:
            with ThreadPoolExecutor(max_workers=4) as pool:
                results = list(
                    pool.map(
                        lambda pair: check_one(
                            uv, pair[0], pair[1], constraints, newest=args.newest != "skip"
                        ),
                        pairs,
                    )
                )
        except Offline as exc:
            print(
                f"check_wheel_availability: could not reach the package index: {exc}",
                file=sys.stderr,
            )
            return 2
    problems = [blocking for blocking, _ in results if blocking]
    advisories = [advice for _, advice in results if advice]
    if args.newest == "fail":
        problems += advisories
    for problem in problems:
        print(f"NO WHEEL: {problem}")
    if args.newest == "warn":
        for advice in advisories:
            if os.environ.get("GITHUB_ACTIONS") == "true":
                print(f"::warning title=wheel availability::{advice}")
            print(f"WARNING (not blocking; PyPI today, not this change): {advice}")
    if not problems:
        print(f"check_wheel_availability: ok ({len(pairs)} interpreter/platform pairs)")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
