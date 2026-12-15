# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""``__lazy_modules__`` in ``roboviva.api`` (02 section 8.4, 06 section 6.2).

Inert on 3.12 to 3.14 (the list is a plain list and the imports are eager); lazy on 3.15, where
the weekly "next" leg runs the rest.
"""

import subprocess
import sys
from pathlib import Path

import pytest

import roboviva.api as api

ROOT = Path(__file__).resolve().parents[2]
LISTED = ["roboviva.pipeline.finalize", "roboviva.sheet.builder"]
NEXT = pytest.mark.skipif(sys.version_info < (3, 15), reason="PEP 810 lazy imports need 3.15")


def _run(code: str) -> str:
    return subprocess.run(
        [sys.executable, "-I", "-c", code],
        capture_output=True,
        encoding="utf-8",
        check=True,
        cwd=ROOT,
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


@NEXT
def test_on_3_15_a_cache_hit_loads_no_sheet_code_and_a_miss_does() -> None:
    out = _run(
        """
import sys
sys.path.insert(0, 'tests/support')
from roboviva import __version__
from roboviva.api import generate
from roboviva.contract import Outcome, Request
from roboviva.ports import CacheEntry
from roboviva.providers.registry import ProviderRegistry
from roboviva.renderers.registry import RendererRegistry
from roboviva.services import Services
from roboviva.settings import Settings
from roboviva.stores.memory import InMemoryBlobStore, InMemoryCache
from roboviva.templates.registry import TemplateRegistry
from roboviva_testing.fakes import FakeProvider
from roboviva_testing.scripted_http import ScriptedHttpClient

providers = ProviderRegistry.default()
providers.register(FakeProvider())
cache, blobs = InMemoryCache(), InMemoryBlobStore()
svc = Services(
    settings=Settings.from_env({}), http=ScriptedHttpClient([]), providers=providers,
    renderers=RendererRegistry.default(), templates=TemplateRegistry.default(),
    cache=cache, blobs=blobs,
)
cache.put('fake/1.pdf', CacheEntry(validator='v1', stored_at=0,
          fingerprint=f'{__version__}:pdf:1:classic:1'))
blobs.put('fake/1.pdf', b'%PDF stored', content_type='application/pdf')
assert generate(Request(source='fake:1'), svc).outcome is Outcome.UNCHANGED
hit = [m in sys.modules for m in ('roboviva.sheet.builder', 'roboviva.pipeline.finalize',
                                  'reportlab', 'PIL')]
cache.put('fake/1.pdf', CacheEntry(validator='old', stored_at=0, fingerprint='stale'))
assert generate(Request(source='fake:1'), svc).outcome is Outcome.RENDERED
miss = [m in sys.modules for m in ('roboviva.sheet.builder', 'roboviva.pipeline.finalize',
                                   'reportlab')]
print(hit, miss)
"""
    )
    assert out.strip() == "[False, False, False, False] [True, True, True]"
