# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Tests for tools/check_harness_ratchet.py."""

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "ratchet", ROOT / "tools" / "check_harness_ratchet.py"
)
assert spec is not None
assert spec.loader is not None
ratchet = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ratchet)


def _junit(path: Path, failing: list[str], passing: list[str]) -> Path:
    cases = "".join(
        f'<testcase classname="tests.t" name="{n}"><failure message="x"/></testcase>'
        for n in failing
    ) + "".join(f'<testcase classname="tests.t" name="{n}"/>' for n in passing)
    path.write_text(f"<testsuites><testsuite>{cases}</testsuite></testsuites>", encoding="utf-8")
    return path


def test_write_then_check_is_ok(tmp_path: Path) -> None:
    junit = _junit(tmp_path / "j.xml", ["a", "b[1]"], ["c"])
    listing = tmp_path / "list.txt"
    assert ratchet.main([str(junit), "--write", "--list", str(listing)]) == 0
    assert "tests.t::b[1]" in listing.read_text(encoding="utf-8")
    assert ratchet.main([str(junit), "--list", str(listing)]) == 0


def test_new_failure_fails(tmp_path: Path) -> None:
    listing = tmp_path / "list.txt"
    ratchet.main([str(_junit(tmp_path / "a.xml", ["a"], ["c"])), "--write", "--list", str(listing)])
    worse = _junit(tmp_path / "b.xml", ["a", "c"], [])
    assert ratchet.main([str(worse), "--list", str(listing)]) == 1


def test_listed_test_that_passes_must_come_off(tmp_path: Path) -> None:
    listing = tmp_path / "list.txt"
    ratchet.main(
        [str(_junit(tmp_path / "a.xml", ["a", "b"], [])), "--write", "--list", str(listing)]
    )
    better = _junit(tmp_path / "b.xml", ["a"], ["b"])
    assert ratchet.main([str(better), "--list", str(listing)]) == 1


def test_missing_list_means_nothing_may_fail(tmp_path: Path) -> None:
    listing = tmp_path / "none.txt"
    assert ratchet.main([str(_junit(tmp_path / "a.xml", [], ["a"])), "--list", str(listing)]) == 0
    assert ratchet.main([str(_junit(tmp_path / "b.xml", ["a"], [])), "--list", str(listing)]) == 1
