# Roboviva next-gen: architecture specification

This directory is the definitive design for the `next-gen` rewrite. Its authority is `.claude/project_prompt.md` (the brief). Where this specification and the brief disagree, the brief wins; raise the conflict rather than working around it. Legacy behaviour is described in `legacy/docs/`, and "existing functionality" is defined by the parity harness in `harness/`.

## Overview

Roboviva turns a route (today a RideWithGPS route id or URL) into a cue sheet. The rewrite is a pure, synchronous Python core library (floor 3.12; deployments pinned to an exact 3.14.x) behind one entry point, `generate(Request) -> Result`. Every data type in the core is a frozen Pydantic v2 model.

A **template layer** separates presentation from content. A template sets typography, colours, page layout, density and the target renderer. This branch ships exactly one template, `classic`, which reproduces the legacy two-column Letter PDF. It is fixed: there is no user-facing selection.

Three equally supported adapters sit on top of the core:
- the `roboviva` CLI, which ships in the PyPI package;
- a containerised FastAPI service, which keeps the legacy `/roboviva/...` endpoints and adds `/api/v1`;
- an AWS Lambda handler that serves `/api/v1` from S3.

All I/O goes through small ports (`HttpClient`, `Cache`, `BlobStore`) that each deployment wires differently. The core needs no state to produce a correct sheet. Validation, defaults and error mapping live once, in the core.

Parity with the legacy system is proven by the harness (`cd harness && pytest`). The only failures allowed are strict xfails tied to accepted entries in `harness/KNOWN_DIVERGENCES.md`.

Every pull request is reviewed by the `code-reviewer` agent before merge. Each artefact is built once in CI and promoted to staging, production and PyPI; PyPI is the last, irreversible step.

## Files

| File | Owner | Contents |
|---|---|---|
| [`01-system-overview.md`](01-system-overview.md) | architect | Goals, the three deployments, layering, data flow through `generate`, the state/caching matrix, extension points, scope |
| [`02-core-library.md`](02-core-library.md) | python-pro | Package layout and tooling; pydantic conventions; model; ports; providers; pipeline; cue sheet; **template layer** (§11); renderer and fonts; `generate`, `Request`/`Result`; errors (`ERROR_TABLE`, messages, `Problem`); settings (`load_settings`); `Services`; events; stores; import rules; dependencies and size budget; the contract offered to adapters |
| [`03-http-service.md`](03-http-service.md) | backend-developer | FastAPI app; legacy `/roboviva/...` parity and error pages; admin auth; filesystem state; settings and security; `/api/v1` and the shared `adapters/v1.py` layer (core models as schemas); Docker image; host-agnostic hosting and `deploy-http.yml`; the harness `http` op |
| [`04-aws-lambda.md`](04-aws-lambda.md) | backend-developer | Handler and event model; `S3Cache`/`S3BlobStore`; settings; sizing and cold start; deterministic zip; SAM template (alias and pre-traffic hook); Lambda tests; the HTTP-versus-Lambda cross-check; environments, `deploy-aws.yml`, bootstrap and observability |
| [`05-cli.md`](05-cli.md) | cli-developer | Command shape (no template option); output and overwrite rules; atomic writes; configuration; `--cache`; the canonical fast-path module lists and `startup_gate.py`; exit codes, messages and progress; release channel (TestPyPI first release); installation; fonts; CLI tests; the harness `cli` op |
| [`06-testing-and-parity.md`](06-testing-and-parity.md) | python-pro | Test tiers; `NewBackend` and the operation map; error shim; the `divergences.py` mechanism; the full draft text of every `KNOWN_DIVERGENCES.md` entry; test doubles (`FakeProvider`, `FakeTemplate`, `FakeRenderer`); unit, contract and packaging tests; network guard; schema snapshots |
| [`07-build-ci-and-security.md`](07-build-ci-and-security.md) | backend-developer | Toolchain; import-linter contracts (canonical); `.github/workflows` layout; `ci.yml` graph with the `ci-pass` aggregator; gates; build-once promotion; zip and image jobs; supply chain; `smoke.sh` and monitoring; code-reviewer evidence; harness and oracle in CI; the release pipeline; provisional defaults (§13); security controls |
| [`08-implementation-plan.md`](08-implementation-plan.md) | architect | One merged, ordered milestone plan, including the template layer and delivery, with dependencies and exit criteria (harness green plus a code-reviewer pass) |
| [`09-open-questions.md`](09-open-questions.md) | architect | Every question awaiting a human decision (including PENDING provisional defaults), accepted corrections to the brief, known risks |
| [`reports/python-version-evaluation.md`](reports/python-version-evaluation.md) | python-pro | Supporting report (not part of the specification): evidence for the Python version floor (H9) |
| [`reports/python-3.15-evaluation.md`](reports/python-3.15-evaluation.md) | python-pro | Supporting report: Python 3.15 and PEP 810 lazy-import evidence (H9, H10) |

In the decision log, "Lands in" cites files by their number (02 = `02-core-library.md`, and so on).

## How to read the set

1. Start with `01` for the shape of the system.
2. Then read `02`. Every adapter document assumes its contract: names, types, the error table and ports.
3. Read the adapter you are working on: `03`, `04` or `05`.
4. Read `06` before touching anything the harness covers.
5. Use `08` to pick work. Each milestone states its exit criterion.
6. `09` lists what is deliberately undecided.

Decisions are cited as **Dn** (architecture decisions) and **Hn** (human decisions). The log below is the single index of them.

## Decision log

### Human decisions (binding)

| # | Decision | Rationale | Lands in |
|---|---|---|---|
| H1 | Keep the `http://ridewithgps.com/...` fetch URL on this branch. Switch to https at cutover or when credentials exist. | Switching would strict-xfail most fetch-path parity tests; RWGPS 301-redirects to https anyway | 02, 06, 09 |
| H2 | *(Superseded by H6.)* Liberation Sans plus a Noto Sans JP subset. | — | — |
| H3 | The accepted "upstream 500 reported as a bad route id" fix covers **all** upstream failures (5xx, timeouts, empty body, malformed JSON, other non-2xx), in one divergence entry | They mislead the rider in the same way | 02, 03, 06 |
| H4 | The CLI always overwrites the default `<route_id>.pdf` (as `make_pdf.py` did) and any path named with `-o`. It never writes to any other path the user did not name. | Legacy behaviour; reruns refresh the sheet | 05 |
| H5 | Template layer: the template interface, typed parameters and registry, with exactly one built-in template, `classic` (fixed, the parity template). No user-facing selection on this branch; enabling it later is non-breaking. The extension point is proven by `FakeTemplate`. | Brief Goal 4; growth without speculative templates | 01, 02, 05, 06 |
| H6 | Fonts: Liberation Sans only (Latin, Greek, Cyrillic) plus the bundled symbol glyphs. No CJK. | Smaller wheel; CJK is not required | 02, 05, 06, 07 |
| H7 | Pydantic v2 everywhere in the core (frozen models, pydantic-settings). Harness JSON stays identical. `--help`/`--version` never import pydantic. | One modelling and validation library; `/api/v1` schemas reuse the core models | 02, 03, 04, 05, 06, 07 |
| H8 | Every pull request is reviewed by the `code-reviewer` agent before merge. Findings are addressed or recorded as not applicable. | Process rule | 07, 08 |
| H9 | Python versions: library floor `requires-python = ">=3.12"` (ruff `py312`, mypy `3.12`); features above 3.12 only behind a version guard. The HTTP service image, the determinism and reproducibility checks and the development `.python-version` are pinned to an exact 3.14.x. Lambda uses the managed `python3.14` runtime on arm64, with patch updates applied by AWS. CI tests 3.12 (floor) and 3.14 (pin) on every pull request. | Riders on older OS Pythons; deployments on a current, fully supported runtime with wheels for every dependency | 01, 02, 03, 04, 05, 06, 07, 08, 09 |
| H10 | PEP 810 lazy imports in the backwards-compatible form: module-level `__lazy_modules__` with ordinary `import`, never the `lazy import` keyword. Manual lazy mechanisms stay wherever the 3.12 floor or the `--help` gate needs them. | 3.15 speed-up without breaking 3.12–3.14 | 02, 05, 06, 07 |

### Architecture decisions

| # | Decision | Rationale | Lands in |
|---|---|---|---|
| D1 | Core spellings are canonical: `roboviva.contract`, `.errors`, `.settings`, `.services`, `.events`, `.ports`, `.stores`, `.net`. Lazy top-level exports are `generate`, `Request`, `Result`, `Services`, `RobovivaError`, `resolve_source`, `__version__`. | One vocabulary across three adapters | 02 |
| D2 | `Request(source: str, format: str = "pdf", template: str = "classic", delivery = BYTES)`. There is no `refresh`. `Request.from_params(Mapping[str, Sequence[str]], *, delivery)` is the only transport parser: it accepts only `source` and `format` (so `template` is rejected) and rejects unknown, duplicate or empty parameters. | Validation lives once; no client-forced re-renders; no template selection on this branch | 02, 03, 04, 05 |
| D3 | `Result(source, outcome, content_type, filename, data, artifact, validator, template)`. `data` is set iff BYTES, including on UNCHANGED. There is no `stored` flag: a failed write is `StorageFailed` under REFERENCE, and a `WARNING` event under BYTES. | Callers never inspect storage state | 02, 03, 05 |
| D4 | One `ErrorCode` set and `ERROR_TABLE` (HTTP status, CLI exit code, retryable, title) in the core. Adapters map only through it. Problem+json bodies are built by the core. Messages are one line and public; `detail` is logs-only. | No re-derived error mapping (brief) | 02, 03, 04, 05 |
| D5 | Ports: `Cache.get/put/delete`, `ListableCache.entries`, `BlobStore.put/get/stat/delete/url_for`, `CacheEntry(validator, stored_at, fingerprint)`, `BlobInfo(…, sha256, metadata)`, `META_*` constants. The blob is written with its metadata first, then the cache entry. | S3 metadata can serve as the cache without DynamoDB | 02, 04 |
| D6 | Artifact keys come from `artifact_key()`: `"ridewithgps/<id>.pdf"` for `classic` (permanently unqualified), `"<provider>/<id>.<template>.<ext>"` for any other template. Every store calls `validate_key`. The S3 object key is `ROBOVIVA_AWS_PREFIX` plus the artifact key. | One key scheme; legacy URLs stay valid; traversal defence in stores | 02, 03, 04 |
| D7 | There is exactly one filesystem store, `roboviva.stores.filesystem` (`FileSystemCache` and `FileSystemBlobStore`): stdlib-only, atomic writes, root created lazily with mode 0700, the sidecar file is the commit marker, no eviction thread. | Shared by the CLI `--cache` and the HTTP service | 02, 03, 05 |
| D8 | Cache fingerprint is `version:renderer.name:renderer.revision:template.id:template.version`. A mismatch is a miss and sends no `If-None-Match`. | New code, layout or template never serves stale PDFs | 02, 04 |
| D9 | `Services(settings, http, providers, renderers, cache, blobs, clock, allow_local_sources, on_event)`. `Services.from_env` obtains the client via `roboviva.net.default_http_client`, looked up at call time. That lookup is the only test seam. | Injectable I/O and progress; no production backdoor | 02, 05, 06 |
| D10 | No per-call deadline. `http_timeout` is 5 s per socket operation, `http_attempts` is 3, and `http_total_timeout` is a 20 s wall-clock budget. | Lambda and HTTP give identical answers; stays under the Lambda timeout | 02, 04 |
| D11 | Configuration comes from a closed `ROBOVIVA_*` list (no template variable), loaded by pydantic-settings through `load_settings(env, Settings, AdapterSettings)`. One deployment settings object composes the core `Settings`. | Zero-config defaults; no drift between adapters | 02, 03, 04, 05 |
| D12 | Built-in provider/renderer registries are static `_BUILTIN` tables with hints. There is no entry-point discovery. `resolve_source` is pure. `source_help()` imports no provider. The `Access.LOCAL` gate stays. | Extension = one module + one line; fast `--help`; no plugin hijack | 02, 05 |
| D13 | `/api/v1`: `GET /api/v1/sheets?source=&format=` returns a 302 to the PDF, `GET /api/v1/health`, and the HTTP-only `GET /api/v1/pdfs/{provider}/{name}`. There is no inline or JSON delivery. `adapters/v1.py` is the shared presentation layer. | Lambda must 302; identical answers on both deployments | 03, 04 |
| D14 | Legacy endpoints keep exact parity: absolute `Location`, Werkzeug bodies, 200 error pages, legacy Guru codes only, no load shedding. | Only pre-approved divergences are allowed | 03 |
| D15 | Harness wiring: `new_backend.py` plus per-adapter op modules, and doubles in `tests/support/roboviva_testing/`. A stdlib ASGI driver replaces TestClient. Strict xfails come from `divergences.py` and apply **only under `--sut=new`**. The shim translates by structured fields. | `--sut=legacy` must stay green; the harness stays independent | 06 |
| D16 | Dependencies: `reportlab>=5.1,<6`, `pydantic>=2.12,<3`, `pydantic-settings>=2.10,<3` and `truststore>=0.10` in the base install; `[server]` = fastapi + uvicorn; `[aws]` = boto3. No platformdirs. Static version (see D45), mirrored in `_version.py`. | Minimal, wheel-only dependencies; pydantic-core has cp314 wheels on every target | 02, 07 |
| D17 | mypy `--strict` everywhere, with the pydantic mypy plugin | One type checker | 02, 07 |
| D18 | TLS verification uses `truststore` (OS trust store), checked by a nightly live canary on three OSes | RWGPS redirects to https; uv-managed Pythons on macOS lack CA roots | 02, 05, 07 |
| D19 | A process-wide render lock; `preload()`; byte identity promised only within one environment. Cross-environment checks compare `pdf_summary` and the cue sheet. | Thread safety; zlib builds differ | 02, 04, 06 |
| D20 | `CueSheet.font.name` is the logical `"Helvetica"` (`classic.typography.family`), which the renderer maps to Liberation Sans. Fonts are bundled under `renderers/pdf/assets/fonts/`. Glyphs come from a five-glyph symbol font (the three symbols, the arrow `>` prints as, and the replacement character; **pending owner confirmation**). | The harness pins the logical name | 02 |
| D21 | import-linter: the core never imports adapters; the CLI never imports the `server`/`aws` extras or other adapters; the help/version path imports no pydantic. The canonical contracts are in 07 §1.1 (see D42). | Brief: the CLI path stays light | 02, 05, 07 |
| D22 | Every new `.py` file carries the AGPL-3.0-or-later header, checked in CI | Brief: keep the licence and its headers | 07 |
| D23 | `Route.id: int \| None`. With `None`, the header omits "Route #". A `str` id still raises `TypeError`. | A file source needs no core change | 02 |
| D24 | Brief-mandated changes are accepted divergences: admin auth, CLI reshaping, `make_latex` retired, CSV/`static_beta`/`tex.*` removed, the service creating its cache directory | The brief requires them | 03, 05, 06 |
| D25 | *(Superseded by H4.)* The earlier `%PDF-` sniff overwrite rule is withdrawn. | — | — |
| D26 | Lambda: `python3.14` managed runtime (H9), zip only, arm64, deterministic precompiled `.pyc` | `/var/task` is read-only; cold start | 04, 07 |
| D27 | No cross-request locks besides the render lock. Duplicate renders are tolerated. Load control is workers, the thread limit and edge throttling. | Output is deterministic and writes are atomic | 02, 03, 04 |
| D28 | S3 state is two classes, `S3Cache` and `S3BlobStore`. The blob store records `sha256` itself. | The two ports' `get` signatures collide | 04 |
| D29 | Stores take no clock. `stored_at` comes from `Services.clock` via the entry or metadata. | The frozen harness clock reaches every use | 02, 03, 04 |
| D30 | Stores raise on write failure. `generate` translates that to `StorageFailed` (REFERENCE) or a warning (BYTES). Read errors are a miss. | One failure policy, in the core | 02, 03 |
| D31 | `problem(code, status, title, detail)`, `problem_from(exc)`, `problem_json(body)`. `v1.py` serialises only through `problem_json`. | Byte-equal error bodies on HTTP and Lambda | 02, 03, 04 |
| D32 | `SourceRef.display` is provider-authored, for example `"RideWithGPS route 54079314"` | The CLI never knows the provider | 02, 05 |
| D33 | The event detail schema is fixed per `Stage`. An exception raised by a callback is wrapped as `InternalError`. | A stable progress/log contract | 02, 03, 05 |
| D34 | The core catches `Exception`, never `BaseException`. Ctrl-C propagates. | CLI exit 130 | 02, 05 |
| D35 | `load_settings(env, *classes)` builds the core and adapter settings from one environment and raises one single-line `ConfigurationError` listing every bad variable | Every bad variable reported at once | 02, 03, 04, 05 |
| D36 | *(Superseded by D41.)* Hard 15 MB ceiling plus a ratchet. | — | — |
| D37 | The harness shim translates timeout, empty and undecodable failures to their legacy names. Only the route-blaming 500 cases are strict-xfailed under H3. | Keeps retry-count and message parity coverage | 06 |
| D38 | The CLI replaces a symlink at the final path component; it never writes through it | Never write to a path the user did not name (H4) | 05 |
| D39 | A hidden same-directory temp file, left behind only on a hard kill, is accepted and documented. There is no startup cleanup. | Atomicity; cleanup would touch files the user did not name | 05 |
| D40 | The core's user-facing message wording is the CLI wording table (budget-aware timeout text) | One voice across CLI, v1 and Lambda | 02, 05 |
| D41 | Wheel-size gate: one fixed hard ceiling of 4 MB on the roboviva wheel; no baseline file, no ratchet. Compiled dependencies count against the Lambda and image budgets. | H6 shrank the wheel; one reviewed constant is simpler | 02, 05, 06, 07 |
| D42 | import-linter contracts have one canonical copy in 07 §1.1. The help-path contract forbids `roboviva._base` and ignores the lazy `roboviva.errors -> roboviva.problem` edge. The runtime module-set gate is authoritative. | No drift; static analysis sees function-level imports | 02, 07 |
| D43 | Adapters set `PYDANTIC_DISABLE_PLUGINS=__all__` (setdefault) before the first core model import: CLI `main()`, Lambda module top, `create_app_from_env`, Dockerfile `ENV`, SAM `Environment`. Library callers are untouched. | No entry-point scan; no third-party validation hooks (as D12) | 02, 03, 04, 05 |
| D44 | The `invalid_source` message is built from the provider hints: `'abc' is not a RideWithGPS route number or a ridewithgps.com/routes/<id> link` | Message and `--help` cannot drift | 02, 05 |
| D45 | Version `0.1.0.dev0`; SemVer `0.x` until cutover; tags map to PEP 440 | Matches the release policy | 02, 07 |
| D46 | Startup Gate 1 is `tests/support/startup_gate.py`, run inside `cli-install-smoke` on every leg. There is no `startup-gates` job. 05 §8.1 owns the module lists. Jobs are cited by name, not number. | One implementation; fewer matrices | 05, 06, 07 |
| D47 | Install smoke: 3 legs on PRs not touching `src/**`, `pyproject.toml`, `uv.lock` or `tests/support/**`; 5 legs otherwise and on `master`, tags and nightly. The offline render uses the Greek route 56811933. | Cost versus coverage; the Japanese route proves nothing after H6 | 05, 07 |
| D48 | First release goes to TestPyPI, checks the wheel SHA-256 against the CI wheel, installs by name on 3 OSes, then publishes to PyPI last behind the `pypi` environment | The published artefact is the tested one; PyPI is irreversible | 05, 07 |
| D49 | Accepted pushbacks: four GitHub environments; bucket `DeletionPolicy: Retain`; no container blue-green; `review-evidence` as a commit status; cross-check and determinism as steps of `unit`; pydantic allowed under `roboviva.api`; stdlib network guard; coverage 90% core / 85% adapters in 07 | Proportionate to one maintainer | 03, 04, 06, 07 |
| D50 | Template contract: transports reject `template`; `classic` is the only built-in and the parity template; the medium must match the renderer; no template files or variables are loaded at runtime | H5 scope with a non-breaking path to selection | 02, 03, 04, 05, 06 |
| D51 | The code-reviewer rule is enforced by attestation: PR template checkbox, owner comment with a head-SHA marker, required `review-evidence` status, rulesets binding admins. Every milestone's exit criterion includes it. | GitHub cannot run a local agent; honest audit trail | 07, 08 |
| D52 | Delivery: build once and promote; `ci-pass` is the only required CI check; staging auto-deploys from `master`; prod goes through the release with approval; PyPI is last; `deploy/smoke.sh` is shared; the HTTP host sits behind the fixed `deploy-http.yml` interface and needs exactly one replica with a persistent volume | Two of three deployments previously had no delivery path | 03, 04, 07, 08 |
| D53 | argparse `color` is set only on 3.14+ behind a version guard; `suggest_on_error` is not used | It suggests only for choices and subcommands, which this CLI lacks | 02, 05 |
| D54 | Lambda pins the minor (`python3.14`); AWS manages the patch. The exact 3.14.x pin governs CI, bytecode compilation, determinism and the image. | Freezing the patch would freeze AWS security updates; bytes are never compared across environments (Q13 to confirm) | 04, 07, 09 |
| D55 | `preload()` is eager in Lambda INIT and at HTTP startup, justified by request latency (a warm cache miss would otherwise pay 100–200 ms), not by INIT CPU or cost | INIT is billed since 2025-08; a CPU boost is undocumented | 01, 02, 03, 04 |
| D56 | Floor smoke legs: Linux via pipx on the system 3.12 on every PR; Windows via uv 3.12 with the five-leg set. The workflow uses explicit `python`/`installer` matrix dimensions. | Covers the pipx-on-Ubuntu rider and the UTF-8 difference at proportionate cost | 05, 07 |
| D57 | Pin-bump flow for 3.14.x patches: one reviewed PR changes `.python-version`, the CI pin and the Docker base digest; CI reruns the pin check, determinism, harness, image, zip and the cold-start report. A minor bump to 3.15 is a separate future decision; its trigger criteria are in [09](09-open-questions.md#14-future-decisions). | Determinism is defined on the exact patch | 07, 08 |
| D58 | `__lazy_modules__` only in `roboviva/api.py` (sheet builder, pipeline finalize); forbidden in model modules; never relied on for correctness or the help gate. It is declared but inert on 3.12–3.14, so it has no effect in any deployment until a future move to 3.15; lazy-behaviour tests run only on the weekly 3.15 "next" leg | Pydantic reifies annotated imports; the 3.12 leg keeps the gate authoritative | 02, 05, 06, 07 |
