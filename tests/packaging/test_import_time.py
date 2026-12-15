# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The module-set gate: where pydantic may load (02 section 8.1).

Covers `import roboviva`, the lazy exports, `generate` access, the PDF renderer and `preload()`, and
the cache hit. The fast path's own set (`_version`, `_userdirs`, `errors`, `providers.hints`) is in
`test_help_path.py`; the assertions that need `roboviva.adapters.cli` arrive with the CLI adapter.
"""

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]  # the snippets name tests/support relative to it

HEAVY = (
    "pydantic",
    "pydantic_core",
    "pydantic_settings",
    "reportlab",
    "PIL",
    "fastapi",
    "starlette",
    "uvicorn",
    "boto3",
    "botocore",
    "urllib.request",
    "truststore",
)


def _modules_after(statement: str) -> set[str]:
    code = f"import sys; {statement}; print('\\n'.join(sys.modules))"
    out = subprocess.run(
        [sys.executable, "-I", "-c", code],
        capture_output=True,
        encoding="utf-8",
        check=True,
        cwd=ROOT,
    ).stdout
    return set(out.split())


def _loaded(modules: set[str], names: tuple[str, ...]) -> list[str]:
    return sorted(m for m in modules if any(m == n or m.startswith(f"{n}.") for n in names))


@pytest.mark.parametrize(
    "statement",
    [
        "import roboviva",
        "import roboviva; roboviva.__version__",
        "import roboviva.errors",
        "import roboviva.providers.hints",
        "import roboviva._version, roboviva._userdirs",
    ],
)
def test_the_light_paths_load_no_heavy_module(statement: str) -> None:
    assert _loaded(_modules_after(statement), HEAVY) == []


def test_the_lazy_exports_do_not_import_on_dir_or_hasattr_of_missing_names() -> None:
    modules = _modules_after("import roboviva; dir(roboviva); hasattr(roboviva, 'nope')")
    assert _loaded(modules, HEAVY) == []


def test_generate_loads_pydantic_and_not_reportlab() -> None:
    modules = _modules_after("from roboviva import generate; generate")
    assert "pydantic" in modules
    assert "roboviva.api" in modules
    assert _loaded(modules, ("reportlab", "PIL", "fastapi", "boto3", "urllib.request")) == []


def test_resolve_source_does_not_load_the_generate_path() -> None:
    modules = _modules_after("import roboviva; roboviva.resolve_source")
    assert "roboviva.api" not in modules
    assert "roboviva.sheet.builder" not in modules


def test_request_loads_pydantic_through_the_lazy_export() -> None:
    modules = _modules_after("import roboviva; roboviva.Request")
    assert "pydantic" in modules
    assert "roboviva.contract" in modules


def test_the_lazy_exports_resolve_to_the_defining_objects() -> None:
    code = (
        "import roboviva, roboviva.api, roboviva.contract, roboviva.errors, roboviva.services;"
        "assert roboviva.generate is roboviva.api.generate;"
        "assert roboviva.Request is roboviva.contract.Request;"
        "assert roboviva.Result is roboviva.contract.Result;"
        "assert roboviva.RobovivaError is roboviva.errors.RobovivaError;"
        "assert roboviva.Services is roboviva.services.Services;"
        "assert roboviva.resolve_source is roboviva.api.resolve_source"
    )
    subprocess.run([sys.executable, "-I", "-c", code], check=True)


def test_an_unknown_export_is_an_attribute_error() -> None:
    code = (
        "import roboviva\n"
        "try:\n roboviva.nope\nexcept AttributeError: pass\nelse: raise SystemExit(1)"
    )
    subprocess.run([sys.executable, "-I", "-c", code], check=True)


def test_obtaining_the_pdf_renderer_does_not_import_reportlab() -> None:
    modules = _modules_after(
        "from roboviva.renderers.registry import RendererRegistry;"
        "r = RendererRegistry.default().get('pdf'); assert r.name == 'pdf'"
    )
    assert "roboviva.renderers.pdf" in modules
    assert _loaded(modules, ("reportlab", "PIL")) == []


def test_the_first_render_imports_reportlab_and_registers_the_fonts() -> None:
    modules = _modules_after(
        "import sys;"
        "from roboviva.renderers.pdf import PdfRenderer;"
        "from roboviva.sheet.builder import build_sheet;"
        "from roboviva.model import Route;"
        "PdfRenderer().render(build_sheet(Route(entries=(), length_mi=0.0, id=1, name=None,"
        " elevation_gain_ft=None)));"
        "from reportlab.pdfbase import pdfmetrics;"
        "assert 'RobovivaSymbols' in pdfmetrics.getRegisteredFontNames()"
    )
    assert "reportlab" in modules


def test_preload_imports_reportlab_pillow_and_registers_the_fonts() -> None:
    modules = _modules_after(
        "import roboviva.api; roboviva.api.preload();"
        "from reportlab.pdfbase import pdfmetrics;"
        "names = pdfmetrics.getRegisteredFontNames();"
        "assert 'LiberationSans-Bold' in names and 'RobovivaSymbols' in names"
    )
    assert "reportlab.pdfgen.canvas" in modules
    assert "PIL.Image" in modules
    assert "roboviva.sheet.builder" in modules
    assert "roboviva.pipeline.finalize" in modules


def test_a_cache_hit_loads_no_reportlab() -> None:
    """An UNCHANGED generate neither imports ReportLab nor Pillow (02 section 8.4, every leg)."""
    code = """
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
result = generate(Request(source='fake:1'), svc)
assert result.outcome is Outcome.UNCHANGED, result.outcome
assert result.data == b'%PDF stored'
assert 'roboviva.renderers.pdf' in sys.modules
"""
    modules = _modules_after(f"exec({code!r})")
    assert _loaded(modules, ("reportlab", "PIL")) == []


def test_two_threads_making_the_first_render_at_once_agree() -> None:
    """The first-registration race: fonts are registered under a lock inside the render lock."""
    code = """
import threading
from roboviva.model import Route
from roboviva.renderers.pdf import PdfRenderer
from roboviva.sheet.builder import build_sheet

sheet = build_sheet(Route(entries=(), length_mi=0.0, id=1, name=None, elevation_gain_ft=None))
results = []
barrier = threading.Barrier(4)

def work():
    barrier.wait()
    results.append(PdfRenderer().render(sheet))

threads = [threading.Thread(target=work) for _ in range(4)]
[t.start() for t in threads]
[t.join() for t in threads]
assert len(results) == 4 and len(set(results)) == 1
"""
    _modules_after(f"exec({code!r})")
