# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Tests for tools/check_harness_ratchet.py."""

import importlib.util
import subprocess
from pathlib import Path

import pytest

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


def test_list_growth_relative_to_base_fails(tmp_path: Path) -> None:
    base = tmp_path / "base.txt"
    ratchet.main([str(_junit(tmp_path / "a.xml", ["a"], ["b"])), "--write", "--list", str(base)])
    listing = tmp_path / "list.txt"
    junit = _junit(tmp_path / "b.xml", ["a", "b"], [])
    ratchet.main([str(junit), "--write", "--list", str(listing)])
    assert ratchet.main([str(junit), "--list", str(listing), "--base", str(base)]) == 1


def test_shrinking_or_identical_list_passes_against_base(tmp_path: Path) -> None:
    base = tmp_path / "base.txt"
    ratchet.main([str(_junit(tmp_path / "a.xml", ["a", "b"], [])), "--write", "--list", str(base)])
    same = _junit(tmp_path / "s.xml", ["a", "b"], [])
    assert ratchet.main([str(same), "--list", str(base), "--base", str(base)]) == 0
    shrunk = tmp_path / "shrunk.txt"
    smaller = _junit(tmp_path / "t.xml", ["a"], ["b"])
    ratchet.main([str(smaller), "--write", "--list", str(shrunk)])
    assert ratchet.main([str(smaller), "--list", str(shrunk), "--base", str(base)]) == 0


def test_missing_list_means_nothing_may_fail(tmp_path: Path) -> None:
    listing = tmp_path / "none.txt"
    assert ratchet.main([str(_junit(tmp_path / "a.xml", [], ["a"])), "--list", str(listing)]) == 0
    assert ratchet.main([str(_junit(tmp_path / "b.xml", ["a"], [])), "--list", str(listing)]) == 1


def _git(repo: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(repo), *args],  # noqa: S607
        capture_output=True,
        encoding="utf-8",
        check=True,
    )
    return done.stdout.strip()


def _repo_with_base_list(tmp_path: Path, ids: list[str] | None) -> tuple[Path, str]:
    repo = tmp_path / "repo"
    (repo / "tools").mkdir(parents=True)
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "t@example.invalid")
    _git(repo, "config", "user.name", "t")
    _git(repo, "config", "commit.gpgsign", "false")
    (repo / "README").write_text("x", encoding="utf-8")
    if ids is not None:
        (repo / ratchet.LIST_PATH_IN_REPO).write_text(
            "".join(f"{i}\n" for i in ids), encoding="utf-8"
        )
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")
    return repo, _git(repo, "rev-parse", "HEAD")


def test_base_sha_reads_the_committed_list(tmp_path: Path) -> None:
    repo, sha = _repo_with_base_list(tmp_path, ["tests.t::a"])
    assert ratchet.resolve_base(sha, require=True, repo=repo) == ({"tests.t::a"}, True)


def test_a_base_without_a_list_warns_and_fails_only_when_required(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, sha = _repo_with_base_list(tmp_path, None)
    assert ratchet.resolve_base(sha, require=False, repo=repo) == (None, True)
    assert "growth check was NOT run" in capsys.readouterr().err
    assert ratchet.resolve_base(sha, require=True, repo=repo) == (None, False)


@pytest.mark.parametrize("sha", ["", "0" * 40])
def test_an_empty_or_zero_base_sha_is_never_silent(
    sha: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, _ = _repo_with_base_list(tmp_path, ["x"])
    assert ratchet.resolve_base(sha, require=False, repo=repo) == (None, True)
    assert "NOT run" in capsys.readouterr().err
    assert ratchet.resolve_base(sha, require=True, repo=repo) == (None, False)


def test_a_base_commit_missing_from_the_clone_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, _ = _repo_with_base_list(tmp_path, ["x"])
    assert ratchet.resolve_base("1" * 40, require=False, repo=repo) == (None, False)
    assert "not in this clone" in capsys.readouterr().err


def test_main_with_an_unresolvable_required_base_fails_and_with_none_given_warns(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    junit = _junit(tmp_path / "a.xml", [], ["a"])
    listing = tmp_path / "list.txt"
    assert ratchet.main([str(junit), "--list", str(listing)]) == 0
    assert "growth check was NOT run" in capsys.readouterr().err
    args = [str(junit), "--list", str(listing), "--base-sha", "0" * 40, "--require-base"]
    assert ratchet.main(args) == 1


def test_allow_growth_is_an_explicit_noticed_skip(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    base = tmp_path / "base.txt"
    ratchet.main([str(_junit(tmp_path / "a.xml", ["a"], ["b"])), "--write", "--list", str(base)])
    listing = tmp_path / "list.txt"
    junit = _junit(tmp_path / "b.xml", ["a", "b"], [])
    ratchet.main([str(junit), "--write", "--list", str(listing)])
    args = [str(junit), "--list", str(listing), "--allow-growth", "harness baseline growth label"]
    assert ratchet.main(args) == 0
    assert "skipped on purpose" in capsys.readouterr().err
