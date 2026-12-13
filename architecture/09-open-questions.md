# 09 — Open questions, corrections to the brief, and risks

This file lists what is undecided, deferred or risky. Nothing here blocks the work in [08](08-implementation-plan.md). Each provisional default is built so it can change without restructuring ([07 §13](07-build-ci-and-security.md#13-decisions-parameterised-for-change)). Before the first real release tag, every item marked **PENDING** must be answered or explicitly deferred (M28).

## 1. Decisions awaiting a human

### 1.0 Delivery, platform and process questions

| # | Question | Provisional default (in effect now) | Alternatives | Status | Where it changes |
|---|---|---|---|---|---|
| Q1 | Where does the HTTP service run? | Host-agnostic. The image is published to GHCR by digest, and `deploy-http.yml` has a fixed interface (image digest in, `smoke.sh` result out). Reference target: one VPS with Docker Compose and Caddy. | Fly.io (one machine with a volume); Cloud Run (needs `max-instances=1` plus an external mount); ECS Fargate with an ALB. All are bound by the single-replica constraint (§3). | **PENDING** | body of `deploy-http.yml` only ([03 §6](03-http-service.md#6-hosting-and-deployment-of-the-container)) |
| Q2 | Which public URL is canonical for `/api/v1` when both the container and Lambda serve it? | Both are deployed (the brief makes them equally important); neither is canonical yet. Legacy `/roboviva/...` exists only on the container. | Container canonical, Lambda secondary; Lambda canonical, container serving legacy plus a v1 mirror; a single domain routed per path | **PENDING** | DNS and docs; no code |
| Q3 | Is the repository public, and will it stay public? | Public (AGPL): free standard runners (arm64 Linux, macOS, Windows), free CodeQL and secret scanning; mitigation for the 60-day scheduled-workflow auto-disable | Private: smaller smoke matrix, paid runner minutes, Advanced Security licences | adopted; confirm | runner assumptions ([07 §2.6](07-build-ci-and-security.md#26-path-sensitive-budgets)) |
| Q4 | code-reviewer evidence: attestation, or executed in CI? Are administrators bound? | Attestation: PR template checkbox, owner comment keyed to the head SHA, required `review-evidence` status, rulesets binding administrators ([07 §9](07-build-ci-and-security.md#9-process-rule-code-reviewer-evidence-on-every-pull-request)) | Run the agent in CI for same-repository PRs (API key secret, per-PR cost, prompt-injection surface; never `pull_request_target`) | **PENDING** (confirm) | `review-evidence.yml`, rulesets |
| Q5 | AWS environments and accounts | `staging` (auto-deploy from `master`) and `prod` (manual approval) as separate stacks in **one** account; alias with a pre-traffic hook (CodeDeploy `AllAtOnce`), instant rollback by re-pointing the alias; no gradual canary | Separate staging and prod accounts (only GitHub environment variables change); gradual canary by parameter | **PENDING**: separate accounts? | `AWS_DEPLOY_ROLE_ARN`, `params/*.json` ([04 §11](04-aws-lambda.md#11-delivery-environments-deploy-workflow-rollback)) |
| Q6 | PyPI project name and release policy | SemVer `0.x` until cutover (version `0.1.0.dev0`); TestPyPI for the first release with a SHA check; PyPI last, behind the `pypi` environment, through trusted publishing | Publish under another name if `roboviva` is unavailable | **PENDING**: is `roboviva` available and owned? | `pyproject.toml`, `release.yml`, README |
| Q7 | Image registry and signing | GHCR plus GitHub artifact attestations; no cosign; native multi-arch builds (amd64 and arm64) | Add cosign; amd64 only if the host needs no arm64 | adopted; confirm | `image-publish` job |
| Q8 | Where do alerts go? | Lambda alarms to SNS e-mail; CI, canary and synthetic failures open deduplicated GitHub issues | An existing uptime monitor (replaces `synthetic.yml`); chat webhook | **PENDING** | `AlarmEmail` parameter, `scheduled.yml` |
| Q9 | Cost guardrails for the public Lambda | Prod reserved concurrency **10**; AWS Budgets alert at **USD 20/month**; API Gateway throttle 10 rps, burst 20 | Other values | **PENDING** (values) | `params/prod.json`, `bootstrap.yaml` |
| Q10 | Python patch pinning | Exact 3.14.x in `.python-version`, the CI pin and the image digest, bumped together by one PR with the determinism tests re-run (D57, [08](08-implementation-plan.md#python-pin-bumps-recurring-after-m0)) | Float to the latest 3.14.x | adopted; confirm | `.python-version`, Dockerfile digest |
| Q11 | Python version floor | **Closed by H9**: library floor `requires-python = ">=3.12"` (ruff `py312`, mypy `3.12`), with features above 3.12 only behind a version guard; the HTTP service image, the determinism and reproducibility checks and the development `.python-version` pinned to an exact 3.14.x; Lambda on the managed `python3.14` runtime (arm64), patched by AWS; CI tests 3.12 and 3.14 on every pull request. Evidence: [reports/python-version-evaluation.md](reports/python-version-evaluation.md), [reports/python-3.15-evaluation.md](reports/python-3.15-evaluation.md). | — | **closed** | — |
| Q12 | Should `roboviva.errors` stay pydantic-free? | Unchanged: `errors` is pydantic-free because the CLI help epilogue imports `ERROR_TABLE` on the `--help` path. `Problem` lives in `roboviva.problem`, reached through a lazy module `__getattr__`, and import-linter ignores that edge (D42). | Make the CLI help epilogue a **static string**, verified by a test against `ERROR_TABLE`. `roboviva.errors` could then use pydantic and absorb `roboviva.problem`, which removes the lazy `__getattr__` and the import-linter ignore. | **PENDING** user decision; not applied | 02 §6.2 and §8.1, 05 §3, 07 §1.1 |
| Q13 | Lambda Python patch level | The minor is pinned (`python3.14`); the patch is AWS-managed (runtime management `Auto`); the exact 3.14.x pin governs CI, bytecode compilation, determinism and the image (D54) | Manual runtime management with a pinned runtime version ARN: exact patch on Lambda, but AWS security patches are frozen until the next bump | **PENDING** (confirm) | SAM `RuntimeManagementConfig` |

### 1.1 "Needs a judgement call" divergences (kept at legacy)

Behaviour on this branch stays at legacy until a human decides otherwise. A change follows the divergence process: a `KNOWN_DIVERGENCES.md` entry plus strict xfails under `--sut=new`.

| Behaviour kept | Harness test | Where a change would land |
|---|---|---|
| Start/End/Generic rows are gray (the "missing comma") | `test_color_from_instruction[none_empty_string]` | `pipeline/colors.py` (one line) |
| All legacy error pages return HTTP 200 | `test_every_error_branch_returns_http_200` | `adapters/http/legacy.py` |
| Missing PDF returns the regen page at 200 | `test_missing_pdf_returns_the_regen_page_at_200` | `adapters/http/legacy.py` |
| `/cache/remove` leaves the PDF on disk | `test_cache_remove_orphans_the_pdf_file` | `adapters/http/admin.py` |
| `>` renders as `⇒` | `test_escape[greater_than]` | `sheet/markup.py` |
| `Bear right` gets the slight modifier, `bear right` does not | `test_slight_modifier_is_case_sensitive` | `providers/ridewithgps/rules.py` |
| A turn at mile 0 is never "quick" | `test_zero_previous_distance_skips_quick_check` | `providers/ridewithgps/rules.py` |
| Emphasis does not work in route names | `test_emphasis_does_not_work_in_route_names` | `sheet/builder.py` |
| `Sharp left onto Foo` keeps its prefix | `test_clean_description[sharp_left_NOT_stripped]` | `providers/ridewithgps/rules.py` |
| Lowercase `right`/`left` types pass through as literal text | `test_unmapped_types_pass_through_as_literal_text` | `providers/ridewithgps/rules.py` |
| `Instruction.CROSSES` and `Instruction.CAT_5` are kept ("probably delete") | enum pins | `model/enums.py` |

Cache admin authentication was also a judgement-call item; the brief resolved it (disabled by default, token-protected).

### 1.2 Deferred by the human decisions

| Item | Current state | When to revisit |
|---|---|---|
| **https for RideWithGPS** (H1) | The fetch URL stays `http://…?api_key=None&version=2`, isolated in one constant; RWGPS 301-redirects to https | At cutover, or as soon as any credential is sent. Switching xfails `test_request_uses_plain_http_and_five_second_timeout`, `test_request_url_carries_literal_api_key_none` and every `fetch_json` case, so it needs its own entry. |
| **Script coverage** (H6) | Liberation Sans only: Latin, Greek and Cyrillic render; CJK, Arabic, Hebrew, Thai and Indic characters are replaced (the PDF is still produced) | When route data shows demand: a future template bundles extra fonts, bounded by the 4 MB wheel gate (D41) or shipped as a companion distribution |
| **Template selection** (H5) | One fixed template, `classic`; `?template=` and `--template` are rejected | When a second template exists: accept `template` in `Request.from_params` and document it on the adapters (non-breaking, D50) |

### 1.3 Follow-ups after cutover (not built on this branch)

- Filesystem cache eviction (size or age sweeper). Today a weekly host timer and admin purge do the job.
- CloudFront by default for Lambda PDF URLs (optional and off today).
- `/api/v1` additions: a JSON descriptor, a `POST` form, template selection. Each must be identical on both deployments.
- In-app rate limiting (edge only today).
- CLI cache maintenance flags (`--clear-cache`, `--cache-info`): flags, never subcommands.
- Running the code-reviewer agent in CI (Q4).
- SnapStart for Lambda.

### 1.4 Future decisions

| Item | Current state | Trigger criteria |
|---|---|---|
| **Move deployments to 3.15** (a minor pin bump, outside the D57 patch flow) | Deployments run on the exact 3.14.x pin and the managed `python3.14` Lambda runtime (H9). The weekly, non-blocking 3.15 "next" leg in `scheduled.yml` tracks readiness ([07 §2.7](07-build-ci-and-security.md#27-python-version-matrix)). | All of: (1) CPython 3.15.4 or later is released; (2) `pydantic-core` and `boto3` list 3.15 in their PyPI classifiers; (3) a full CI run on 3.15 is green, including `harness-new`, the determinism tests and the Lambda smoke on the 3.15 arm64 image. Preferably (4) before the first PyPI release; because the deployment pin is not visible to library users, this is a preference, not a requirement. When the move happens, `__lazy_modules__` (D58) becomes active in the deployed artefacts. |

## 2. Accepted deviations from, and corrections to, the brief

| Brief says | Specification does | Why |
|---|---|---|
| "ReportLab ships compiled extensions" (the reason for a platform-specific Lambda zip) | ReportLab 5.x is pure Python; **Pillow** and **pydantic-core** are the compiled dependencies | Verified on PyPI. The conclusion is unchanged: the zip is built per platform. |
| `pipeline` diagram lists "clean, custom [tags], modifiers" | Text cleaning, `[tag]` parsing and modifiers live in the RideWithGPS provider; `pipeline` holds only provider-neutral stages | The brief's prose ("Provider-specific parsing … stays inside the provider") is explicit |
| "Bundle every font" while the harness pins `font.name == "Helvetica"` | `classic.typography.family` is the logical `"Helvetica"`; the renderer maps it to bundled Liberation Sans | Not a behaviour change |
| "Configuration … one typed settings object" | Each deployment has one pydantic-settings object composing the core `Settings`, loaded together by `load_settings` | Keeps the core free of adapter knowledge |
| "Every setting has a safe default" | `ROBOVIVA_AWS_BUCKET` has no default; the SAM template sets it | A Lambda with no bucket cannot redirect; the stack provides it |
| "Never overwrite a file the user did not name" | The CLI's atomic write uses a hidden temp file next to the target (a hard kill can leave it); a symlink at the target is replaced, not written through | D38, D39 |
| Legacy `Location` header | Kept absolute (from `ROBOVIVA_PUBLIC_BASE_URL` or the request) | Parity |
| Harness `no_cache_dir` means "cache dir missing" | The service creates its cache directory; the harness models `no_cache_dir` as "root unwritable" to keep the 0xCE branch covered | Zero-configuration image; recorded as a divergence |
| "Pydantic is imported lazily enough that `--help` stays fast" | `roboviva.errors` and `providers.hints` are pydantic-free; `Problem` lives in `roboviva.problem` behind a lazy import (see Q12) | Keeps the fast path free of pydantic |

## 3. Known risks

| Risk | Impact | Mitigation |
|---|---|---|
| **Single-replica volume constraint** (HTTP service) | The legacy flow writes the PDF and redirects to it; with several instances or an ephemeral filesystem the second request shows the "regenerate" page | Exactly one replica with a persistent volume on `ROBOVIVA_CACHE_DIR` on any host ([03 §6.2](03-http-service.md#62-host-requirements-apply-to-every-target)); no blue-green; seconds of downtime per deploy accepted; scale-to-zero hosts only with `max-instances=1` and an external mount |
| **Scheduled workflows auto-disable** after 60 days without repository activity (public repo) | The nightly canary, daily supply-chain audit and weekly legacy run stop silently after cutover | `ci.yml` and `release.yml` re-enable `scheduled.yml`/`synthetic.yml` on push; failure-issue template reminds to dispatch manually; an external uptime monitor preferred ([07 §2.5](07-build-ci-and-security.md#25-scheduled-workflows-and-the-60-day-rule)) |
| **PyPI publication is irreversible** (versions cannot be reused or deleted; yanking only hides them) | A broken or mis-named release is permanent | PyPI is the last release step behind a manual `pypi` environment; TestPyPI first release with a SHA check; `dry_run` exercised in M28; build once and publish the tested wheel; name ownership confirmed first (Q6) |
| Template layer drifts from parity | `classic` stops reproducing the pinned CueSheet | All legacy literals live only in `templates/classic.py`; the builder has no style literals; any `classic` change is a golden diff and a `version` bump |
| Pydantic changes the harness JSON | Parity failures (float/int, aliases, `None` handling) | Explicit dump shapes, `extra="forbid"`, string ids raise a plain `TypeError`, schema snapshots, float-vs-int page-size guard |
| Pydantic on the `--help` path | Slow CLI startup | Static contract 4 plus the runtime `startup_gate.py` on every smoke leg; positive lazy-export test |
| Pydantic cold start and size | Lambda INIT 0.15–0.3 s more; about 11 MB unpacked | `preload()` at initialisation for predictable miss latency (D55); reported, not gated; the 200 MB zip gate |
| `pydantic-core`/Pillow wheel availability on new Python patches or platforms | Install failure for riders or the zip | `--no-build`/`--only-binary :all:` in every install path; wheel-availability step in `build`; nightly canary |
| Porting `_format` (emphasis) from LaTeX-escaped text | Markup parity failures; the injection boundary | Faithful port with the legacy intermediate alphabet first; corpus as oracle ([02 §5.4](02-core-library.md#54-markup-boundary-security-critical--sheetmarkuppy)) |
| `AdjustStartAndEnd` aliasing | Subtle `[start]`/`[end]` differences | Loop-for-loop port against the corpus before the fixes (M5) |
| ReportLab determinism and thread safety | Non-reproducible PDFs; corrupted output under the threadpool | Invariant mode, process-wide render lock, A-B-A and two-thread tests over `classic` and FakeTemplate; exact CPython patch pinned (Q10) |
| zlib vs zlib-ng across CPython builds | PDF bytes differ across OSes and between Lambda and the host | Cross-environment checks compare `pdf_summary` and the cue sheet only |
| TLS roots on uv-managed or python.org Pythons | "Certificate problem" for riders | `truststore`; nightly canary on three OSes; README "Network errors" section |
| Upstream shape changes (RideWithGPS) | Fetch failures in production | Weekly `pytest -m live`; `api_key=None` preserved |
| Long-lived deploy credentials for the HTTP host (VPS or Fly) | Credential leak gives deploy access | Environment-scoped secret, SSH forced command, no secrets on PR jobs; OIDC where the host supports it |
| Self-attested code review (one maintainer) | The rule can be bypassed silently | Head-SHA-bound evidence, rulesets binding admins, audit trail in PR history; executing in CI is Q4 |
| Lambda total time (20 s fetch budget plus render vs 29 s timeout) | Gateway 504 on very long renders | `http_total_timeout`; power tuning on the longest route |
| Intel macOS CI runners being retired | Loss of x86_64 macOS smoke coverage | Rosetta leg with an x86_64 uv-managed Python |
| Python version on riders' machines | Install failures with an old OS Python | Floor 3.12 (H9) covers Ubuntu 24.04's system Python; `uv tool install` brings its own interpreter; the pipx-on-system-3.12 smoke leg runs on every PR (D56) |
| **CPython 3.12 end of life (2028-10-31)** | The floor stops receiving security fixes while riders may still use it | Revisit the floor before 2028-10; raising it is a library-level decision (a new minor of roboviva), announced in the README and release notes; the weekly 3.13/3.14 legs keep the next floor tested |
| `python3.14` Lambda runtime deprecation (2029-06-30; block-create 2029-07-31, block-update 2029-08-31) | Deployments blocked after the dates | Move to a newer minor well ahead of the dates (§1.4); `cfn-lint` flags the runtime; tracked in the release checklist |
| **CPython 3.14 end of life (2030-10)** | The deployment pin stops receiving security fixes | The pin moves to a newer minor long before then (§1.4) |
| Lambda patch floats within 3.14 (D54) | A CPython patch on Lambda differs from the CI pin | Bytecode is valid across patches; cross-environment checks compare `pdf_summary`, never bytes; the `cli-install-smoke` pin legs install the latest 3.14.x on every PR and catch patch regressions; Q13 |
| Behaviour that differs between the 3.12 floor and newer interpreters (eager annotations on 3.12–3.13; the UTF-8 default and active `__lazy_modules__` on 3.15) | A bug visible only on riders' older interpreters | Mandatory 3.12 `unit`, `layers`, `harness-new` and smoke legs on every PR; `EncodingWarning` as error on the floor; `__lazy_modules__` never relied on for correctness, with the 3.12 gate authoritative (D58) |
