# 08 — Implementation plan

This is the single delivery plan. The component documents ([02](02-core-library.md), [03](03-http-service.md), [04](04-aws-lambda.md), [05](05-cli.md), [07](07-build-ci-and-security.md)) specify *what* is built; this file says *when*. [05 §13](05-cli.md#13-implementation-milestones) maps the CLI scope onto M11–M15. CI jobs are cited by name from [07 §2.3](07-build-ci-and-security.md#23-ciyml-job-graph-and-the-aggregator). Divergence entries are in [06 §4](06-testing-and-parity.md#4-known_divergencesmd-entries-to-add-draft-text).

## Rules for every milestone

- A milestone is one or a few small, reviewable PRs.
- **Every PR** passes `ci-pass` and has a code-reviewer pass recorded: the `review-evidence` status is green, and each finding is addressed or recorded as not applicable ([07 §9](07-build-ci-and-security.md#9-process-rule-code-reviewer-evidence-on-every-pull-request), H8, D51).
- `cd harness && pytest` stays **at least as green as before**. A newly failing harness test must be a strict xfail listed in `harness/tests/divergences.py` (applied only under `--sut=new`), with its `KNOWN_DIVERGENCES.md` entry in the same PR. `--sut=legacy` stays green.
- The column "Exit" below lists only the milestone-specific criteria. The three rules above apply to every milestone in addition.

**Baseline:** `--sut=new` fails every test with `NotImplementedError`.

**Tracks:**

| Track | Owner | Milestones |
|---|---|---|
| **C** core | python-pro | M0 (shared), M1–M10 |
| **L** CLI | cli-developer | M11–M15 |
| **S** HTTP service | backend-developer | M16–M22 |
| **A** AWS Lambda | backend-developer | M23–M27 |
| **X** cross-cutting | all | M28 |

Milestones in different tracks run in parallel once their dependencies are met.

## Dependency graph

```
M0 ─► M1 ─► M2 ─┬─► M3 ─► M4 ─► M5 ─► M6 ─► M7 ─► M8 ─┬─► M10
                ├─► M9 (fs stores) ─────────────────────┤
M0,M2 ─► M11 ─► M12 ─► M13 ─► M14 (M4, M8) ─► M15 (M9)
M2 ─► M16 ─► M17 ─► M18 (M8, M9) ─► M19 ─► M20 ─► M21 (image) ─► M22 (deploy-http)
M2 ─► M23 (S3) ─► M24 (handler; M16, M8) ─► M25 (cross-check; M18) ─► M26 (zip) ─► M27 (SAM + deploy-aws)
all ─► M28 (release dry-run, hardening, cutover readiness)
```

## M0 — repository and process bootstrap (shared; python-pro with backend-developer)

| Scope | Files | Exit |
|---|---|---|
| Package skeleton and tooling | `pyproject.toml` (version `0.1.0.dev0`; `requires-python = ">=3.12"`, ruff `py312`, mypy `3.12` (H9); reportlab, pydantic, pydantic-settings, truststore; extras; `[project.scripts]`; uv_build; ruff, mypy with the pydantic plugin, import-linter as in [07 §1.1](07-build-ci-and-security.md#11-import-linter-contracts-and-ruff-bans)); `uv.lock` (resolved for 3.12 through the newest version CI tests, so one lock serves every leg); `.python-version` (exact 3.14.x); `tools/check_python_pin.py`; `tools/check_lazy_modules.py`; `src/roboviva/{__init__,_version,_fsutil,_userdirs,__main__}.py`; `py.typed`; `tools/check_headers.py` | `_version` equals pyproject; `atomic_write` and `user_cache_dir` unit tests green |
| CI bootstrap | `.github/workflows/ci.yml` skeleton with the Python matrix of 07 §2.7 (3.12 floor and 3.14 pin on every PR; weekly 3.13 and non-blocking 3.15 "next" legs in `scheduled.yml`): `changes`, `lint`, `types`, `workflows-lint`, `repo-checks`, `layers`, `unit`, `build`, `harness-new`, `harness-legacy`, `docs` and the **`ci-pass` aggregator**; `review-evidence.yml`; `.github/pull_request_template.md` (code-reviewer section); `.github/dependabot.yml`; `tools/post_review.sh`; `SECURITY.md` | `ci-pass` and `review-evidence` run on the bootstrap PR itself |
| Repository settings | Rulesets on `master` and `next-gen` (required: `ci-pass`, `review-evidence`; administrators included; no force-push), tag ruleset for `v*`, SHA-pinned actions policy, CodeQL default setup, secret scanning with push protection, applied by the maintainer and documented in 07 §7.3 | Ruleset blocks a PR without review evidence |
| Oracle in CI | `oracle-image.yml` (content-addressed image on GHCR), `regen-goldens.yml`; `harness.yml` retired | `harness-legacy` green from the pulled image |
| Harness loader | `harness/tests/sut.py` loader, `new_backend.py` skeleton, empty `divergences.py` and its `conftest.py` hook | `ping` passes; the hook is inert under `--sut=legacy` |

## Core track (C)

| M | Scope | Main files | Tests | Exit | Depends on |
|---|---|---|---|---|---|
| M1 | Model and colours (pydantic) | `_base.py`, `model/{enums,entry,route,text}.py`, `pipeline/colors.py` | dump shape equals the harness dicts; string id raises `TypeError` (not wrapped); `id=None` | `enums`, `entry_repr`, `route_repr`, `color_from_instruction` green | M0 |
| M2 | **Contract walking skeleton** (after this, the adapters can start) | `contract.py` (`Request` with `template`, `Result` with `TemplateRef`), `errors.py` (pydantic-free) and `problem.py` (`Problem`), `settings.py` (`SettingsBase`, `load_settings`), `events.py`, `ports.py`, `services.py`, `net/__init__.py`, `providers/{hints,base,registry}.py`, `renderers/{base,registry}.py`, `templates/{base,registry}.py` (no built-in yet), `stores/{keys,memory}.py`, `api.py` against fakes; `tests/support/roboviva_testing/` (ScriptedHttpClient, FakeProvider, **FakeTemplate**, FakeRenderer, CountingRenderer, FailingRenderer, CrashingRenderer, contract mixins); network guard in `tests/conftest.py`; `docs/schemas/` with `tools/gen_schemas.py` | contract suites; `from_params` rejects `template`, unknown, duplicate and empty parameters; `ERROR_TABLE` is exhaustive; `KeyboardInterrupt` propagates; one combined `ConfigurationError`; `import roboviva` loads no pydantic on 3.12 and 3.14 (and on the 3.15 "next" leg); pydantic forward references resolve on 3.12; FakeTemplate key and fingerprint tests | no harness change; `schemas` job green | M1 |
| M3 | RideWithGPS text rules | `providers/ridewithgps/rules.py` | per-rule unit tests | `strings/*`, `entry_from_rwgps`, `modifier_for` green; `quick_threshold_mi` strict xfail with its entry | M2 |
| M4 | RideWithGPS fetch | `providers/ridewithgps/{source,provider,parse}.py`, `providers/_http.py`, `net/urllib_client.py`; harness `fetch_json` op and error shim | loopback urllib client (timeouts, budget, redirects keep `If-None-Match`, off-host refused, size cap); SSRF source table; `invalid_source` message from hints (D44) | `fetch_json`, `parse_json`, URL/header/timeout pins green; H3 500-blame strict xfails; CSV removal entry | M3 |
| M5 | `[start]`/`[end]` | `pipeline/{start_end,finalize}.py` | faithful port first, then the two fixes in separate commits | corpus green except the two strict xfails | M4 |
| M6 | **Template layer and `classic`** | `templates/classic.py` (the only home of legacy geometry and style literals); template validation | `Template` validators; registry (call-time `_BUILTIN`, duplicate rejection, unknown id is `invalid_request`); medium mismatch | `classic` validates; FakeTemplate registered end to end with the memory renderer | M2 |
| M7 | Cue sheet built from the template | `sheet/{model,markup,rows,builder}.py`: `build_sheet(route, template=CLASSIC)` with no style literals; `CueSheet.template` excluded from the dump | markup injection boundary; builder consumption table (each FakeTemplate field changes only its CueSheet fields); float-vs-int page-size guard | `markup/*`, `cue_row`, `cue_sheet` and all 11 approval sheet goldens green **through `classic`** | M5, M6 |
| M8 | PDF renderer and lazy loading | `renderers/pdf/*` (light `__init__`, `render()` imports the engine; reads style from `sheet.template`; Liberation Sans plus the symbol font), eager `api.preload()` (D55), render lock; `__lazy_modules__` in `api.py` for the sheet builder and pipeline (D58); `tools/check_wheel_size.py` (fixed 4 MB, D41) | `to_reportlab` identity; A-B-A and two-thread byte identity over `classic` and FakeTemplate on the pin; FakeTemplate PDF is A4 with one column; cache hit loads no ReportLab (all legs) and no sheet code (weekly 3.15 "next" leg only) | `render_pdf` and the approval PDF tier green; strict xfails for caret, non-Latin and double render with their entries | M7 |
| M9 | Filesystem stores | `stores/filesystem.py` | contract mixins; crash between blob and sidecar; multiprocess writers; traversal; unwritable root | adapters can wire state | M2 |
| M10 | Packaging hardening | `tests/packaging/*` (module sets: no pydantic on the help path, pydantic present after `generate` access), wheel availability step, licence allow-list (pydantic stack), `docs/architecture.md`, `docs/extending.md` (provider, template, medium), `docs/errors.md` | import-time and wheel contents | all core jobs required in `ci-pass` | M8, M9 |

## CLI track (L)

| M | Scope | Exit | Depends on |
|---|---|---|---|
| M11 | Parser and fast path: `adapters/cli/{__init__,_args}.py` (`color` behind a 3.14 guard, D53); `tests/support/startup_gate.py`; `cli-install-smoke` (3 or 5 pin legs, D47, plus the floor legs, D56) with Gate 1 | Gate 1 green on the 3.12 and 3.14 legs; `--template` is a usage error | M0, M2 (`errors`, `providers.hints`) |
| M12 | Output handling: `_output.py` (plan, H4 overwrite, symlink replaced, Windows lock, BrokenPipe) | unit tests green on three OS families | M11 |
| M13 | `main()`, `_run.py`, reporting; `PYDANTIC_DISABLE_PLUGINS` setdefault (D43) | in-process tests; exit code = `exc.info.exit_code`; Ctrl-C exits 130 | M12, M2 |
| M14 | Subprocess suite, harness `cli` op, CLI rows in `divergences.py` and their entries; offline render of the Greek route in the smoke job | `test_cli.py`: 1 pass, 15 strict xfails; legacy green | M13, M4, M8 |
| M15 | `--cache`, README install section, `docs/cli.md`, nightly install canary | cache tests green | M14, M9 |

## HTTP service track (S)

| M | Scope | Exit | Depends on |
|---|---|---|---|
| M16 | `adapters/v1.py` (route table, `Problem` responses via `ERROR_TABLE`, HEAD/404/405), `adapters/_log.py` | status equals `ERROR_TABLE` for every `ErrorCode` | M2 |
| M17 | App skeleton: `http/{app,settings,routes_v1,middleware,openapi}.py`, `/healthz`, `docs/openapi-v1.json` from the core models | OpenAPI sync and `schemas` job green; no `template` parameter in the document | M16 |
| M18 | v1 end to end with the core filesystem stores; absolute `Location` | SSRF tables; `?template=` gives 400; 302 and pdf 200/304; `storage_failed` 503 | M17, M8, M9 |
| M19 | Legacy endpoints, stdlib ASGI driver, harness `http` op | non-rendering and passing scenarios green; render-count scenarios strict-xfail only under "pdflatex twice"; H3 scenario xfails | M18 |
| M20 | Admin endpoints (bearer token) | all `test_http_endpoints.py` green or strict-xfail with entries | M19 |
| M21 | Image from the tested wheel: Dockerfile (digest-pinned literal `FROM`, `PYDANTIC_DISABLE_PLUGINS`), `image` job (native amd64 and arm64, run checks, Trivy), `deploy/smoke.sh` against the local container | `image` green | M20 |
| M22 | Container delivery: `deploy-http.yml` with the fixed interface ([03 §6](03-http-service.md#6-hosting-and-deployment-of-the-container)) and the reference target body (provisional, Q1); staging deploy from `master` | staging deploy plus `smoke.sh` green; rollback by previous digest exercised once | M21 |

## Lambda track (A)

| M | Scope | Exit | Depends on |
|---|---|---|---|
| M23 | `adapters/s3_store.py` (`S3Cache`, `S3BlobStore`) | moto contract mixins green | M2 |
| M24 | Handler (`load_settings`, `preload` at init, plugins disabled) and recorded events | handler fuzz and event tests green; `?template=` gives 400 | M23, M16, M8 |
| M25 | Cross-check suite as a step of `unit` | HTTP and Lambda answers equal for every case | M24, M18 |
| M26 | Zip from the tested wheel, deterministic `.pyc`, twice-build digest, smoke in the Lambda image | `lambda-zip` green (arm64 on PRs; x86_64 on tags and nightly) | M24 |
| M27 | SAM template (alias, pre-traffic hook, alarms, parameter files), `deploy/aws/bootstrap.yaml`, `deploy-aws.yml`; staging stack auto-deployed from `master` | `sam-lint` green; staging deploy, hook and `smoke.sh` green; alias rollback exercised once | M26 |

## Cross-cutting (X)

| M | Scope | Exit | Depends on |
|---|---|---|---|
| M28 | Release and readiness: `release.yml` exercised with `dry_run` (TestPyPI plus staging, the D48 SHA check, no prod, no PyPI); `scheduled.yml` (supply chain, weekly legacy run, nightly canary, re-enable on push); optional `synthetic.yml`/`perf.yml`; coverage gates (90% core, 85% adapters); `docs/release.md` (rollback and yank policy); final `KNOWN_DIVERGENCES.md` review; `check_docs.py` | dry run green end to end; every strict xfail maps to one entry; open questions in [09](09-open-questions.md) answered or explicitly deferred before the first real tag | all |

## Python pin bumps (recurring, after M0)

The pin is an exact 3.14.x (H9). A patch bump is a routine PR (D57):

1. Dependabot or the maintainer opens one PR that changes `.python-version`, the CI pin and the Docker base-image digest (`python:3.14-slim-trixie@sha256:...`) together.
2. CI reruns `check_python_pin.py` (the minors agree across `.python-version`, Dockerfile, Lambda `Runtime` and `--python-version`), the determinism tests on the new patch, `harness-new`, `image`, `lambda-zip` and the cold-start report.
3. The PR gets a code-reviewer pass like any other.
4. The Lambda patch is AWS-managed within `python3.14` (D54); nothing to bump there.
5. The pin legs of `cli-install-smoke` install on the latest 3.14.x ([05 §12.4](05-cli.md#124-ci-install-smoke-test-and-nightly-live-run)), so a new patch is exercised before the pin moves.

A **minor** bump (to 3.15) is not routine. It is a separate decision with its own trigger criteria, recorded in [09 §1.4](09-open-questions.md#14-future-decisions) and observed by the weekly 3.15 "next" leg ([07 §2.7](07-build-ci-and-security.md#27-python-version-matrix)). When the criteria hold, one reviewed PR moves `.python-version`, the CI pin, the Docker base tag and digest, the Lambda `Runtime` and `--python-version`, the zip wheel tags and the determinism baseline together, with bytecode recompiled.

The floor (3.12) is revisited before its end of life (2028-10-31, see [09 §3](09-open-questions.md#3-known-risks)).

## Expected strict xfails at completion

This is an index only; the authoritative list is `divergences.py` ([06](06-testing-and-parity.md)).

| Group | Divergence entries |
|---|---|
| Core | "pdflatex twice" (including rendering whole-scenario HTTP cases); caret; non-Latin; `[start]` on the last cue; two `[start]` tags; `quick_threshold_mi`; H3 upstream-blame (500 cases only); CSV removal |
| HTTP | purge with a missing PDF; age boundaries |
| CLI | `make_latex.py` retired; progress to stderr; usage exit 2 |

Entries recorded without xfails: admin auth; cache directory created at startup (with the `no_cache_dir` mapping); one-line CLI errors; atomic CLI writes.
