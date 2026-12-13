# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The duplicated version constant must equal pyproject.toml."""

import tomllib
from pathlib import Path

import pytest

import roboviva
from roboviva import _version

ROOT = Path(__file__).resolve().parents[2]


def test_version_matches_pyproject() -> None:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert _version.__version__ == data["project"]["version"]


def test_package_exports_version() -> None:
    assert roboviva.__version__ == _version.__version__


def test_unknown_attribute_raises() -> None:
    with pytest.raises(AttributeError, match="does_not_exist"):
        roboviva.does_not_exist  # noqa: B018


def test_dir_lists_lazy_exports() -> None:
    assert {"generate", "Request", "__version__"} <= set(dir(roboviva))


def test_lazy_export_imports_its_module_on_first_access(monkeypatch: pytest.MonkeyPatch) -> None:
    import posixpath

    monkeypatch.setitem(roboviva._LAZY_EXPORTS, "join", "posixpath")
    try:
        assert roboviva.join is posixpath.join
        assert vars(roboviva)["join"] is posixpath.join  # cached after the first access
    finally:
        vars(roboviva).pop("join", None)
