# Architecture of the core library

The core is the Python package `roboviva`. It turns a route source (today a RideWithGPS route
number or link) into a cue sheet document (today a PDF). Command-line, HTTP and Lambda front ends
are adapters over the same call, `roboviva.generate`; they live in the adapters package, outside the core, and are not
described here.

## The call

```python
from roboviva import Request, generate

result = generate(Request(source="54079314"))   # Result.data holds the PDF bytes
```

`generate(request, services=None)` does this, in order:

1. Look up the renderer for `request.format` and the template for `request.template`; the template
   must target that renderer's medium.
2. Resolve the source to a provider and a `SourceRef` (`ProviderRegistry.resolve`). Providers marked
   `Access.LOCAL` are skipped unless `Services.allow_local_sources` is set.
3. Compute the artifact key (`<provider>/<key>[.<template>].<extension>`) and the fingerprint
   (`<roboviva>:<renderer>:<revision>:<template>:<version>`). If the cache holds a validator for that key
   with the same fingerprint and the blob is still stored, send it with the fetch.
4. `provider.fetch(...)` returns `Fetched(route, validator)` or `NotModified(validator)`. On
   `NotModified` the stored artifact is returned with `Outcome.UNCHANGED` and nothing is rendered.
5. `finalize_route` applies the provider-neutral stages (the `[start]` and `[end]` tags), then
   `build_sheet(route, template)` makes the `CueSheet`, and `renderer.render(sheet)` makes the bytes:
   exactly one render per regeneration.
6. The blob is stored first and the cache entry second. A failed write is a warning for
   `Delivery.BYTES` and `StorageFailed` for `Delivery.REFERENCE`.

`generate` raises only `RobovivaError` ([errors.md](errors.md)).

## Packages and layers

| Module | Role | May import |
|---|---|---|
| `roboviva.errors`, `providers.hints`, `_version`, `_userdirs` | the fast path of a command line: no pydantic | the standard library |
| `model`, `_base` | `Route`, `Entry` and the enums; frozen pydantic models | pydantic |
| `ports` | the protocols the core talks through: `HttpClient`, `Cache`, `BlobStore` | `model` |
| `settings`, `services`, `events`, `contract`, `problem` | configuration, injected dependencies, progress events, `Request`/`Result`, problem bodies | `errors`, `model` |
| `pipeline` | provider-neutral stages on a `Route` (colours, `[start]`/`[end]`) | `model` |
| `providers` | `Provider` protocol, registry, and the RideWithGPS provider (`rules`, `source`, `parse`, `provider`) | the ports, not their implementations |
| `net` | the standard-library HTTP client behind the `HttpClient` port | the ports |
| `templates` | `Template` data and the built-in `classic` | `model` |
| `sheet` | the markup boundary, and the builder from route and template to `CueSheet` | `model`, `templates` |
| `renderers` | `Renderer` protocol, registry, and the PDF renderer (ReportLab, bundled fonts) | `sheet`, `templates` |
| `stores` | in-memory and filesystem implementations of `Cache` and `BlobStore` | the ports, `stores.keys` |
| `api` | `generate`, `fetch_route`, `preload` | everything above |

These rules are checked by import-linter (`uv run lint-imports`, the contracts in `pyproject.toml`)
and, for the markup boundary, by AST scans in the unit tests.

## Dependencies are injected

`Services` is a frozen dataclass: settings, an `HttpClient`, the three registries, an optional
`Cache` and `BlobStore`, a clock, `allow_local_sources` and an `on_event` hook.
`Services.from_env()` builds the defaults from `ROBOVIVA_*` variables. Tests and embedders pass
their own, which is how the test doubles in `tests/support/roboviva_testing/` plug in.

## Startup cost

`import roboviva` is cheap: public names are exported lazily (PEP 562), so it imports no pydantic,
ReportLab or network stack. Where each heavy module may load:

| Path | pydantic | ReportLab, Pillow | `urllib.request`, `truststore` |
|---|---|---|---|
| `import roboviva`, `roboviva.errors`, `roboviva.providers.hints` | no | no | no |
| first access of `generate`, `Request`, `Result`, `Services` | yes | no | no |
| first `renderers.get("pdf")` | yes | no (the renderer module is light) | no |
| first render, or `preload()` | yes | yes, with the fonts registered | no |
| the default HTTP client is built | yes | no | `urllib.request` yes; `truststore` on the first https request |

A cache hit renders nothing and therefore loads no ReportLab. `preload()` imports the generate path
and registers the fonts eagerly, for long-lived processes that want a predictable first request.
`tests/packaging/` enforces these sets with subprocesses, on every supported Python.

On Python 3.15, `roboviva.api` declares `__lazy_modules__` for the sheet builder and the pipeline
(PEP 810); on 3.12 to 3.14 the list is inert. The library stays at the 3.12 language level.

## Stores

`Cache` maps an artifact key to a `CacheEntry` (validator, stored time, fingerprint); `BlobStore`
holds the bytes and their description. The in-memory stores are for tests and single-process use.
The filesystem stores share one root: `blobs/<key>/<sha256>` holds each rendered artifact under its
own digest and is never overwritten, and `meta/<key>.json` is the sidecar that names the blob it
describes and carries the cache entry. The sidecar is replaced atomically and last, so a reader
always sees a blob and a validator that were written together, and a crash leaves the previous
pair. There is no lock and no eviction; unreferenced blobs older than five minutes are removed by the
next write of the same key.

## Output is deterministic

For one environment (same locked dependencies, same Python patch and zlib), rendering the same
sheet gives the same bytes, in one process, across threads and across processes. Comparisons across
environments use the cue sheet and `pdf_summary`, never a hash of a PDF.

## The cue sheet

`CueSheet` is the contract between the builder and every renderer. Its dump (`page`, `font`,
`header`, `footer`, `table`) is pinned by the parity harness. The template and the plain title are
attached to the sheet but excluded from the dump, so a round trip needs them re-attached. Every text
field is `Markup`, validated on construction. Rider text is escaped first and given emphasis second
(`sheet/markup.py`), so rider text can never introduce a tag.

## Scripts the fonts do not cover

The renderer bundles Liberation Sans (Latin, Greek, Cyrillic, and Hebrew by accident of its
coverage) and a small symbol font, and never uses fonts installed on the machine. A character
outside that coverage (Chinese, Japanese, Korean, Arabic, Thai, the Indic scripts and so on) is
drawn as U+FFFD, the replacement character, so the PDF never shows a blank or a missing-glyph box
and its text layer stays honest. The Latin words of a route name or description around such
characters still print. A future template may bundle further fonts.

## Packaging

The wheel holds the code, four Liberation Sans faces, a five-glyph symbol font, `SHA256SUMS`, the
font licences and `THIRD_PARTY_NOTICES`. It is at most 4 MB (`tools/check_wheel_size.py`). Licences
are checked by `tools/check_licenses.py`, and `tools/check_wheel_availability.py` proves that every
dependency has a wheel on every supported interpreter and platform.
