# Python version evaluation: is 3.14+ necessary?

Date of evidence: 2026-12-13. Report only. Nothing in the brief or the architecture was changed.

Sources: PyPI JSON API (queried today), endoflife.date API (python, aws-lambda, ubuntu, debian, fedora), the AWS Lambda runtimes page, the Debian sources and Ubuntu Launchpad package APIs, Homebrew formula API, Docker Hub tag API, docs.python.org "What's New in 3.14". Items I could not verify are marked **[unverified]**.

Context worth noting first: today is after the 3.15 release (CPython 3.15 GA 2026-10-09, Lambda `python3.15` available 2026-11-20, pydantic-core and Pillow already ship `cp315` wheels). `requires-python = ">=3.14"` therefore already admits 3.15, while CI only tests 3.14. The brief's "3.14+" is a floor, not a pin; the architecture's real pin is `.python-version`.

## 1. Bottom line

The architecture uses almost nothing that needs 3.14. Measured against the 02-09 text, the 3.14-only items are:

| 3.14-only item | Where | Cost to drop |
|---|---|---|
| argparse `color=True`, `suggest_on_error=True` | 05 §3 parser table (line 44), the `_args.py` listing (lines 242-243), §9.3 (line 799) | Two keyword arguments. Guard with `sys.version_info >= (3, 14)` or drop them. Cosmetic only. |
| PEP 649/749 deferred annotations (implicit; no unquoted forward references) | Whole core; only named in 02 §1.4 (line 252) as "supported by mypy on 3.14" | Add `from __future__ import annotations` to model modules, or order classes / quote refs. Pydantic copes (see section 6). |
| Install/CI strings `--python 3.14`, `python:3.14-slim-trixie`, `python3.14`, `.python-version` | 03 §5, 04 §5-7, 05 §10/§12.4, 06 §2.2/§7, 07 §1/§3.3/§5/§12 | Mechanical edits. |

Features that are 3.11/3.12-level and used: `StrEnum` (3.11, 14 mentions in 02), `typing.Self` (3.11, 2 uses in 02), one PEP 695 `type` alias, `FetchOutcome = Fetched | NotModified` (3.12, 02 line 491), and `dataclass(slots=True, kw_only=True)` (3.10). Not used anywhere in the architecture: `tomllib`, `@override`, `itertools.batched`, `ReadOnly`, `TypeIs`, `copy.replace`, `warnings.deprecated`, exception groups, `add_note`, template strings, `compression.zstd`, `annotationlib`, subinterpreters, free-threading. (I grepped all nine files.) `except*` appears once in 07 and is not a Python feature use.

The design is a synchronous, single-threaded, I/O-light core; free-threading, the JIT and subinterpreters bring it nothing.

So 3.14 is not technically necessary. The real floor of the whole dependency tree is 3.11 (Pillow 13, pydantic-settings, FastAPI, uvicorn, Hypothesis all require `>=3.11`). The decision is about rider reach versus CI cost and tail risk, not about language capability.

## 2. Feature analysis per version

### 3.11 (EOL 2027-10-31)
| Feature | Used by design? | Backport / workaround | Code touched |
|---|---|---|---|
| `StrEnum` | Yes, heavily (02 §3 enums, `Stage`, `Access`, `Delivery`, `Outcome`, `ErrorCode`) | None needed; it is 3.11 | 0 |
| `typing.Self` | Yes, 2 sites (02 lines 711, 1122) | Present in 3.11 | 0 |
| `tomllib` | No | n/a | 0 |
| Exception groups, `add_note` | No | n/a | 0 |
| Faster CPython (about 25% over 3.10) | Benefit only | n/a | 0 |
| PEP 695 `type X = ...` | Yes, one alias | `FetchOutcome: TypeAlias = Fetched | NotModified` (works at runtime on 3.11, mypy fine) | 1 line |
Missing on 3.11 and relevant: Lambda SnapStart for Python (09 §3 lists SnapStart as a follow-up) is only offered on newer managed runtimes **[unverified for exact versions; I believe 3.12+]**.

### 3.12 (EOL 2028-10-31)
| Feature | Used? | Note |
|---|---|---|
| PEP 695 `type` alias | Yes, 1 line | Native |
| `@override` (PEP 698) | No | `typing_extensions.override` is free (already a transitive dep of pydantic) if wanted |
| `itertools.batched` | No | trivial helper if needed |
| f-string grammar | No | no impact |
Everything the design uses is native on 3.12.

### 3.13 (EOL 2029-10-31)
`warnings.deprecated`, `copy.replace`, `TypeIs`, `ReadOnly`: none used. `typing_extensions` backports all of them. Free-threaded and JIT builds are experimental and irrelevant. Nothing in the design needs 3.13.

### 3.14 (EOL 2030-10-31)
| Feature | Used? | Backport |
|---|---|---|
| PEP 649/749 deferred annotations | Implicitly (no `__future__` import except in `_args.py`) | `from __future__ import annotations` per module; for pydantic models see section 6 |
| argparse `color`, `suggest_on_error` | Yes (05), cosmetic | version guard or drop; `suggest_on_error` has no backport |
| `annotationlib`, t-strings, `compression.zstd`, subinterpreters, free-threading (PEP 779 "officially supported", confirmed in What's New), incremental GC | No | not needed |
| Windows zlib is now zlib-ng (What's New 3.14, confirmed) | Indirect: affects compressed PDF stream bytes on Windows CPython 3.14 | see section 5 |

## 3. Dependency support (PyPI, queried today)

| Package (latest) | `Requires-Python` | Classifiers | Notes |
|---|---|---|---|
| reportlab 5.1.3 | `>=3.10,<4` | 3.10-3.15 | pure-Python wheel |
| pillow 13.0.0 | `>=3.11` | 3.11-3.15 | `cp311`-`cp315` wheels for mac, win, linux (arch detail not individually checked **[unverified per arch]**) |
| pydantic 2.14.4 | `>=3.10` | 3.10-3.15 | pure Python |
| pydantic-core 2.50.5 | `>=3.10` | 3.10-3.14 (wheels `cp310`-`cp315` on mac, win, linux) | compiled |
| pydantic-settings 2.16.4 | `>=3.11` | 3.11-3.15 | |
| fastapi 0.168.0 | `>=3.11` | 3.11-3.15 | |
| uvicorn 0.56.0 | `>=3.11` | 3.11-3.15 | |
| boto3 1.44.23 | `>=3.10` | 3.10-3.14 | boto3 does not yet list 3.15 |
| truststore 0.10.5 | `>=3.10` | 3.10-3.15 | |
| mypy 2.4.1 | `>=3.10` | 3.10-3.15 | |
| ruff 0.17.7 | `>=3.7` | up to 3.15 | |
| moto 5.2.7 | `>=3.10` | 3.10-3.15 | |
| hypothesis 6.173.2 | `>=3.11` | 3.11-3.15 | |

Conclusion: every dependency in the architecture supports 3.11, 3.12, 3.13 and 3.14 with wheels. No version in the 3.11-3.14 range is blocked by a dependency. The architecture's pinned minimums (`pydantic>=2.12`, `reportlab>=5.1`) are what newer Pythons need, not older ones. 3.15 is the only version where boto3 classifiers lag (cosmetic).

## 4. Deployment impact

### AWS Lambda managed runtimes (endoflife.date, mirrors the AWS runtimes page, which lists python3.11-3.15 as supported)
| Runtime | Released | Deprecation (EOL) per AWS | Block create/update |
|---|---|---|---|
| python3.11 | 2023-07-27 | 2027-08-31 | 2027-06-30 |
| python3.12 | 2023-12-14 | 2029-01-10 | 2028-10-31 |
| python3.13 | 2024-11-14 | 2029-08-31 | 2029-06-30 |
| python3.14 | 2025-11-18 | 2029-08-31 | 2029-06-30 |
| python3.15 | 2026-11-20 | 2029-08-31 | 2029-06-30 |
The "support" column in endoflife.date is the block-function-update date; I read it that way. Exact AWS wording **[not independently re-checked in the AWS doc beyond runtime list]**. Key point: python3.11 on Lambda ends 2027-08, within about 8 months; python3.12 outlives CPython 3.12 by 2.5 months; 3.13 and 3.14 have the same Lambda end date (2029-08-31). The service/Lambda should run 3.13 or 3.14; 3.11 is not a sensible Lambda target. The zip build (04 §6) uses `uv pip install --python-version 3.14` and the `public.ecr.aws/lambda/python:3.14-<arch>` smoke; both parametrise trivially.

### Docker official images
`python:3.11-slim-trixie`, `3.14-slim-trixie` and `3.15-slim-trixie` exist (verified via Docker Hub API); 3.12/3.13 are standard tags **[not individually queried]**. The image can stay on 3.14 regardless of the library floor. No effect on image size beyond a few MB.

### OS-provided Pythons (riders using `pipx`/`pip`)
| Platform | Default `python3` | Meets floor 3.14 | 3.13 | 3.12 | 3.11 |
|---|---|---|---|---|---|
| macOS system (`/usr/bin/python3`, Xcode CLT) | 3.9.6 (verified on this machine) | no | no | no | no |
| macOS Homebrew | `python@3.14` formula is 3.14.11 and `python@3.15` is 3.15.3; which one plain `python3` points at is **[unverified]** | yes | yes | yes | yes |
| Ubuntu 22.04 LTS (supported to 2027) | 3.10.6 | no | no | no | no |
| Ubuntu 24.04 LTS (to 2029-05) | 3.12.3 | no | no | **yes** | yes |
| Ubuntu 26.04 LTS (to 2031-05) | 3.14.3 (`resolute`) | yes | yes | yes | yes |
| Debian 12 (to 2028-06) | 3.11.2 | no | no | no | yes |
| Debian 13 (to 2030-06) | 3.13.5 | no | yes | yes | yes |
| Fedora 43-45 | 3.14.x **[from memory, not verified today]** | yes | yes | yes | yes |
| Windows python.org / Store | latest of choice | yes | yes | yes | yes |

A 3.14 floor excludes `pipx install` for every currently supported Ubuntu LTS except 26.04, Debian 12 and 13, and macOS system Python. A 3.12 floor adds Ubuntu 24.04 (the most widely deployed LTS, plus WSL default and many CI images). A 3.13 floor adds only Debian 13. A 3.11 floor adds Debian 12, which loses CPython support in 2027-10 anyway. Ubuntu 22.04 and macOS system Python fail every floor, so `uv tool install` remains the primary path in all options (05 §10.4 text already says so).

### GitHub Actions cost of a range
The 07 pipeline is one Python (pinned `.python-version`), with `unit` on Linux only (about 3 min), `cli-install-smoke` on 5 legs (about 4 min on Windows), `determinism`, `lambda-zip`, `image`. Adding a second interpreter for the floor costs, at minimum: one Linux `unit` + `mypy` leg (about 4 min) and optionally one install-smoke leg. A full matrix on all five OS legs would multiply the slow Windows/macOS minutes by the number of versions. If the repository is public, minutes are free; for private repos macOS is 10x and Windows 2x Linux (billing multipliers, from memory **[unverified for current rates]**). The 12-minute critical path in 07 §3 is not lengthened by a parallel Linux leg.

## 5. Support lifecycle and reproducibility

EOL (endoflife.date): 3.11 2027-10-31, 3.12 2028-10-31, 3.13 2029-10-31, 3.14 2030-10-31 (3.15 2031-10-31). Against an assumed project life of 3-5 years (to 2029-2031): 3.11 is dead within 10.5 months and should not be a floor for a new project; 3.12 dies in the middle of that life and forces a floor bump around late 2028; 3.13 and 3.14 cover the whole horizon (3.13 just short of 2031).

**Byte-identical PDF guarantee.** 07 §12 line 480 already defines it as byte-identical only within one environment (same lock, same CPython patch, same zlib), and states that across environments only the cue sheet and `pdf_summary` are compared. A library floor below the pin therefore does not change that rule. What matters:
- ReportLab invariant mode removes dates and random IDs, but compressed streams depend on the zlib build. zlib-ng on Windows CPython 3.14 is a known different encoder (What's New 3.14); uv's python-build-standalone and distro Pythons use zlib or zlib-ng depending on build **[unverified for each]**. This risk already exists with a single version (different OS legs, Debian image versus uv-managed Python), so a range does not add a new class of risk.
- ReportLab's own output across 3.11-3.14 should be stable (pure Python, no version-dependent float formatting in 3.x), but I have not run it **[unverified; recommend one empirical check: render the same fixture on 3.12 and 3.14 with the same lock on Linux and compare SHA-256]**.
- Determinism tests should stay on the single pinned version. Run the floor-version leg for cue sheet and `pdf_summary` equality only. This adds one job, not a multiplication.

## 6. Typing and tooling

- **mypy**: `python_version = "3.14"` (02 §1.3, line 193) becomes the floor version, or mypy is run twice. Checking on the floor version catches use of newer features. With `--strict` and the pydantic plugin on mypy 2.4.1 there is no obstacle on 3.11-3.14.
- **ruff**: `target-version` is derived from `requires-python`; set it to the floor (`py312`, etc.), which makes ruff flag syntax not available there (for example `type` statements on a 3.11 floor, generic syntax) and enables the right upgrade rules (UP).
- **pydantic and deferred annotations on 3.14**: pydantic 2.12+ supports 3.14 and PEP 649, so model building works unchanged on 3.14. On 3.11-3.13 models are fine so long as forward references resolve: either `from __future__ import annotations` (pydantic evaluates the strings using module namespace; models whose annotations are imported only under `TYPE_CHECKING` need a `model_rebuild()` with the namespace, which 02's lazy-import layering may trigger, since 02 has a `TYPE_CHECKING` use) or quoted/ordered definitions. Because the core uses frozen models in dependency order (Route/Entry etc.), the impact is small, but this is the single non-mechanical item to test. On 3.14 itself, a `TYPE_CHECKING`-only import used in a model annotation would also fail, so the rule "no TYPE_CHECKING-only types in model fields" is already needed.
- `import-linter`, `pytest`, `pypdf`, `types-reportlab`: no known version gates in the 3.11-3.14 range **[not individually checked]**.

## 7. Performance and startup

I could not benchmark: this machine has only Python 3.9.6 and no `uv`, so I could not install other interpreters. The figures below are estimates from general knowledge and the What's New pages, **not measured for this project**.

- Interpreter speed: 3.11 gave about 25% over 3.10; 3.12 and 3.13 are roughly flat versus 3.11 (+/- 5%); 3.14 gives about 3-5% from the tail-call interpreter, only on Clang 19 builds (What's New 3.14), and the JIT is experimental. For an I/O-plus-ReportLab workload dominated by one PDF render, version differences are well within noise (under 10%).
- CLI `--help`: the 05 §8 design keeps pydantic, ReportLab and Pillow off the path, so the cost is interpreter start (about 15-25 ms) plus argparse. Differences between versions are a few milliseconds. 3.14's argparse colour adds a small `_colorize` check on TTY only. All four versions will pass the module-set gate (Gate 1), which is deterministic.
- Generate path / Lambda cold start: dominated by pydantic model construction (about 60-120 ms laptop, 02 §8.3 estimate, itself measured on 3.9) and ReportLab/Pillow imports. Newer CPython is marginally faster; 3.11 vs 3.14 maybe 5-10%. Lambda arm64 AL2023 runtimes share the same base image for 3.11-3.14. Not a decision driver. SnapStart (if adopted later) requires a recent managed runtime.
- Free-threading, JIT, incremental GC: no benefit for a synchronous core; the HTTP service runs sync handlers in a threadpool, where the GIL is irrelevant to a ReportLab render that is CPU-bound only briefly.

## 8. Options

### (a) Keep 3.14+ everywhere
- Pros: zero change; one interpreter in CI; every 3.14 nicety (argparse colour and suggestions); longest runway (EOL 2030-10); all docs and tests already specified.
- Cons: `pipx`/`pip` fail on Ubuntu 22.04/24.04, Debian 12/13, macOS system Python; riders must install `uv` (already the recommended path, README 05 §10.4); contributors on distro Pythons need uv too; no technical benefit buys this cost.
- Architecture changes: none.

### (b) Floor 3.13
- Pros: adds Debian 13 only; drops 3.14-only argparse kwargs behind a guard; tiny code change. EOL 2029-10.
- Cons: the reach gain is the smallest (one distro); still excludes Ubuntu 24.04. Not a meaningful improvement for the cost of a second CI leg.
- Changes: see section 9.

### (c) Floor 3.12
- Pros: covers Ubuntu 24.04 LTS (supported to 2029-05), the biggest practical gain; native `type` alias, no workaround; Lambda 3.12 supported to 2029-01; dependencies fine; one-line workarounds only.
- Cons: EOL 2028-10, so a floor bump falls within the project life; second CI leg; 3.12 semantics (no deferred annotations) must be tested, not assumed; argparse colour/suggestions only on 3.14+.
- Changes: see section 9.

### (d) Floor 3.11
- Pros: adds Debian 12 and the full dependency tree floor; only 1 more line (`TypeAlias` instead of `type`).
- Cons: EOL 2027-10 (about 10 months), which defeats a floor for a new project; Lambda `python3.11` ends 2027-08; Debian 12 users would be on an interpreter with months of upstream support. Not recommended.
- Changes: as (c) plus the `type` alias change and ruff/mypy target 3.11.

### Range versus single pin per deployment (applies to b-d)
Hybrid: **library `requires-python` = floor; HTTP service image, Lambda and the determinism job stay pinned at 3.14.** This satisfies the brief's "equally important" rule: the service and Lambda lose nothing, the CLI gains reach. Costs are limited to a floor-version CI leg (unit + mypy on Linux; optionally install smoke on Linux with `--python <floor>` using a distro Python) and a docs line. The determinism guarantee stays tied to one environment, as 07 §12 already states. Risk: untested drift if the floor leg is skipped; mitigate with a required check.

## 9. Recommendation

Recommend **(c): library floor 3.12, service/Lambda/determinism/dev pinned to 3.14**, if reach for non-uv riders matters. Reasoning: the design needs nothing newer than 3.12, 3.12 is the only floor that reaches a major LTS (Ubuntu 24.04) without taking on a dying runtime, and the pin keeps the service and Lambda on the longest-lived runtimes with no behaviour change. If the maintainer judges the pipx audience negligible (uv is the documented path and already tested on five legs), **(a) is a legitimate, cheaper choice**; the case against it is reach, not capability. I would not choose (b) (too little reach) or (d) (too little life). Before committing, run the empirical checks I could not: a floor-version render and `--help` timing on 3.12 versus 3.14, and the pydantic `TYPE_CHECKING`/forward-reference check.

If (a) is kept, consider stating `>=3.14` is intentional (reproducibility on one interpreter) and noting 3.15 is already admitted by `requires-python` but untested; either add a scheduled 3.15 leg or cap the range.

## 10. Architecture sections that would change (not edited)

Common to (b), (c), (d):
- Brief `.claude/project_prompt.md`: Goal ("Python 3.14+ codebase"), the CLI install paragraph about the 3.14 hurdle, the CLI install smoke bullet, and the Toolchain bullet ("Python 3.14+").
- `01-system-overview.md` Goals (line 17).
- `README.md` Overview (line 7) and decision D26 (line 81) only if Lambda moves.
- `02-core-library.md`: §0 Decision summary C2 and §1.1 `.python-version` line (floor vs pin wording); §1.3 pyproject (`requires-python`, `[tool.mypy] python_version`, ruff target); §1.4 mypy note (line 252, drop "supported on 3.14"); providers/base `type FetchOutcome` (line 491) for (d) only; `from __future__ import annotations` rule for model modules; §8.2 wheel availability paragraph (extend to the floor, cp312/cp313); §8.3 estimates.
- `05-cli.md`: §1 Summary parser row (line 44); §2 `requires-python` (line 113); `_args.py` listing (lines 242-243) and §9.3 (line 799) for argparse colour/suggestions guard; §10.1 release channel command (`--python 3.14`); §10.3 download note (managed interpreter, line 888); §10.4 README text (line 942, "Python 3.14 or newer" becomes the floor); §12.4 install smoke legs (lines 1294-1325, add a floor leg using a distro or uv-installed floor Python).
- `06-testing-and-parity.md`: §2.2 loader (harness venv `uv venv --python 3.14`, keep at 3.14 so likely unchanged); §7 CLI tests summary (line 536) for the floor leg.
- `07-build-ci-and-security.md`: §1 Tooling (Python row, mypy `python_version`); §2.1 workflow list and scheduled canary; §2.3 job graph (new floor job); §3.3 install-smoke matrix; §12 Reproducibility (state that determinism stays on the pin and the floor leg checks cue sheet and `pdf_summary` only); §13 parameterised decisions (line 502); Dependabot notes (line 349).
- `08-implementation-plan.md`: milestone M10 (parser fast path, add floor leg) and M14 (README install text).
- `09-open-questions.md` §3 Known risks (line 79, the "3.14 as a hurdle" row is resolved or reworded; add a floor-bump risk for 3.12 EOL 2028-10).

Additional for (c) and (d): 05 §1 / §10.4 distro-Python pipx guidance (Ubuntu 24.04 now works).
Additional for (b): none beyond the common list.
Additional for (d): 02 line 491 (`type` alias), 04 only if Lambda moves (it should not).

Under (a): no changes. Optional edit: 09 §3 line 79 plus a sentence recording this evaluation.

Lambda/Docker (03 §5 lines 351-369; 04 §5 line 185, §6 lines 213-230, §7 lines 320 and 349, §11.4 line 523; 07 §5 line 289) change only if the service/Lambda are also moved off 3.14, which this report does not recommend.
