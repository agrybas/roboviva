# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Tests for roboviva._userdirs.user_cache_dir: the three platform branches."""

from pathlib import Path

import pytest

from roboviva import _userdirs
from roboviva._userdirs import user_cache_dir


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    return tmp_path


def test_macos(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_userdirs, "_platform", lambda: "darwin")
    assert user_cache_dir("roboviva") == home / "Library" / "Caches" / "roboviva"


def test_linux_default(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_userdirs, "_platform", lambda: "linux")
    monkeypatch.delenv("XDG_CACHE_HOME", raising=False)
    assert user_cache_dir("roboviva") == home / ".cache" / "roboviva"


def test_linux_xdg_absolute(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_userdirs, "_platform", lambda: "linux")
    xdg = home / "xdg"
    monkeypatch.setenv("XDG_CACHE_HOME", str(xdg))
    assert user_cache_dir("roboviva") == xdg / "roboviva"


@pytest.mark.parametrize("value", ["", "relative/dir"])
def test_linux_xdg_ignored_unless_absolute(
    home: Path, monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setattr(_userdirs, "_platform", lambda: "linux")
    monkeypatch.setenv("XDG_CACHE_HOME", value)
    assert user_cache_dir("roboviva") == home / ".cache" / "roboviva"


def test_other_unix_uses_linux_branch(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_userdirs, "_platform", lambda: "freebsd14")
    monkeypatch.delenv("XDG_CACHE_HOME", raising=False)
    assert user_cache_dir("roboviva") == home / ".cache" / "roboviva"


def test_windows_localappdata(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_userdirs, "_platform", lambda: "win32")
    local = home / "Local"
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    assert user_cache_dir("roboviva") == local / "roboviva" / "Cache"


def test_windows_without_localappdata(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_userdirs, "_platform", lambda: "win32")
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    assert user_cache_dir("roboviva") == home / "AppData" / "Local" / "roboviva" / "Cache"


def test_does_not_create_directory(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_userdirs, "_platform", lambda: "darwin")
    assert not user_cache_dir("roboviva").exists()
