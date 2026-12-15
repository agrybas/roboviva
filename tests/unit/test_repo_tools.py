# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Tests for the repository check scripts under tools/."""

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools" / f"{name}.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


HEADER = (
    "# SPDX-License-Identifier: AGPL-3.0-or-later\n# Copyright (C) 2026 Roboviva contributors\n"
)


def test_headers_accepts_good_empty_and_shebang(tmp_path: Path) -> None:
    mod = _load("check_headers")
    good = tmp_path / "good.py"
    good.write_text(HEADER + "x = 1\n", encoding="utf-8")
    shebang = tmp_path / "sb.py"
    shebang.write_text("#!/usr/bin/env python3\n" + HEADER, encoding="utf-8")
    empty = tmp_path / "__init__.py"
    empty.write_text("", encoding="utf-8")
    assert mod.main([str(good), str(shebang), str(empty)]) == 0


def test_headers_rejects_missing_or_partial(tmp_path: Path) -> None:
    mod = _load("check_headers")
    bare = tmp_path / "bare.py"
    bare.write_text("x = 1\n", encoding="utf-8")
    partial = tmp_path / "partial.py"
    partial.write_text(HEADER.splitlines()[0] + "\nx = 1\n", encoding="utf-8")
    assert mod.main([str(bare)]) == 1
    assert mod.main([str(partial)]) == 1


def test_headers_repository_is_clean() -> None:
    assert _load("check_headers").main([]) == 0


def _write_pin_repo(tmp_path: Path, pin: str) -> None:
    (tmp_path / ".python-version").write_text(pin + "\n", encoding="utf-8")


@pytest.mark.parametrize("pin", ["3.14.11", "3.14.0"])
def test_pin_accepts_exact_314(tmp_path: Path, pin: str) -> None:
    _write_pin_repo(tmp_path, pin)
    assert _load("check_python_pin").check(tmp_path, None) == []


@pytest.mark.parametrize("pin", ["3.14", "3.13.5", "3.15.3", "3.14.x"])
def test_pin_rejects_inexact_or_other_minor(tmp_path: Path, pin: str) -> None:
    _write_pin_repo(tmp_path, pin)
    assert _load("check_python_pin").check(tmp_path, None)


def test_pin_checks_image_patch_and_other_files(tmp_path: Path) -> None:
    mod = _load("check_python_pin")
    _write_pin_repo(tmp_path, "3.14.11")
    assert mod.check(tmp_path, "3.14.11") == []
    assert mod.check(tmp_path, "3.14.10")
    docker = tmp_path / "deploy" / "docker" / "Dockerfile"
    docker.parent.mkdir(parents=True)
    docker.write_text("FROM python:3.13-slim@sha256:abc\n", encoding="utf-8")
    assert any("Dockerfile" in p for p in mod.check(tmp_path, None))
    docker.write_text("FROM python:3.14-slim@sha256:abc\n", encoding="utf-8")
    assert mod.check(tmp_path, None) == []


def test_pin_ci_must_use_the_file_outside_comments(tmp_path: Path) -> None:
    mod = _load("check_python_pin")
    _write_pin_repo(tmp_path, "3.14.11")
    ci = tmp_path / ".github" / "workflows" / "ci.yml"
    ci.parent.mkdir(parents=True)
    ci.write_text("# reads .python-version\njobs: {}\n", encoding="utf-8")
    assert any("ci.yml" in p for p in mod.check(tmp_path, None))
    ci.write_text("run: cat .python-version\n", encoding="utf-8")
    assert mod.check(tmp_path, None) == []


def test_pin_repository_is_consistent() -> None:
    assert _load("check_python_pin").main([]) == 0


def test_lazy_modules_repository_is_clean() -> None:
    assert _load("check_lazy_modules").main([]) == 0


def test_lazy_modules_rules(tmp_path: Path) -> None:
    mod = _load("check_lazy_modules")
    ok = tmp_path / "api.py"
    ok.write_text("__lazy_modules__ = ['a.b']\nimport a.b\n", encoding="utf-8")
    assert mod.check_file(ok, "roboviva/api.py") == []

    dead = tmp_path / "dead.py"
    dead.write_text("__lazy_modules__ = ['a.b']\n", encoding="utf-8")
    assert any("not imported" in p for p in mod.check_file(dead, "roboviva/api.py"))

    guarded = tmp_path / "guarded.py"
    guarded.write_text(
        "__lazy_modules__ = ['a.b']\ntry:\n    import a.b\nexcept ImportError:\n    pass\n",
        encoding="utf-8",
    )
    assert any("not imported" in p for p in mod.check_file(guarded, "roboviva/api.py"))

    elsewhere = tmp_path / "x.py"
    elsewhere.write_text("__lazy_modules__ = []\n", encoding="utf-8")
    assert any("not allowed" in p for p in mod.check_file(elsewhere, "roboviva/other.py"))
    assert any("model modules" in p for p in mod.check_file(elsewhere, "roboviva/model/route.py"))

    keyword = tmp_path / "kw.py"
    keyword.write_text("lazy import json\n", encoding="utf-8")
    assert any("keyword" in p for p in mod.check_file(keyword, None))


def test_wheel_size_ceiling_is_four_megabytes(tmp_path: Path) -> None:
    mod = _load("check_wheel_size")
    assert mod.MAX_WHEEL_BYTES == 4 * 1024 * 1024
    small = tmp_path / "small.whl"
    small.write_bytes(b"x" * 10)
    big = tmp_path / "big.whl"
    big.write_bytes(b"x" * (mod.MAX_WHEEL_BYTES + 1))
    assert mod.main([str(small)]) == 0
    assert mod.main([str(big)]) == 1
    assert mod.main([]) == 2
