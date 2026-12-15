#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Ratchet for the ``--sut=new`` parity run (08-implementation-plan.md, rules for every milestone).

The harness may never get less green: a test that is not on the committed list of expected
failures must not fail, and a listed test that no longer fails must come off the list, so each
milestone shrinks it.  Strict xfails from ``harness/tests/divergences.py`` are not failures.

  check_harness_ratchet.py JUNIT_XML           compare a run with the expected-failure list
  check_harness_ratchet.py --write JUNIT_XML   regenerate the list from a run (never by hand)
  check_harness_ratchet.py JUNIT_XML --base F  also fail if the list gained ids relative to F
                                               (the base branch's list)
  check_harness_ratchet.py JUNIT_XML --base-sha SHA [--require-base]
                                               the same, with the list read from commit SHA (CI)
  check_harness_ratchet.py JUNIT_XML --allow-growth REASON
                                               skip the growth check on purpose (the PR label)

The growth check is never skipped silently: when no base list is given or it cannot be resolved,
the tool says so on stderr (a GitHub warning annotation under Actions).  With --require-base an
unresolvable base fails the run, so a pull request cannot slip past the check.

Regenerate locally (see harness/README.md):
  cd harness && .venv/bin/python -m pytest -q --junitxml=../.harness-junit.xml; cd ..
  uv run python tools/check_harness_ratchet.py --write .harness-junit.xml

The list is produced from a real run, outside the frozen harness trees.  The core track leaves only
the HTTP and CLI parity tests on it; the file can go when every adapter track is complete.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree

LIST_FILE = Path(__file__).resolve().parent / "harness_expected_failures.txt"
REPO_ROOT = Path(__file__).resolve().parent.parent
LIST_PATH_IN_REPO = "tools/harness_expected_failures.txt"


def failing_ids(junit: Path) -> set[str]:
    """Return the node ids of every failed or errored test case in a JUnit XML file."""
    root = ElementTree.parse(junit).getroot()  # noqa: S314 - our own pytest output
    failed: set[str] = set()
    for case in root.iter("testcase"):
        if case.find("failure") is not None or case.find("error") is not None:
            failed.add(f"{case.get('classname', '')}::{case.get('name', '')}")
    return failed


def read_list(path: Path) -> set[str]:
    """Return the expected-failure ids (blank lines and comments ignored)."""
    if not path.is_file():
        return set()
    lines = path.read_text(encoding="utf-8").splitlines()
    return {ln for ln in lines if ln and not ln.startswith("#")}


def _notice(message: str, *, error: bool = False) -> None:
    """Print a loud notice on stderr, as a workflow annotation under GitHub Actions."""
    kind = "error" if error else "warning"
    if os.environ.get("GITHUB_ACTIONS") == "true":
        print(f"::{kind} title=harness ratchet::{message}", file=sys.stderr)
    print(f"check_harness_ratchet: {kind.upper()}: {message}", file=sys.stderr)


def _git_show_list(sha: str, repo: Path) -> str | None:
    """Return the list file as committed at ``sha``, or None if that commit has none."""
    shown = subprocess.run(  # noqa: S603 - fixed git argv, the sha is checked by git itself
        ["git", "-C", str(repo), "show", f"{sha}:{LIST_PATH_IN_REPO}"],  # noqa: S607
        capture_output=True,
        encoding="utf-8",
        check=False,
    )
    return shown.stdout if shown.returncode == 0 else None


def resolve_base(
    sha: str, *, require: bool, repo: Path = REPO_ROOT
) -> tuple[set[str] | None, bool]:
    """Resolve the base branch's list from commit ``sha``.

    Returns ``(ids, ok)``: ``ids`` is None when the growth check cannot run, and ``ok`` is False
    when that must fail the run (``require`` set, or a base commit that is missing from the clone).
    """
    if not sha.strip("0 \n"):
        _notice(
            "no base commit (empty or all-zero sha): the growth check was NOT run", error=require
        )
        return None, not require
    exists = subprocess.run(  # noqa: S603 - fixed git argv
        ["git", "-C", str(repo), "cat-file", "-e", f"{sha}^{{commit}}"],  # noqa: S607
        capture_output=True,
        check=False,
    )
    if exists.returncode != 0:
        _notice(
            f"base commit {sha} is not in this clone (shallow?): the growth check cannot run",
            error=True,
        )
        return None, False
    text = _git_show_list(sha, repo)
    if text is None:
        _notice(
            f"the base commit {sha[:12]} has no {LIST_PATH_IN_REPO}: the growth check was NOT run",
            error=require,
        )
        return None, not require
    return {ln for ln in text.splitlines() if ln and not ln.startswith("#")}, True


def compare(failed: set[str], expected: set[str]) -> tuple[list[str], list[str]]:
    """Return (new failures, listed tests that no longer fail)."""
    return sorted(failed - expected), sorted(expected - failed)


def main(argv: list[str] | None = None) -> int:
    """Run the ratchet; return the process exit code."""
    parser = argparse.ArgumentParser(description="Parity-run ratchet")
    parser.add_argument("junit", type=Path)
    parser.add_argument("--write", action="store_true", help="regenerate the expected list")
    parser.add_argument("--list", type=Path, default=LIST_FILE)
    parser.add_argument("--base", type=Path, help="the base branch's list; the list may not grow")
    parser.add_argument("--base-sha", help="read the base list from this commit (CI)")
    parser.add_argument("--require-base", action="store_true", help="an unresolvable base fails")
    parser.add_argument("--allow-growth", metavar="REASON", help="skip the growth check on purpose")
    args = parser.parse_args(argv)
    failed = failing_ids(args.junit)
    if args.write:
        header = "# Generated by tools/check_harness_ratchet.py --write; never edit by hand.\n"
        body = "".join(f"{i}\n" for i in sorted(failed))
        args.list.write_text(header + body, encoding="utf-8")
        print(f"check_harness_ratchet: wrote {len(failed)} ids to {args.list}")
        return 0
    expected = read_list(args.list)
    base: set[str] | None = None
    base_ok = True
    if args.allow_growth:
        _notice(f"growth check skipped on purpose: {args.allow_growth}")
    elif args.base:
        base = read_list(args.base)
    elif args.base_sha is not None:
        base, base_ok = resolve_base(args.base_sha, require=args.require_base)
    else:
        _notice("no --base, --base-sha or --allow-growth given: the growth check was NOT run")
    grown = sorted(expected - base) if base is not None else []
    for node in grown:
        print(f"ADDED TO THE LIST (a regression relative to the base): {node}")
    new, fixed = compare(failed, expected)
    for node in new:
        print(f"NEWLY FAILING (not on the list): {node}")
    for node in fixed:
        print(f"NOW PASSING, remove from the list (regenerate with --write): {node}")
    if new or fixed or grown or not base_ok:
        return 1
    print(f"check_harness_ratchet: ok ({len(failed)} expected failures)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
