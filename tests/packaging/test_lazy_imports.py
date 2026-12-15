# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""``__lazy_modules__`` in ``roboviva.api`` (02 section 8.4, 06 section 6.2).

Inert on 3.12 to 3.14 (the list is a plain list and the imports are eager); lazy on 3.15, where
the weekly "next" leg runs the rest.
"""

import subprocess
import sys

import pytest

import roboviva.api as api

LISTED = ["roboviva.pipeline.finalize", "roboviva.sheet.builder"]
NEXT = pytest.mark.skipif(sys.version_info < (3, 15), reason="PEP 810 lazy imports need 3.15")


def _run(code: str) -> str:
    return subprocess.run(
        [sys.executable, "-I", "-c", code], capture_output=True, text=True, check=True
    ).stdout


def test_the_declaration_names_the_sheet_builder_and_the_pipeline() -> None:
    assert api.__lazy_modules__ == LISTED


def test_a_cache_hit_needs_nothing_that_is_listed() -> None:
    """Nothing on the cache-hit path is lazy-listed; the builder and finalizer are miss-only."""
    assert "roboviva.contract" not in api.__lazy_modules__
    assert "roboviva.stores.keys" not in api.__lazy_modules__


@pytest.mark.skipif(sys.version_info >= (3, 15), reason="eager below 3.15 only")
def test_below_3_15_the_imports_are_eager() -> None:
    out = _run(f"import sys, roboviva.api; print(*[m in sys.modules for m in {LISTED!r}])")
    assert out.split() == ["True", "True"]


@NEXT
def test_on_3_15_importing_api_loads_neither_listed_module() -> None:
    out = _run(
        "import sys, roboviva.api;"
        f"print(*[(m not in sys.modules, m in sys.lazy_modules) for m in {LISTED!r}])"
    )
    assert out.split("\n")[0] == "(True, True) (True, True)"


@NEXT
def test_on_3_15_preload_loads_them_eagerly() -> None:
    out = _run(
        "import sys, roboviva.api; roboviva.api.preload();"
        f"print(*[m in sys.modules for m in {LISTED!r}])"
    )
    assert out.split() == ["True", "True"]


@NEXT
def test_on_3_15_a_name_reifies_on_first_use() -> None:
    out = _run(
        "import sys; from roboviva.api import build_sheet;"
        "print(build_sheet.__name__, 'roboviva.sheet.builder' in sys.modules)"
    )
    assert out.split() == ["build_sheet", "True"]
