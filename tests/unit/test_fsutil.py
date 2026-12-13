# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Tests for roboviva._fsutil.atomic_write."""

import os
import stat
import sys
from pathlib import Path

import pytest

from roboviva._fsutil import atomic_write

posix_only = pytest.mark.skipif(sys.platform == "win32", reason="POSIX permission bits")


def _leftovers(folder: Path) -> list[str]:
    return [p.name for p in folder.iterdir() if p.name.endswith(".tmp")]


def test_creates_file(tmp_path: Path) -> None:
    target = tmp_path / "out.pdf"
    atomic_write(target, b"hello")
    assert target.read_bytes() == b"hello"
    assert _leftovers(tmp_path) == []


def test_accepts_str_path(tmp_path: Path) -> None:
    atomic_write(str(tmp_path / "s.bin"), b"x")
    assert (tmp_path / "s.bin").read_bytes() == b"x"


def test_overwrites_existing(tmp_path: Path) -> None:
    target = tmp_path / "out.pdf"
    target.write_bytes(b"old")
    atomic_write(target, b"new")
    assert target.read_bytes() == b"new"


def test_missing_folder_raises_oserror(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        atomic_write(tmp_path / "nope" / "out.pdf", b"x")


def test_directory_target_raises(tmp_path: Path) -> None:
    (tmp_path / "adir").mkdir()
    with pytest.raises(IsADirectoryError):
        atomic_write(tmp_path / "adir", b"x")
    assert _leftovers(tmp_path) == []


@posix_only
def test_new_file_mode_follows_umask(tmp_path: Path) -> None:
    old = os.umask(0o027)
    try:
        atomic_write(tmp_path / "f", b"x")
    finally:
        os.umask(old)
    assert stat.S_IMODE((tmp_path / "f").stat().st_mode) == 0o640


@posix_only
def test_umask_is_never_touched(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(mask: int) -> int:
        raise AssertionError("os.umask must not be called (it is process-wide)")

    old = os.umask(0o022)
    try:
        monkeypatch.setattr(os, "umask", forbidden)
        atomic_write(tmp_path / "f", b"x")
    finally:
        monkeypatch.undo()
        os.umask(old)
    assert stat.S_IMODE((tmp_path / "f").stat().st_mode) == 0o644


@posix_only
def test_replaced_file_drops_setuid_and_sticky_bits(tmp_path: Path) -> None:
    target = tmp_path / "f"
    target.write_bytes(b"old")
    target.chmod(0o4755)
    atomic_write(target, b"new")
    assert stat.S_IMODE(target.stat().st_mode) == 0o755


@posix_only
def test_replaced_file_keeps_mode(tmp_path: Path) -> None:
    target = tmp_path / "f"
    target.write_bytes(b"old")
    target.chmod(0o604)
    atomic_write(target, b"new")
    assert stat.S_IMODE(target.stat().st_mode) == 0o604


@posix_only
def test_explicit_mode_wins(tmp_path: Path) -> None:
    target = tmp_path / "f"
    target.write_bytes(b"old")
    target.chmod(0o644)
    atomic_write(target, b"new", mode=0o600)
    assert stat.S_IMODE(target.stat().st_mode) == 0o600


@posix_only
def test_symlink_is_replaced_not_followed(tmp_path: Path) -> None:
    real = tmp_path / "real"
    real.write_bytes(b"keep")
    link = tmp_path / "link"
    link.symlink_to(real)
    atomic_write(link, b"new")
    assert real.read_bytes() == b"keep"
    assert not link.is_symlink()
    assert link.read_bytes() == b"new"


def test_failure_keeps_old_file_and_removes_temp(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "out.pdf"
    target.write_bytes(b"old")

    def boom(src: object, dst: object) -> None:
        raise OSError("replace failed")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError, match="replace failed"):
        atomic_write(target, b"new")
    assert target.read_bytes() == b"old"
    assert _leftovers(tmp_path) == []


def test_keyboard_interrupt_cleans_up(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "out.pdf"

    def interrupt(fd: int) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(os, "fsync", interrupt)
    with pytest.raises(KeyboardInterrupt):
        atomic_write(target, b"data")
    assert not target.exists()
    assert _leftovers(tmp_path) == []


def test_temp_file_is_hidden_and_in_target_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[str] = []
    real_replace = os.replace

    def spy(src: str, dst: object) -> None:
        seen.append(src)
        real_replace(src, dst)  # type: ignore[arg-type]

    monkeypatch.setattr(os, "replace", spy)
    atomic_write(tmp_path / "out.pdf", b"x")
    (src,) = seen
    assert Path(src).parent == tmp_path
    assert Path(src).name.startswith(".out.pdf.roboviva-")
    assert src.endswith(".tmp")
