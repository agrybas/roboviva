# 07. Build, CI, delivery and security

Specification of the toolchain, the GitHub Actions layout and every CI job across the core, the CLI, the container image and the Lambda zip; the build-once pipeline; the process rule that every pull request is reviewed by the `code-reviewer` agent; release and deployment workflows; vulnerability scanning and licence checks; and the summary of security controls. The code under test is specified in `02-core-library.md` (core), `03-http-service.md` (HTTP service, image, hosting), `04-aws-lambda.md` (Lambda, SAM, deployment of the function), `05-cli.md` (CLI) and `06-testing-and-parity.md` (harness and test suites). This file does not restate their contracts.

Several delivery choices are deliberately **parameterised**, because the owner has not yet decided them. Section 13 lists each with its default and the single place that changes it.

---

## 1. Tooling

| Concern | Tool | Rules |
|---|---|---|
| Python | library floor **3.12**; service, Lambda, determinism and development pinned to an exact **3.14.x** | `requires-python = ">=3.12"`. The exact patch release (for example `3.14.2`) is pinned in `.python-version` and used by every job that builds, runs the determinism tests, compiles Lambda bytecode or builds the image; the image base digest and the Lambda build use the same minor. Library code stays at the 3.12 language level (`02-core-library.md`, section 8). Section 2.7 defines the CI matrix between the floor and the pin. |
| Packaging and environments | **uv** with a committed `uv.lock` | every job installs with `uv sync --locked`; a stale lockfile fails the job. Build backend `uv_build`, pinned to the current minor. `[tool.uv] required-version` is set. |
| Layout | `src/` layout, `pyproject.toml`, PEP 735 `dev` group | base dependencies `reportlab>=5.1,<6`, `pydantic>=2.12,<3`, `pydantic-settings>=2.10,<3`, `truststore`; extras `roboviva[server]` (`fastapi`, `uvicorn`) and `roboviva[aws]` (`boto3`) |
| Version | static in `pyproject.toml`, duplicated in `roboviva/_version.py` | a unit test asserts equality; `tools/bump_version.py` edits both in one command (no dynamic versioning) |
| Lint and format | **ruff** (`check`, `format --check`) | `target-version = "py312"` so syntax newer than 3.12 (including the `lazy import` keyword) is flagged; rule set in `pyproject.toml` includes `FA` (future annotations) and the encoding rule below; `TID251` bans as in 1.1 |
| Types | **mypy `--strict`** with the pydantic plugin, over `src` and `tests` | `python_version = "3.12"` (the floor, so newer typing features and stdlib APIs are rejected), `warn_unreachable`; `types-reportlab` in the dev group. The `types` job runs on the 3.14 pin interpreter; the floor leg of `unit` runs the code on a real 3.12. |
| Import boundaries | **import-linter** | contracts in 1.1 |
| Tests | pytest, pytest-xdist, pytest-cov (branch coverage), hypothesis, pypdf, moto (`s3`) | a network guard in the shared `conftest.py` (or `pytest-socket` with loopback allowed) makes any unit, contract or parity test that reaches an external host fail; only the `live` marker is exempt |
| Workflow linting | `actionlint` and `zizmor` | one `workflows-lint` job |
| Container | Docker buildx, hadolint, Trivy | section 6 |
| Lambda | `uv export`, `uv pip install --python-platform`, `cfn-lint`, `sam validate` | `04-aws-lambda.md` |

### 1.1 import-linter contracts and ruff bans

Pydantic is the core's modelling library, so the rule is **where** it may load, not whether it may be a dependency. It is allowed on the generate path (library, HTTP, Lambda, and the CLI after argument parsing) and forbidden on the `--help`/`--version` path.

```toml
[tool.importlinter]
root_packages = ["roboviva"]
include_external_packages = true

[[tool.importlinter.contracts]]       # 1. the core never imports an adapter
name = "core is adapter-free"
type = "forbidden"
source_modules = ["roboviva.model", "roboviva.ports", "roboviva.contract", "roboviva.errors", "roboviva.problem",
                  "roboviva.settings", "roboviva.services", "roboviva.events", "roboviva.api", "roboviva.pipeline",
                  "roboviva.sheet", "roboviva.providers", "roboviva.renderers", "roboviva.templates",
                  "roboviva.stores", "roboviva.net"]
forbidden_modules = ["roboviva.adapters"]

[[tool.importlinter.contracts]]       # 2. layering inside the core
name = "model and ports are leaves"
type = "forbidden"
source_modules = ["roboviva.model", "roboviva.ports"]
forbidden_modules = ["roboviva.pipeline", "roboviva.sheet", "roboviva.providers", "roboviva.renderers",
                     "roboviva.templates", "roboviva.api", "roboviva.adapters"]

[[tool.importlinter.contracts]]       # renderers consume CueSheet only
name = "renderers do not reach back"
type = "forbidden"
source_modules = ["roboviva.renderers"]
forbidden_modules = ["roboviva.pipeline", "roboviva.providers"]


# The contracts below belong to the core track: layering rules of 02 sections 3 to 5 and 8, one per layer (added with the code they guard)
[[tool.importlinter.contracts]]
name = "pipeline stages are provider-neutral"
type = "forbidden"
source_modules = ["roboviva.pipeline"]
forbidden_modules = ["roboviva.providers", "roboviva.sheet", "roboviva.renderers",
                     "roboviva.templates", "roboviva.net", "roboviva.stores", "roboviva.api",
                     "roboviva.services"]

[[tool.importlinter.contracts]]
name = "providers see the ports, not their implementations"
type = "forbidden"
source_modules = ["roboviva.providers"]
forbidden_modules = ["roboviva.net", "roboviva.stores", "roboviva.sheet", "roboviva.renderers",
                     "roboviva.templates", "roboviva.api", "roboviva.services"]

[[tool.importlinter.contracts]]
name = "templates are plain data over the model"
type = "forbidden"
source_modules = ["roboviva.templates"]
forbidden_modules = ["roboviva.pipeline", "roboviva.providers", "roboviva.sheet",
                     "roboviva.renderers", "roboviva.net", "roboviva.stores", "roboviva.api",
                     "roboviva.services", "roboviva.contract", "roboviva.settings",
                     "roboviva.events", "roboviva.ports", "reportlab", "PIL", "truststore"]

[[tool.importlinter.contracts]]
name = "the net client is a leaf"
type = "forbidden"
source_modules = ["roboviva.net"]
forbidden_modules = ["roboviva.providers", "roboviva.pipeline", "roboviva.sheet", "roboviva.model",
                     "roboviva.renderers", "roboviva.templates", "roboviva.stores", "roboviva.api",
                     "roboviva.services"]

[[tool.importlinter.contracts]]
name = "the markup boundary is self-contained"
type = "forbidden"
source_modules = ["roboviva.sheet.markup"]
forbidden_modules = ["roboviva.sheet.model", "roboviva.sheet.rows", "roboviva.sheet.builder",
                     "roboviva.templates", "roboviva.pipeline", "roboviva.providers",
                     "roboviva.renderers", "roboviva.net", "roboviva.stores", "roboviva.api",
                     "roboviva.services", "reportlab", "PIL", "truststore"]

[[tool.importlinter.contracts]]
name = "the sheet builds from the model and the template data only"
type = "forbidden"
source_modules = ["roboviva.sheet"]
forbidden_modules = ["roboviva.pipeline", "roboviva.providers", "roboviva.renderers",
                     "roboviva.net", "roboviva.stores", "roboviva.api", "roboviva.services",
                     "roboviva.contract", "roboviva.settings", "roboviva.events", "roboviva.ports",
                     "reportlab", "PIL", "truststore"]

[[tool.importlinter.contracts]]
name = "the pdf markup rewrite is a pure leaf"
type = "forbidden"
source_modules = ["roboviva.renderers.pdf.markup"]
forbidden_modules = ["roboviva.sheet", "roboviva.templates", "roboviva.pipeline", "roboviva.providers",
                     "roboviva.net", "roboviva.stores", "roboviva.api", "roboviva.services",
                     "roboviva.model", "reportlab", "PIL", "truststore", "pydantic"]

[[tool.importlinter.contracts]]
name = "the filesystem store is stdlib, the ports and the key rules only"
type = "forbidden"
source_modules = ["roboviva.stores.filesystem", "roboviva.stores.keys"]
forbidden_modules = ["roboviva.api", "roboviva.services", "roboviva.pipeline", "roboviva.providers",
                     "roboviva.sheet", "roboviva.renderers", "roboviva.templates", "roboviva.net",
                     "roboviva.settings", "roboviva.events", "reportlab", "PIL", "truststore"]

[[tool.importlinter.contracts]]       # 3. no server or cloud stack, and no other adapter, behind the CLI (indirect chains are checked)
name = "cli is isolated from the server and cloud adapters"
type = "forbidden"
source_modules = ["roboviva.adapters.cli"]
forbidden_modules = ["fastapi", "starlette", "uvicorn", "boto3", "botocore",
                     "roboviva.adapters.http", "roboviva.adapters.aws_lambda",
                     "roboviva.adapters.s3_store", "roboviva.adapters.v1"]

[[tool.importlinter.contracts]]       # 4. the help/version path is pydantic-free (indirect chains are checked)
name = "cli help path is lightweight"
type = "forbidden"
source_modules = ["roboviva.adapters.cli._args", "roboviva.errors", "roboviva.providers.hints",
                  "roboviva._userdirs", "roboviva._version"]
ignore_imports = ["roboviva.errors -> roboviva.problem"]   # the lazy module-__getattr__ edge that grimp sees; the runtime gate is authoritative
forbidden_modules = ["pydantic", "pydantic_core", "pydantic_settings", "reportlab", "PIL", "truststore",
                     "roboviva._base", "roboviva.api", "roboviva.contract", "roboviva.model", "roboviva.problem", "roboviva.settings",
                     "roboviva.services", "roboviva.pipeline", "roboviva.sheet", "roboviva.renderers",
                     "roboviva.templates", "roboviva.stores", "roboviva.net", "roboviva.providers.registry",
                     "roboviva.providers.ridewithgps", "roboviva.adapters.http", "roboviva.adapters.v1"]

[[tool.importlinter.contracts]]       # 5. the Lambda handler stays thin
name = "lambda handler uses only the contract surface"
type = "forbidden"
source_modules = ["roboviva.adapters.aws_lambda"]
forbidden_modules = ["roboviva.pipeline", "roboviva.sheet", "roboviva.providers", "roboviva.renderers.pdf",
                     "roboviva.adapters.http"]
```

These contracts are the one canonical copy; `02-core-library.md` refers to them. The eight contracts after "renderers do not reach back" were added by the core track: each layer is forbidden to reach upward or sideways (pipeline stages are provider-neutral; providers see the ports, not the net client or the stores; templates are plain data; `net` is a leaf; the markup boundary, the sheet builder, the pdf markup rewrite and the filesystem store each import only what their section of 02 names). import-linter fails on a module that does not exist, so a contract lists only modules that exist, and the contracts that name `roboviva.adapters` (1, 3, 5, and the adapter entries of 2 and 4) are added with the first adapter; until then `tests/unit/test_core_isolation.py` scans the core's source for contract 1. The CLI's lazy `roboviva.adapters.cli -> roboviva.adapters.cli._run` edge is not a source of contract 4 and needs no ignore. Contract 3 cannot forbid `pydantic`: the CLI's generate path legitimately imports core models. Contract 4 is expressed on the help-path modules as separate source modules, because static analysis sees function-level imports and the CLI's `main()` imports the run module only after argument parsing. The runtime gate in section 3.1 catches what static analysis cannot (lazy `__getattr__` loads, third-party side effects).

ruff `TID251` banned APIs (messages explain the rule):

| Banned | Allowed only in |
|---|---|
| `reportlab`, `PIL` | `roboviva.renderers.pdf` |
| `fastapi`, `starlette`, `uvicorn` | `roboviva.adapters.http`, `roboviva.adapters.v1` (v1 is shared with Lambda and imports no framework, so effectively `adapters.http`) |
| `boto3`, `botocore` | `roboviva.adapters.s3_store`, `roboviva.adapters.aws_lambda` (and tests) |

`pydantic` is **not** banned anywhere: it is a core dependency (H7), and where it may load is governed by contract 4 and the runtime gate.

**Pydantic plugins are disabled by every adapter.** Each adapter runs `os.environ.setdefault("PYDANTIC_DISABLE_PLUGINS", "__all__")` before the first core model import, so no `importlib.metadata` entry-point scan happens on the generate path and no third-party plugin can hook validation inside a service: the CLI in `main()` before importing `_run`, the Lambda at the top of `aws_lambda.py`, the HTTP app in `create_app_from_env`; the container image also sets it with `ENV` (`03-http-service.md`, section 5) and the SAM template with an `Environment` entry (`04-aws-lambda.md`, section 7). `setdefault` leaves library callers' choice untouched. A packaging test asserts that no pydantic plugin entry points are loaded on the generate path.

### 1.2 Repository checks (`tools/`, run by the `repo-checks` job)

- `check_headers.py`: every `.py` file carries the AGPL-3.0-or-later SPDX line and copyright notice.
- `check_licenses.py`: dependency and font licence allow-list (section 7.4).
- `check_wheel_size.py`: wheel-size gate (section 3.2).
- `check_wheel_availability.py`: every dependency resolves wheels-only for every supported interpreter and platform (02 section 8.2; `--next` adds 3.15).
- `check_fixtures.py`: committed adapter fixtures (recorded Lambda events, cross-check cases, approval routes) contain no account ids, IP addresses or tokens.
- `check_lazy_modules.py`: enforces the `__lazy_modules__` rules of `02-core-library.md`, section 8.4: every listed name is also imported by a plain module-level `import` statement outside `try`/`with` in the same file, the list is declared only in the modules the specification names (and never in a model module), and no `lazy import` keyword appears anywhere.
- `check_python_pin.py`: `.python-version` is an exact `3.14.x`; its minor equals the Dockerfile base-image tag minor, the Lambda `--python-version`/`Runtime` minor and the CI pin; and its patch equals the patch reported by the digest-pinned base image (the `image` job passes `python -V` from the built image).
- Text files are opened with an explicit `encoding="utf-8"`: the UTF-8-by-default mode of 3.15 (PEP 686) would hide a violation on the 3.15 "next" leg, so the 3.12 floor leg runs the test suite with `-X warn_default_encoding -W error::EncodingWarning`.
- Version equality (`pyproject.toml` equals `_version.py`), and a changelog check: a pull request that changes `src/**` must add a line to `CHANGELOG.md` (Keep a Changelog format, edited by hand) unless labelled `no-changelog`.
- `check_harness_ratchet.py` (in `harness-new`): nothing outside `tools/harness_expected_failures.txt` may fail, a listed test that passes must come off, and the list may not grow relative to the base commit (`--base-sha`; the `harness baseline growth` label becomes `--allow-growth`). The growth check is never skipped silently: an unresolvable base prints a warning annotation, and on pull requests it fails (`--require-base`).
- `golden-guard`: a pull request that touches `harness/golden/**`, `harness/corpus/**` or `legacy/**` fails unless it carries the `golden regeneration` label (a human step on purpose; section 10).
- `python3 legacy/docs/check_docs.py` stays green (job `docs`).

---

## 2. GitHub Actions layout

### 2.1 Workflow files (`.github/workflows/`)

| File | Trigger | Purpose |
|---|---|---|
| `ci.yml` | `pull_request`; `push` to `master` and `next-gen`; `workflow_call` | The job graph in 2.3. A `changes` job computes path filters, jobs fan out, `ci-pass` aggregates. On pushes to `master` it also re-enables the scheduled workflows (2.5). |
| `review-evidence.yml` | `pull_request`, `issue_comment` | Computes the `review-evidence` commit status (section 9). |
| `scheduled.yml` | `schedule`, `workflow_dispatch` | Daily supply-chain run on `master` and the published image scan; weekly `--sut=legacy` and live-fixture drift; weekly `unit` on 3.13; weekly non-blocking 3.15 "next" leg (section 2.7); nightly install canary on three OSes and a leg on the newest stable CPython (the rider default). Opens or updates one deduplicated issue per failure type and closes it on success. |
| `oracle-image.yml` | `push` (paths `harness/oracle/**`, `legacy/**`), `workflow_dispatch` | Builds and pushes the content-addressed oracle image (section 10). |
| `regen-goldens.yml` | `workflow_dispatch` only | Runs `harness/oracle/run.sh generate`, uploads the diff, optionally opens a pull request labelled `golden regeneration`. |
| `release.yml` | `push` of tags `v*`; `workflow_dispatch` with `dry_run` | Section 11. |
| `deploy-aws.yml` | `workflow_call`, `workflow_dispatch` | Lambda deployment and rollback (`04-aws-lambda.md`, section 11). |
| `deploy-http.yml` | `workflow_call`, `workflow_dispatch` | Container deployment and rollback with the interface in `03-http-service.md`, section 6. |
| `synthetic.yml` | `schedule` (hourly) | Optional: runs `deploy/smoke.sh` against production; superseded by an external uptime monitor if one is used (section 8.3). |
| `perf.yml` | `workflow_dispatch` | Optional informational load run (section 8.4). |

**Amendment (owner request, core track):** `ci.yml` currently runs on `push` to every branch (`branches: ['**']`) and `workflow_dispatch`, with no `pull_request` trigger, no `changes` job and no path filters, so every commit gets the whole suite. Concurrency is keyed on the commit SHA and never cancels. No job builds a package: the `build` job is gone, `harness-new` installs the project editable into the harness venv, and the wheel content, size and licence checks run as `tests/packaging`. `harness-legacy` builds the oracle image and caches it as a tarball with `actions/cache` until `oracle-image.yml` exists. The ratchet's growth check compares with the previous branch tip, else the merge-base with `next-gen` or `master`, else the parent commit; growth needs a `Harness-Baseline-Growth: <reason>` trailer in the tip commit. The golden guard, the changelog check and `dependency-review` need a pull request and are not run. `harness.yml` keeps only the weekly live canary.

Not workflows (repository settings and files): CodeQL default setup; secret scanning with push protection; Dependabot security updates; rulesets; the "only actions pinned to a full commit SHA" policy; `.github/pull_request_template.md`; `.github/dependabot.yml`; `SECURITY.md`; a tag ruleset protecting `v*`.

### 2.2 Hygiene rules for every workflow

- Third-party actions are pinned by full commit SHA (enforced by the repository policy as well as by `zizmor`); runners are pinned (`ubuntu-24.04`, not `ubuntu-latest`).
- Workflow-level `permissions: contents: read`; raise per job only: `id-token: write` (deploy, publish), `packages: write` with `attestations: write` (image publish), `security-events: write` (SARIF upload), `statuses: write` and `pull-requests: read` (review evidence only), `issues: write` (scheduled failure issues only).
- `persist-credentials: false` on every checkout; no `pull_request_target`; no secrets on pull-request jobs; fork pull requests get the same CI minus publish and deploy.
- `timeout-minutes` on every job.
- `ci.yml` concurrency: `group: ci-${{ github.workflow }}-${{ github.ref }}`, `cancel-in-progress: ${{ github.event_name == 'pull_request' }}`. Release and deploy runs never cancel; deploy groups are per environment.
- `push` triggers are limited to `master` and `next-gen` (a `**` filter would run everything twice for same-repository pull requests).
- Path filters live inside `ci.yml` as job-level `if: needs.changes.outputs.<area> == 'true'`, never as workflow-level `on.paths` (a workflow that does not run leaves a required check pending forever).
- The existing `harness.yml` is replaced by this layout; its corpus-builder determinism check moves into the `harness-new` job and its docs check into `docs` (on the pinned Python 3.14 through uv, or explicitly on the system Python, stated in the job).

### 2.3 `ci.yml` job graph and the aggregator

```
changes (path filters: src, deploy/docker, deploy/aws, harness, legacy, docs, uv.lock, workflows)
 +- lint ............ ruff check, ruff format --check                              (always)
 +- types ........... mypy --strict                                               (always)
 +- workflows-lint .. actionlint + zizmor                                         (always; cheap)
 +- repo-checks ..... headers, licences, fixtures scrub, version equality, golden-guard, changelog
 +- layers .......... import-linter + packaging/import-time tests (3.12 and 3.14)
 +- unit ............ linux, Python 3.12 (floor) AND 3.14 (pin): full suite; pin leg adds determinism, coverage;
 |                    cross-check on both; platform subset: macOS arm64, Windows, Linux arm64
 +- build ........... uv build ONCE, twine check, content and size gates, upload dist/ + SHA256SUMS
 |    +- harness-new ...... install the wheel in a uv venv, pytest --sut=new (Python 3.12 and 3.14)
 |    +- cli-install-smoke  clean rider-style install on the 3.14 pin; startup Gate 1; 3 legs (5 on master, tags, src changes);
 |                         plus floor legs on Python 3.12 (Linux and Windows)
 |    +- image ............. native amd64 and arm64 builds FROM the wheel; run checks; Trivy (informational on PRs)
 |    +- lambda-zip ........ arm64 zip FROM the wheel (x86_64 on tags and nightly); twice-build digest; smoke
 +- harness-legacy .. pulled oracle image; oracle verify; pytest --sut=legacy     (harness/**, legacy/**, workflows)
 +- schemas ......... regenerate docs/openapi-v1.json and docs/schemas/*.json; git diff --exit-code
 +- sam-lint ........ cfn-lint + sam validate --lint                              (deploy/aws)
 +- docs ............ legacy check_docs.py + link check
 +- supply-chain .... pip-audit when pyproject.toml, uv.lock or the Dockerfile changed; dependency-review on pull requests
 +- ci-pass ......... aggregator: the ONLY required status check from this workflow
```

```yaml
ci-pass:
  if: always()
  needs: [changes, lint, types, workflows-lint, repo-checks, layers, unit, build, harness-new, cli-install-smoke,
          image, lambda-zip, harness-legacy, schemas, sam-lint, docs, supply-chain]
  runs-on: ubuntu-24.04
  permissions: {}
  steps:
    - name: Fail on any failed or cancelled need (skipped is fine)
      run: echo '${{ toJSON(needs) }}' | jq -e 'all(.[]; .result == "success" or .result == "skipped")'
```

Required checks in GitHub are matched by job name, and matrix leg names change when a matrix changes (for example when an OS leg is retired). Making `ci-pass` the only required status check from `ci.yml` means the matrix can change without editing the ruleset, and a path-filtered job that did not run cannot wedge a merge. The other required status is `review-evidence` (section 9).

### 2.4 Caching

- uv: `astral-sh/setup-uv` with `enable-cache: true` and `cache-dependency-glob: uv.lock` on every job **except** `cli-install-smoke` and the live canary, where a clean rider-like install is the point (`enable-cache: false` and a fresh `UV_CACHE_DIR`). Windows cached jobs set `UV_LINK_MODE=copy`.
- Docker: BuildKit cache mounts are not persisted on ephemeral runners, so image builds use `cache-from`/`cache-to type=gha,scope=image-<arch>,mode=max`. The dependency layer is keyed on `pyproject.toml` and `uv.lock`.
- The oracle image is not cached with `actions/cache`; it is a pulled, content-addressed image (section 10).

### 2.5 Scheduled workflows and the 60-day rule

On a public repository GitHub disables scheduled workflows after 60 days without repository activity. After cutover the nightly canary and the daily audit would stop silently. Mitigations: every push to `master` runs `gh workflow enable scheduled.yml` (and `synthetic.yml`) from `ci.yml` (`actions: write` on that one step), the release workflow does the same, and the scheduled workflow's failure issue template reminds the maintainer to dispatch it manually if issues stop appearing.

### 2.6 Path-sensitive budgets

Target pull-request wall time is under 12 minutes on the critical path `build -> cli-install-smoke`. Indicative runtimes: lint and types about 1 minute each, unit about 3, build about 1, install smoke about 4 on Windows, image about 5, zip about 5, `harness-new` about 2. For a public repository GitHub-hosted runners, including macOS, Windows and arm64 Linux, are free; wall time and queueing (the Intel macOS runner in particular) matter more than money.

### 2.7 Python version matrix

The library supports CPython 3.12 and later; the deployed service, the Lambda runtime (`python3.14`), the determinism checks and development are pinned to one exact 3.14.x. CI therefore tests the floor and the pin on every pull request, runs 3.13 weekly, and observes 3.15 weekly as the next pin.

| Leg | Where | Why |
|---|---|---|
| **3.12 (floor)** | every pull request: `unit` (Linux), `layers`, `harness-new`, and the Linux `cli-install-smoke` floor leg (pipx on the system 3.12); the Windows floor leg (uv-managed 3.12) runs with the five-leg set (source changes, `master`, tags, nightly), as in [05 §12.4](05-cli.md#124-ci-install-smoke-test-and-nightly-live-run) | catches syntax and stdlib use newer than 3.12, pydantic forward-reference failures hidden by deferred annotations (3.14 and later), the UTF-8 default that arrives in 3.15, and proves the help-path gate with eager import semantics (mandatory) |
| **3.14.x (pin)** | every pull request: everything else (`types`, `unit`, determinism, coverage, `harness-new`, install smoke x3/5, `image`, `lambda-zip`, `build`) | the deployed interpreter; determinism is defined on it |
| 3.13 | weekly in `scheduled.yml`: `unit` on Linux only | not per pull request: 3.13 behaves like 3.12 for annotations and encoding, so the floor and the pin bracket its behaviour; a weekly run catches a stdlib or dependency regression on a version riders may still use |
| **3.15.x ("next")** | weekly in `scheduled.yml`, non-blocking (its failure opens or updates the deduplicated issue and never gates a merge): the pin job set on the latest 3.15.x (`unit` with determinism, `harness-new`, install smoke), plus a cp315 Lambda zip smoke-tested in `public.ecr.aws/lambda/python:3.15-arm64` | makes the pin-bump trigger observable; also the only leg where `__lazy_modules__` is active and the lazy-behaviour tests run |
| newest stable CPython (rider default; 3.16 when released) | nightly canary and a weekly `unit` leg | `uv tool install` picks the newest interpreter, so riders move to it without notice |

**Pin-bump trigger (3.14 to 3.15).** The deployment pin moves to 3.15 when all of the following hold: (1) CPython 3.15.4 or later is released; (2) `pydantic-core` and `boto3` list 3.15 in their PyPI classifiers; (3) a full CI run on 3.15 is green, including `harness-new`, the determinism tests and the Lambda smoke in `public.ecr.aws/lambda/python:3.15-arm64`, which the weekly "next" leg provides; (4) preferably, the move happens before the first PyPI release. The bump follows the pin-bump flow (D57): one reviewed pull request changes together `.python-version`, the CI pin, the Docker base tag and digest, the Lambda `Runtime` and `--python-version`, the zip wheel tags (cp314 to cp315) and the determinism baseline. The 3.14 leg then becomes a second non-floor leg, weekly, and `__lazy_modules__` becomes active in the deployed artefacts.

The wheel is built once (on the pin) and installed into every leg; no leg builds the project. `uv.lock` is resolved for the whole supported range so a single lock serves every leg.

---

## 3. Jobs: details and gates

### 3.1 `unit`, `layers`, startup Gate 1, and the install smoke

**`unit`** (the `determinism` and `crosscheck` steps below are steps of this job and therefore inside the `ci-pass` aggregate) runs the full suite on `ubuntu-24.04` with `-n auto` on **two interpreters, 3.12 (the floor) and the exact 3.14.x pin**, both required. The pin leg carries branch coverage (core gate 90%, adapters gate 85%, measured on Linux and uploaded as an artefact; `TYPE_CHECKING` and `__main__` blocks excluded) and the determinism tests (render A, B, A again in one process and from two threads, parametrised over `classic` and the fake template double; byte-identical per fixture within the one environment, which is the pin); the floor leg skips the determinism byte assertions by marker and instead runs with `-X warn_default_encoding -W error::EncodingWarning`. Both legs run the HTTP-versus-Lambda cross-check suite (`04-aws-lambda.md`, section 9). A reduced **platform** leg runs the platform-sensitive tests only (`tests/cli`, the filesystem store, `_fsutil`, `_userdirs`, packaging) on `macos-15`, `windows-2025` and `ubuntu-24.04-arm`; everything else is pure Python. Tests use `tmp_path` everywhere (no shared cache directory), Hypothesis runs a `ci` profile (`deadline=None`, fixed `max_examples`, `derandomize=True` on pull requests, random on the nightly), and wall-clock budget assertions are not used on shared runners (module-set checks and `-X importtime` thresholds with generous headroom replace them). Cross-environment and cross-version comparisons use `pdf_summary` and the cue sheet, never SHA-256 (zlib and zlib-ng differ between builds); `ci.yml` carries a comment saying so. The floor leg exists to catch what the pin hides: pydantic forward-reference failures (3.14 and later defer annotation evaluation, 3.12 and 3.13 do not), the UTF-8-by-default difference introduced in 3.15 (which the 3.14 pin does not exhibit), and any use of syntax or stdlib API newer than 3.12.

**`layers`** runs `lint-imports` and `tests/packaging` (the fast path's own part, without `roboviva.adapters.cli`, is `test_help_path.py`): subprocess tests that import `roboviva`, `roboviva.adapters.cli` and run the `--help` and `--version` code paths and assert the module sets of `05-cli.md` section 8.1, plus a positive test that merely importing `roboviva.api` through its lazy exports does not import `pydantic`.

**Startup Gate 1 (enforcing, deterministic, every OS).** `tests/support/startup_gate.py <console script>` (stdlib only; owned by `05-cli.md`, section 8.1, which holds the canonical allow-list and deny-list and is not copied here) runs inside `cli-install-smoke` on every leg, on both the 3.14 pin legs and the 3.12 floor legs. The module-set assertions are identical on both: it asserts true absence from `sys.modules` (on 3.14 `__lazy_modules__` is inert; on the 3.15 "next" leg a lazily bound but unreified module is absent from `sys.modules` and may appear in `sys.lazy_modules`, which is not a violation; because `__lazy_modules__` can only hide an import and never create one, a help-path regression is always visible on the 3.12 leg, which is therefore the authoritative one). It executes `PYTHONPROFILEIMPORTTIME=1 <console script> --help` and `--version`, parses the imported module names from stderr, and fails if a denied module appears or a module outside the allow-list is imported. The deny-list covers: pydantic and its siblings (`pydantic`, `pydantic_core`, `pydantic_settings`), ReportLab and Pillow, the TLS and HTTP client stack, `importlib.metadata`, the lazy core modules (`roboviva.api`, `contract`, `model`, `problem`, `settings`, `services`, `pipeline`, `sheet`, `renderers`, `templates`, `stores`, `net`, `providers.registry`, `providers.ridewithgps`), the server and cloud stacks (`fastapi`, `starlette`, `uvicorn`, `boto3`, `botocore`) and the other adapters. There is no separate startup job. Gates 2 and 3 are informational: median overhead of `--version` over `python -c pass` (target at most 30 ms, warning above 60 ms, never failing) and the top-10 cumulative `-X importtime` entries for a scripted render. Because pydantic and pydantic-settings are on the generate path, their import cost is reported there, not gated; the numbers are re-measured on the pinned 3.14.x.

### 3.2 `build`: build once, and the size gate

`build` runs once per commit (`SOURCE_DATE_EPOCH` = commit time) and produces `dist/roboviva-*.whl`, `dist/roboviva-*.tar.gz` and `SHA256SUMS`, building the wheel twice to check byte reproducibility. It runs `twine check dist/*` (metadata and README rendering), inspects the wheel (Liberation Sans and the symbol font present with their licence texts, no `legacy/`, no tests, no `.pyc`; `check_licenses.py --wheel` for the fonts, licence files, `THIRD_PARTY_NOTICES` and the licence expression), runs the **wheel-availability step** (`tools/check_wheel_availability.py`, 02 section 8.2: `uv pip compile --only-binary :all:` for every interpreter and platform, constrained to the locked versions, which blocks; the unconstrained newest-release comparison with a resolution that allows sdists only warns in `build` and fails in the scheduled weekly job, because it depends on PyPI and not on the pull request), builds the wheel from the sdist in a clean environment, and uploads `dist/` and `SHA256SUMS` as the single artefact every later job consumes (section 4).

**Wheel-size gate** (`tools/check_wheel_size.py`): the roboviva wheel must be at most **4 MB**. The ceiling is a single constant in the script, changed only in a reviewed pull request; there is no baseline file and no ratchet. The wheel holds the code, Liberation Sans (four faces, about 1.6 MB), the symbol font and licence texts; measured at about 1 MB (the faces are stored compressed). The compiled `pydantic-core` and Pillow wheels are separate distributions and are not part of this figure; they count against the Lambda unzipped gate (under 200 MB) and the image size, not the wheel gate.

### 3.3 `cli-install-smoke`: install smoke-test matrix

It installs the **built wheel** as a rider would, with uv provisioning the interpreter and only wheels allowed, on `{macos-15, macos-15-intel, ubuntu-24.04, ubuntu-24.04-arm, windows-2025}` with `--python 3.14`, plus **floor legs** that repeat the install, Gate 1 and offline render on Python 3.12: on `ubuntu-24.04` on every pull request, installing the wheel with `pipx` on the runner's system Python (Ubuntu 24.04 ships 3.12) with `--only-binary=:all:` (the pipx-on-Ubuntu rider), and on `windows-2025` with `uv tool install --python 3.12` together with the five-leg set (Windows because of the UTF-8-default difference). The legs and steps are owned by [05 §12.4](05-cli.md#124-ci-install-smoke-test-and-nightly-live-run). Pull requests that touch `src/**`, `pyproject.toml`, `uv.lock` or `tests/support/**` run all five legs; other pull requests run three (`macos-15`, `ubuntu-24.04`, `windows-2025`); `master`, tags and the nightly run all five. The two rarest rider platforms (Intel macOS, Linux arm64) therefore still run on every merge.

```yaml
cli-install-smoke:
  needs: build
  strategy:
    fail-fast: false
    matrix:                                                            # pin legs (3 or 5) plus floor legs, all decided in `changes`
      os: ${{ fromJSON(needs.changes.outputs.smoke_os) }}
      python: ['3.14']                                                 # an explicit dimension: an `include` that overrides it adds a NEW leg
      installer: ['uv']
      include: ${{ fromJSON(needs.changes.outputs.smoke_floor) }}      # [{os: ubuntu-24.04, python: '3.12', installer: pipx}] (+ windows-2025/uv on five-leg runs)
  runs-on: ${{ matrix.os }}
  steps:
    - uses: actions/checkout@<pinned-sha>
      with: { persist-credentials: false }
    - uses: actions/download-artifact@<pinned-sha>
    - uses: astral-sh/setup-uv@<pinned-sha>
      with: { enable-cache: false }
    - name: Clean install as a rider would (uv-managed Python, wheels only)
      if: matrix.installer == 'uv'
      shell: bash
      env: { UV_TOOL_DIR: "${{ runner.temp }}/tools", UV_TOOL_BIN_DIR: "${{ runner.temp }}/bin",
             UV_PYTHON_INSTALL_DIR: "${{ runner.temp }}/py", UV_CACHE_DIR: "${{ runner.temp }}/uvcache" }
      run: |
        uv tool install --managed-python --python ${{ matrix.python }} --no-build "$(ls dist/roboviva-*.whl)"
        echo "${{ runner.temp }}/bin" >> "$GITHUB_PATH"
    - name: Clean install with pipx on the system Python 3.12 (floor leg, Linux)
      if: matrix.installer == 'pipx'
      run: |
        /usr/bin/python3 -c 'import sys; assert sys.version_info[:2] == (3, 12)'
        pipx install --python /usr/bin/python3 --pip-args='--only-binary=:all: --no-cache-dir' "$(ls dist/roboviva-*.whl)"
    - run: roboviva --version && roboviva --help
    - name: Startup Gate 1 (module allow-list and deny-list from 05 section 8.1)
      run: python3 tests/support/startup_gate.py "$(command -v roboviva)"
    - shell: bash
      run: set +e; roboviva abc; test $? -eq 2                  # usage error exits 2, no traceback
    - name: Compiled dependencies resolved as wheels on this platform
      run: python3 tests/support/check_wheels.py                # pydantic_core and PIL import from the tool environment
    - name: Offline render through the shim (fonts, ReportLab, Pillow, pydantic-core on this platform)
      shell: bash
      env: { PYTHONPATH: "tests/support/cli_shim${{ runner.os == 'Windows' && ';' || ':' }}tests/support",
             ROBOVIVA_TEST_HTTP_SCRIPT: tests/support/scripts/greek_route.json }
      run: |
        roboviva 56811933
        python3 tests/support/check_pdf.py 56811933.pdf          # %PDF- header, page count, text layer holds the Greek route name
        roboviva 56811933 -o - > piped.pdf && cmp piped.pdf 56811933.pdf
    - if: matrix.python == '3.14'                               # pin legs only (05 §12.4 step 7)
      shell: bash
      run: uvx --from "$(ls dist/roboviva-*.whl)" roboviva --version
```

`--no-build` makes "wheels only" a tested guarantee, including for `pydantic-core` and Pillow on all five CLI targets; `--managed-python` proves the install works with no suitable Python present; the render uses the Greek approval route 56811933 (the bundled fonts cover Greek; there is no CJK coverage, so a Japanese route would prove nothing about fonts) and checks structure, never a hash across platforms. The shim fails loudly (a sentinel on stderr) if `ROBOVIVA_TEST_*` is set but the shim was not loaded, so a missing shim can never reach the real network. The console script is located next to `sys.executable` in the harness and test suites, not through `PATH`. After the Intel macOS runner is retired, that leg runs under Rosetta on arm64 with an x86_64 uv-managed Python. The Lambda's `--only-binary :all:` installs prove the same wheels for Linux aarch64 and x86_64.

---

## 4. Build once, promote

The published artefact is the tested artefact.

| Artefact | Source |
|---|---|
| Wheel and sdist | built once by `build` and uploaded with `SHA256SUMS` |
| `harness-new`, `cli-install-smoke` | `uv pip install dist/roboviva-*.whl` (never `src/`) |
| Container image | third-party dependencies from `uv.lock` (`uv sync --frozen --no-install-project`), then `uv pip install --no-deps` of the wheel from the `build` artefact (`03-http-service.md`, section 5) |
| Lambda zip | hash-pinned dependency wheels from the lockfile for the Lambda platform plus the same wheel installed `--no-deps` (`04-aws-lambda.md`, section 6) |
| Release | **does not rebuild**: `release.yml` calls `ci.yml` as a reusable workflow for the tagged commit and publishes the artefacts of that very run (wheel, sdist, zips, `docs/openapi-v1.json`, `SHA256SUMS`, images by digest) |

Every artefact carries build provenance (`actions/attest-build-provenance`), verifiable with `gh attestation verify`.

---

## 5. Lambda zip jobs (`lambda-zip`)

Runs when `src/**`, `deploy/aws/**` or `uv.lock` change, on a native arm64 runner; the x86_64 zip is built on tags and nightly (it is not deployed by default).

1. `make build/lambda-$ARCH.zip` with `WHEEL` pointing at the downloaded wheel: `uv export --frozen` with hashes, `uv pip install --python-platform {aarch64,x86_64}-manylinux_2_28 --only-binary :all: --require-hashes --no-deps --no-compile`, the wheel, deterministic `compileall --invalidation-mode unchecked-hash`, deterministic zip (`04-aws-lambda.md`, section 6).
2. **Reproducibility**: build twice in separate directories; fail unless the SHA-256 digests are equal; record the digest.
3. **Size gate**: the unzipped size must stay under 200 MB (the platform limit is 250 MB). The figure includes the compiled pydantic stack, Pillow, boto3/botocore and Liberation Sans.
4. **Smoke test** in `public.ecr.aws/lambda/python:3.14-<arch>` on a native runner: import the handler, `preload()`, render a fixture route, and compare the cue sheet and `pdf_summary` with the host's (never the PDF SHA-256); confirm `pydantic_core` and `PIL` import from the unpacked zip; invoke the handler with a recorded event against in-process moto.
5. When both architectures are built, assert that both zips produce the same `pdf_summary`.
6. Upload the zip, the digest and `SHA256SUMS`; tag builds attach them to the release.

`sam-lint` validates the template with `cfn-lint` (its runtime enumeration tracks AWS) and `sam validate --lint`, and runs when `deploy/aws/**` changes. The real integration test of the template and its IAM is the automatic staging deployment (section 11).

---

## 6. Container image jobs (`image`)

1. **Static checks**: `hadolint`; a script that fails if any `FROM` or `COPY --from` lacks `@sha256:` (the Dockerfile uses literal `FROM` lines, `03-http-service.md`, section 5).
2. **Native builds**: one build per architecture on native runners (`ubuntu-24.04` for amd64, `ubuntu-24.04-arm` for arm64), no emulation, with `cache-from`/`cache-to type=gha`. Pull-request builds load the image locally (`type=docker`) and push nothing; builds of `master` and tags push each architecture **by digest** to GHCR (`ghcr.io/<owner>/roboviva`, public package linked to the repository by the OCI source label).
3. **Run checks** (the same on both architectures): start with `--read-only --tmpfs /tmp` and a cache volume as uid 10001; `deploy/smoke.sh http://127.0.0.1:8080` (section 8.1); `/etc/ssl/certs/ca-certificates.crt` exists and `import truststore` works; `id -u` is not 0; no compiler or `uv` binary in the runtime image; zero-configuration startup with the admin endpoints answering 404; `docker stop` exits 0 within 30 seconds (graceful shutdown).
4. **Scan**: Trivy image and Dockerfile-configuration scan. On pull requests it is informational (SARIF upload to code scanning); it blocks only the release job and the scheduled run (section 7.1). Ignore-file entries carry an expiry date and a justification.
5. **Publish** (`image-publish`, `master` and tags): merge the per-architecture digests into a multi-architecture manifest with `docker buildx imagetools create`; tags `X.Y.Z`, `X.Y` and `latest` (stable releases only), plus `sha-<short>` for builds deployed to staging; `X.Y.Z` is never overwritten; deployment is by digest. Provenance and an SBOM come from buildx (`provenance: mode=max`, `sbom: true`) and `actions/attest-build-provenance` with `push-to-registry: true`; consumers verify with `gh attestation verify oci://ghcr.io/<owner>/roboviva@sha256:... --owner <owner>`. There is no cosign: the platform attestation is the single signing mechanism.

If the chosen host needs only amd64, the arm64 build can be dropped without touching anything else; it costs nothing on a public repository, so it stays by default.

---

## 7. Supply chain, scanning and licences

### 7.1 Vulnerability scanning (rationalised)

| Tool | When | Blocking? |
|---|---|---|
| `pip-audit` on `uv export --frozen --all-extras --no-emit-project` with hashes | pull requests that change `pyproject.toml`, `uv.lock` or the Dockerfile; daily on `master`; release | yes on those pull requests and on release; the daily run opens or updates one issue |
| Trivy image and Dockerfile configuration scan | informational on pull requests; blocking on release; daily scan of the **published** `latest` image | release and scheduled only |
| `dependency-review-action` (diff of the lock: new vulnerabilities, denied licences) | pull requests that change the lock | yes |
| CodeQL default setup (Python and `actions`), secret scanning with push protection, Dependabot alerts and security updates | repository settings, no workflow | alerts |
| `zizmor`, `actionlint` | `workflows-lint` | yes |
| ruff `S` rules (bandit-equivalent) | `lint` | yes |

A new advisory published against an unchanged lock or an unchanged base image must not turn an unrelated pull request red, hence the split by trigger. Scanner actions are pinned by SHA and their releases verified before adoption (scanner actions are a high-value supply-chain target); running a verified release binary is the alternative. **Dropped** as redundant for a single maintainer: OSV-Scanner (duplicates `pip-audit` and Dependabot alerts), Trivy filesystem scan of the zip (the zip holds only the exported wheels, covered by `pip-audit`), a separate SBOM generator (buildx produces the image SBOM; the lockfile is the wheel and zip SBOM), gitleaks (GitHub secret scanning and push protection are free and need no workflow), keyless cosign, and `pip-licenses` (one tool, `check_licenses.py`, covers dependencies and fonts). OpenSSF Scorecard is optional after cutover.

### 7.2 Dependency updates

Dependabot (zero install, native `uv`, `github-actions` and `docker` ecosystems):

```yaml
# .github/dependabot.yml
version: 2
updates:
  - package-ecosystem: uv
    directory: /
    schedule: {interval: weekly}
    cooldown: {default-days: 3}                 # let yanked releases surface first
    groups: {python-minor-patch: {update-types: [minor, patch]}}
  - package-ecosystem: github-actions
    directory: /
    schedule: {interval: weekly}
    groups: {actions: {patterns: ["*"]}}
  - package-ecosystem: docker
    directory: /deploy/docker
    schedule: {interval: weekly}
  - package-ecosystem: docker                    # oracle base image, pinned by digest
    directory: /harness/oracle
    schedule: {interval: monthly}
```

Dependency pull requests run the full job set and are reviewed like any other (section 9). A bump that changes `docs/openapi-v1.json` or `docs/schemas/*.json` fails `schemas`, which is the intended signal. Python patch bumps: Dependabot's docker updater bumps the digest of the `python:3.14-slim-trixie` base image (it cannot edit `.python-version`, which no Dependabot ecosystem covers); `check_python_pin.py` then fails until `.python-version` carries the same patch, so the bump lands as one pull request that also re-runs the determinism test on the new patch. The managed Lambda runtime patch is AWS-controlled and not pinned.

### 7.3 Repository settings (documented, applied by the maintainer)

Rulesets, "only actions pinned to a full commit SHA", secret scanning and push protection, Dependabot security updates, CodeQL default setup, private vulnerability reporting (`SECURITY.md`), and a tag ruleset on `v*` (only administrators may create such tags, because a tag triggers publishing).

### 7.4 Licence checks

`tools/check_licenses.py` evaluates every runtime dependency in the lock and every bundled font against an allow-list compatible with AGPL-3.0, and fails on unknown or incompatible licences. Allowed: MIT, BSD-2/3, Apache-2.0, ISC, HPND and MIT-CMU, PSF-2.0, MPL-2.0 (data files only), SIL OFL-1.1 (fonts only). Expected runtime set: `reportlab` (BSD), `pillow` (HPND), `charset-normalizer` (MIT), `pydantic`, `pydantic-core`, `pydantic-settings`, `annotated-types`, `typing-inspection` (MIT), `typing-extensions` (PSF-2.0), `python-dotenv` (BSD-3, installed by pydantic-settings, never imported), `truststore` (MIT), `fastapi` (MIT), `starlette` (BSD), `uvicorn` (BSD), `h11` (MIT), `boto3` and `botocore` (Apache-2.0). Fonts: Liberation Sans 2.x (OFL-1.1) and the five-glyph symbol font (OFL-1.1 as a whole file, derived from Noto Sans Symbols 2; three of its outlines are our own and also CC0). A package outside that list that a lock extra pulls in (for example `anyio`) passes when its licence is on the allow-list; the named ones must be present with their expected licence. The check reads installed metadata, so `repo-checks` syncs every extra and passes `--require-installed`. The wheel ships the AGPL text, the font licences and a `THIRD_PARTY_NOTICES` file. `dependency-review-action` complements it on lock changes. Each new dependency's licence is checked before it is added.

---

## 8. Smoke tests, monitoring and canaries

### 8.1 `deploy/smoke.sh BASE_URL`

One POSIX shell script (curl only) used by the image CI job against the local container, by the staging and production deploy jobs for both the container and the Lambda, and by the optional scheduled synthetic. It exits non-zero with a one-line reason on the first failure.

| Check | Expectation |
|---|---|
| `GET /api/v1/health` | 200, JSON body with `"status":"ok"` |
| `GET /api/v1/sheets` (no source) | 400 `application/problem+json` with code `invalid_request` |
| `GET /api/v1/sheets?source=abc` | 400 problem with code `invalid_source` |
| `GET /api/v1/sheets?template=classic&source=1` | 400 problem with code `invalid_request` (template selection is not offered) |
| `GET /no/such/path` under `/api/v1/` | 404 problem |
| `GET /api/v1/sheets?source=<known route>` (skipped when the environment variable `SMOKE_SOURCE` is empty) | 302, then following `Location` yields `Content-Type: application/pdf`, a body starting `%PDF-` and larger than 1 KB; a second identical request yields a PDF whose SHA-256 equals the first (the sheet is unchanged and served from the store; redirects need not be equal because presigned URLs differ per call) |

Against production the real-route check uses a cached route at most once per 15 minutes, to be polite to the upstream. The three negative checks need no upstream and no state, so they run everywhere.

### 8.2 Install canary and live fixtures

Never on pull requests; never required. Nightly: a clean `uv tool install` of the latest wheel (the `master` artefact until the first PyPI release, then the latest PyPI release, then both) on macOS, Linux and Windows with uv-managed Python and one real route fetch, which validates the http-to-https redirect, the `truststore` roots and the font path. Weekly: `pytest -m live` for fixture drift, one request per fixture with a clear `User-Agent`. On failure the workflow opens or updates **one** issue (label and dedupe search) after two consecutive failures, and closes it on the next success. `continue-on-error` is not used to hide failures.

### 8.3 Synthetic monitoring

Production is checked by `deploy/smoke.sh` on a schedule. A GitHub schedule is imprecise and subject to the 60-day rule, so an external uptime monitor is preferred if one exists; `synthetic.yml` (hourly, issue on two consecutive failures) is the fallback and is optional.

### 8.4 Load and performance

No pull-request gate on performance (shared runners are noisy). A manual `perf.yml` runs `k6` or `hey` against the container with the scripted upstream and records p50 and p95 render time for the 120-cue route as an informational artefact; a nightly `pytest-benchmark` render benchmark is reported, not gated.

---

## 9. Process rule: code-reviewer evidence on every pull request

The project rule is that **every pull request is reviewed by the `code-reviewer` agent before merge, and its findings are addressed or recorded as not applicable**. The agent is a local Claude Code subagent; GitHub cannot call it or verify that it ran. What the pipeline enforces is therefore **attestation by the maintainer with an audit trail**, not verification, and this document says so plainly. GitHub also forbids approving one's own pull request, so "require one approval" cannot work with one maintainer; the ruleset binds administrators instead.

### 9.1 Mechanism

1. `.github/pull_request_template.md` has a mandatory section:

   ```
   ## code-reviewer pass
   - [ ] Reviewed by the `code-reviewer` agent at commit: <short sha>
   - [ ] Findings: addressed / not applicable (list each with a reason below)
   ```
2. The maintainer posts the agent's summary as a pull-request comment containing the marker `<!-- code-reviewer: sha=<full head sha> -->`; `tools/post_review.sh` wraps `gh pr comment` and fills the marker from `git rev-parse HEAD`.
3. `review-evidence.yml` computes a **commit status** named `review-evidence` on the pull request's head commit. It triggers on `pull_request` (opened, synchronize, edited) and on `issue_comment` (created, edited). Because an `issue_comment` run executes on the default branch and its check runs do not attach to the pull request's head, the workflow does not produce a check run: it queries the pull request through the API and writes a commit status to the head SHA (`POST /repos/{repo}/statuses/{sha}`, `statuses: write`). It never checks out or executes pull-request code.

   ```yaml
   # .github/workflows/review-evidence.yml (core of the script)
   - run: |
       pr=$(gh api repos/$REPO/pulls/$PR)
       sha=$(jq -r .head.sha <<<"$pr"); body=$(jq -r .body <<<"$pr")
       ticked=$(grep -c '^- \[x\] Reviewed by the `code-reviewer` agent' <<<"$body" || true)
       found=$(gh api repos/$REPO/issues/$PR/comments --paginate \
         --jq "[.[] | select(.author_association==\"OWNER\" and (.body | contains(\"<!-- code-reviewer: sha=$sha -->\")))] | length")
       if [ "$ticked" -ge 1 ] && [ "$found" -ge 1 ]; then state=success; desc="code-reviewer evidence for $sha"
       else state=failure; desc="missing code-reviewer evidence for current head"; fi
       gh api repos/$REPO/statuses/$sha -f state=$state -f context=review-evidence -f description="$desc"
   ```
   A new push changes the head SHA, so the status is absent or failing until the review is repeated and a new marker comment is posted.
4. Rulesets on `master` and `next-gen` (the latter until cutover): pull request required; required status checks `ci-pass` and `review-evidence`; **administrators included** (no bypass); zero required approvals; force-push and deletion blocked. Pull requests opened by Dependabot are reviewed the same way.
5. Optional later: running the agent in CI for same-repository pull requests (needs an API key secret and a prompt-injection surface on forks; never with `pull_request_target`). Not adopted now.

The evidence is bound to the head SHA, requires the owner's comment (`author_association == OWNER`) and the ticked box, and is reproducible from the pull-request history. Whether the maintainer would rather have the agent executed in CI is an open decision (section 13).

### 9.2 Milestone exit criterion

Every milestone of `08-implementation-plan.md` ends with "code-reviewer pass recorded on the pull request (`review-evidence` green)" in addition to the harness criteria.

---

## 10. Harness and legacy oracle in CI

- `harness-new` installs the built wheel (with the `server` extra) into a uv venv and runs `cd harness && pytest`; only strict xfails from `harness/tests/divergences.py` may fail. The harness venv stays `pytest` plus `pypdf` plus the wheel.
- `harness-legacy` proves the harness itself (`--sut=legacy` must stay green) and `oracle verify` (goldens are reproducible, needs no network). It runs when `harness/**`, `legacy/**` or `.github/workflows/**` change and unconditionally on the weekly schedule, and is required through `ci-pass`. A pull request that edits `harness/tests/divergences.py`, `conftest.py` or `sut.py` can therefore not break the legacy run unnoticed.
- **Oracle image.** The legacy toolchain is a pinned `debian:bullseye-slim@sha256:...` base plus about 513 MB of archived Debian packages. `oracle-image.yml` builds it with `docker/build-push-action` (`cache-from`/`cache-to type=gha`) and pushes `ghcr.io/<owner>/roboviva-oracle:<sha256 of harness/oracle/** and legacy/**>`. `harness-legacy` pulls that tag (`ROBOVIVA_ORACLE_IMAGE` is already honoured by `run.sh`), building locally only if it is absent (fork pull requests). A pull takes one to two minutes; the harness run itself about 30 seconds.
- **Goldens are never re-recorded in a normal pull request.** A corpus or golden change uses the manual `regen-goldens.yml`; `golden-guard` fails any pull request touching `harness/golden/**`, `harness/corpus/**` or `legacy/**` without the `golden regeneration` label. This implements the rule that a golden diff is a behaviour change and expected values are never written by hand.

---

## 11. Release and deployment pipeline

One tag `vX.Y.Z` is the single release trigger; one version flows to the wheel, the image and the Lambda zip. SemVer, `0.x` until cutover; pre-releases such as `v0.1.0-rc.1` map to PEP 440 (`0.1.0rc1`) and `release.yml` verifies tag, `pyproject.toml` and `_version.py` agree after that mapping.

Irreversible steps come last. PyPI uploads cannot be reused or deleted (yanking only hides a version); images, aliases and deployments are reversible.

| Step | Job | Environment and approval | Reversible |
|---|---|---|---|
| 1 | `verify`: tag equals the versions; the tagged commit is on `master`; call `ci.yml` as a reusable workflow in this run so artefacts come from the same run | none | yes |
| 2 | collect artefacts: wheel, sdist, both zips, `docs/openapi-v1.json`, `SHA256SUMS`; attest provenance; create a draft GitHub release | none | yes |
| 3 | `image-publish`: multi-architecture manifest to GHCR by digest, Trivy gate blocking, attest | none | tags re-pointable, digests immutable |
| 4 | `testpypi`: publish by trusted publishing, then run the TestPyPI install check owned by `05-cli.md` section 10.1: the SHA-256 of the TestPyPI wheel must equal the CI wheel, and a by-name install (`--index-url` TestPyPI, `--extra-index-url` PyPI) on three OSes must pass `--version`, Gate 1 and the offline render. First release and packaging-metadata changes only; skipped otherwise by input | `testpypi` | disposable |
| 5 | `deploy-aws` to staging (`04-aws-lambda.md`, section 11), smoke | `staging` | yes |
| 6 | manual approval, then `deploy-aws` and `deploy-http` to production, smoke | `prod` (required reviewer: the maintainer) | yes |
| 7 | `pypi`: publish by trusted publishing with PEP 740 attestations (`pypa/gh-action-pypi-publish`, `id-token: write` on this job only) | `pypi` (required reviewer) | **no** |
| 8 | publish the GitHub release with zips, `SHA256SUMS`, OpenAPI and notes copied from `CHANGELOG.md` | none | yes |

Environments are `staging`, `prod`, `testpypi` and `pypi`. With one maintainer the required-reviewer gate is a deliberate pause rather than separation of duties; "prevent self-review" is disabled on those environments or the pipeline could never proceed. A `dry_run` input runs the whole workflow against TestPyPI and the staging environment without publishing to production or PyPI.

Staging deploys automatically from `master` after green CI (image digest from the `master` build, zip from the same run). PyPI trusted publishers are configured for the repository, workflow file `release.yml` and the environment names above (first release through a pending publisher); whether the `roboviva` project name is available and owned is an open decision.

**Rollback**

| Deployment | Rollback | Time |
|---|---|---|
| PyPI | yank, publish a fixed patch; riders pin with `uv tool install roboviva==<previous>` | minutes; not instant for riders |
| Image / container host | redeploy the previous digest through `deploy-http.yml` (never retag `X.Y.Z`) | seconds to minutes |
| Lambda | CodeDeploy `AllAtOnce` with the pre-traffic hook (no gradual canary) rolls back automatically when the hook or an alarm fails; manual rollback is `aws lambda update-alias --name live --function-version <previous>` | seconds |

`docs/release.md` documents these and the yank policy.

---

## 12. Reproducibility rules

| Artefact | Rule |
|---|---|
| Python environment | `uv.lock` committed (resolved for `>=3.12`); `uv sync --locked` everywhere; exact `3.14.x` in `.python-version`; a stale lock fails CI |
| Wheel and sdist | built once by `uv_build` with `SOURCE_DATE_EPOCH`; wheel built twice and compared; content inspected |
| PDF output | ReportLab invariant mode; no timestamps or random ids; byte-identical **within one environment** (same lockfile, same CPython patch and zlib), checked by the determinism tests on the 3.14 pin over `classic` and the fake template. The same inputs have been observed to give identical bytes across 3.12 to 3.15 with one zlib build, but zlib differs between uv-managed builds, the Debian image and Amazon Linux (and Windows builds use zlib-ng from 3.14), so cross-version and cross-environment checks compare the cue sheet and `pdf_summary` only. Across environments only the cue sheet and `pdf_summary` are compared. |
| Docker image | base and uv pinned by digest in literal `FROM` lines; dependencies from the lockfile; the project is the tested wheel; reproducibility is by pinned inputs plus attested digest, not by bit-identical layers |
| Lambda zip | hash-pinned wheels for the Lambda platform, the tested wheel, deterministic bytecode, sorted entries, fixed timestamps and modes; two builds must hash equal |
| CI | actions pinned by SHA; no floating tags; runners pinned |

---

## 13. Decisions parameterised for change

These are provisional defaults adopted without a human decision. Each is isolated so it can change without restructuring. They are listed in `09-open-questions.md` with their alternatives.

| Decision | Provisional default | Where it changes |
|---|---|---|
| HTTP hosting target | host-agnostic; reference target is a VPS with Docker Compose and Caddy | the body of `deploy-http.yml` only; interface fixed in `03-http-service.md`, section 6 |
| Canonical public `/api/v1` URL when both the container and the Lambda serve it | undecided; both stay deployed (the brief makes them equally important) | DNS and documentation; no code |
| Repository visibility | public (AGPL) | runner cost assumptions in section 2.6; no workflow change |
| code-reviewer evidence | maintainer attestation (template box, owner comment keyed to the head SHA, `review-evidence` status, ruleset binding administrators) | `review-evidence.yml` and the ruleset; executing the agent in CI would replace the comment check |
| AWS environments | `staging` and `prod`, one account, separate stacks, alias flip with pre-traffic smoke, no gradual canary | `params/*.json`, `AWS_DEPLOY_ROLE_ARN` per environment; a second account changes variables only |
| PyPI | SemVer `0.x` until cutover; TestPyPI first release only; PyPI is the last step behind a manual gate; project-name ownership unconfirmed | `release.yml` inputs |
| Image registry and signing | GHCR with GitHub artifact attestations, no cosign, native multi-architecture | `image-publish` |
| Alert destination | SNS e-mail for alarms; GitHub issues for CI and synthetic failures | `AlarmEmail` parameter, issue step in `scheduled.yml` |
| Cost guardrails | production `ReservedConcurrency` 10; AWS Budgets alert at USD 20 per month | `params/prod.json`, `bootstrap.yaml` parameter |
| Python versions | library floor 3.12; service, Lambda, determinism and development pinned to an exact 3.14.x (H9); weekly 3.13 leg and weekly non-blocking 3.15 "next" leg | `requires-python`, ruff and mypy targets, `.python-version`, the Dockerfile base tag, the Lambda `Runtime` and `--python-version`; raising the floor later is a one-line change plus dropping the floor leg |

Deliberately simpler choices, with reasons (D49): the GitHub environments are four (`staging`, `prod`, `testpypi`, `pypi`), because the container and the Lambda share `prod` and a separate `release` environment adds a gate without adding control; the pre-traffic hook is a ~25-line inline function because a gradual canary window on a low-traffic service sees no invocations; `DeletionPolicy` stays `Retain` and is not parameterised (CloudFormation accepts a conditional there only under the `AWS::LanguageExtensions` transform, which is unnecessary because staging is a long-lived stack that is never torn down); the container deployment accepts a few seconds of downtime instead of a blue-green swap (a consequence of the single-replica volume constraint), smokes after deploy and rolls back by redeploying the previous digest; `crosscheck` and `determinism` are steps inside `unit`, not separate jobs; the synthetic check prefers an external monitor to a 15-minute GitHub schedule; and the required `review-evidence` result is a commit status, not a check run, because an `issue_comment` workflow's check run does not attach to the pull request.

---

## 14. Security controls summary

| Threat | Control | Specified in | Verified by |
|---|---|---|---|
| SSRF through `source` | No fetching of arbitrary user URLs. The registry accepts `http`, `https` and scheme-less forms of allow-listed provider hosts only and rebuilds the fetch URL from the numeric id; the `HttpClient` does not follow redirects off an allow-listed host | `02`, `03` section 3.8 | hostile and valid source tables in core, HTTP and cross-check suites, with a scripted client that fails if called |
| Input validation | One parser (`Request.from_params`) and pydantic models for every request, result and error; unknown, repeated and empty parameters (including `template`) rejected; legacy paths use an int converter; no adapter-side rules | `02`, `03` | unit, contract and `ErrorCode` enumeration tests |
| Markup injection | User text escaped before formatting (ordering is the injection boundary); a pure markup rewrite for glyphs; PDF `/Title` from the plain route name | `02` | `test_user_text_cannot_inject_markup`, identity tests of the rewrite |
| Outbound abuse and hangs | Per-socket timeout (5 s), attempts (3), total wall-clock budget (20 s), response-size cap, TLS through `truststore`; no subprocesses in the request path | `02` | scripted-client tests, nightly canary |
| Request abuse | Request, header and query limits on the HTTP app; GET-only API; edge throttling; process-count load control | `03` section 3.8 | middleware tests |
| Admin surface | Disabled by default; when enabled a `SecretStr` token of at least 32 characters as `Authorization: Bearer`, constant-time comparison, 401 without detail, never in query or cookies, never on Lambda, no CORS | `03` section 3.5 | auth tests (disabled, missing, wrong, correct) |
| Information disclosure | Clients see only `RobovivaError.message`; `detail` is logs-only; `Problem` bodies carry no request data; invalid blob keys answer 404; no `Server` header | `03` section 4.6 | cross-check byte equality of problem bodies |
| Path traversal | `validate_key` in every store plus a resolved-path check under the store root | `02` | store contract and traversal tests |
| Secrets | Environment-only configuration; `SecretStr` for the admin token and the optional API key (masked in `repr` and `model_dump`, never logged); no secrets in code, image or zip; secret scanning with push protection; no long-lived cloud keys (OIDC only) | `02`, `03`, this file | `repr` tests, platform secret scanning |
| Container compromise | Non-root uid, slim base pinned by digest, no build tools in the runtime image, read-only filesystem supported | `03` section 5 | image run checks |
| Lambda privilege | Least-privilege role, no delete, bucket never public, TLS-only policy, short-lived key-scoped presigned URLs; per-environment deploy roles with OIDC subject conditions and a permissions boundary | `04` sections 7 and 11 | `cfn-lint`, staging deployment |
| Dependency vulnerabilities | Hash-pinned lock, `pip-audit` on lock changes and daily, `dependency-review`, CodeQL, Trivy on the image, Dependabot | section 7 | `supply-chain`, scheduled runs |
| Supply-chain tampering | Actions pinned by SHA with a repository policy, OIDC publishing, build provenance attestations on every artefact, hash-checked installs, build-once promotion, reproducible zip | sections 4, 5, 6 | `build`, `lambda-zip`, `image` |
| Process integrity | Every pull request reviewed by the `code-reviewer` agent, evidenced and bound to the head SHA; rulesets bind administrators; golden changes need a label | section 9 | `review-evidence`, `golden-guard` |
| Licence compliance | AGPL-3.0 headers on every source file; allow-listed dependency and font licences; notices shipped | section 7.4 | `repo-checks`, `dependency-review` |
| Host-header influence | Redirects are `no-cache`; `ROBOVIVA_PUBLIC_BASE_URL` must be set in production | `03` section 3.8 | `Location` construction tests |
| Resource exhaustion | One render at a time per process (render lock), bounded thread pool, Lambda reserved concurrency and API throttling, S3 lifecycle, budget alert | `02`, `03`, `04` | hardening milestone load test |

Known gaps, stated plainly: there is no in-app rate limiter (edge only); the filesystem cache has no automatic eviction (operational cleanup and the admin purge only); the admin HTML links cannot be used from a browser because only the Bearer header is accepted; and the code-reviewer rule is self-attested, not machine-verified.
