# 01 — System overview

## Goals

Roboviva generates cycling cue sheets from route navigation data. A route's course points become turn-by-turn instructions and waypoints, rendered today as a two-column, letter-size PDF. The rewrite must do four things.

1. **Preserve existing behaviour, as proven by the harness.**
   - `cd harness && pytest` (default `--sut=new`) passes.
   - The only failures allowed are strict xfails tied to accepted entries in `harness/KNOWN_DIVERGENCES.md`.
   - `--sut=legacy` stays green.
2. **Ship from one core in three equally important deployments.**
   - Each deployment is a thin adapter over the same `generate(Request) -> Result`.
   - No deployment is traded off against another.
   - A difference in *transport* is allowed; a difference in *answers* is not.
3. **Grow without being built yet.**
   - A new route source (another provider, a GPX/TCX/FIT file) is one module plus one registry line.
   - A new output is one template, plus one renderer for a new medium, plus a registry line each.
   - None of these touches the core.
4. **Separate presentation from content through a template layer.**
   - A template decides typography and colour, page layout (page size, columns, printer-friendliness) and information density. It also selects the renderer (medium).
   - This branch ships one built-in template, `classic`, which reproduces the legacy sheet and through which parity is proven.
   - There is no user-facing selection yet. The contract allows it to be added later without breaking anything.

The library supports CPython **3.12 and later** (H9). Library code stays at the 3.12 language level, and features above 3.12 appear only behind a version guard. The HTTP image, the determinism and reproducibility checks and development are pinned to one exact **3.14.x**; Lambda uses the managed **`python3.14`** runtime on arm64, whose patch level AWS maintains (D54). CI tests 3.12 (floor) and 3.14 (pin) on every PR ([07 §2.7](07-build-ci-and-security.md#27-python-version-matrix)). Modules may declare PEP 810 `__lazy_modules__` (H10, D58); the declaration is inert on 3.12–3.14 and takes effect only on 3.15 and later, as an optimisation, never for correctness. The core models all data as frozen Pydantic v2 models. The project uses a `src/` layout, `uv` with a committed lockfile, ruff and mypy `--strict`, and is licensed AGPL-3.0-or-later. Every pull request is reviewed by the `code-reviewer` agent before merge (07 §9).

## The three deployments

| Deployment | Who uses it | Adapter | Artefact and delivery | Detail |
|---|---|---|---|---|
| Library + CLI | Riders on their own machine; Python users | `roboviva.adapters.cli` (`roboviva` console script), plus `from roboviva import generate` | Wheel built once in CI; PyPI is the last release step (TestPyPI first) | [05](05-cli.md), [07 §11](07-build-ci-and-security.md#11-release-and-deployment-pipeline) |
| HTTP service | Riders on the web; third-party integrations | `roboviva.adapters.http` (FastAPI/ASGI), serving legacy `/roboviva/...` and `/api/v1` | Image built from the tested wheel, published to GHCR by digest; host-agnostic `deploy-http.yml`; exactly one replica with a persistent volume | [03](03-http-service.md) |
| AWS Lambda | Serverless hosting of `/api/v1` | `roboviva.adapters.aws_lambda.handler` (calls the core directly, not the ASGI app) | Reproducible zip from the tested wheel; SAM stacks for staging and prod; alias with a pre-traffic smoke test | [04](04-aws-lambda.md) |

`adapters/v1.py` is shared by the HTTP service and Lambda. It turns a `Result` or `RobovivaError` into `(status, headers, body)`, using the core's pydantic models as the `/api/v1` schemas. Both deployments therefore give identical `/api/v1` answers by construction. The cross-check suite ([04 §9](04-aws-lambda.md#9-shared-cross-check-suite-testsadapterscrosscheck)) proves it.

## Layering

```
          ┌────────────────────── adapters (deployment-specific) ───────────────────────┐
          │  cli/ (argparse)     http/ (FastAPI) ──┐        aws_lambda.py ──┐           │
          │                                        └── v1.py (shared) ──────┘           │
          │                      s3_store.py (S3Cache, S3BlobStore)   _log.py           │
          └──────────────────────────────────────┬──────────────────────────────────────┘
                                                 │ uses only the public contract (02 §9)
┌──────────────────────────────────────── roboviva core ────────────────────────────────────────┐
│ api          generate(Request) -> Result, preload()     contract  Request/Result/SourceRef/      │
│ errors       ErrorCode, ERROR_TABLE, Problem                      TemplateRef (pydantic)         │
│ services     Services (ports + registries)              settings  Settings, load_settings        │
│ providers/   hints (static) + registry + ridewithgps/   model     Route, Entry, enums (pydantic) │
│ pipeline/    provider-neutral stages ([start]/[end], colours)                                    │
│ templates/   Template (typography, colours, layout, density, labels, medium) + registry;        │
│              built-in: classic                                                                   │
│ sheet/       Route + Template -> CueSheet (escape before format)                                 │
│ renderers/   CueSheet -> bytes (ReportLab PDF; Liberation Sans + symbol font)                    │
│ ports        HttpClient, Cache, BlobStore (protocols)   stores/   memory, filesystem, keys       │
│ net          default_http_client() -> urllib + truststore                                        │
└──────────────────────────────────────────────────────────────────────────────────────────────────┘
```

Rules, enforced by import-linter ([07 §1.1](07-build-ci-and-security.md#11-import-linter-contracts-and-ruff-bans)) and by runtime module-set gates:
- The core never imports `roboviva.adapters`, fastapi, uvicorn or boto3.
- `pipeline/` and `providers/` never see a template.
- `templates/` imports only `model`.
- Renderers consume only the `CueSheet`, including the template it carries.
- The CLI never imports the `server`/`aws` extras or another adapter.
- The `--help`/`--version` path imports neither pydantic nor ReportLab.

## Data flow through `generate`

Common path (the algorithm is in [02 §6.3](02-core-library.md#63-generate--algorithm-with-caching-and-conditional-fetch); the template part is in [02 §11](02-core-library.md#11-templates-robovivatemplates)):

```
Request(source, format="pdf", template="classic")
  ─► TemplateRegistry.get(template) + RendererRegistry.get(format)   (template.medium must equal renderer.name)
  ─► registry.resolve(source) ─► (Provider, SourceRef)
  ─► [Cache.get + BlobStore.stat: reuse the validator if the fingerprint
      version:renderer:revision:template-id:template-version matches]
  ─► Provider.fetch(ref, validator) via HttpClient ─► Fetched(Route) | NotModified
       NotModified ─► Result(UNCHANGED, artifact, data=blob if BYTES)              (no render)
       Fetched     ─► finalize_route ─► build_sheet(route, template) ─► Renderer.render (once, under render lock)
                   ─► BlobStore.put(blob + META_*) ─► Cache.put ─► Result(RENDERED, template=TemplateRef)
errors ─► RobovivaError subclass only (ERROR_TABLE gives the HTTP status and exit code; Problem gives the JSON body)
```

Each deployment wires the flow differently:

| | CLI | HTTP legacy `/roboviva/routes/<id>` | HTTP `/api/v1/sheets` | Lambda `/api/v1/sheets` |
|---|---|---|---|---|
| Request built from | argv, via `Request.from_params({"source": [...]})` | path int, `source=str(id)` | `Request.from_params(query)` | `Request.from_params(rawQueryString)` |
| Template | `classic` (no option; `--template` is a usage error) | `classic` | `classic` (`?template=` is a 400) | `classic` (`?template=` is a 400) |
| `delivery` | BYTES | REFERENCE | REFERENCE | REFERENCE |
| Stores | none, or the core filesystem stores with `--cache` | core filesystem stores (`ROBOVIVA_CACHE_DIR`) | same | `S3Cache` + `S3BlobStore` |
| Success | `Result.data` written to `./<filename>`, `-o PATH` or stdout | 302, absolute `Location` → `/roboviva/pdfs/<id>.pdf` | 302 → `/api/v1/pdfs/ridewithgps/<id>.pdf` | 302 → presigned (or CloudFront) S3 URL |
| Error | one stderr line, `exit_code` | legacy HTML page, HTTP 200 | problem+json (`Problem`), `http_status` | identical problem+json |
| Progress/logging | `on_event` → stderr lines | `on_event` → JSON logs | same | same (CloudWatch) |

**Where pydantic loads.**
- It is never loaded on the CLI's `--help`/`--version` path, or by `import roboviva` (lazy exports).
- It is loaded on first use of the contract types, which is the generate path, in every deployment.
- Lambda and the HTTP service pay for it at initialisation through `preload()`, so a cache miss on a warm environment carries no import cost ([04 §2.2](04-aws-lambda.md#22-state-and-cold-start)).
- Adapters disable pydantic plugins (D43).

## State and caching

The core works with **no state**: fetch, build, render, return bytes. Caching is an optional optimisation behind the `Cache` and `BlobStore` ports. It needs both ports, and it keeps the legacy conditional fetch: an unchanged upstream ETag (with an unchanged fingerprint, which includes the template) skips rendering entirely.

| Deployment | Default cache / blob store | Location | Lifetime |
|---|---|---|---|
| Library / CLI | none; opt-in `--cache` / `ROBOVIVA_CACHE=1` → `FileSystemCache` + `FileSystemBlobStore` | `ROBOVIVA_CACHE_DIR` or the platform user cache directory, never next to the output | until the user deletes the folder |
| HTTP service | `FileSystemCache` + `FileSystemBlobStore` (the legacy two-level ETag cache) | `ROBOVIVA_CACHE_DIR` (image: `/var/cache/roboviva` on a persistent volume; **one replica only**) | admin purge (token-protected) or host cleanup; no eviction thread |
| Lambda | `S3Cache` (HEAD reads validator, fingerprint and stored-at from metadata) + `S3BlobStore` (PDF objects) | bucket from SAM, prefix `sheets/` | S3 lifecycle expiry (default 90 days) |

- The `classic` artifact key is unqualified (`ridewithgps/<id>.pdf`), so legacy URLs and stored blobs stay valid. Any other template gets a qualified key.
- Nothing depends on a database.
- Store read errors are misses. A write failure is `storage_failed` under REFERENCE delivery and a warning under BYTES delivery.
- Output is byte-deterministic within one environment, and writes are atomic, so concurrent duplicate renders are harmless.

## Extension points

| Extension | How | Proven by |
|---|---|---|
| New route source (provider, file) | One module implementing `Provider`, plus one `_BUILTIN` line and a static hint in `providers/hints.py`. Local-file providers declare `Access.LOCAL` and run only where `allow_local_sources` is set (CLI). `Route.id` may be `None`. | `FakeProvider`, `LocalFakeProvider` ([06 §5](06-testing-and-parity.md#5-test-doubles-testssupportroboviva_testing)) |
| New layout for an existing medium | One module defining a `Template` instance (validated at import), plus one line in `templates/registry.py` | `FakeTemplate`: A4, one column, printer palette, sparse density; distinct key and fingerprint |
| New medium (for example mobile HTML) | One renderer module plus a template with that `medium` | `FakeTemplate(medium="txt")` with `FakeRenderer` |
| Template selection (later) | Accept `template` in `Request.from_params` and document it on the adapters' surfaces. The field, its `classic` default, keys and fingerprints already exist. | the tests that reject `template` flip deliberately |
| New storage backend | Implement `Cache`/`BlobStore` and run the shared contract mixins | filesystem, memory and S3 stores pass the same suites |

There is no plugin discovery (no entry points). Extensions are in-tree modules.

## Out of scope (designed for, not implemented)

- File upload and parsing of GPX/TCX/FIT.
- Providers other than RideWithGPS.
- Templates other than `classic`, output media other than PDF, and user-facing template selection or options.
- Fonts beyond Liberation Sans and the symbol glyphs (no CJK).
- An in-app rate limiter, cache eviction, CloudFront by default, a JSON descriptor or inline PDF delivery on `/api/v1`, and a `POST` form of v1. These are follow-ups ([09 §1.3](09-open-questions.md#13-follow-ups-after-cutover-not-built-on-this-branch)).
- Changing any "Needs a judgement call" behaviour ([09 §1.1](09-open-questions.md#11-needs-a-judgement-call-divergences-kept-at-legacy)).

Legacy-only API slated for deletion is not reimplemented: the CSV fetch path, `make_latex.py`, unused `tex.*` and `static_beta/`. Each removal is a recorded divergence ([06 §4](06-testing-and-parity.md#4-known_divergencesmd-entries-to-add-draft-text)).
