# 02. Core library specification

Scope: everything under `src/roboviva/` except the three adapters (`adapters/cli/`, `adapters/http/` with `adapters/v1.py` and `adapters/s3_store.py`, `adapters/aws_lambda.py`), which sit on the contract in section 9. Decisions are cited as D-numbers (the cross-cutting decision list) and H-numbers (the owner's binding answers; H5-H8 supersede earlier decisions where they conflict). Tests, the harness backend, divergence entries and test doubles are specified in `06-testing-and-parity.md`; adapters in [`03-http-service.md`](03-http-service.md), [`04-aws-lambda.md`](04-aws-lambda.md) and [`05-cli.md`](05-cli.md); CI jobs in [`07-build-ci-and-security.md`](07-build-ci-and-security.md); the delivery order in [`08-implementation-plan.md`](08-implementation-plan.md). This file does not repeat them.

---------------------------------------------------------------------------------------------------

## 0. Decision summary

Rows C1-C12 are decisions local to this document; D-numbers cite the cross-cutting decision list.

| # | Decision | One-line reason |
|---|---|---|
| C1 | **Synchronous core**, stdlib `urllib` default HTTP client, no asyncio in core | ReportLab is CPU-bound/sync; CLI and Lambda are sync; FastAPI runs `def` handlers in a threadpool. One code path. |
| C2 | **Pydantic v2 for every model** (H7): frozen `BaseModel`s with `extra="forbid"`, `StrEnum` enums, `model_validate`/`model_dump` (no hand-written `to_dict`/`from_dict`), **pydantic-settings** for `Settings`, the problem body as a model, template parameters as models | One validation layer and one schema source for the core, the harness JSON, `/api/v1` and OpenAPI. Costs and mitigations: compiled `pydantic-core` wheels exist for all six targets on 3.14; imports stay off the `--help`/`--version` path (section 8). Only `Services` and `FetchContext` (carriers of ports and callables) are plain dataclasses. |
| C3 | **mypy `--strict`** with the `pydantic.mypy` plugin | Pure-Python tool pinned in `uv.lock`; no Node download in CI; the plugin types model constructors and aliases. |
| C4 | `generate(request, services=None) -> Result` (D3, D4) raises only `RobovivaError` subclasses; a **canonical error table** (code, HTTP status, CLI exit code, retryable) in the pydantic-free `roboviva.errors` and the RFC 9457 `Problem` model with `problem*` builders in `roboviva.problem` (D4) | Adapters never re-derive mapping or error bodies; the help path never imports pydantic. |
| C5 | Cache and BlobStore share one key: the **artifact key** `"<provider>/<id>[.<template>].<ext>"` (the default template `classic` is unqualified); validators are opaque strings; cache entries carry a `fingerprint` (`version:renderer:revision:template:template-version`) | S3 metadata fits the `Cache` port with no DynamoDB; deploying new code, a new layout or a new template version invalidates old PDFs automatically; legacy `/pdfs/<id>.pdf` URLs stay stable. |
| C6 | Providers own text interpretation (type mapping, `[tag]` syntax, phrase cleaning, slight/quick modifiers); `roboviva.pipeline` holds provider-neutral model-level stages (colour rule, `[start]/[end]`, finalisation) | Resolves a tension inside the brief (recorded in [09 §2](09-open-questions.md#2-accepted-deviations-from-and-corrections-to-the-brief)). |
| C7 | Cue sheet `font.name` stays the **logical family `"Helvetica"`**, now supplied by the template's `typography.family`; the PDF renderer maps it to bundled **Liberation Sans** | The harness pins `font == {"name": "Helvetica", "size": 11}` in every document golden (recorded in [09 §2](09-open-questions.md#2-accepted-deviations-from-and-corrections-to-the-brief)). |
| C8 | Filesystem cache/blob store (stdlib only) lives in **core** `roboviva.stores`, not in the HTTP adapter | The CLI `--cache` and the HTTP service need the same thing. |
| C9 | Built-in providers, renderers and templates are lazy `"module:Name"` specs. **No entry-point discovery** | Adding a provider, renderer or template = new module + one `_BUILTIN` line; zero changes to api/pipeline/sheet/CLI/adapters; no `importlib.metadata` scan on cold start; no installed distribution can claim sources inside the server. |
| C10 | Local-file sources are gated by `Services.allow_local_sources` (default False), **not** by a field on `Request` | An HTTP adapter that forwards query params must not be able to turn on file access. |
| C11 | **Template layer** (H5, brief Goal 4): `roboviva.templates` supplies typography, colours, page layout, density, labels and the target medium as a typed pydantic `Template`; exactly one built-in template, `classic`, FIXED; `build_sheet(route, template)` consumes it; `Request.template` exists but transports do not accept it on this branch | Presentation is separated from content; `classic` reproduces the pinned CueSheet exactly; adding formats later is non-breaking. |
| C13 | **Python versions (H9):** library floor `requires-python = ">=3.12"`; deployments (HTTP image, Lambda managed `python3.14` arm64), determinism and the dev `.python-version` are pinned to an exact **3.14.x**; CI runs 3.12 (mandatory floor leg) and 3.14 (pin) on every pull request plus a weekly non-blocking 3.15 "next" leg that tracks the move-to-3.15 trigger (section 1.7); no language feature above 3.12 in library code unless guarded | The floor keeps riders on Ubuntu 24.04 and similar; the 3.12 leg catches pydantic forward-reference and UTF-8-default differences that 3.14+/3.15 hide. |
| C14 | **Lazy imports (H10):** manual mechanisms stay wherever correctness or the `--help` gate depends on them on 3.12; module-level `__lazy_modules__` (PEP 810, regular `import` syntax, inert before 3.15) is an additional optimisation that takes effect on 3.15 only, so it becomes active in deployments when the pin moves to 3.15 (section 1.7, section 8.4) | One source tree for the whole range; no `lazy import` keyword. |
| C12 | **Fonts: Liberation Sans only** (Latin, Greek, Cyrillic) plus the five-glyph symbol font (H6; the two added outlines are **pending owner confirmation**) | Smaller wheel, simpler renderer; scripts outside Liberation's coverage draw U+FFFD. |


---------------------------------------------------------------------------------------------------

## 1. Repository, packaging, tooling

### 1.1 Repo layout

```
pyproject.toml            uv.lock            LICENSE (AGPL-3.0, existing)
src/roboviva/             the package (below)
tests/                    first-party tests (NOT the harness)
  unit/  contract/  packaging/  support/
harness/                  untouched except harness/tests/{sut.py, conftest.py hook} and the new harness/tests/{new_backend,new_backend_http,new_backend_cli,divergences}.py (see 06)
docs/                     new-system docs (architecture.md, extending.md, errors.md)
deploy/aws/               SAM template (see 04)
tools/                    dev scripts (build_symbols_font.py, gen_schemas.py, check_licenses.py, check_headers.py, check_fixtures.py)
docs/schemas/             committed JSON Schemas of the public models (section 2.5)
.python-version           exact CPython 3.14.x patch (H9): used by uv for development, the determinism tests in `unit`, the HTTP image, the Lambda zip build and the smoke jobs (section 5.6); the 3.12 floor is tested as a separate CI leg (section 1.6, 1.7)
legacy/                   frozen
```

### 1.2 Package tree (file by file)

Modules marked (no pydantic) are on the `--help`/`--version` path of the CLI and must not import pydantic, pydantic-settings or any module that does (section 8).

```
src/roboviva/
  __init__.py            lazy exports via PEP 562 __getattr__: generate, Request, Result, Services,
                         RobovivaError, resolve_source, __version__.  Imports nothing heavy.  Never imports pydantic or reportlab at import.
  _version.py            __version__ constant (no pydantic; duplicate of pyproject; a unit test asserts equality: uv_build has no dynamic version)
  _fsutil.py             atomic_write(path, data, *, mode=None): same-dir temp, fsync, os.replace, umask-aware, cleanup in finally
                         (used by the CLI output writer and the filesystem store; see 05-cli.md §5.4)
  _userdirs.py           user_cache_dir(app): stdlib, three branches (no pydantic; see 05-cli.md)
  _base.py               Model: the shared pydantic base (frozen, extra="forbid", serialize_by_alias)
  events.py              Stage (StrEnum), Event (frozen model)
  __main__.py            `from roboviva.adapters.cli import main; raise SystemExit(main())`
  py.typed
  contract.py            Request, Result, Artifact, Outcome, Delivery, SourceRef, TemplateRef, DEFAULT_TEMPLATE_ID  (models)
  errors.py              (no pydantic) ErrorCode, ErrorInfo (frozen dataclass), ERROR_TABLE, RobovivaError + subclasses;
                         `problem`, `problem_from`, `problem_json`, `Problem` are re-exported lazily (module __getattr__) from problem.py
  problem.py             Problem (RFC 9457 model), problem(), problem_from(), problem_json()
  settings.py            SettingsBase, Settings (pydantic-settings), load_settings()
  services.py            Services (injected dependencies for generate; a dataclass)
  api.py                 generate(), fetch_route(), preload()  -- the orchestration (resolve_source re-exported from providers.registry)
  ports.py               HttpClient, HttpRequest, HttpResponse, HttpError family,
                         Cache, CacheEntry, ListableCache, BlobStore, BlobInfo
  model/
    __init__.py          re-exports
    enums.py             Instruction, Modifier, Color (StrEnum, legacy values)
    entry.py             Entry
    route.py             Route
    text.py              Entry.__str__/Route.__str__ fixed-width debug format (pinned by harness repr tests)
  pipeline/              provider-NEUTRAL stages over model types
    colors.py            color_from_instruction
    start_end.py         apply_start_end_tags (port of AdjustStartAndEnd, with the two bug fixes)
    finalize.py          finalize_route(route) -> Route   (the ordered list of neutral stages)
  templates/             the template layer (section 11)
    __init__.py          lazy re-exports (Template, TemplateRegistry, CLASSIC)
    base.py              Template, Typography, ColorScheme, PrinterPalette, PageLayout, Margins, ColumnLayout, Density, Labels,
                         PageSizeName, PAGE_SIZES_PT
    registry.py          TemplateRegistry (static _BUILTIN spec table + register() for tests)
    classic.py           CLASSIC: the one built-in template (every legacy geometry/style constant lives here and nowhere else)
  providers/
    hints.py             (no pydantic) BUILTIN spec table with static hints; source_help() -> list[str]
    base.py              Provider Protocol, Access, FetchContext, Fetched, NotModified, FetchOutcome
    registry.py          ProviderRegistry (reads hints.BUILTIN at call time + explicit register for tests),
                         resolve_source(text) -> SourceRef (pure, no I/O); re-exports source_help
    _http.py             get_with_retries(), status->error helpers shared by HTTP-backed providers
    ridewithgps/
      __init__.py        exports RideWithGpsProvider
      source.py          source-string matching: bare id, URL, host allow-list
      provider.py        RideWithGpsProvider.fetch (URL building, conditional GET, retries); the URL scheme is ONE constant
                         `_SCHEME = "http"` (H1: keep http:// on this branch; switch later is a one-line change)
      parse.py           JSON payload -> RwgpsCoursePoint[] -> Route  (sentinels, unit conversion)
      rules.py           clean_description, parse_custom_tag, map_instruction, turn_modifier, to_entry
  sheet/                 Route + Template -> CueSheet (rows + markup + geometry; no style constants)
    model.py             CueSheet, PageSpec, FontSpec, HeaderSpec, FooterSpec, TableSpec, ColumnSpec,
                         HeadRow, CueRow, Markup (validated alias)
    markup.py            escape_user_text, format_emphasis, render_markup, paragraph_markup, instruction_markup, and the combinators (bold, italic, colored, join) the builder composes cells with
    rows.py              build_row(entry, template)
    builder.py           build_sheet(route, template=CLASSIC) -> CueSheet
  renderers/
    base.py              Renderer Protocol
    registry.py          RendererRegistry (static spec table + register(); medium name -> Renderer; no entry points)
    pdf/
      __init__.py        PdfRenderer: the class and its ClassVars (name, content_type, extension, revision) only; imports no ReportLab at module
                         level, so obtaining the renderer on a cache hit costs nothing; render() imports `engine` on first call (a manual, performance-only deferral, section 8.4)
      engine.py          the ReportLab-importing core: render(sheet) -> bytes, and prepare() (module-level reportlab imports allowed in this package except __init__);
                         it also holds the BaseDocTemplate, the N Frames, the numbered canvas, the header/footer drawing and the Table build
      fonts.py           lazy, locked font registration; logical family -> Liberation Sans faces; coverage table
      markup.py          cue-sheet markup -> ReportLab Paragraph markup (glyph rewriting, uncovered-character replacement,
                         control-char sanitising)
      assets/fonts/      Liberation Sans x4, RobovivaSymbols.ttf, licenses/*
  stores/
    keys.py              artifact_key(), validate_key()
    memory.py            InMemoryCache, InMemoryBlobStore
    filesystem.py        FileSystemCache, FileSystemBlobStore (shared root, _fsutil.atomic_write, traversal-safe) -- the ONLY
                         filesystem store (CLI --cache and the HTTP service default; no adapters/fs_store.py)
  net/
    __init__.py          default_http_client(settings) -> HttpClient   (the single subprocess/test seam, looked up at call time)
    urllib_client.py     UrllibHttpClient  (urllib.request, ssl and http.client imported at module level, which only default_http_client imports; truststore and the SSL context on the first https request)
  adapters/              adapter packages (specified in 03, 04, 05):
    __init__.py          EMPTY (never imports an adapter)
    cli/   aws_lambda.py   http/…   v1.py   s3_store.py
```

Layering rules, enforced in CI (section 1.6): `model` and `ports` import nothing from roboviva except each other;
`pipeline`, `sheet`, `providers`, `renderers`, `stores`, `net` may import `model/ports/errors/settings/events/_fsutil`; `sheet` and `renderers` may import `templates.base` (data models only); `templates` imports only `model`; `renderers` never import
`pipeline` or `providers` (renderers consume `sheet.model` and the template carried by the sheet only); `providers` never import `sheet` or `renderers`; only `api.py` and
`services.py` know all of them; nothing outside `adapters/` imports `adapters/`.

### 1.3 pyproject.toml

```toml
[build-system]
requires = ["uv_build>=0.13,<0.14"]         # MIT/Apache; src layout native; ships package data (fonts); pinned to the current minor
build-backend = "uv_build"

[project]
name = "roboviva"
version = "0.1.0.dev0"                          # static (D45: SemVer 0.x until cutover; tag v0.1.0-rc.1 = PEP 440 0.1.0rc1); duplicated in src/roboviva/_version.py, unit test asserts equality
description = "Cycling cue sheets from navigation routes"
readme = "README.md"
requires-python = ">=3.12"                     # the library floor (H9); deployments and development use the 3.14.x pin (.python-version)
license = "AGPL-3.0-or-later"
license-files = ["LICENSE", "src/roboviva/renderers/pdf/assets/fonts/licenses/*"]
dependencies = [
  "reportlab>=5.1,<6",        # BSD-3.  py3-none-any; requires pillow>=13 (compiled; wheels on all platforms) + charset-normalizer
  "pydantic>=2.12,<3",        # MIT.  Pulls pydantic-core (compiled Rust wheels, cp314 on all six targets), annotated-types, typing-inspection, typing-extensions
  "pydantic-settings>=2.10,<3",   # MIT.  Pulls python-dotenv (BSD-3; never imported: env_file is None)
  "truststore>=0.10",         # MIT, pure Python: OS trust store for TLS (D18). No platformdirs (core ships _userdirs.py), no httpx/requests/rl_accel
]
[project.optional-dependencies]
server = ["fastapi>=0.115", "uvicorn>=0.34"]    # MIT / BSD-3  (not uvicorn[standard]; exact versions come from uv.lock)
aws    = ["boto3>=1.35"]                        # Apache-2.0 (compatible with AGPL-3.0)

[project.scripts]
roboviva = "roboviva.adapters.cli:main"        # cli is a package; main re-exported from its __init__

[dependency-groups]                              # PEP 735, installed by `uv sync`
dev = ["pytest>=8", "pytest-cov", "mypy>=1.18", "types-reportlab", "ruff", "import-linter",
       "pypdf>=4", "hypothesis", "pip-audit", "moto[s3]", "fonttools", "pip-licenses"]
# httpx is NOT used by the harness (stdlib ASGI driver); adapter tests may add it in their own group

[tool.uv]
required-version = ">=0.9"

[tool.ruff]
target-version = "py312"             # the floor: syntax newer than 3.12 is flagged
line-length = 100
src = ["src", "tests"]
[tool.ruff.lint]
select = ["E","F","W","I","UP","B","SIM","RUF","PT","C4","S","TID","TC","PLW1514","PLR0911","PLR0912","T20","ANN","D1"]
# PLW1514: every text open()/read_text()/write_text() names its encoding (3.15 defaults to UTF-8 mode, 3.12-3.14 do not)
[tool.ruff.lint.flake8-type-checking]
# pydantic resolves field annotations at class creation: never move their imports under TYPE_CHECKING
runtime-evaluated-base-classes = ["pydantic.BaseModel", "pydantic_settings.BaseSettings", "roboviva._base.Model", "roboviva.settings.SettingsBase"]
ignore = ["D105","D107"]
[tool.ruff.lint.flake8-tidy-imports.banned-api]
"reportlab".msg = "ReportLab may only be imported under roboviva.renderers.pdf"
"PIL".msg       = "Pillow is a ReportLab internal"
"fastapi".msg   = "server extra: adapters only"
"uvicorn".msg   = "server extra: adapters only"
"boto3".msg     = "aws extra: adapters only"
"botocore".msg  = "aws extra: adapters only"
"pydantic_settings".msg = "only roboviva.settings may import pydantic-settings"
[tool.ruff.lint.per-file-ignores]
"src/roboviva/renderers/pdf/**" = ["TID251"]
"src/roboviva/adapters/**"      = ["TID251"]     # adapters/cli.py additionally forbidden by import-linter
"tests/**" = ["S101","ANN","D"]

[tool.mypy]
strict = true
python_version = "3.12"                 # type-check at the floor so that newer typing features and newer stdlib APIs are rejected; CI also runs mypy on the pin
plugins = ["pydantic.mypy"]
warn_unreachable = true
enable_error_code = ["ignore-without-code","redundant-expr","truthy-bool","possibly-undefined"]
files = ["src", "tests"]

[tool.pydantic-mypy]
init_forbid_extra = true
init_typed = true
warn_required_dynamic_aliases = true

[tool.pytest.ini_options]
testpaths = ["tests"]
addopts = "-ra --strict-markers --strict-config"
markers = ["allow_network: the test may open non-loopback sockets (only the live tier)"]

[tool.coverage.run]
branch = true
source = ["roboviva"]
omit = ["src/roboviva/adapters/*", "src/roboviva/__main__.py"]
[tool.coverage.report]
fail_under = 90                      # core, line + branch; measured on Linux only (adapters carry their own gates, 03/04/05)
exclude_also = ["if TYPE_CHECKING:", "if __name__ == .__main__.:", "raise NotImplementedError", "@overload", "\\.\\.\\.$"]

# import-linter contracts: the canonical copy is 07-build-ci-and-security.md §1.1 (D42)
```
The import-linter contracts are specified once, in [07 §1.1](07-build-ci-and-security.md#11-import-linter-contracts-and-ruff-bans) (D42); they are not repeated here. What the core requires of them: (1) the core never imports `roboviva.adapters`; (2) `model` and `ports` are leaves and renderers do not reach back into `pipeline` or `providers`; (3) `roboviva.adapters.cli` is isolated from the server and cloud stacks and from the other adapters; (4) the help/version path (`roboviva.adapters.cli._args`, `roboviva._version`, `roboviva._userdirs`, `roboviva.errors`, `roboviva.providers.hints`) may not import `pydantic`, `pydantic_settings`, `pydantic_core`, `roboviva._base`, `roboviva.contract`, `roboviva.model`, `roboviva.settings`, `roboviva.api` or `roboviva.problem`, with `ignore_imports = ["roboviva.errors -> roboviva.problem"]` for the lazy module-`__getattr__` edge that the import graph sees. The CLI's lazy `roboviva.adapters.cli -> roboviva.adapters.cli._run` edge is not a source of contract 4 and needs no ignore. The runtime module-set test in `tests/packaging` is authoritative. (`uv.lock` is committed; CI runs `uv sync --locked`. Dependency pins for the Lambda zip come from `uv export --no-dev --extra aws --frozen`.)

### 1.4 Type checker choice
mypy strict with the `pydantic.mypy` plugin, configured for the 3.12 floor (`python_version = "3.12"`; typeshed then rejects stdlib APIs introduced after 3.12) and also run on the 3.14 pin. It is a pure-Python wheel resolved by `uv.lock` (reproducible, no Node bootstrap, works the same on Windows CI); the plugin types model constructors, `Field(alias=...)` and `model_copy`. Protocols/`ClassVar`/`StrEnum`/PEP 695 `type` aliases are available on 3.12 (PEP 649 deferred annotations are not: see section 1.7). pyright is faster and a little stricter on inference; swapping is mechanical because the code uses only standard typing constructs and pydantic's dataclass-transform behaviour. No `Any` in public signatures except `Mapping[str, object]` for raw JSON input.

### 1.5 Test layout (separate from the harness)

```
tests/unit/        pure tests per module (model, templates, rules, markup, builder, errors, settings, keys, stores, urllib client vs local http.server)
tests/contract/    port/extension contracts: CacheContract, BlobStoreContract, HttpClientContract, ProviderContract, RendererContract, TemplateContract
                   + test doubles proving extension points (FakeProvider, FakeTemplate, FakeRenderer) running through generate()
tests/packaging/   import-time test (subprocess: pydantic/reportlab/PIL/fastapi/boto3 not in sys.modules after `import roboviva`, `import roboviva.adapters.cli`
                   and the --help path; pydantic present after `from roboviva import generate`), wheel contents (Liberation fonts, symbol font, licences), wheel size gate, `python -X importtime` report
tests/support/roboviva_testing/   ScriptedHttpClient (corpus script format + first-party-only dns/connect/tls/delay verbs; records urllib2-style
                   capitalised header keys), FakeProvider, FakeTemplate, FakeRenderer, CountingRenderer (returns the oracle's exact 20-byte stub
                   b"%PDF-1.4 stub\n%%EOF\n"; raises RenderFailed on `fail`), contract mixins.  Never in the wheel.
                   harness/tests/new_backend.py puts tests/support on sys.path; adapter tests import it the same way.
```
Reusable contract mixins let `S3Cache`/`S3BlobStore` (`moto`) run the identical `CacheContract/BlobStoreContract` as the FS and in-memory stores.

### 1.6 CI jobs (core)

The job graph, runners, path filters and the `ci-pass` aggregator are specified in [07 §2.3](07-build-ci-and-security.md#23-ciyml-job-graph-and-the-aggregator); jobs are referred to by name, not number (D46). The jobs that gate core changes are: `lint`, `types`, `repo-checks` (licence headers D22, fixture scrub, `_version.py == pyproject`, golden guard), `layers` (import-linter plus the import-time tests), `unit` (Linux: the full suite with coverage, the determinism tests (A-B-A and two threads within one environment; cross-environment comparisons use `pdf_summary` and the cue sheet only, D19) and the HTTP/Lambda cross-check; plus a platform subset on macOS arm64, Windows and Linux arm64), `build` (wheel contents; the fixed 4 MB wheel-size ceiling of section 8.3 (H6, D41); and the wheel-availability check that resolves every dependency wheels-only for the six targets, section 8.2), `harness-new` (`--sut=new` against the built wheel), `harness-legacy` (`--sut=legacy` plus `oracle verify`), `cli-install-smoke` (which runs the startup Gate 1 script `tests/support/startup_gate.py`, owned by [05](05-cli.md)), `schemas` (`docs/openapi-v1.json` and `docs/schemas/*.json` regenerate without diff), `supply-chain` and `docs` (`python3 legacy/docs/check_docs.py`); the scheduled `live-canary` (truststore/TLS on uv-managed Python, D18) runs outside `ci.yml`. All consume the same `uv.lock`.

### 1.7 Python versions and the language level (H9)

* **Floor and pin (H9).** `requires-python = ">=3.12"`. The HTTP service image, the Lambda runtime (managed `python3.14`, arm64; AWS applies patch releases to the managed runtime), the determinism tests and the development `.python-version` use one exact `3.14.x` patch for the image and the tests, bumped by a reviewed pull request with the determinism tests re-run on the bump (D57). CI runs the floor (3.12) and the pin (3.14) on every pull request, a weekly non-blocking 3.15 "next" leg, and 3.13 on the schedule given in [07 §2.7](07-build-ci-and-security.md); the matrix is in [06 §9](06-testing-and-parity.md#9-ci-jobs-that-run-tests). Nothing is deployed on 3.15.
* **Trigger for moving the pin to 3.15.** All of: (1) CPython 3.15.4 or later is released; (2) pydantic-core and boto3 list 3.15 in their PyPI classifiers; (3) a full CI run on 3.15 is green, including the harness, the determinism tests and the Lambda smoke on the 3.15 arm64 image; and, preferably, (4) the move happens before the first PyPI release. The move follows the D57 pin-bump flow. Until then the 3.15 leg only reports; the lazy-import benefits of section 8.4 (for example no ReportLab import on cache hits) arrive with this move, because `__lazy_modules__` is inert on 3.12-3.14.
* **Library code stays at the 3.12 language level.** ruff (`target-version = "py312"`) rejects newer syntax and mypy (`python_version = "3.12"`) rejects newer stdlib APIs. Not used unless guarded by `sys.version_info`: PEP 649/749 deferred annotations and `annotationlib` (3.14), t-strings (3.14), parenthesis-free multi-`except` (3.14), PEP 696 type-parameter defaults and `TypeIs`/`ReadOnly` (3.13), `warnings.deprecated` and `copy.replace` (3.13), argparse `color=` (3.14, guarded in the CLI parser; `suggest_on_error` is not used, D53; see [05](05-cli.md)), the `lazy import` soft keyword and `frozendict`/`sentinel` (3.15). PEP 695 `type` statements, `StrEnum`, `typing.Self` and `tomllib` are all 3.12-safe and used.
* **Annotations and pydantic on 3.12.** 3.12 and 3.13 evaluate annotations eagerly, so a pydantic model that refers to a class defined later in the file fails `model_rebuild()` with `NameError`, while 3.14+ hides the problem. Rules: model modules define classes in dependency order with real (unquoted) annotations; a genuine forward or self reference uses an explicit string annotation plus `model_rebuild()` at module end; `from __future__ import annotations` is allowed in a model module only when every name used in a field annotation is imported at runtime (never under `TYPE_CHECKING`, which leaves the model incomplete: `__pydantic_complete__` is false and validation fails at first use), which `ruff`'s `runtime-evaluated-base-classes` setting enforces. Non-model modules (protocols, services, registries) may use `from __future__ import annotations` freely. A unit test asserts `__pydantic_complete__` for every model on every CI leg.
* **UTF-8.** 3.15 enables UTF-8 mode by default; 3.12-3.14 do not. Every text `open()`, `read_text()` and `write_text()` names `encoding="utf-8"` (ruff `PLW1514`), JSON is read and written as UTF-8 bytes, and the CLI writes its own streams with explicit handling ([05](05-cli.md)). The 3.12 leg runs with the platform default (no `PYTHONUTF8`) to catch violations.

---------------------------------------------------------------------------------------------------

## 2. Model (`roboviva.model`)

### 2.1 Pydantic conventions (H7)

Every data type of the core is a frozen pydantic v2 model deriving from one base. Enums stay `StrEnum`. Serialisation is `model_dump(mode="json")` / `model_dump_json()`; construction from JSON is `model_validate` / `model_validate_json`. There are no hand-written `to_dict`/`from_dict` methods.

```python
# roboviva/_base.py   (imports pydantic: not on the help/version path)
class Model(BaseModel):
    model_config = ConfigDict(
        frozen=True,                 # immutable and hashable (tuples, not lists, for sequences)
        extra="forbid",              # unknown keys are an error: harness dicts and API payloads are exact
        strict=False,                # lax coercion where legacy coerced (see below); strictness is opted into per field
        populate_by_name=True,       # fields with a wire alias also accept their attribute name
        serialize_by_alias=True,     # model_dump() emits wire names (CueRow.for_ -> "for") without by_alias=True
        revalidate_instances="never",
    )
```
Rules that keep the harness JSON identical:
* **Harness shape = `model_dump(mode="json")`.** `Entry` dumps `{instruction, description, absolute_distance, note, modifier, for_distance, color}` (enum members as their legacy string values, `None` kept); `Route` dumps `{name, id, entries, elevation_gain_ft, length_mi}` with `entries` as a list; `CueSheet` dumps exactly the key set of `harness/tests/cuesheet.py` (section 6.3). Dict key order is irrelevant to the harness comparisons.
* **Lax inbound coercion where legacy coerced.** `absolute_distance`, `for_distance`, `length_mi` are `float`; ints and numeric strings coerce as legacy `float()` did. Enum fields accept their value strings (`"B"`, `"Gray"`).
* **Strict where legacy was strict.** `Route.id` uses a `mode="before"` validator that raises a plain `TypeError` for anything that is not an `int` (or `None`) and for `bool`. Pydantic does not wrap `TypeError` into `ValidationError`, so the harness's string-id golden (error type `TypeError` from `cue_sheet`/`render_pdf`) holds without a shim.
* **Request-like models translate validation failures** (section 6.1) so adapters see `InvalidRequest`, never `ValidationError`. Models built from provider data (`Entry`, `Route`) let `ValidationError` propagate; providers convert upstream-shape problems into `UpstreamInvalidResponse` before constructing them.
* **Updating immutable values:** pipeline stages use `entry.model_copy(update={...})` (values are already-validated types) instead of `dataclasses.replace`; `model_copy` does not re-validate, which is intended.
* **Performance:** validation of a 10 000-entry route is a few milliseconds in pydantic-core; providers construct `Entry` through the normal constructor. `defer_build` is not used (every model on the generate path is built anyway).
* **Dataclasses are the exception, not the rule:** only `Services` and `FetchContext`, which carry ports and callables rather than data, remain frozen dataclasses.
* **Schema reuse:** `/api/v1` response and error schemas and the OpenAPI document are generated from these models (`Problem`, `Result` public fields); adapters do not mirror them.

### 2.2 Enums (values identical to legacy; the harness pins them in `environment.json`)

```python
# model/enums.py
from enum import StrEnum

class Instruction(StrEnum):
    LEFT = "L"; RIGHT = "R"; STRAIGHT = "S"; PIT = "PIT"; DANGER = "!"; CROSSES = "X"
    CAT_HC = "CHC"; CAT_1 = "C1"; CAT_2 = "C2"; CAT_3 = "C3"; CAT_4 = "C4"; CAT_5 = "C5"
    SUMMIT = "^"; FIRST_AID = "+"; NONE = ""

class Modifier(StrEnum):
    NONE = ""; SLIGHT = "B"; QUICK = "Q"

class Color(StrEnum):
    NONE = "None"; GRAY = "Gray"; YELLOW = "Yellow"
```
`CROSSES` and `CAT_5` are kept (the harness pins them; removal is on the "probably delete" list and needs an owner decision).
`StrEnum` keeps `==`/`in`/concatenation with `str` working, as in legacy, but we never rely on substring tests (see the colour rule).

### 2.3 Entry and Route

```python
# model/entry.py
class Entry(Model):
    instruction: str                 # printed in Go: an Instruction value OR a custom string (never validated)
    description: str                 # On column, after normalisation (raw user text; escaped at sheet time)
    absolute_distance: float         # At, miles from start (lax: ints and numeric strings coerce, as legacy float())
    note: str = ""                   # italic second line
    modifier: Modifier = Modifier.NONE
    for_distance: float | None = None   # For; miles to next cue
    color: Color = Color.NONE
    def __str__(self) -> str: ...    # "Entry[QR |  1.25 |  2.50 | Foo St. | watch the gravel | Gray]"; for_distance printed only if truthy

# model/route.py
class Route(Model):
    entries: tuple[Entry, ...]
    length_mi: float
    id: int | None                   # int or None (D23); bool and str raise TypeError. None: the header omits "Route #..."
    name: str | None = None
    elevation_gain_ft: float | None = None   # 0 behaves like None in the header (legacy truthiness, harness-pinned)

    @field_validator("id", mode="before")
    @classmethod
    def _id_is_int(cls, v: object) -> object:
        if v is None or (isinstance(v, int) and not isinstance(v, bool)):
            return v
        raise TypeError(f"route id must be an int, got {type(v).__name__}")   # TypeError is not wrapped by pydantic (legacy parity)

    def __str__(self) -> str: ...    # 'Route:\n  Name:  "None"  Id:    123  Climb: None ft  Length: 10.0 mi\n    Entry[...]\n'
```
* All fields are keyword-only by construction (pydantic models take keywords), which removes the legacy `Route(entries, length_mi, route_id, ...)` transposition hazard.
* `__str__` exists solely because legacy `__repr__` is pinned by `test_entry_repr`/`test_route_repr`; the pydantic `__repr__` stays default. The truthiness quirk (`for_distance == 0.0` prints blank) is preserved with a comment pointing at the harness test.
* `id=None` serves providers without numeric ids (file sources). The sheet header then omits `Route #n` (left `<i>NAME (..)</i>` unchanged; with no name the stats go alone in `right`). Covered by new tests via `FakeProvider`; no corpus case uses a null id, so parity is unaffected.
* Harness construction: `Route.model_validate(route_dict)`; output: `route.model_dump(mode="json")`.

### 2.4 Colour rule (the "missing comma")
Legacy `instruction in (Instruction.RIGHT)` is a *substring* test, so `""` and `"R"` both return GRAY. We reproduce the **behaviour**, not the accident:

```python
# pipeline/colors.py
_GRAY = frozenset({Instruction.RIGHT, Instruction.NONE})   # "" and "R": see harness test_color_from_instruction[none_empty_string]
def color_from_instruction(instruction: str) -> Color:
    if instruction in (Instruction.PIT, Instruction.DANGER): return Color.YELLOW
    if instruction in _GRAY: return Color.GRAY
    return Color.NONE
```
Whether to change this is a "needs a judgement call" item; the design keeps it so the change is a one-line, one-test divergence later.

### 2.5 Public JSON Schemas (`docs/schemas/`)

The JSON shapes the harness and the transports exchange are contracts, so they are committed. `tools/gen_schemas.py` writes one file per public model, `docs/schemas/<Model>.json`, from `Model.model_json_schema(mode=...)` (validation mode for inbound models, serialisation mode for outbound ones) with sorted keys and a trailing newline, for exactly these models: `Request`, `Result`, `Artifact`, `TemplateRef`, `SourceRef`, `Problem`, `Entry`, `Route`, `CueSheet` and `Template` (which carries the template parameter schema, including the optional `Request.template` defaulting to `classic`). `tools/gen_schemas.py --check` regenerates in memory and fails on any difference. A unit test (`tests/unit/test_schemas.py`) runs the same check, and the CI job that diffs `docs/openapi-v1.json` also runs `git diff --exit-code docs/schemas` (see [07](07-build-ci-and-security.md)). A schema diff in a pull request is a contract change reviewed as one; a pydantic upgrade that only reorders or rewords the schema is regenerated in the same pull request as the lock bump. Only these ten models are snapshotted; internal models (ports, events, settings) are not.

---------------------------------------------------------------------------------------------------

## 3. Ports (`roboviva.ports`)

### 3.1 HttpClient

```python
class HttpRequest(Model):
    url: str                                   # absolute https/http URL, already built by the provider
    headers: Mapping[str, str] = {}            # ONLY semantic headers (e.g. If-None-Match). See note.
    timeout: float = 5.0                       # seconds, per socket operation (legacy: 5; pinned by the harness)
    total_timeout: float = 20.0                # wall-clock budget for THIS call's body read; the provider retry loop also spends against Settings.http_total_timeout
    max_bytes: int = 32 * 1024 * 1024          # response body cap, after decompression
    allowed_hosts: frozenset[str] = frozenset()   # MUST be non-empty: "host" (default port) or "host:port" entries; the client refuses the initial URL and every redirect hop outside it (also userinfo)

class HttpResponse(Model):
    status: int
    headers: Mapping[str, str]                 # keys lower-cased
    body: bytes
    def header(self, name: str) -> str | None: ...

class HttpError(Exception): ...
class HttpTimeout(HttpError): ...              # connect/read timeout, or total budget exceeded
class HttpConnectionError(HttpError):          # DNS/refused/TLS/reset
    kind: Literal["dns", "connect", "tls", "reset"]
class HttpResponseTooLarge(HttpError): ...     # exceeded max_bytes
class HttpHostNotAllowed(HttpError): ...       # URL or redirect target outside allowed_hosts, or https->http downgrade

class HttpClient(Protocol):
    def get(self, request: HttpRequest) -> HttpResponse: ...
```
Semantics:
* **Any HTTP status is returned, not raised** (200, 304, 404, 500...). Only transport problems raise. Providers own status interpretation.
* Redirects: followed (legacy relied on RWGPS' 301 http→https), at most 5 hops, only to hosts in `allowed_hosts`, never https→http. This is the port-level SSRF backstop; the provider-level backstop is that URLs are built from a validated id, never from user text.
* `headers` contains only what the provider means (`If-None-Match`). **No default headers in `HttpRequest`**: the harness goldens record `headers == {}` when no ETag is sent. The default client adds `User-Agent: roboviva/<version>` and `Accept-Encoding: gzip` at transport level (decompression bounded by `max_bytes` via `zlib.decompressobj(...).decompress(chunk, remaining)`); these are invisible to the recorded request.
* `timeout` is per socket operation as in legacy. There is **no per-attempt `6 x timeout` cap** and **no `deadline` parameter anywhere** (a deadline derived from Lambda's remaining time would make Lambda answer differently from HTTP). The slow-drip defence is the total budget: `total_timeout` (default 20 s, `ROBOVIVA_HTTP_TOTAL_TIMEOUT`) is enforced in the client's body-read loop and, across attempts, in `get_with_retries`, which passes each attempt `min(total_timeout, remaining)` and stops retrying when the budget is spent (-> `upstream_unreachable`, reason `budget`). Lambda's 29 s timeout exceeds the 20 s budget plus render time.
* Retries are **not** the client's job (provider-level; section 4.3) so scripted tests see each attempt.
* `If-None-Match` is preserved across the http->https 301 (stdlib `urllib` copies request headers on redirect) ; `tests/unit` pins this against a local two-server redirect fixture.
* TLS: the default client builds `truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)` (OS trust store; built on the first https request, not at import). Even with the `http://` URL kept by H1, RWGPS 301s to https, so roots matter today (uv-managed and python.org macOS Pythons are the known failure; nightly canary above).
* Selecting the client: `roboviva.net.default_http_client(settings) -> HttpClient`. `Services.from_env` calls it **by attribute at call time** (`roboviva.net.default_http_client(...)`, never a `from ... import` binding), so a subprocess `sitecustomize` shim replaces that one attribute. It is the sole test seam; there is no other production hook.

Default implementation: `roboviva.net.urllib_client.UrllibHttpClient` (stdlib `urllib.request` with a custom `HTTPRedirectHandler`
and a truststore SSL context; honours `HTTP(S)_PROXY`). Decision: stdlib over `httpx` — no dependency, no extra import cost,
all we need is one GET with conditional headers. The stdlib network modules load when `roboviva.net.urllib_client` is imported, which only `default_http_client` does (through `importlib`), and `truststore` plus the SSL context are built on the first https request, so `import roboviva` and the CLI help path stay cheap.

### 3.2 Cache and BlobStore

```python
class CacheEntry(Model):
    validator: str        # opaque upstream validator: an ETag, or "sha256:<hex>" when upstream has none
    stored_at: float      # epoch seconds from Services.clock (frozen-clock friendly: harness /cache ages)
    fingerprint: str      # f"{__version__}:{renderer.name}:{renderer.revision}:{template.id}:{template.version}"; mismatch == miss, and no If-None-Match is sent
    # The filesystem store keeps the entry inside its sidecar document (below), next to the description of the blob it
    # belongs to; an unparsable sidecar is a miss.

class Cache(Protocol):
    def get(self, key: str) -> CacheEntry | None: ...
    def put(self, key: str, entry: CacheEntry) -> None: ...      # idempotent overwrite
    def delete(self, key: str) -> bool: ...

class ListableCache(Cache, Protocol):                           # optional; HTTP /cache admin only
    def entries(self) -> Iterable[tuple[str, CacheEntry]]: ...

META_VALIDATOR = "validator"; META_FINGERPRINT = "fingerprint"; META_STORED_AT = "stored-at"   # core constants; stores use exactly these

class BlobInfo(Model):
    key: str; size: int; content_type: str; stored_at: float
    sha256: str
    metadata: Mapping[str, str]

class BlobStore(Protocol):
    def put(self, key: str, data: bytes, *, content_type: str,
            metadata: Mapping[str, str] | None = None) -> BlobInfo: ...    # atomic: readers never see a partial blob
    def get(self, key: str) -> bytes | None: ...
    def stat(self, key: str) -> BlobInfo | None: ...                      # cheap existence/size check, no body read
    def delete(self, key: str) -> bool: ...                               # returns whether something was deleted; admin uses stat() before delete()
    def url_for(self, key: str) -> str | None: ...                        # CloudFront/presigned URL, or None (adapter builds its own); replaces any PdfLocator
```
Rules:
* **Keys** are artifact keys: `stores.keys.artifact_key("ridewithgps", "54079314", "pdf") == "ridewithgps/54079314.pdf"` for the default template and `artifact_key("ridewithgps", "54079314", "pdf", template="compact-a4") == "ridewithgps/54079314.compact-a4.pdf"` for any other (section 11.6). `validate_key` enforces `^[a-z0-9][a-z0-9._-]*(/[a-z0-9][a-z0-9._-]*)*$` and no `..`; every store calls it (the HTTP adapter maps URL paths to keys, so traversal defence must live in the store).
* Cache and BlobStore share keys so an **`S3Cache`** can be implemented as `HEAD` on the blob (validator/fingerprint/stored-at in object metadata under the `META_*` names; it returns `None` when the `META_*` keys are absent); its `put` is a documented no-op because `generate` writes the blob **with the same metadata** *before* calling `cache.put`. DynamoDB stays unnecessary. `generate` does `cache.get` then `blobs.stat` (two HEADs on S3): acceptable and documented; no special-casing of combined stores.
* Write order in `generate`: blob first, cache entry second. A cache hit therefore implies a blob existed at write time; deletion races are handled by always re-`stat`ing (section 6.3).
* **Stores take no `clock`** (D29): `stored_at` comes from the caller (`CacheEntry.stored_at` and `metadata[META_STORED_AT]`, both written by `generate` from `Services.clock`); `FileSystemBlobStore.stat` reads it from the sidecar and falls back to file mtime only when metadata is absent. Constructors: `FileSystemCache(root)`, `FileSystemBlobStore(root)`.
* **Stores raise on write failure** (D30): an uncreatable or unwritable root (for example a parent that is a regular file) raises `OSError` from `put`; stores never swallow write errors. Read-path errors on such a root (`NotADirectoryError`, `PermissionError`) are a miss. `S3BlobStore.put` records the body's SHA-256 under a store-private metadata key `sha256` (D28) and `stat` reads it back into `BlobInfo.sha256`.
* Failure policy in `generate`: **read** errors are a miss and are logged. A **write** failure with `delivery=BYTES` emits a `WARNING` event plus a log line and the call still succeeds (state is optional); with `delivery=REFERENCE` it raises `StorageFailed` (a 403 on S3 write surfaces the same way). There is no `Result.stored` flag.
* No Null classes: `None` in `Services` *is* the null object (fewer types, and `generate` can skip `stat/put` calls entirely).
* In-memory implementations (`stores.memory`) are real and thread-safe (`threading.Lock`), used by tests.
* **The filesystem store is the single implementation for CLI and HTTP** (`stores.filesystem`): `FileSystemCache` and `FileSystemBlobStore` share one root. **Layout:** `<root>/blobs/<key>/<sha256>` holds each stored artifact under the SHA-256 of its own bytes (so `blobs/<key>` is a folder, and a blob file is never overwritten with different bytes), and `<root>/meta/<key>.json` is the **sidecar**. **Sidecar format:** one JSON document per key, `{"blob": {content_type, size, sha256, stored_at, metadata}, "entry": {validator, stored_at, fingerprint}}` (compact, sorted keys). `"blob"` names the blob the sidecar describes; `"entry"` is the `CacheEntry`, and is `null` after `Cache.delete`. The blob description survives `Cache.put`, because the blob store and the cache share the document. `Cache.get` falls back to the blob's `META_VALIDATOR`, `META_FINGERPRINT` and `META_STORED_AT` metadata when no `entry` was put (the `S3Cache` model). **Commit protocol:** the blob is written first, under its digest, and the sidecar is replaced atomically **last**; the sidecar is the commit marker and names its blob, so a reader always gets a blob and a validator that were written together, and a crash between the two leaves the previous pair (a miss for a new key). Two writers of one key leave the pair of whichever sidecar landed last; no lock is needed. **Agreement rule:** `Cache.put` merges the entry into the sidecar it reads only when that sidecar's blob was stored with the same `META_VALIDATOR` and `META_FINGERPRINT` (a newer blob owns the sidecar, and the late entry is dropped), and `Cache.get` repeats the check; an entry therefore never decorates a different blob. The guard covers blobs written with the `META_*` keys only (`generate` always writes them); a blob stored without them accepts any entry. A `put` or `delete` that read the sidecar re-reads it just before writing and gives up if the blob changed in between, so a blob committed during the call is not rolled back. `Cache.delete` removes the entry only (it writes `"entry": null`, or removes a sidecar that has no blob); the blob stays, and `stat` still answers from the sidecar's blob description. `BlobStore.stat` reads no body; a key without a sidecar has no blob. Unreferenced blobs and stray temp files older than five minutes are removed by the next `put` of the same key (a stalled writer can therefore only cause a miss, never stale bytes; the sweep trusts the local clock, and `fsync` is the platform's), and `BlobStore.delete` removes every blob of the key. Writes go through `roboviva._fsutil.atomic_write` (data and directory fsynced); the root is created lazily with mode 0700 on first write; every path is built from a validated key, resolved and verified to stay under `<root>` (a symlink that leads out is refused). Beyond `validate_key`, the store rejects Windows reserved device names, components that end in a dot and components shaped like a digest (64 hex characters), on every platform. Write errors are `OSError(errno, strerror)` with no path (D30); read errors are a miss. `FileSystemCache` implements `ListableCache`. No background eviction thread. Root location is chosen by the adapter (`ROBOVIVA_CACHE_DIR`; CLI falls back to `_userdirs.user_cache_dir("roboviva")`). Its unit/contract tests cover the robustness cases (see `06-testing-and-parity.md`): a kill at every step of a write leaves a whole old or new pair, orphan temp files are ignored, multi-process writers on the same key never tear a blob or mismatch a pair, and path traversal (`../`, absolute, backslash, NUL, Windows drive keys) is rejected by `validate_key`.

---------------------------------------------------------------------------------------------------

## 4. Providers

### 4.1 Types

```python
# contract.py
class SourceRef(Model):
    provider: str      # registry name, always "ridewithgps" (never "rwgps"), e.g. "ridewithgps"
    key: str           # canonical id within the provider, e.g. "54079314"; safe as a key segment AND as a filename stem (validate_key)
    display: str       # authored by the provider as the whole phrase, e.g. "RideWithGPS route 54079314"; the CLI prints `Fetching {display}...` without knowing the provider

# providers/base.py
class Access(StrEnum):
    REMOTE = "remote"   # may be reached from untrusted input (HTTP/Lambda)
    LOCAL  = "local"    # touches the local machine (future file paths); needs Services.allow_local_sources

@dataclass(frozen=True, slots=True)      # carries a port and a callable, not data
class FetchContext:
    http: HttpClient
    settings: Settings
    emit: Callable[[Event], None]          # no-op when Services.on_event is None

class Fetched(Model):       route: Route; validator: str
class NotModified(Model):   validator: str
type FetchOutcome = Fetched | NotModified

class Provider(Protocol):
    name: ClassVar[str]
    label: ClassVar[str]           # "RideWithGPS" -- used in messages
    access: ClassVar[Access]
    hint: ClassVar[str]            # human phrase for error messages: "a RideWithGPS route number or ridewithgps.com/routes/<id> URL"
    def match(self, source: str) -> SourceRef | None: ...
        # None  = "not mine" (registry tries the next provider)
        # raises InvalidSource = "looks like mine but is invalid" (e.g. ridewithgps.com URL with a non-numeric id)
    def fetch(self, ref: SourceRef, *, validator: str | None, ctx: FetchContext) -> FetchOutcome: ...
        # validator is what the Cache stored for this artifact (already fingerprint-checked); provider decides how to use it
        # (HTTP: If-None-Match; file: compare content hash and return NotModified).
```
Providers are stateless, thread-safe, and raise only `RobovivaError` subclasses.

### 4.2 Registry

```python
# providers/hints.py   (NO pydantic: importable on the CLI --help path)
BUILTIN: dict[str, tuple[str, tuple[str, ...]]] = {      # provider name -> (lazy "module:Class", static hints)
    "ridewithgps": ("roboviva.providers.ridewithgps:RideWithGpsProvider",
                    ("a RideWithGPS route number", "a ridewithgps.com/routes/<id> link")),
}
def source_help() -> list[str]: ...        # reads the static hints; imports no provider and no model

# providers/registry.py
def resolve_source(text: str, *, allow_local: bool = False) -> SourceRef: ...   # PURE: no I/O; same code path generate() uses; also exported as roboviva.resolve_source
# source_help is re-exported here for convenience; the CLI imports it from providers.hints.

class ProviderRegistry:
    @classmethod
    def default(cls) -> ProviderRegistry: ...         # reads hints.BUILTIN AT CALL TIME (lazy imports); NO entry-point discovery
    def register(self, provider: Provider) -> None: ...   # tests and embedders
    def resolve(self, source: str, *, allow_local: bool) -> tuple[Provider, SourceRef]: ...
        # iterate in deterministic order (built-ins in declared order, then explicitly registered);
        # skip Access.LOCAL providers unless allow_local; first non-None match wins;
        # none -> InvalidSource(f"'{source}' is not {' or '.join(hints)}")   (D44: built from the static hints, so the text and --help cannot drift)
    def get(self, name: str) -> Provider: ...           # for fetch by SourceRef (legacy HTTP /routes/<id> knows "ridewithgps")
```
Built-ins are lazy specs (above); the class is imported on first `resolve`, and `resolve_source` only needs the matching provider's
`match`. **No entry-point discovery** (D12): it is speculative production code, costs an `importlib.metadata` scan on every cold start, and would let any
installed distribution claim sources inside the server. A new provider = one module + one `providers/hints.py` `BUILTIN` line (with its hints); tests and embedders use `register()`. Nothing else changes.
`Access`/`allow_local_sources` stays: one ClassVar and one bool, and it is the LFI gate a future file provider needs without a core change.
The CLI and HTTP adapters call only `generate`; they never see provider names except the legacy endpoints, which
construct `Request(source=str(route_id))` (bare ids resolve to RWGPS).

### 4.3 RideWithGPS provider

`source.py`:
* Bare source: `^\s*(\d{1,12})\s*$` with value > 0, else `InvalidSource("route ids are positive integers")`. (`"0"`, `"-5"`: not digits-only → `match` returns None → registry error; `"000"` → invalid.)
* URL: accepted if (after optional scheme-less normalisation) `urlsplit` gives scheme in {http, https} (or none), **hostname** (lower-cased, IDNA-decoded and compared exactly) in `{"ridewithgps.com","www.ridewithgps.com"}`, no userinfo, port absent or default, path matching `^/routes/(\d{1,12})/?$`. Query and fragment are ignored. Anything else on those hosts → `InvalidSource`; any other host → `match` returns None. The fetch URL is **always rebuilt from the integer id**; the user's URL is never requested.
* Canonical `SourceRef("ridewithgps", "54079314")`.

`provider.py` (parity-critical details):
* URL: `f"http://ridewithgps.com/routes/{id}.json?api_key={api_key}&version=2"` where `api_key` is `settings.rwgps_api_key` and **defaults to the literal `None` → "None"** (load-bearing, harness `test_request_url_carries_literal_api_key_none`). Scheme `http://` is kept (H1) and isolated in the single constant `_SCHEME`.
* Request: `HttpRequest(url, headers={"If-None-Match": validator} if validator else {}, timeout=settings.http_timeout, max_bytes=settings.max_response_bytes, allowed_hosts=RWGPS_HOSTS)`. Empty-string validator sends nothing (legacy truthiness; harness `etag_empty_string_not_sent`).
* Retry: `providers/_http.get_with_retries(ctx.http, req, attempts=settings.http_attempts, total_timeout=settings.http_total_timeout, on_retry=...)` retries **only `HttpTimeout`** (legacy: 3 attempts, no sleep; each retry emits a `RETRY` event). Exhausted attempts or budget → `UpstreamUnreachable(reason="timeout"|"budget")`, message `ridewithgps.com did not respond in time (3 tries); try again later`. DNS/connect/TLS failures → `UpstreamUnreachable(reason="dns"|"connect"|"tls")` (no retry).
* Status interpretation (one helper, `_http.classify`): 304 to a conditional request → `NotModified(validator)`, while a 304 to an unconditional one (no or empty validator) → `UpstreamUnavailable(reason="http_status")` (a `NotModified` without a validator cannot be served; legacy returned `(None, None)`, unpinned); 200 → parse; 404/410 → `RouteNotFound` ("route N was not found on RideWithGPS; check the number"); 401/403 → `RouteNotFound` (reason `private`, "route N is private on RideWithGPS"); 429, >=500 and any other unexpected status → `UpstreamUnavailable(reason="http_status", retry_after=<Retry-After seconds if present>)`, message `RideWithGPS had a problem (HTTP 503); try again later`. **Per H3 the accepted divergence covers all upstream failures** (5xx, timeouts, empty body, malformed JSON, other non-2xx): legacy showed "'<id>' is not a valid RideWithGPS Route" for every `RideWithGpsError`; the rewrite reports them as upstream errors (legacy page 0xFA via the table).
* Empty 200 body → `UpstreamInvalidResponse(reason="empty")`; non-JSON → `UpstreamInvalidResponse(reason="undecodable", detail=<first 2000 chars>)`; wrong shape → `UpstreamInvalidResponse(reason="shape", missing_key="route"|"course_points"|"metrics")` (**structured field**, used by the harness shim; the omitted-`api_key` flat response triggers `missing_key="route"`); oversized → `UpstreamInvalidResponse(reason="too_large")`. Messages follow the style rules in 6.2 and never contain URLs, paths or reprs.
* Events: `FETCH_START`, `RETRY`, `FETCH_DONE`/`NOT_MODIFIED` are emitted through `ctx.emit(...)`; the api_key and query string never appear in event details or logs (the provider reports the route id and host only).
* Validator on success: the `ETag` response header if present, else `"sha256:" + hexdigest(body)`.

`parse.py` (literal port, order and float arithmetic preserved because the goldens compare floats exactly):
* `Miles_Per_Meter = 0.000621371192`, `Feet_Per_Meter = 3.28084`; `distance = d * MPM`; `elevation_gain_ft = ele_gain * FPM`.
* Synthesise sentinels: `Generic "Start of route"` at 0.0 and `Generic "End of route"` at `metrics.distance * MPM`; fill `prev/next_absolute_distance` as legacy.
* **Field-name inversion**: RWGPS `n` → `Entry.description`, RWGPS `description` → `Entry.note`; missing keys default `""`.
* `elevation_gain_ft`/`length_mi` and `route.name` as legacy; `route_id` is the int id.

`rules.py` (provider-private text interpretation; each function is a harness operation):
* `clean_description(text)`: the ten `re.sub` rules in order (cue-pipeline.md table), all `re.I` except rule 1. `Sharp` stays missing (a "needs judgement" item).
* `parse_custom_tag(text) -> str | None`: `^\s*\[([^\]]+)\]`.
* `map_instruction(t) -> str`: exact, case-sensitive table with verbatim fall-through.
* `turn_modifier(entry, quick_threshold_mi=0.1)`: SLIGHT if instruction is L/R and description matches `^(Keep|Bear|Slight) ` (case-sensitive); elif `prev_absolute_distance` truthy and gap `< quick_threshold_mi` → QUICK. The parameter is **now honoured** (accepted divergence "quick_threshold_mi accepted and ignored").
* `to_entry(point)` composes in legacy order: instruction → modifier → colour (computed from the *mapped* instruction, **before** the tag override) → tag override sets instruction, resets modifier, leaves colour → `clean_description` → `for_distance` only if `next_absolute_distance` truthy.

`pipeline.finalize_route` runs after every provider's `Fetched` (see 5.1); the RWGPS provider therefore does **not** apply `[start]/[end]` itself. `[tag]` parsing stays in the RWGPS provider (the brief's prose); `[start]/[end]` handling of `instruction` values stays in `pipeline`.

### 4.4 Plugging in a future GPX provider (one module + one `BUILTIN` line)
A `GpxProvider` is one module implementing the Protocol: `access = Access.LOCAL` (reads a path) or `REMOTE` for an upload adapter that
passes bytes through a different `Provider`-private channel; `match("ride.gpx")` claims existing `*.gpx` paths; `fetch` reads the file,
returns `Fetched(route, "sha256:"+hash)` or `NotModified` when the hash equals `validator`; it builds `Entry`s using the neutral
helpers (`pipeline.colors`, `Route`/`Entry`) and never touches sheet/renderer code. Registration: one line in `providers/hints.py` `BUILTIN` (with hints). `generate`, the CLI (`roboviva ride.gpx`), HTTP and Lambda are unchanged. `tests/contract` includes a `FakeProvider` registered
through `ProviderRegistry.register` that exercises exactly this path, including the `Access.LOCAL` gate and a `Route(id=None)`. A remote upload channel (bytes rather than a path) is deliberately not modelled: a provider may accept a registered handle such as `upload:<token>` with `Access.REMOTE`.

---------------------------------------------------------------------------------------------------

## 5. Pipeline, cue sheet, renderers

### 5.1 Stage order (data flow)

```
source str ──registry──▶ (Provider, SourceRef)
Provider.fetch ──▶ Fetched(Route, validator)          # RWGPS: sentinels, mapping, tags, cleaning, modifiers, colours (providers/ridewithgps)
pipeline.finalize_route ──▶ Route                     # [start]/[end] tags (neutral)           (pipeline/)
templates.get(request.template) ──▶ Template          # typography, colours, layout, density, labels, medium (section 11)
sheet.build_sheet(route, template) ──▶ CueSheet       # escape → format → rows, header/footer, geometry from the template (sheet/)
renderers.get(template.medium).render ──▶ bytes       # ReportLab for medium "pdf" (renderers/pdf)
```
`finalize_route(route) -> Route` is the ordered list of provider-neutral stages (today: `apply_start_end_tags`). It is called by
`api.fetch_route`, not by providers, so every provider gets `[start]/[end]` semantics and new neutral stages need no provider change.

### 5.2 `[start]` / `[end]` (`pipeline/start_end.py`)
`apply_start_end_tags(entries: Sequence[Entry]) -> tuple[Entry, ...]` ports `AdjustStartAndEnd` loop-for-loop on a local working list
(`list[Entry]`, mutations expressed as `entries[i] = replace(entries[i], ...)`). Trap: legacy mutates entries **in place through
aliases** (`route.entries[0] = entry` followed by `del route.entries[index]`, `prev_entry` may be the same object as a just-replaced
one). The port must re-read from the list after each store instead of holding stale references; the 14 cases in
`corpus/model/adjust_start_end.json` are the oracle for this and must pass before any fix is applied.
Fixes (accepted, "Almost certainly fix"), each isolated in its own commit so the divergence entry names one test:
1. `[start]` on the last entry: guard `index + 1 < len` like the `end` branch (no `IndexError`). Legacy test `test_start_tag_on_last_entry_raises_indexerror` → strict-xfail.
2. Two `[start]` tags no longer delete a cue (the later tag wins and the earlier tag's entry is kept as an ordinary row, as recorded in the divergence entry in 06 §4). `test_two_start_tags_silently_drop_an_entry` → strict-xfail.
Everything else (negative `for_distance` for `[start]` on index 0, `[end]` on the last entry ignored) stays **as legacy** until the owner decides; they are not on the "almost certainly fix" list.

### 5.3 CueSheet (what the harness `cue_sheet` op returns for `classic`, exactly)

```python
Markup = Annotated[str, AfterValidator(_check_markup)]   # the ReportLab Paragraph subset: <b> <i> <br/> <font color="#RRGGBB"> <glyph name=...> &amp; &lt;
                                                         # (same grammar as harness/tests/cuesheet.check_markup); anything else fails validation

class CueRow(Model):      background: HexColor | None; go: Markup; at: str; on: Markup; for_: str = Field(alias="for")
class HeadRow(Model):     background: HexColor; cells: tuple[Markup, Markup, Markup, Markup]
class ColumnSpec(Model):  align: Literal["LEFT", "CENTER", "RIGHT"]; width: float | None; wrap: bool
class TableSpec(Model):   align: str; columns: tuple[ColumnSpec, ...]; grid: GridSpec; repeat_rows: int
                          head: HeadRow; rows: tuple[CueRow, ...]
class GridSpec(Model):    width: float; color: HexColor
class PageSpec(Model):    size: tuple[float, float]; margins: Margins; columns: int
class FontSpec(Model):    name: str; size: float             # LOGICAL family from template.typography.family ("Helvetica" for classic)
class HeaderSpec(Model):  left: Markup | None; right: Markup; size: float
class FooterSpec(Model):  center: Markup; size: float        # contains "{page}" and "{pages}" placeholders
class CueSheet(Model):
    page: PageSpec; font: FontSpec; header: HeaderSpec; footer: FooterSpec; table: TableSpec
    template: Template = Field(exclude=True)                 # presentation parameters the renderer reads (section 11.5); NOT part of the parity shape
    title: str = Field(default="", exclude=True)             # the plain document title: route name, else the route-number label, else ""; text, never markup; NOT part of the parity shape
```
`cue_sheet.model_dump(mode="json")` has exactly the key set `{page, font, header, footer, table}` and the nested shapes of `harness/tests/cuesheet.py` (`table.grid` is `{width, color}`; row key `for` comes from the alias); `check(sheet)` passes. Because `Markup` validates on construction, a builder bug that emitted a disallowed tag fails closed (an `InternalError`) instead of reaching a renderer.

Every value in a CueSheet is supplied by the **template** (section 11) or computed from the route; `sheet/` contains no page, font, colour, label or width literal. For `classic` the values are: page `612x792`, margins left/right 14.4, top 50.4, bottom 18, 2 columns, `Helvetica 11`, header size 10, footer size 9, column widths `[None, 21.6, 162, None]` aligned CENTER/LEFT/LEFT/LEFT with wrap `[False, True, True, False]`, grid 0.4 `#000000`, `repeat_rows=1`, head background `#000000` with `<b><font color="#FFFFFF">Go</font></b>` and so on, row backgrounds `#CCCCCC` (gray 0.8) and `#FFFF00`.
Header text rules (pinned by the harness; content logic in the builder, wording from `template.labels`): named route → `left = "<i>NAME (X.X mi[ / N ft])</i>"`, `right = "<i>Route #ID</i>"`; unnamed → `left None`, `right = "<i>Route #ID</i> <i>(X.X mi)</i>"`; elevation printed only when truthy (and `density.show_elevation`) and truncated (`%d`), distances `%.1f`; the route name is escaped but **not** emphasis-formatted (legacy quirk, pinned). Footer `"<i>Page {page} of {pages}</i>"`.
`title` is what the renderer puts in the document metadata (`/Title`); the renderer has no route, so the builder supplies it, and it is never derived from header markup. The dump omits both `template` and `title`, so a `CueSheet` round-trips through `model_validate` only with both re-attached.
`render(build_sheet(route, template))` is the whole pipeline end.

### 5.4 Markup boundary (security-critical) — `sheet/markup.py`

```python
def paragraph_markup(text: str) -> Markup:       # == harness op paragraph_markup
    return render_markup(format_emphasis(escape_user_text(text)))   # ORDER IS THE INJECTION BOUNDARY (test_user_text_cannot_inject_markup)
def instruction_markup(instruction: str, modifier: str) -> Markup: ...
```
* `escape_user_text` returns the legacy intermediate alphabet, a distinct type `Escaped` (a `NewType` over `str`), not markup: rider text and escaped text cannot be mixed up, and only `sheet/markup.py` may mint an `Escaped`: no other module may name it at all (a source scan, which also catches aliased imports and `getattr` strings), the other sheet modules may not use `cast`, `Any` or `type: ignore` (an AST test), and mypy runs every sheet module but `markup.py` with `disallow_any_expr`, so an expression of implicit `Any` (for example `json.loads`) cannot be passed where an `Escaped` belongs. It does: `&`→`&amp;`, `<`→`&lt;`, `>`→`⇒`, everything else the contract lists (backslash, `_ $ # | % { }`) literal, U+200B preserved; ASCII whitespace runs collapse to one space **once, at the end** (in `render_markup`; legacy formatted the uncollapsed text, and collapsing earlier changes which `*` the emphasis rules see; do **not** use `str.split()`, it collapses NBSP).
* `render_markup`: the last pass maps the `Escaped` alphabet to markup. It recognises a closed set of constructs and raises on anything else, so the output can only contain the contract's tag subset; combinators (`bold`, `italic`, `colored`, `join`) compose cells from `Escaped` parts and render once. A `*` that follows a backslash never opens emphasis (a guard that keeps the legacy `\\emph{` garbage out of the output; **pending owner decision**, see KNOWN_DIVERGENCES).
* `format_emphasis`: port of `_format` (two passes, `**`→`<b>`, `*`→`<i>`, unescape `\*`/`\_`), with the harness `markup/emphasis.json` as oracle.
  **Porting risk**: legacy `_format` operates on *LaTeX-escaped* text, so its `\\.` regex alternatives interact with `\textbackslash `. Recommended method: first port faithfully using the same intermediate alphabet (escape to legacy fragments, run the two regex passes emitting `\textbf{}`/`\emph{}`, then map to markup in a final trivial pass), get all `emphasis.json`/`escape.json` cases green, and only then consider simplifying. Never "clean up" this function without the corpus.
* `instruction_markup`: climbs C1-C5/CHC/SUMMIT → `<glyph name="mountain"/><br/><b>{1..5|HC|End}</b>`; DANGER → `<glyph name="danger"/>`; FIRST_AID → `<glyph name="first-aid"/>`; else `<b>{escape(modifier)}{escape(instruction)}</b>`; empty → `""` (no empty `<b></b>`).
* `build_row(entry, template)`: note-as-description when the escaped description is blank; note appended as `<br/><i>{note}</i>` otherwise (and only when `template.density.show_notes`); `at = f"{x:.1f}"`; `for = f"{x:.1f}" if entry.for_distance else ""` (truthiness preserved); background from `template.colors.row_background(entry.color, printer=...)`.
* Control characters and anything illegal in ReportLab's markup parser are sanitised **in the renderer** (`renderers/pdf/markup.py`), never in the sheet, so cue-sheet parity is unaffected.
The caret fix is free: `^` is plain text in markup.

### 5.5 Renderer protocol and registry

```python
class Renderer(Protocol):
    name: ClassVar[str]            # the medium: registry key, Template.medium and Request.format value, e.g. "pdf"
    content_type: ClassVar[str]    # "application/pdf"
    extension: ClassVar[str]       # "pdf"
    revision: ClassVar[str]        # constant bumped with any layout/output change; part of the cache fingerprint
    def render(self, sheet: CueSheet) -> bytes: ...     # pure; raises RenderFailed on any internal error

class RendererRegistry:
    @classmethod
    def default(cls) -> RendererRegistry: ...     # static specs {"pdf": "roboviva.renderers.pdf:PdfRenderer"}; no entry points; reads _BUILTIN AT CALL TIME
    def register(self, renderer: Renderer) -> None: ...
    def get(self, name: str) -> Renderer: ...     # unknown -> InvalidRequest(code invalid_request, "unknown format 'x'; available: pdf")
```
Renderers consume a `CueSheet` (including the template it carries) only; import-linter forbids importing `pipeline`/`providers`. A mobile HTML sheet = a template with `medium="html"` plus a renderer module and one spec line each (section 11.7). `ProviderRegistry.default()`, `RendererRegistry.default()` and `TemplateRegistry.default()` read their `_BUILTIN` tables at call time (never at import into a frozen copy), so a test shim that patches one spec entry takes effect without any production hook. Specs are `"module:Class"` strings instantiated with no arguments (templates: `"module:ATTRIBUTE"` naming a `Template` instance), so test renderers are plain classes (`FailingRenderer`, `CrashingRenderer` in `roboviva_testing`), never `"module:Class.factory"` specs.

### 5.6 ReportLab PDF renderer (`renderers/pdf`)
* **Determinism**: `BaseDocTemplate(buf, ..., invariant=1, pageCompression=1)` per document (no global `rl_config` mutation); no `/CreationDate`/random `/ID`; no author. **`/Title` is set from `sheet.title`** (the plain route name, else the route-number label), never from header markup. **`PdfRenderer.render` runs under a process-wide lock** (renders are GIL-bound so it costs nothing and removes ReportLab global-state hazards under FastAPI's threadpool); fonts are registered once. Byte identity is promised **only within one environment**: the same lockfile, the same exact CPython patch release and the same zlib build. `.python-version` pins an exact `3.14.x` (bumped by a Dependabot or Renovate pull request, with the determinism tests re-run on every bump); the determinism tests, the HTTP image, the Lambda zip build and the smoke jobs all use that pin, and a scheduled non-blocking leg on the latest `3.15.x` runs the unit tests and the `pdf_summary` equivalence to notice drift early and to track the move-to-3.15 trigger (section 1.7; see [07](07-build-ci-and-security.md)). Across 3.12-3.15 the evaluation produced byte-identical PDFs when the zlib build was the same (it was), but the 3.12 leg compares only `pdf_summary` and the cue sheet; byte identity is promised on the pin alone. CI asserts A-B-A in one process plus two threads, parametrised over `classic` and the fake template. Cross-environment checks (Lambda smoke vs host, OS matrix) compare `pdf_summary` and the cue sheet, not SHA-256.
* **`roboviva.api.preload()`** explicitly imports the core models, the sheet builder and pipeline, ReportLab and Pillow (`importlib.import_module`, eager on every Python version regardless of `__lazy_modules__`) and registers the Liberation faces and the symbol font; Lambda init and the HTTP service startup call it. The CLI never calls it (section 8.4).
* **Styling comes from the sheet and its template, never from renderer literals** (section 11.5). Pinned values are read from the CueSheet fields (page size and margins, font family and size, header/footer sizes, column specs, grid, head and row backgrounds). Unpinned presentation values are read from `sheet.template`: `layout.column_gap`, `density.row_padding` (vertical cell padding), `density.column_padding` (horizontal cell padding), `typography.symbol_scale`, `layout.table_align`. The renderer's own constants are limited to algorithmic ones (for example the auto-width clamp).
* **Layout**: a `PageTemplate` with `sheet.page.columns` `Frame`s separated by `column_gap`, margins from `sheet.page`, flowable `Table(repeatRows=sheet.table.repeat_rows, hAlign=sheet.table.align)`, grid from `sheet.table.grid`, backgrounds as `("BACKGROUND", (0,i), (-1,i), color)`. `ColumnLayout.width` is the **text width** (LaTeX `p{}`): the cell adds `density.column_padding` on both sides. `auto` columns (Go, For) are sized from the whole line when `wrap` is false and from `Paragraph.minWidth()` when it is true, plus `2 x density.column_padding`, then clamped so the row fits the frame. A cell taller than a frame is shrunk to fit, so no rider text raises a layout error. Cells are `Paragraph`s (wrap) so a fixed-width "On" column wraps; `splitByRow=1` for pagination.
* **Header/footer**: drawn in `onPage` via small `Paragraph`s; `"Page {page} of {pages}"` uses the standard two-pass numbered canvas (page states saved, totals filled at `save()`), deterministic.
* **Markup translation (`pdf/markup.py`)** is a **pure function** `to_reportlab(markup: Markup, coverage: Coverage, symbol_size: float) -> str` (no I/O, no registration side effects; font coverage and the absolute glyph size, the body size times `typography.symbol_scale` computed by the engine, are explicit arguments). Rewrites: `<glyph name="x"/>` → `<font name="RobovivaSymbols" size="{symbol_size}">⛰/⚠/✚</font>` (real Unicode code points so text extraction is sane); the arrow U+21D2 that `>` prints as and the replacement character U+FFFD are drawn through the same font at the surrounding size; characters Liberation Sans does not cover are replaced by U+FFFD (so ReportLab never warns about missing glyphs and the text layer stays honest); C0 controls and unpaired surrogates are stripped; U+200B is kept as a breaking opportunity. A unit test asserts the function is the **identity** for text that contains no glyph tags, no uncovered characters and no control characters, so the cue sheet remains "exactly what is handed to ReportLab" in every case the harness compares.
* **Fonts (all bundled, wheel-only, no system fonts, registered once on first render or in `preload()`)** — licences are re-verified against upstream when the font files are committed:

| Role | Font | Licence | Notes |
|---|---|---|---|
| Body (logical family "Helvetica"): Latin, Greek, Cyrillic | **Liberation Sans 2.1.x** Regular/Bold/Italic/BoldItalic, registered as one ReportLab font family | SIL OFL-1.1 | Metric-compatible with Helvetica/Arial, so the 21.6/162 pt column widths and wrapping stay faithful. Shipped **unmodified** (Reserved Font Name). About 1.6 MB for the four faces. |
| Symbols | **RobovivaSymbols.ttf**: five glyphs, built by `tools/build_symbols_font.py` from **Noto Sans Symbols 2** v2.008: U+26A0 warning and U+271A cross are copied outlines; U+26F0 mountain, U+21D2 double arrow and U+FFFD replacement are our own outlines (Noto has no U+26F0, and neither it nor Liberation has U+21D2 or U+FFFD) | SIL OFL-1.1 as a whole file; the three own outlines are also CC0 1.0 | About 2.3 KB. `licenses/RobovivaSymbols-NOTICE.txt` states this. Five glyphs instead of three is **pending owner confirmation**. |

  The renderer's family table maps the logical family `"Helvetica"` to the Liberation faces; a template naming a family the renderer does not know fails with `RenderFailed("font family 'X' is not available in the pdf renderer")`. Scripts outside Liberation's coverage (CJK, Hangul, Arabic, Thai, Indic; Liberation does cover Hebrew) render as U+FFFD; this is documented in `docs/` and the README, and a future template may bundle additional fonts (brief). The dev-only `fonttools` builds the symbol subset; the committed `.ttf` files and their licence texts are the artefacts (`license-files` ships them in the wheel).
* `PdfRenderer.render` wraps any failure as `RenderFailed(detail=…)`; it never raises for user text.

---------------------------------------------------------------------------------------------------

## 6. The entry point

### 6.1 Types (all in `contract.py`; validation and defaults live here and nowhere else)

```python
DEFAULT_TEMPLATE_ID = "classic"

class Delivery(StrEnum):
    BYTES = "bytes"            # Result.data is set (default; CLI, library)
    REFERENCE = "reference"    # Result.data is None; artifact is in the BlobStore (legacy redirect, v1 302, Lambda)

class Outcome(StrEnum):
    RENDERED = "rendered"      # fetched and rendered in this call
    UNCHANGED = "unchanged"    # upstream validator matched; stored artifact reused, nothing rendered

class Request(Model):
    source: str
    format: str = "pdf"                       # the medium; registry-validated str (a new renderer needs no enum edit)
    template: str = DEFAULT_TEMPLATE_ID       # template id (section 11); NOT accepted from transports on this branch
    delivery: Delivery = Delivery.BYTES       # set by ADAPTERS, never a client parameter

    @field_validator("source", mode="after")
    @classmethod
    def _source(cls, v: str) -> str: ...      # strip; non-empty; len <= 2048; no control characters
    @field_validator("template", mode="after")
    @classmethod
    def _template(cls, v: str) -> str: ...    # id grammar ^[a-z0-9][a-z0-9-]{0,31}$ ; existence is checked in generate()
    @model_validator(mode="wrap")
    @classmethod
    def _as_invalid_request(cls, data: object, handler: ModelWrapValidatorHandler[Self]) -> Self:
        try:
            return handler(data)
        except ValidationError as exc:
            raise InvalidRequest(_one_line(exc)) from exc    # callers see InvalidRequest from Request(...) and Request.model_validate(...)

    @classmethod
    def from_params(cls, params: Mapping[str, Sequence[str]], *, delivery: Delivery = Delivery.BYTES) -> Request: ...
        # THE only transport parser (HTTP query via parse_qs, Lambda event, CLI argv mapping).
        # Accepts only `source` and `format`. Unknown (including `template`), duplicate or empty parameters -> InvalidRequest.
        # `delivery` is a keyword for the adapter, not a client-supplied key.
```
There is **no `refresh`** (it would let any client bypass the conditional fetch and force renders), no `SourceRef` union, no `output`. `template` is a real field so the library API and tests can select a template today, while `from_params` keeps the transports on `classic`: enabling user selection later means adding `"template"` to the accepted parameter names (and `format` becomes optional, defaulting to the template's medium); no existing caller changes (section 11.6).

```python
class TemplateRef(Model):
    id: str                    # "classic"
    version: str               # "1"

class Artifact(Model):
    key: str                   # artifact_key(); adapters map it to /pdfs/<id>.pdf or to an S3 key
    content_type: str
    size: int | None
    url: str | None            # BlobStore.url_for(key)

class Result(Model):
    source: SourceRef
    outcome: Outcome
    template: TemplateRef      # the template that produced (or, for UNCHANGED, produced) the artifact
    content_type: str
    filename: str              # f"{source.key}.{ext}" for classic; f"{source.key}.{template.id}.{ext}" otherwise (CLI default output name, Content-Disposition)
    data: bytes | None = Field(default=None, exclude=True)   # set iff delivery == BYTES, INCLUDING on UNCHANGED (core reads the blob); never serialised
    artifact: Artifact | None  # None when no BlobStore is configured
    validator: str | None
# Result.model_dump(mode="json") is the JSON-safe public form (no bytes). `Result.to_dict()` does not exist.
```
These names do not exist anywhere in the codebase (use the ones above): `Result.content`, `Result.stored`, `Result.unchanged`, `media_type`, `Cache.lookup/store`, `blob_key`, `Runtime`, `ErrorKind`, `OutputFormat`, `CoreSettings`, `EnvReader`.

### 6.2 Errors (`errors.py`) and the canonical mapping (D4)

```python
class ErrorCode(StrEnum):
    INVALID_REQUEST = "invalid_request"; INVALID_SOURCE = "invalid_source"; ROUTE_NOT_FOUND = "route_not_found"
    UPSTREAM_UNAVAILABLE = "upstream_unavailable"; UPSTREAM_INVALID_RESPONSE = "upstream_invalid_response"
    UPSTREAM_UNREACHABLE = "upstream_unreachable"
    RENDER_FAILED = "render_failed"; STORAGE_FAILED = "storage_failed"
    INVALID_CONFIGURATION = "invalid_configuration"; INTERNAL_ERROR = "internal_error"

@dataclass(frozen=True, slots=True)      # plain data, no pydantic: this module is on the CLI help path
class ErrorInfo:  code: ErrorCode; http_status: int; exit_code: int; retryable: bool; title: str

ERROR_TABLE: Mapping[ErrorCode, ErrorInfo]      # the table below, verbatim; adapters have an exhaustiveness test over ErrorCode

class RobovivaError(Exception):
    code: ClassVar[ErrorCode]
    def __init__(self, message: str, *, detail: str | None = None, reason: str | None = None,
                 retry_after: float | None = None) -> None: ...
    message: str      # PUBLIC: one line, actionable, no URLs/paths/reprs (style guide = the message table below)
    detail: str | None   # logs only, NEVER in responses
    reason: str | None   # short slug: "timeout"|"budget"|"dns"|"connect"|"tls"|"http_status"|"empty"|"undecodable"|"shape"|"too_large"|"private"...
    retry_after: float | None
    @property
    def info(self) -> ErrorInfo: ...          # ERROR_TABLE[self.code]
class UpstreamInvalidResponse(RobovivaError):
    missing_key: str | None                   # structured: set when reason == "shape" (harness shim key; never parsed from text)
# + InvalidRequest, InvalidSource, RouteNotFound, UpstreamUnavailable, UpstreamUnreachable, RenderFailed,
#   StorageFailed, ConfigurationError (aggregates every problem found), InternalError (wraps, keeps __cause__)

# roboviva/problem.py  -- RFC 9457 problem+json as a model, built by the CORE so HTTP and Lambda bodies are byte-equal.
# Fields are declared in alphabetical order so that model_dump_json() (compact separators, declaration order) equals
# json.dumps(..., sort_keys=True, separators=(",", ":")) for ASCII content; a unit test asserts this.
class Problem(Model):
    code: str                  # ErrorCode value, or a transport-only code (not_found, method_not_allowed, sheet_not_found)
    detail: str                # RobovivaError.message (never .detail)
    retryable: bool = False
    status: int
    title: str
    type: str                  # "urn:roboviva:error:<code>"
def problem(code: str, status: int, title: str, detail: str) -> Problem: ...      # transport-only errors; retryable False
def problem_from(exc: RobovivaError) -> Problem: ...                              # from ERROR_TABLE + exc.message
def problem_json(body: Problem) -> bytes: ...                                     # body.model_dump_json().encode("utf-8")
```
`roboviva.errors` does not import pydantic: `problem`, `problem_from`, `problem_json` and `Problem` are exposed there through a module-level `__getattr__` that imports `roboviva.problem` on first access, so `from roboviva.errors import problem_from` works and the CLI help path (which imports `errors` for the exit-code epilogue) stays pydantic-free. Adapters serialise problem bodies **only** through `problem_json`; none hand-rolls a body or calls `json.dumps` on one. The `ErrorInfo` field is `title`. FastAPI uses `Problem` directly as the error response model and OpenAPI schema.

| ErrorCode | Raised when | HTTP (v1 + Lambda) | CLI exit | retryable | Legacy page (http/legacy.py, exhaustive over ErrorCode) |
|---|---|---|---|---|---|
| `invalid_request` | bad/unknown/duplicate params (including `template`), empty or overlong source, unknown format or template, template/format mismatch | 400 | 2 | no | n/a |
| `invalid_source` | no provider claims it, provider rejects it, host not allow-listed | 400 | 2 | no | "not a valid RideWithGPS Route" |
| `route_not_found` | upstream 404/410/401/403 (message distinguishes private) | 404 | 3 | no | "not a valid RideWithGPS Route" |
| `upstream_unavailable` | upstream 5xx, 429, other unexpected status (`retry_after` optional) | 502 | 4 | yes | 0xFA (H3) |
| `upstream_invalid_response` | empty, undecodable, wrong shape or oversized body | 502 | 4 | no | 0xFA (H3) |
| `upstream_unreachable` | DNS, connect, TLS, timeouts after retries, total budget exceeded (`reason` says which) | 504 | 5 | yes | 0xFA (H3) |
| `render_failed` | renderer raised | 500 | 6 | no | 0xFF |
| `storage_failed` | REFERENCE delivery and store write failed | 503 | 7 | yes | 0xCE |
| `invalid_configuration` | bad `ROBOVIVA_*` value, REFERENCE delivery without a BlobStore | 500 | 2 | no | n/a (startup failure) |
| `internal_error` | anything else (wrapped, `__cause__` kept, logged with traceback) | 500 | 1 | no | 0xFA |

`ProviderRegistry.resolve` skips `Access.LOCAL` providers unless `Services.allow_local_sources` is true, so a file path submitted over HTTP or Lambda is `invalid_source` (400), never a configuration error.

The CLI owns three exit codes outside the table: 0 OK, 7 for local output I/O, 130 for SIGINT. **Rule: `generate` raises only `RobovivaError`**; unexpected exceptions become `InternalError`. A `Result` is only ever a success. The set is closed: there are no other codes (for example, no `route_too_large`, `upstream_timeout` or `overloaded`).

Message wording (core-owned; this table is the style guide and the exact text; one line, no URLs with query strings, no paths, no reprs):

| Situation | Message |
|---|---|
| source no provider claims (for example a non-numeric id) | `'abc' is not a RideWithGPS route number or a ridewithgps.com/routes/<id> link` (built as `f"'{source}' is not {' or '.join(hints)}"` from the provider's static hints) |
| unknown host URL (host-specific variant) | `links from example.com are not supported; use a RideWithGPS route number or link` |
| 404 / 410 | `route 54079314 was not found on RideWithGPS; check the number` |
| 401 / 403 | `route 54079314 is private on RideWithGPS` |
| 5xx / 429 / other status | `RideWithGPS had a problem (HTTP 503); try again later` |
| invalid upstream body | `RideWithGPS sent a response Roboviva could not read; try again later` |
| DNS failure | `could not look up ridewithgps.com; check your internet connection` |
| connect failure | `could not connect to ridewithgps.com; check your internet connection` |
| timeouts / budget | `ridewithgps.com did not respond in time (3 tries); try again later` |
| TLS failure | `secure connection to ridewithgps.com failed (certificate problem); see "Network errors" in the README` |
| render failure | `could not make the PDF for route 54079314; please report this route number` |
| bad env (all problems, one line) | `ROBOVIVA_HTTP_TIMEOUT must be a number of seconds, got 'fast'; ROBOVIVA_CACHE must be 1/0/yes/no/true/false/on/off, got 'maybe'` |

Exhaustiveness (every `ErrorCode` has a table row, a message example and an adapter mapping) and the one-line/no-URL properties are unit-tested in core.

### 6.3 `generate` — algorithm with caching and conditional fetch

```python
def generate(request: Request, services: Services | None = None) -> Result: ...
def fetch_route(source: str, services: Services, *, validator: str | None = None) -> tuple[Provider, SourceRef, FetchOutcome]: ...  # resolve + fetch + finalize
def preload() -> None: ...         # import ReportLab, register base fonts; called by Lambda init / service startup
```
```
svc      = services or Services.from_env()
renderer = svc.renderers.get(request.format)                    # InvalidRequest if the format is unknown
template = svc.templates.get(request.template)                  # InvalidRequest if the template is unknown
if template.medium != renderer.name:                            # the template targets one medium; format must agree
    raise InvalidRequest(f"template '{template.id}' produces {template.medium}, not {request.format}")
if request.delivery is REFERENCE and svc.blobs is None: raise ConfigurationError(...)
provider, ref = svc.providers.resolve(request.source, allow_local=svc.allow_local_sources)
akey        = artifact_key(ref.provider, ref.key, renderer.extension, template=template.id)
fingerprint = f"{__version__}:{renderer.name}:{renderer.revision}:{template.id}:{template.version}"

validator = None
if svc.cache and svc.blobs:
    entry = svc.cache.get(akey)                                  # read errors: miss + log
    if entry and entry.fingerprint == fingerprint and svc.blobs.stat(akey):
        validator = entry.validator                              # only trust a validator whose blob still exists

outcome = provider.fetch(ref, validator=validator, ctx=FetchContext(svc.http, svc.settings, emit))
if isinstance(outcome, Fetched) and validator and outcome.validator == validator:
    outcome = NotModified(validator=validator)                   # hash-validator providers skip rendering too

if isinstance(outcome, NotModified):
    data = None if REFERENCE else svc.blobs.get(akey)
    if REFERENCE or data is not None:                            # blob vanished between stat and get -> fall through, refetch unconditionally
        return Result(outcome=UNCHANGED, template=TemplateRef(id=template.id, version=template.version),
                      artifact=Artifact(key=akey, ..., url=svc.blobs.url_for(akey)), data=data, ...)
    outcome = provider.fetch(ref, validator=None, ctx=...)       # at most one extra fetch

route  = finalize_route(outcome.route)
sheet  = build_sheet(route, template)
data   = renderer.render(sheet)                                  # RenderFailed on error; exactly ONE render per regeneration (legacy: two)
if svc.blobs:
    try:
        svc.blobs.put(akey, data, content_type=..., metadata={META_VALIDATOR: v, META_FINGERPRINT: fingerprint, META_STORED_AT: str(now)})
        svc.cache and svc.cache.put(akey, CacheEntry(validator=v, stored_at=now, fingerprint=fingerprint))   # blob FIRST, cache second
    except Exception as e:
        if REFERENCE: raise StorageFailed(...) from e
        emit(WARNING); log.warning(...)                          # BYTES: success with a warning
return Result(outcome=RENDERED, template=TemplateRef(...), ..., data=data if BYTES else None)
```
Notes:
* **Unchanged ETag skips rendering entirely** (harness `test_unchanged_etag_skips_rendering_entirely`): with scripted 304, the render counter does not move.
* Cache requires **both** `cache` and `blobs`; stateless library/CLI default to neither; `--cache` wires the FS stores.
* A fingerprint mismatch (new release, new renderer revision) is a miss and **no `If-None-Match` is sent** (a 304 would resurrect a stale artifact).
* `cache.get` then `blobs.stat` costs two HEADs on S3: accepted and documented; no combined-store special case. An `UNCHANGED` result with `delivery=REFERENCE` re-stats the blob after the provider round trip (a third HEAD) so a 302 never points at a deleted object; with `BYTES` the `blobs.get` itself detects a vanished blob.
* Concurrency (D27): no cross-request locks except the render lock inside `PdfRenderer`. Concurrent misses may render twice; output is deterministic and writes atomic, so last-writer-wins is harmless.
* **Exceptions:** `generate` and every core `except` that wraps or swallows catch `Exception`, never `BaseException` (D34): `KeyboardInterrupt` and `SystemExit` propagate unchanged, and the render lock and `atomic_write` release via `with`/`finally`. Unit test: an `on_event` callback raising `KeyboardInterrupt` mid-fetch propagates. An `Exception` raised by an `on_event` callback is wrapped as `InternalError` like any other unexpected error.
* **Events** (`Services.on_event`, `roboviva.events.Event(stage, source, detail, template=None)` (`template` is the template id on every event `generate` itself emits: render, warning, and the not-modified event of a hash validator; provider events leave it `None`); `source` always set; never secrets, URLs or query strings). Fixed detail schema (D33):

| Stage | Detail keys |
|---|---|
| `FETCH_START` | none |
| `RETRY` | `attempt: int`, `attempts: int` |
| `FETCH_DONE` | `status: int`, `validator: str`, `seconds: float` |
| `NOT_MODIFIED` | `validator: str` |
| `RENDER_START` | `name: str` (empty if None), `length_mi: float`, `entries: int` |
| `RENDER_DONE` | `seconds: float`, `bytes: int`, optional `pages: int` |
| `WARNING` | `message: str` (one line, rider-safe), `code: str` |
 Logging: `logging.getLogger("roboviva")` only; core never configures handlers.

### 6.4 Stable URL / redirect
`Result.artifact.key` + `artifact.url` (for the default template the key is exactly the legacy-compatible `<provider>/<id>.pdf`): the legacy `GET /roboviva/routes/<id>` handler calls `generate(Request(source=str(id)), services)` with `delivery=REFERENCE` and redirects (absolute `Location`, per D14) to its own `/roboviva/pdfs/<id>.pdf`, which serves `blobs.get(artifact_key("ridewithgps", str(id), "pdf"))` (regen page when `None`); it never builds paths itself. `GET /api/v1/sheets` returns 302 to `artifact.url` on Lambda and to the HTTP service's `/api/v1/pdfs/{provider}/{key}.{ext}` on the server (D13). `Result.filename` gives the CLI default `<route_id>.pdf` without the CLI knowing the provider.

---------------------------------------------------------------------------------------------------

## 7. Settings (`roboviva.settings`)

Settings are pydantic-settings models reading **environment variables only** (no env file, no secrets directory, no config file).

```python
# settings.py   (imports pydantic-settings: not on the help/version path)
class SettingsBase(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="ROBOVIVA_", frozen=True, extra="ignore", env_file=None, secrets_dir=None,
        case_sensitive=False, validate_default=True,
    )
    @classmethod
    def settings_customise_sources(cls, settings_cls, init_settings, env_settings, dotenv_settings, file_secret_settings):
        return (init_settings, _MappingEnvSource(settings_cls))     # only init kwargs and the injected environment mapping

class Settings(SettingsBase):
    http_timeout: float = Field(5.0, gt=0, description="a number of seconds")                    # ROBOVIVA_HTTP_TIMEOUT      seconds per socket operation
    http_attempts: int = Field(3, ge=1, le=10, description="a whole number from 1 to 10")        # ROBOVIVA_HTTP_ATTEMPTS     retries on timeout only
    http_total_timeout: float = Field(20.0, gt=0, description="a number of seconds")             # ROBOVIVA_HTTP_TOTAL_TIMEOUT  wall-clock budget across all attempts and the body read
    max_response_bytes: int = Field(32 * 1024 * 1024, ge=1024, description="a number of bytes")  # ROBOVIVA_MAX_RESPONSE_BYTES
    user_agent: str | None = Field(None, description="text")                                     # ROBOVIVA_USER_AGENT        default "roboviva/<version>"
    rwgps_api_key: SecretStr | None = Field(None, description="text")                            # ROBOVIVA_RWGPS_API_KEY     None -> literal "None" in the URL (legacy, load-bearing)

# Settings also has:  Settings.from_env(env=None) -> Settings  == load_settings(env, Settings)
def load_settings(env: Mapping[str, str] | None, *classes: type[SettingsBase]) -> ...: ...
    # typed with overloads for 1, 2 and 3 classes returning the instance or a tuple of instances.
    # Reads `env` (None -> os.environ) through _MappingEnvSource, instantiates every class, COLLECTS all pydantic ValidationErrors
    # and raises ONE ConfigurationError whose one-line message lists every problem, joined by "; ":
    #   "ROBOVIVA_HTTP_TIMEOUT must be a number of seconds, got 'fast'; ROBOVIVA_CACHE must be 1/0/yes/no/true/false/on/off, got 'maybe'"
    # The text is "<ENV NAME> must be <field description>, got <repr(input)>"; fields typed SecretStr never echo their input ("got <hidden>").
```
* **One combined error across core and adapter variables (D35).** Adapters define their own `SettingsBase` subclasses (`HttpSettings`, `AwsSettings`, `CliSettings`) and call `load_settings(env, Settings, HttpSettings)` once; they hold `core: Settings` by composition. Core never imports adapter settings and ignores unknown `ROBOVIVA_*` variables.
* **Injectable environment.** `_MappingEnvSource` subclasses pydantic-settings' `EnvSettingsSource` and overrides `_load_env_vars()` to return the mapping passed to `load_settings` (kept in a `ContextVar` for the duration of the call; case-folded). This overrides one protected hook of pydantic-settings, so a unit test pins the behaviour against every locked version of the library.
* **One bool grammar** (pydantic's: `1/0`, `true/false`, `yes/no`, `on/off`, plus the single-letter `t/f/y/n`, case-insensitive) everywhere.
* The closed variable list (D11): core `ROBOVIVA_HTTP_TIMEOUT`, `_HTTP_ATTEMPTS`, `_HTTP_TOTAL_TIMEOUT`, `_MAX_RESPONSE_BYTES`, `_RWGPS_API_KEY`, `_USER_AGENT`; filesystem store (HTTP and CLI) `ROBOVIVA_CACHE_DIR`; CLI `ROBOVIVA_CACHE`, `ROBOVIVA_DEBUG`; server `ROBOVIVA_ADMIN_ENABLED`, `_ADMIN_TOKEN`, `_MAX_REQUEST_BYTES`, `_CORS_ORIGINS`, `_PUBLIC_BASE_URL`, `_LOG_LEVEL`, `_LOG_FORMAT`; AWS `ROBOVIVA_AWS_BUCKET`, `_AWS_PREFIX`, `_AWS_PRESIGN_TTL`, `_AWS_PUBLIC_BASE_URL` (Lambda also reads `ROBOVIVA_CORS_ORIGINS`). Adapters add nothing outside their namespace. There is no template-related variable on this branch (the template is fixed).
* CLI precedence (flags > env > defaults) is built by the CLI constructing the mapping `env | flag_overrides` before `load_settings`; no config file. Secrets (`SecretStr`: API key, admin token) are env-only, never logged, never dumped (`model_dump` shows `**********`), and the URL in logs is always redacted: the provider logs the route id, never the URL. The provider reads the key with `.get_secret_value()` only to build the request URL.

`Services` (injection container; immutable; a frozen dataclass because it carries ports and callables, not data):

```python
@dataclass(frozen=True, slots=True, kw_only=True)
class Services:
    settings: Settings
    http: HttpClient                         # default: roboviva.net.default_http_client(settings), looked up AT CALL TIME
    providers: ProviderRegistry              # default ProviderRegistry.default()
    renderers: RendererRegistry              # default RendererRegistry.default()
    templates: TemplateRegistry              # default TemplateRegistry.default()  (only `classic`)
    cache: Cache | None = None
    blobs: BlobStore | None = None
    clock: Callable[[], float] = time.time   # also the source of stored_at / harness frozen clock
    allow_local_sources: bool = False        # only the CLI sets this (C10, D12)
    on_event: Callable[[Event], None] | None = None   # progress/structured-log hook (CLI progress lines, service logs)
    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None, **overrides: object) -> Services: ...   # typed via explicit keyword list in the real code
```

---------------------------------------------------------------------------------------------------

## 8. Startup time, laziness, dependencies

### 8.1 Import rules

Pydantic is the core's modelling library (H7), so the rule is about **where** it may load, not whether it loads.

| Path | Pydantic / pydantic-settings | ReportLab / Pillow | truststore, `urllib.request` | Allowed modules |
|---|---|---|---|---|
| `roboviva --help`, `--version`, argparse usage errors | **forbidden** | forbidden | forbidden | `roboviva._version`, `roboviva._userdirs`, `roboviva.errors` (exit-code epilogue; pydantic-free), `roboviva.providers.hints` (`source_help()`), `roboviva.adapters.cli._args` and the stdlib |
| `import roboviva` / `import roboviva.adapters.cli` | forbidden (lazy `__getattr__`; the CLI imports `_run` only inside `main()` after parsing) | forbidden | forbidden | as above |
| `from roboviva import generate, Request, ...` and any call of `generate` | allowed (loaded by `roboviva.api`/`roboviva.contract` on first attribute access) | loaded when the PDF renderer is first obtained or by `preload()` | loaded when `roboviva.net.urllib_client` is imported (`truststore` on the first https request) | everything in the core |

* `roboviva/__init__.py` exports through PEP 562 `__getattr__`; the model-bearing modules are imported only when an attribute is first touched.
* `roboviva.errors` never imports pydantic at module level. `problem*`/`Problem` are served by a module `__getattr__` that imports `roboviva.problem` on demand.
* `roboviva.providers.hints` holds the static spec table and `source_help()`; `providers.registry` (which imports `SourceRef`) is not on the help path.
* `roboviva.api` imports registry modules but **not** providers, renderers or templates (they are `"mod:Name"` strings resolved on first use). Provider classes load on the first `resolve`, ReportLab inside `PdfRenderer`'s module (first `renderers.get("pdf")` or `preload()`), `urllib.request`/`ssl` when `roboviva.net.urllib_client` is imported (only `default_http_client` does), `truststore` on the first https request, fonts on first render or in `preload()`. No `importlib.metadata` use on any path except the CLI `--debug` dump.
* **Gates.** `tests/packaging/test_import_time.py` runs subprocesses: (a) `import roboviva`, `import roboviva.adapters.cli`, and the `--help`/`--version` code path assert that none of `pydantic`, `pydantic_core`, `pydantic_settings`, `reportlab`, `PIL`, `fastapi`, `starlette`, `uvicorn`, `boto3`, `botocore`, `urllib.request`, `truststore` is in `sys.modules`; (b) `from roboviva import generate` followed by attribute access asserts pydantic **is** loaded and ReportLab is not. Importing the module `roboviva.api` directly is by definition the generate path (it imports the models), so the "pydantic must not load" assertions are made for `import roboviva` (lazy exports) and `import roboviva.adapters.cli`, not for `roboviva.api`. The part of (a) that the core owns (the fast path's module set `_version`, `_userdirs`, `errors`, `providers.hints`, its `-X importtime` profile and the plugin rule) is `tests/packaging/test_help_path.py`; the assertions that import `roboviva.adapters.cli` arrive with the CLI adapter. The canonical `--help` forbidden list is [05 §8.1](05-cli.md#81-modules-that-must-not-load-on---help-or---version); the module-set check is the enforcing gate, wall-clock timing is informational only (non-blocking `-X importtime` report), and the import-linter contract of section 1.3 backs it statically.
* **Pydantic plugins are disabled by every adapter (D43).** Each adapter runs `os.environ.setdefault("PYDANTIC_DISABLE_PLUGINS", "__all__")` before the first core model import: the CLI in `main()` before it imports `_run`, the Lambda handler at the top of `aws_lambda.py`, the HTTP service in `create_app_from_env` (plus `ENV PYDANTIC_DISABLE_PLUGINS=__all__` in the Dockerfile and an `Environment` entry in the SAM template). The reasons mirror D12: no `importlib.metadata` entry-point scan on the generate path and no third-party plugin able to hook validation inside the service. `setdefault` respects an explicit choice, so library callers are untouched.
* Lambda: the handler module-level builds `Services` once (warm reuse) and calls `preload()` in the init phase (for predictable cache-miss latency, section 8.4); fonts register once.

### 8.2 Dependencies, licences, wheel availability

| Package | Where | Licence | Why / notes |
|---|---|---|---|
| reportlab 5.x | base | BSD-3 | PDF rendering (pure Python wheel; no rl_accel) |
| pillow >=13 (transitive) | base | MIT-CMU (HPND) | ReportLab hard dependency; compiled |
| charset-normalizer (transitive) | base | MIT | ReportLab hard dependency |
| pydantic >=2.12,<3 | base | MIT | models, validation, JSON (H7). Resolved at the time of writing: 2.14.x |
| pydantic-core (transitive, pinned by pydantic) | base | MIT | compiled Rust validator/serialiser; resolved 2.50.x |
| pydantic-settings >=2.10,<3 | base | MIT | `Settings` (H7). Resolved 2.16.x |
| annotated-types, typing-inspection, typing-extensions (transitive) | base | MIT / MIT / PSF-2.0 | pydantic dependencies |
| python-dotenv (transitive of pydantic-settings) | base | BSD-3 | installed, never imported (`env_file=None`) |
| truststore | base | MIT | OS trust store for TLS (pure Python) |
| fastapi / uvicorn | `server` | MIT / BSD-3 | HTTP adapter (fastapi already requires pydantic: no second validation stack) |
| boto3 | `aws` | Apache-2.0 | S3 adapter |
| Liberation Sans, RobovivaSymbols (five glyphs from Noto Sans Symbols 2 and our own outlines) | bundled assets | OFL-1.1 | fonts |
| dev: pytest, mypy (+pydantic plugin), ruff, import-linter, pypdf, hypothesis, pip-audit, moto, fonttools, types-reportlab | dev group | MIT/BSD/Apache | tooling; none ship |

All are AGPL-3.0 compatible (permissive; OFL fonts are separate aggregated works, embedded subsets in PDFs are permitted by OFL). No platformdirs, httpx, requests or rl_accel.

**Machine-checked licence allow-list** (`tools/check_licenses.py`, run against the resolved lock and the wheel's bundled files): MIT, BSD-2-Clause, BSD-3-Clause, Apache-2.0, HPND / MIT-CMU (Pillow), PSF-2.0 (`typing-extensions`), and SIL OFL-1.1 for font files only. Packages that must appear by name in the resolved set with their expected licence: `pydantic`, `pydantic-core`, `pydantic-settings`, `annotated-types`, `typing-inspection` (MIT), `typing-extensions` (PSF-2.0), `python-dotenv` (BSD-3), `reportlab` (BSD-3), `pillow` (MIT-CMU), `charset-normalizer` (MIT), `truststore` (MIT). Bundled fonts are checked by file: `Liberation Sans` (OFL-1.1, `licenses/LiberationSans-OFL.txt`) and `RobovivaSymbols.ttf` (a Modified Version of Noto Sans Symbols 2, OFL-1.1 as a whole, `licenses/NotoSansSymbols2-OFL.txt` and `licenses/RobovivaSymbols-NOTICE.txt`); no other font file (`.ttf .otf .ttc .otc .woff .woff2 .pfb .pfa .afm .dfont`) may be present in the wheel. The wheel's `License-Expression` is `AGPL-3.0-or-later AND OFL-1.1`, it ships the AGPL text, the font licences and `THIRD_PARTY_NOTICES` under `dist-info/licenses`, and `check_licenses.py --wheel` verifies all of it. The checker reads each package's licence from its installed metadata (`License-Expression`, else the classifiers, else the `License` text) and evaluates SPDX `AND`/`OR` expressions; the named packages above must be in the lock's runtime closure with their expected licence, and a transitive package of an extra that is not named (for example `anyio` or `s3transfer`) passes when its licence is on the allow-list. CI installs every extra (`uv sync --all-extras`) and passes `--require-installed`, so no licence is checked by name only. A package that only a platform marker reaches (say a Windows-only dependency) cannot be installed on the Linux runner, so its licence cannot be read there: it must be named, with its reviewed licence, in `EXPECTED_MARKED`, and an unnamed one fails the check. Every `License ::` classifier must be an OSI one that maps to the allow-list, and the wheel's licence expression must require both `AGPL-3.0-or-later` and `OFL-1.1`. Any package outside the list, or any licence string not on it, fails the job.

**Installed-wheel proof for the compiled dependency.** In addition to the resolution check above, the install smoke jobs (`uv tool install --no-build`, [05](05-cli.md)) and the Lambda smoke ([04](04-aws-lambda.md)) assert `import pydantic_core` succeeds in the installed environment, which proves that the `pydantic-core` wheel was installed (not built) on every CLI platform and on both Lambda architectures.

**Wheel availability (checked against PyPI while writing this specification; `cp314` shown, the Python 3.15 evaluation in [reports/python-3.15-evaluation.md](reports/python-3.15-evaluation.md) confirms `cp315` wheels for every compiled dependency on all five CLI platforms and both Lambda architectures, and `cp312` wheels exist for the floor).** `pydantic-core 2.50.5` publishes `cp314` wheels (and equivalent `cp312`/`cp315` ones) for: macOS arm64 (`macosx_11_0_arm64`, 2.1 MB), macOS x86_64 (`macosx_10_12_x86_64`, 2.2 MB), Linux x86_64 (`manylinux_2_17_x86_64`, 2.3 MB), Linux aarch64 (`manylinux_2_17_aarch64`, 2.1 MB), Windows x86_64 (`win_amd64`, 2.3 MB) and Windows arm64 (`win_arm64`, 2.2 MB). The Lambda arm64 runtime (Amazon Linux 2023, glibc 2.34) installs the same `manylinux_2_17_aarch64` wheel; Lambda x86_64 uses the `manylinux_2_17_x86_64` wheel. `pydantic`, `pydantic-settings`, `reportlab` and `truststore` are pure-Python `py3-none-any` wheels. Pillow 13 (a ReportLab dependency, not new) ships `cp314` wheels for macOS, Windows and Linux; its manylinux wheels use newer tags than the checking tool available while writing could evaluate, so the guarantee is a CI check rather than a one-off observation: the `wheel-availability` step of the `build` job (`tools/check_wheel_availability.py`, which runs `uv pip compile --only-binary :all: --python-version V --python-platform P pyproject.toml --extra server --extra aws` for V in `3.12` and `3.14` (and, in the non-blocking 3.15 leg, `3.15`) for P in `aarch64-apple-darwin`, `x86_64-apple-darwin`, `x86_64-unknown-linux-gnu`, `aarch64-unknown-linux-gnu`, `x86_64-pc-windows-msvc`, `aarch64-manylinux_2_34` and `x86_64-manylinux_2_34` and fails if any dependency would need a source build; `--next` adds 3.15). The tool resolves three ways per pair: constrained to the versions in `uv.lock` wheels-only (the set CI, the image and the Lambda zip install; **this leg blocks**), newest wheels-only, and newest with sdists allowed; if the last two fail or differ, then `--only-binary` backed off from an sdist-only newest release that a rider's install would try to build. That depends on what PyPI shows today and not on the pull request, so the `build` job runs those legs with `--newest warn` (a warning annotation, exit 0) and the scheduled weekly job runs them with `--newest fail`. With no network it exits 2 rather than claiming a missing wheel).

### 8.3 Cost estimates and the size gate

**Figures measured on an Apple M4 with uv-managed CPython 3.12.16, 3.13.18, 3.14.11 and 3.15.3** (median of 40 fresh subprocess runs, bytecode caches warm; full tables in [reports/python-3.15-evaluation.md](reports/python-3.15-evaluation.md)). Absolute numbers on Lambda arm64 and CI runners differ; only the deltas between versions and between components carry over. They are informational (non-blocking `-X importtime` and cold-start reports) and gate nothing except the module sets of section 8.1 and the size gate below:

* **Import time (generate path), eager imports.** `import pydantic` about 13 ms; `pydantic_settings` about 32-36 ms more; building 40 frozen models plus a `BaseSettings` about 5.5 ms; `PIL.Image` about 4 ms; ReportLab (pdfgen, platypus, styles, colors, pdfbase) about 27 ms; `import boto3` plus `client("s3")` about 71 ms; `urllib.request` about 12 ms. The whole Lambda cold-start set sums to about 165-170 ms on every version from 3.12 to 3.15 (spread under 3%). The CLI `--help` path costs about 14 ms on 3.12/3.13 and 21-22 ms on 3.14/3.15 because stdlib `argparse` imports more on 3.14+; the floor is therefore not a speed handicap for riders. Expect Lambda arm64 at 1024 MB to run the import set two to three times slower than the M4 (roughly 350-500 ms in the INIT phase, which receives boosted CPU), and none of it on warm invocations.
* **CPU path.** 200 model constructions, dumps and validations take under half a millisecond on every version; a two-page ReportLab table PDF renders in about 15 ms on every version. The experimental JIT gains about 5% and is not used.
* **Footprint.** Pydantic stack wheels total about 3.0 MB compressed (pydantic-core 2.1-2.3 MB, pydantic 0.5 MB, pydantic-settings 0.09 MB, the rest under 0.1 MB) and about 11 MB unpacked; that is the whole increase to the Lambda zip and the container image. Lambda stays far below its 250 MB unzipped limit.
* **Roboviva wheel size gate (D41, H6).** Contents: Liberation Sans (four faces, about 1.6 MB), the symbol font (about 5 KB), licence texts and the code (a few hundred KB). Expected size 2.0-2.5 MB. The gate is **one fixed hard ceiling of 4 MB** on the wheel, a single constant in `tools/check_wheel_size.py` that is re-set deliberately (about twice the measured size) when the fonts land and changed only in a reviewed pull request; there is no recurring baseline file or ratchet. `pydantic-core` is a compiled wheel on every platform and counts against the Lambda zip gate in [04](04-aws-lambda.md), not this one.

### 8.4 Lazy imports (PEP 810 `__lazy_modules__`, H10)

**Form.** Library and adapter modules may declare a module-level `__lazy_modules__ = ["pkg.mod", ...]` list and use ordinary `import` / `from ... import` statements. They never use the `lazy import` soft keyword (a `SyntaxError` before 3.15). On 3.15 the listed modules are imported lazily; on 3.12-3.14 the variable is an inert list and the imports behave as written. Because deployments are pinned to 3.14 (H9), the declarations have no runtime effect in any deployment until the pin moves to 3.15 (section 1.7).

**Verified behaviour on CPython 3.15.3 (checked empirically against 3.12.16 and 3.14.11; scratch experiments, not repository code).**

| Question | Result |
|---|---|
| Which statements are affected | Module-level `import x`, `import x.y`, `import x.y as z`, `from x import name` and `from x import submodule` whose target module name appears in the list. Names are bound to `lazy_import` proxy objects visible in `module.__dict__`. |
| Not affected (always eager) | Imports inside a function body (even of a listed module); imports inside `try`/`except` or `with` blocks at module level; modules not listed; `importlib.import_module`; `from x import *`. |
| When reification happens | On first **use of the bound name** (attribute access, call, `isinstance`, ...), including `hasattr(module, name)`, `getattr`, `inspect.getmembers`, and `from module import *` of a lazily bound name. `vars(module)`, `module.__dict__[name]`, `dir(module)` do **not** reify (they return the proxy or the name). `import x.y` reifies `x` on first use of `x`; the submodule `x.y` loads when `.y` is used. |
| `sys.modules` | A lazily bound but unreified module is **absent** from `sys.modules`; it appears in `sys.lazy_modules` (a set of names, which on 3.15 also contains some stdlib entries) and leaves that set when reified. A gate that asserts "not in `sys.modules`" therefore passes for lazily bound modules; the gate stays authoritative only because the 3.12 leg runs it with eager semantics. |
| Module `__getattr__` | Independent: a lazily bound name found in the module namespace is resolved before `__getattr__` is consulted (`hasattr` on it reifies it); `__getattr__` runs only for missing names. |
| Pydantic | A model whose field annotation names a lazily imported module (`x: heavy.Thing`) reifies it **at class creation** (pydantic evaluates annotations), so listing such a module defeats the purpose. A `TYPE_CHECKING`-only import used in an annotation leaves the model incomplete on every version (not a lazy-import effect). Using a lazily imported `BaseModel` as a base class reifies pydantic when the class statement runs. |
| `-X importtime` | Shows nothing for a lazy import at the importer; the import appears as its own line when it is reified, not nested under the importer. |
| Global controls | `-X lazy_imports=all` / `normal` and `PYTHON_LAZY_IMPORTS=all` / `normal` (default `normal`: honour `__lazy_modules__`; `all`: every module-level import lazy); `sys.set_lazy_imports(mode)` / `sys.get_lazy_imports()` accept only `normal` and `all` (there is no `none` mode); `sys.set_lazy_imports_filter` can veto laziness for named modules. 3.12-3.14 have none of these. |
| Static analysis | `__lazy_modules__` leaves the `import` statements in place, so import-linter/grimp (which works on 3.15) sees every edge exactly as for an eager import: contracts are conservative, never weaker. |

**Policy.** `__lazy_modules__` is an *additional optimisation for 3.15 deployments*, which do not exist until the pin moves (section 1.7); on the 3.14 pin it is inert. It is never relied on for correctness, never used to satisfy the `--help`/`--version` gate, and never changes behaviour (no import-time side effect may depend on it). Anything that is needed for correctness or the help-path gate on 3.12-3.14 stays a manual mechanism, listed here:

| Mechanism | Needed on the 3.12 floor? | Why it stays |
|---|---|---|
| `roboviva/__init__.py` module `__getattr__` exports | **Yes (correctness for the gate)** | `import roboviva` must not load pydantic on 3.12-3.14. |
| `roboviva.adapters.cli.main()` importing `_run` inside the function; `_args.py` stdlib-only | **Yes (gate)** | The `--help`/`--version` path must not import pydantic, ReportLab or the network stack. |
| `roboviva.providers.hints` (static spec table, `source_help()`) | **Yes (gate)** | Help text without importing models. |
| `roboviva.errors` lazy `problem*` re-export via module `__getattr__` (the `errors -> problem` edge) | **Yes (gate)** | `errors` is imported on the help path and must stay pydantic-free; the import-linter ignore for this edge is unchanged. |
| `net/__init__` importing `urllib_client` inside `default_http_client`; `truststore` and the SSL context built on the first https request (`urllib_client` itself imports `urllib.request`, `ssl` and `http.client` at module level) | **Yes (gate)** | Forbidden on the help path and part of the test seam. |
| Provider and renderer classes resolved from `"module:Class"` strings; `ProviderRegistry.default()` reading specs at call time | **Yes (design)** | Extension and test-shim mechanism, independent of laziness. |
| `adapters/s3_store.py` importing `boto3` inside the bucket handle | **Yes (test)** | `import roboviva.adapters.s3_store` must not import boto3. |
| `renderers/pdf/__init__.py` light with `render()` importing `engine` | No (**performance only**, works on every version) | Obtaining the renderer must not load ReportLab on a cache hit. |

**Where `__lazy_modules__` is declared (performance only; 3.15 deployments).**

| Module | `__lazy_modules__` | Effect |
|---|---|---|
| `roboviva/api.py` | `["roboviva.sheet.builder", "roboviva.pipeline.finalize"]` | An `UNCHANGED` (cache-hit) call never builds a sheet, so the sheet models, markup and `[start]/[end]` code load only on a miss. On 3.12 they load with `api`. |
| `roboviva/adapters/http/**` and `roboviva/adapters/aws_lambda.py` | none | These always need what they import. |
| `roboviva/adapters/cli/_run.py` | none | `_run` is itself reached lazily from `main()`; the run always needs the API. A cache-hit CLI run avoids ReportLab on every version through the `pdf/__init__` split and avoids the sheet code on 3.15 through `api`. |
| Model modules (`_base`, `model/*`, `contract`, `templates/base`, `sheet/model`, `ports`, `problem`, `settings`, `events`) | **forbidden** | Annotations force reification and any use defeats the point; `tools/check_lazy_modules.py` fails the build if one declares the list. |
| Everything else | none | No other module has a deferrable, rarely used import; adding an entry needs a measured saving and a test. |

Every listed name must also be imported by a plain module-level `import`/`from` statement outside `try`/`with` in the same file (otherwise it is dead or silently eager); `tools/check_lazy_modules.py` verifies this and runs in the repository checks.

**`preload()` on Lambda (decision).** `preload()` stays **eager** on Lambda and in the HTTP service: it imports the sheet builder, the pipeline, ReportLab and Pillow with `importlib.import_module` and registers the fonts during initialisation, irrespective of `__lazy_modules__`. The reasoning rests on latency, not on cost or CPU (the AWS facts are in [04 §2.2](04-aws-lambda.md#22-state-and-cold-start)): INIT has been billed like invocation time since 2025-08-01, and a CPU boost during INIT is not documented, so neither is assumed. (1) On an on-demand cold start the request waits for INIT anyway, so importing in INIT adds nothing to that request compared with importing lazily inside it. (2) A lazy first cache miss on an already-warm environment would add roughly 100-200 ms to the request the rider is waiting for. (3) Environments that Lambda initialises ahead of requests take the cost off the request path entirely. (4) The price is that a cold start whose first request is a cache hit loads ReportLab it never uses; at this scale the predictable miss latency is preferred, and the cold-start report (04 §8) records both numbers so the decision can be revisited. The CLI never calls `preload()`: a single run imports only what it uses, so a `--cache` hit loads neither ReportLab nor (on 3.15) the sheet code.

**Gates (hold on the 3.12 floor, the 3.14 pin and the 3.15 next legs).**
* `tests/support/startup_gate.py` (owned by [05](05-cli.md)) asserts the help/version module set on **every** leg. On 3.12 and 3.14 it asserts true absence from `sys.modules` (the authoritative check, because no module is lazy there). On 3.15 the same assertion on `sys.modules` also holds, and an absent module may legitimately be present in `sys.lazy_modules`; the gate does not treat that as a violation. Because lazy listing can only hide, never create, a help-path import, a regression is always visible on the 3.12 leg.
* The `import roboviva` and generate-path assertions of section 8.1 are identical on every leg; generate-path assertions about the sheet builder and ReportLab ("not loaded after a cache hit") are asserted on all legs for ReportLab (through the `pdf/__init__` split) and on 3.15 only for the sheet code.
* import-linter: the contracts are unchanged (the static edges exist in both views); the runtime module-set test is authoritative.

---------------------------------------------------------------------------------------------------

---------------------------------------------------------------------------------------------------

## 9. Contract offered to adapters

Adapters may import and rely on (stable, semver-governed public surface):

* `roboviva` (lazy): `generate`, `Request`, `Result`, `Services`, `RobovivaError`, `resolve_source`, `__version__`.
* `roboviva.contract`: `Request` (fields `source`, `format`, `template`, `delivery`; `Request.from_params(Mapping[str, Sequence[str]], *, delivery=...)`), `Result` (public JSON via `result.model_dump(mode="json")`; `data` is excluded from dumps), `Artifact`, `TemplateRef`, `Outcome`, `Delivery`, `SourceRef` (`provider`, `key`, `display`), `DEFAULT_TEMPLATE_ID`.
* `roboviva.errors` (importable on the CLI help path; pydantic-free): `ErrorCode`, `ErrorInfo`, `ERROR_TABLE`, all `RobovivaError` subclasses; `.code`, `.message`, `.reason`, `.retry_after`, `.info.http_status`, `.info.exit_code`, `.info.retryable`. `roboviva.problem` (pydantic; also reachable as `roboviva.errors.problem_from` etc. through a lazy `__getattr__`): `Problem`, `problem(code, status, title, detail) -> Problem`, `problem_from(exc) -> Problem`, `problem_json(problem) -> bytes`. **Adapters map errors only through the table and build bodies only through `problem*`.** `.detail` is for logs, never for responses.
* `roboviva.settings`: `SettingsBase`, `Settings`, `load_settings(env, *classes)` (adapters subclass `SettingsBase` for their own variables; one `ConfigurationError` lists every problem). There is no `EnvReader`.
* `roboviva.services.Services` (incl. `templates`, `on_event`, `clock`, `Services.from_env(env=None, **overrides)`), `roboviva.events` (`Event`, `Stage`), and the ports in `roboviva.ports` (`HttpClient`, `Cache`, `ListableCache`, `BlobStore`, `CacheEntry`, `BlobInfo`, `META_VALIDATOR`, `META_FINGERPRINT`, `META_STORED_AT`).
* `roboviva.stores`: `artifact_key(provider, key, ext, *, template=DEFAULT_TEMPLATE_ID)`, `validate_key`, `InMemory*`, `FileSystemCache`, `FileSystemBlobStore` (the only filesystem store: HTTP default and CLI `--cache`); `roboviva._fsutil.atomic_write` and `roboviva._userdirs.user_cache_dir` (CLI output and cache dir).
* `roboviva.templates`: `Template`, `TemplateRegistry`, `CLASSIC` (tests, embedders and the library; adapters do not expose them on this branch).
* `roboviva.net.default_http_client(settings)` (the single test seam; adapters never construct `UrllibHttpClient`).
* `roboviva.api.generate` / `fetch_route` / `preload`; `roboviva.providers.hints.source_help()` (CLI `--help` text; imports no provider and no pydantic); `roboviva.sheet.build_sheet`, `roboviva.renderers.pdf.PdfRenderer` for harness/tests only.

Guarantees: `generate` is synchronous, thread-safe given thread-safe stores, performs no I/O beyond the injected ports (plus lazy font file reads), raises only `RobovivaError`, renders at most once per call, never writes outside the provided stores, and `Result.data` is set iff `delivery == BYTES`. `Request.from_params` is the single place that parses transport parameters into a request (adapters never validate unknown/duplicate/length themselves, and none of them accepts `template` on this branch: it is rejected as an unknown parameter); `ERROR_TABLE` is the single place that maps errors to status/exit codes. Core never imports `fastapi`, `boto3`, `uvicorn` or anything under `roboviva.adapters`. Adapters may use pydantic freely on the generate path (FastAPI already does); the CLI may not import it before `main()` has parsed its arguments.

### Assumptions about other adapters
1. **HTTP adapter** builds `Services` once at startup (settings via `load_settings`; core `FileSystemCache` + `FileSystemBlobStore` under `ROBOVIVA_CACHE_DIR`; no adapter-owned FS store), calls `preload()`, uses `delivery=REFERENCE` everywhere it redirects, runs handlers as `def` (threadpool), owns `/cache*` admin logic over `ListableCache` + `BlobStore.stat/delete`, owns legacy error pages (exhaustive over `ErrorCode`), and exposes `create_app(settings=None, *, services=None)` so the harness can inject scripted dependencies and a counting renderer; the frozen clock is `services.clock`.
2. **Lambda adapter** builds `Services` at module load (and calls `preload()`) with `S3Cache(Cache)` and `S3BlobStore(BlobStore)` sharing one lazily created bucket handle (two classes because the ports' `get` signatures collide; `S3Cache.get` = HEAD decoding the `META_*` metadata, `S3Cache.put` a documented no-op, `url_for` presigned/CloudFront, object key = `ROBOVIVA_AWS_PREFIX` + `artifact_key`), always uses `delivery=REFERENCE`, returns 302 to `artifact.url`, maps errors through `ERROR_TABLE` and error bodies through `problem_from` so the HTTP/Lambda cross-check compares byte-equal bodies. No `deadline` plumbing.
3. **CLI adapter** keeps argument parsing lazy, builds `Services.from_env(..., cache=..., blobs=..., on_event=reporter.event)` with `allow_local_sources=True`, `delivery=BYTES`, optional `--cache` core FS stores under `ROBOVIVA_CACHE_DIR` or `_userdirs.user_cache_dir("roboviva")`, writes `result.data` to `-o` or `result.filename` via `_fsutil.atomic_write` (default `<id>.pdf` always overwritten, per H4; `-o PATH` overwritten; no other path ever), and exits with `exc.info.exit_code` (it adds only 0, 7 local output I/O, 130 SIGINT). It never names a provider. `python -m roboviva` and the `roboviva` script share `adapters.cli:main`.
4. All adapters pass the same `Request` shapes; `/api/v1` query fields are exactly `source` and `format` (no `template`) via `Request.from_params(parse_qs(...))`; `delivery` is set by the adapter (REFERENCE for legacy, v1 and Lambda; BYTES for CLI/library).
5. `/api/v1/sheets` returns 302 on both deployments (D13); `adapters/v1.py` turns `Result`/`RobovivaError` into `(status, headers, body)` using `problem*`; it holds no error table and parses no parameters. `/api/v1` error responses and the OpenAPI schemas use core models (`Problem`, the public fields of `Result`) instead of mirroring them.
6. Legacy `/roboviva/...` keeps absolute `Location`, the Werkzeug redirect body and 200 error pages; Guru codes come from the table column above (no new codes).

---------------------------------------------------------------------------------------------------

---------------------------------------------------------------------------------------------------

## 10. Harness, tests and rollout

The harness `NewBackend`, the operation map, the strict-xfail map, divergence entries, test doubles (`tests/support/roboviva_testing/`, including the fake template), unit/contract test layout and CI test jobs are specified in `06-testing-and-parity.md`. The delivery order is the single plan in [`08-implementation-plan.md`](08-implementation-plan.md) (M0 bootstrap, core track M1–M10); in short: model, contract skeleton (types, errors, ports, settings, services, registries, in-memory stores, `generate` against fakes), RideWithGPS rules, fetch, `[start]/[end]`, template layer and `classic`, sheet, PDF renderer, filesystem stores, packaging gates.

---------------------------------------------------------------------------------------------------

## 11. Templates (`roboviva.templates`)

A template controls how a cue sheet document is laid out and presented (brief Goal 4, H5): typography and colour, layout (columns, printer-friendliness, page size), density, labels, and the medium it targets. The pipeline decides what the sheet says; the template decides how it looks. On this branch there is exactly one built-in template, `classic`, and it is the fixed default: no CLI option, no `/api/v1` parameter and no environment variable selects another one.

### 11.1 Where it sits

```
Request.template ("classic") ──▶ TemplateRegistry.get ──▶ Template ──┬──▶ build_sheet(route, template) ──▶ CueSheet(template attached)
                                                                    └──▶ template.medium ──▶ RendererRegistry.get ──▶ Renderer.render(CueSheet)
```
`pipeline/` and `providers/` never see a template. `sheet/` reads it; renderers read the copy the sheet carries. `templates/` imports only `model`.

### 11.2 Models (`templates/base.py`)

```python
HexColor = Annotated[str, StringConstraints(pattern=r"^#[0-9A-F]{6}$")]
PageSizeName = Literal["letter", "a4"]
PAGE_SIZES_PT: Mapping[PageSizeName, tuple[float, float]] = {"letter": (612.0, 792.0), "a4": (595.2756, 841.8898)}

class Typography(Model):
    family: str                      # LOGICAL font family; the renderer resolves it ("Helvetica" -> bundled Liberation Sans)
    body_size: float                 # pt, > 0
    header_size: float; footer_size: float
    header_italic: bool = True; footer_italic: bool = True     # content markup choice (<i>...</i>), applied by the builder
    symbol_scale: float = 1.25       # size of the danger/mountain/first-aid glyphs relative to body_size (read by the renderer)

class PrinterPalette(Model):         # used instead of ColorScheme's fields when layout.printer_friendly is true
    head_background: HexColor; head_text: HexColor; gray_row: HexColor; yellow_row: HexColor; grid: HexColor

class ColorScheme(Model):
    head_background: HexColor; head_text: HexColor; grid: HexColor
    gray_row: HexColor; yellow_row: HexColor
    printer: PrinterPalette | None = None
    def row_background(self, color: Color, *, printer: bool) -> HexColor | None: ...   # Color.NONE -> None

class Margins(Model):               left: float; right: float; top: float; bottom: float
class ColumnLayout(Model):          align: Literal["LEFT", "CENTER", "RIGHT"]; width: float | None; wrap: bool    # width None = auto

class PageLayout(Model):
    size: PageSizeName
    margins: Margins
    columns: int = Field(ge=1)       # text columns (frames) per page
    column_gap: float                # pt between frames (read by the renderer)
    printer_friendly: bool           # true -> the builder uses colors.printer (required to be present)
    table_align: Literal["LEFT", "CENTER", "RIGHT"]
    table_columns: tuple[ColumnLayout, ColumnLayout, ColumnLayout, ColumnLayout]   # Go, At, On, For
    grid_width: float
    repeat_rows: int = 1

class Density(Model):
    level: Literal["compact", "normal", "relaxed"]   # descriptive name, shown by future template pickers
    row_padding: float               # pt of cell padding above and below the text (vertical; read by the renderer)
    column_padding: float            # pt of cell padding left and right of the text (horizontal; read by the renderer)
    show_notes: bool = True          # false: the italic second line (RWGPS description) is omitted from the On cell
    show_elevation: bool = True      # false: the climb figure is omitted from the header

class Labels(Model):
    column_heads: tuple[str, str, str, str]          # ("Go", "At", "On", "For")
    footer: str                                       # must contain "{page}" and "{pages}"
    route_number: str                                 # "Route #{id}"
    distance_unit: str                                # "mi"
    climb_unit: str                                   # "ft"

class Template(Model):
    id: str                          # ^[a-z0-9][a-z0-9-]{0,31}$ ; the registry key and the artifact-key segment
    version: str                     # bumped with ANY change to the parameters below; part of the cache fingerprint
    title: str                       # human name for future pickers
    medium: str                      # renderer name this template targets ("pdf")
    typography: Typography; colors: ColorScheme; layout: PageLayout; density: Density; labels: Labels

    @model_validator(mode="after")
    def _coherent(self) -> Self: ...
        # printer_friendly requires colors.printer; footer contains both placeholders; the fixed column widths plus
        # the cell padding (2 x column_padding per column) plus 1 pt (MIN_AUTO_TEXT_WIDTH) per auto column fit in the frame
        # width (page width - margins - (columns-1)*column_gap) / columns; the page height minus margins, 4 x row_padding and 1 pt
        # leaves at least 2 pt (a head row and a body row, MIN_CELL_HEIGHT each); sizes > 0.
        # The rule is the PDF renderer's guarantee: a template that validates renders (property-tested). The renderer shrinks
        # auto columns' text first (never their padding) and a head or row taller than its frame to fit.
```
A `Template` is plain frozen data validated on construction: a malformed template, including one whose columns and padding cannot fit its page, fails at import/registration, never in the middle of a request. There is no subclassing and no behaviour to override; behaviour that differs by medium belongs to the renderer.

### 11.3 The registry (`templates/registry.py`), same pattern as providers and renderers

```python
DEFAULT_TEMPLATE_ID = "classic"                                     # re-exported from contract.py
_BUILTIN: dict[str, str] = {"classic": "roboviva.templates.classic:CLASSIC"}   # id -> "module:ATTRIBUTE" (a Template instance)

class TemplateRegistry:
    @classmethod
    def default(cls) -> TemplateRegistry: ...        # reads _BUILTIN AT CALL TIME; imports a template module on first get(); no entry points
    def register(self, template: Template) -> None: ...   # tests and embedders; rejects a duplicate id
    def get(self, template_id: str) -> Template: ...      # unknown -> InvalidRequest("unknown template 'x'; available: classic")
    def ids(self) -> list[str]: ...
```
A resolved spec must be a `Template` whose `id` equals its registry key; otherwise the registry raises `ConfigurationError`. `Services.templates` holds the registry.

### 11.4 How `classic` reproduces the pinned CueSheet, and how the builder consumes any template

`templates/classic.py` is the only place in the codebase that contains legacy geometry and styling literals:

```python
CLASSIC = Template(
    id="classic", version="1", title="Classic two-column Letter", medium="pdf",
    typography=Typography(family="Helvetica", body_size=11, header_size=10, footer_size=9,
                          header_italic=True, footer_italic=True, symbol_scale=1.25),
    colors=ColorScheme(head_background="#000000", head_text="#FFFFFF", grid="#000000",
                       gray_row="#CCCCCC", yellow_row="#FFFF00", printer=None),
    layout=PageLayout(size="letter", margins=Margins(left=14.4, right=14.4, top=50.4, bottom=18), columns=2, column_gap=10,
                      printer_friendly=False, table_align="CENTER",
                      table_columns=(ColumnLayout(align="CENTER", width=None, wrap=False),
                                     ColumnLayout(align="LEFT", width=21.6, wrap=True),
                                     ColumnLayout(align="LEFT", width=162, wrap=True),
                                     ColumnLayout(align="LEFT", width=None, wrap=False)),
                      grid_width=0.4, repeat_rows=1),
    density=Density(level="normal", row_padding=1.5, column_padding=6.0, show_notes=True, show_elevation=True),
    labels=Labels(column_heads=("Go", "At", "On", "For"), footer="Page {page} of {pages}",
                  route_number="Route #{id}", distance_unit="mi", climb_unit="ft"),
)
```
`build_sheet(route: Route, template: Template = CLASSIC) -> CueSheet` maps template fields to sheet fields one to one; it contains no page, font, colour, width or label literal:

| CueSheet field | Source |
|---|---|
| `page.size` | `PAGE_SIZES_PT[layout.size]` |
| `page.margins`, `page.columns` | `layout.margins`, `layout.columns` |
| `font.name`, `font.size` | `typography.family`, `typography.body_size` |
| `header.size`, `footer.size` | `typography.header_size`, `typography.footer_size` |
| `header.left` / `header.right` | route data formatted with `labels.route_number`, `labels.distance_unit`, `labels.climb_unit`; italics from `typography.header_italic`; elevation only if `density.show_elevation` |
| `footer.center` | `labels.footer` (italics from `typography.footer_italic`) |
| `table.align`, `table.columns[*]` | `layout.table_align`, `layout.table_columns` |
| `table.grid` | `layout.grid_width`, `colors.grid` (printer palette when printer-friendly) |
| `table.repeat_rows` | `layout.repeat_rows` |
| `table.head` | `labels.column_heads` wrapped as `<b><font color="{head_text}">..</font></b>`; background `colors.head_background` |
| `rows[*].background` | `colors.row_background(entry.color, printer=layout.printer_friendly)` |
| `rows[*].on` note line | included only if `density.show_notes` |

The pinned content rules (escape-before-format, truthiness quirks, `%.1f`/`%d` number formatting, the header wording rules of section 5.3) live in the builder because they are content, not style.

**Parity statement.** `build_sheet(route)` and `build_sheet(route, CLASSIC)` are the same call. The harness `NewBackend` never passes a template; therefore the CueSheet it compares against every golden under `harness/golden/markup/` and `harness/golden/approval/` is produced by `classic`, and `classic` is the template the harness exercises. A change to any value of `CLASSIC` that alters the dump is a golden diff and is reviewed as a behaviour change (and bumps `version`).

### 11.5 How the renderer reads styling

`CueSheet.template` carries the template the sheet was built from (`Field(exclude=True)`: it never appears in the harness dump or in JSON, because the harness pins the key set `{page, font, header, footer, table}`). A renderer reads:
* pinned, per-document values from the CueSheet fields (page, font, sizes, columns, grid, head and row backgrounds), and
* unpinned presentation values from `sheet.template` (`layout.column_gap`, `density.row_padding`, `density.column_padding`, `typography.symbol_scale`, `layout.table_align`; a future renderer reads whichever it needs).

A renderer holds no per-style constants. It validates that it can serve the template (`PdfRenderer` knows the family `"Helvetica"`; an unknown family raises `RenderFailed`).

### 11.6 Request, Result, keys and transports

* `Request.template: str = "classic"` and `Result.template: TemplateRef(id, version)` exist now. Library callers and tests may pass any registered id. **Transports do not accept it:** `Request.from_params` accepts only `source` and `format`, so `?template=x` is rejected as an unknown parameter (`invalid_request`, HTTP 400, CLI exit 2) and no CLI option exists. No transport silently ignores a template parameter.
* **Enabling selection later is non-breaking:** add `"template"` to the accepted names in `from_params` (and to the adapters' documented surfaces), and make `format` optional (`str | None`, default: the template's medium; an explicit value must match). Existing requests, results and artifact keys are unchanged because the field and its default already exist.
* **Artifact key.** `artifact_key(provider, key, ext, *, template="classic")` returns `provider/key.ext` for `classic` and `provider/key.<template-id>.ext` otherwise (template ids contain no dots). The `classic` key is deliberately unqualified so legacy `/roboviva/pdfs/<id>.pdf` URLs and stored blobs stay valid; the unqualified key belongs to `classic` permanently, not to "whichever template is the default".
* **Fingerprint.** `f"{__version__}:{renderer.name}:{renderer.revision}:{template.id}:{template.version}"`. Changing a template's parameters (and bumping its `version`) invalidates stored artifacts for that template only; the conditional `If-None-Match` is not sent on a mismatch.
* **Medium agreement.** `generate` resolves the renderer from `request.format` and the template from `request.template`, and requires `template.medium == renderer.name`; a mismatch is `invalid_request` ("template 'x' produces html, not pdf").
* Events and logs include the template id; no secret is involved.

### 11.7 Adding a template or a medium (no core changes)

New template for an existing medium (for example an A4 single-column printer-friendly sheet):
1. Add `src/roboviva/templates/<name>.py` defining `TEMPLATE = Template(id="<name>", version="1", medium="pdf", ...)` with all parameters (a malformed one fails at import).
2. Add one line to `templates/registry.py` `_BUILTIN`: `"<name>": "roboviva.templates.<name>:TEMPLATE"`.
3. Add its tests: validation, builder output for a fixture route, a PDF render smoke test. No change to `api`, `sheet`, `pipeline`, `providers`, `renderers`, `contract` or any adapter. If the owner later exposes selection, only `Request.from_params` and the adapters' parameter lists change.

New medium (for example a mobile HTML sheet):
1. Add `renderers/html/__init__.py` with an `HtmlRenderer` implementing `Renderer` (`name = "html"`, `content_type`, `extension`, `revision`, `render(sheet)`), and one line in `renderers/registry.py` `_BUILTIN`.
2. Add a template with `medium="html"` (step 1-2 above) whose parameters suit the medium (for example `columns=1`, `printer_friendly=False`).
3. The CueSheet is the shared intermediate, so no pipeline change is needed. Limits: a medium that needs rows of a different shape (cards, grouped sections) needs a richer CueSheet, which is a deliberate core change reviewed on its own.

### 11.8 What this branch does not build

No second production template, no template selection UI/option/parameter, no template files loaded from disk or the network (templates are code reviewed in the repository), no template-specific settings. The double that proves the extension point is `FakeTemplate` in the test suite (06).
