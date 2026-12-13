# Python 3.15 evaluation: library floor 3.12, runtime pin 3.15

Date of evidence: 2026-12-13. Report only; nothing else in the repo was changed. This follows `python-version-evaluation.md` (same folder) and replaces its estimates of startup and performance with measurements.

## 1. Summary

1. **3.15 is available.** CPython 3.15.0 shipped 2026-10-09; latest patch is 3.15.3 (2026-12-08). A managed AWS Lambda `python3.15` runtime exists (released 2026-11-20), `python:3.15-slim-trixie` exists for amd64 and arm64, and every compiled dependency has `cp315` wheels on all five target platforms.
2. **3.15 brings no measurable startup or performance gain for this project.** Across 3.12, 3.13, 3.14 and 3.15 the Lambda cold-start import set differs by 3% or less (about 165-170 ms on an M4 in all four, and 3.12/3.13 are marginally the fastest). The request-path CPU benchmark is flat within noise. The experimental JIT gave about 5% on the PDF render and nothing elsewhere.
3. **Measured surprise: the CLI `--help` path is about 50% slower on 3.14 and 3.15 than on 3.12 and 3.13** (21-22 ms against 14 ms), because stdlib `argparse` imports more on 3.14+. It is independent of the `color`/`suggest_on_error` kwargs. The 3.12 floor is therefore not a speed handicap for riders; it is slightly faster.
4. **Byte-identical PDFs across all four versions** in my test: the same 2-page invariant-mode PDF hashed identically on 3.12, 3.13, 3.14, 3.15 and 3.15 with the JIT. The condition is that the zlib is the same (all four share one build, zlib 1.2.12 from uv's python-build-standalone).
5. **3.15's headline feature, `lazy import` (PEP 810), cannot be used** by a library with a 3.12 floor: it is a SyntaxError on 3.12-3.14. It would also not help Lambda (see section 5).
6. **Recommendation:** floor 3.12 confirmed. Pin 3.15 is workable now but is not justified by performance. Prefer starting on 3.14 and moving the pin to 3.15 on a stated trigger (section 9). The sections of the architecture to edit are in section 10.

## 2. Test environment and method

- Machine: Apple M4, macOS 26.6.1 (arm64), uv 0.13.15. These are local macOS numbers; Lambda arm64 (Graviton) and its slower, memory-scaled CPU will differ in absolute terms. Only deltas between versions are informative.
- Interpreters: uv-managed python-build-standalone builds CPython 3.12.16, 3.13.18, 3.14.11, 3.15.3 (Clang 23.1.3). All have zlib 1.2.12, OpenSSL 3.5.10, GIL enabled, JIT off by default.
- Packages installed identically in four throwaway venvs: pydantic 2.14.4, pydantic-core 2.50.5, pydantic-settings 2.16.4, reportlab 5.1.3, pillow 13.0.0, boto3 1.44.23, truststore 0.10.5. All installed from wheels on 3.15 with no source build.
- Each figure is the median (and min) of 40 fresh subprocess runs after 2-3 warm-up runs (bytecode caches warm, as in a Lambda zip with precompiled `.pyc`). Two complete passes were run, the second in reversed version order, to expose drift. Values below are shown as `pass A / pass B`.
- Venvs, scripts and raw JSON live in the scratchpad, never in the repo: `/private/tmp/claude-501/-Users-algirdas-Documents-dev-roboviva-next-gen/f5126690-fd79-4e7a-8a23-579916a63c72/scratchpad/pyeval/` (`scripts/`, `results_A.json`, `results_B.json`).

## 3. Measurements

### 3.1 Raw tables (median ms, pass A / pass B)

| metric | 3.12 | 3.13 | 3.14 | 3.15 | 3.15 + JIT (`PYTHON_JIT=1`) |
|---|---|---|---|---|---|
| (a) `python -c pass` wall | 7.63 / 7.65 | 8.40 / 8.22 | 8.61 / 8.44 | 8.41 / 8.41 | 8.53 / 8.62 |
| `python -I -S -c pass` wall | 6.82 / 6.81 | 7.08 / 6.92 | 7.17 / 6.96 | 7.06 / 7.11 | 7.05 / 7.18 |
| `-X importtime` self-time sum, `pass` | 1.98 / 2.01 | 2.65 / 2.70 | 2.72 / 2.69 | 2.61 / 2.63 | 2.58 / 2.65 |
| (d) CLI `--help` wall (argparse, stdlib only) | 14.3 / 14.3 | 14.4 / 14.5 | 21.3 / 21.5 | 22.0 / 22.2 | 22.1 / 22.3 |
| CLI `--help` `-X importtime` sum | 7.1 / 7.2 | 7.4 / 7.5 | 13.2 / 13.3 | 13.9 / 14.1 | 14.0 / 14.2 |
| (b) import `json` | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 |
| import `urllib.request` | 12.7 / 13.1 | 11.5 / 11.8 | 11.2 / 11.5 | 11.7 / 11.8 | 11.8 / 11.8 |
| import `pydantic` | 12.8 / 13.4 | 13.7 / 14.0 | 13.9 / 14.2 | 13.2 / 13.5 | 13.4 / 13.5 |
| import `pydantic_settings` | 31.5 / 32.7 | 32.6 / 33.4 | 35.8 / 36.7 | 35.2 / 35.5 | 35.4 / 35.6 |
| build 40 frozen models + a `BaseSettings` | 5.5 / 5.8 | 5.4 / 5.6 | 5.5 / 5.7 | 5.6 / 5.6 | 5.6 / 5.7 |
| import `PIL.Image` | 4.0 / 4.2 | 4.3 / 4.4 | 4.4 / 4.4 | 4.2 / 4.2 | 4.2 / 4.2 |
| import reportlab (pdfgen, platypus, styles, colors, pdfbase) | 27.4 / 28.1 | 27.1 / 27.6 | 26.2 / 26.7 | 27.0 / 27.1 | 26.1 / 26.3 |
| `import boto3` + `client("s3")` | 72.8 / 75.8 | 69.1 / 71.3 | 71.0 / 72.5 | 71.3 / 71.6 | 71.7 / 71.7 |
| **cold-start set total (in-process sum)** | 166.2 / 172.7 | 164.5 / 168.3 | 168.6 / 171.9 | 168.2 / 169.3 | 168.1 / 169.1 |
| whole cold-set process wall (incl. interpreter) | 205.7 / 212.3 | 207.6 / 210.2 | 219.3 / 218.4 | 214.3 / 215.9 | 215.8 / 219.1 |
| (c) 200 frozen models: build, `model_dump(mode="json")`, `model_dump_json`, `model_validate` x2 | 0.460 / 0.470 | 0.430 / 0.430 | 0.430 / 0.440 | 0.420 / 0.430 | 0.420 / 0.420 |
| (c) 2-page ReportLab platypus table PDF, `invariant=1` | 14.8 / 15.4 | 14.9 / 15.1 | 15.3 / 15.4 | 15.1 / 15.2 | 14.2 / 14.6 |

Minimums (ms, A / B): CLI `--help` 13.9/13.8 (3.12), 13.9/14.0 (3.13), 20.5/20.7 (3.14), 21.5/21.4 (3.15); cold-set total 162.4/168.3, 160.5/164.7, 164.5/167.9, 163.2/165.4; 2-page PDF 14.4/15.1, 14.2/14.5, 14.7/14.9, 14.7/14.6 (3.15+JIT 13.7/13.6).
PDF SHA-256 prefix, all versions and both passes: `8f5dc921db92673d` (4784 bytes, 2 pages).

### 3.2 Reading the numbers

- **Bare interpreter**: 3.12 starts about 0.8 ms faster than 3.13-3.15 (7.6 against 8.4 ms), about 10%, but it is under 1 ms absolute. 3.13, 3.14 and 3.15 are indistinguishable.
- **Cold-start import set**: pass-to-pass noise (3-5 ms) exceeds the version-to-version gap. Spread across versions is under 3%. Dominant costs are boto3 (about 71 ms), pydantic plus pydantic-settings (about 48 ms), reportlab plus PIL (about 31 ms) and `urllib.request` (about 12 ms); model construction is only 5-6 ms. Nothing here is version dependent. pydantic-settings is the slowest on 3.14/3.15 by about 3-4 ms (35.2-36.7 against 31.5-33.4); small, but it is on the cold path.
- **CPU path**: 200 models plus serialisation is under half a millisecond on every version; the PDF render is about 15 ms on every version. The JIT (experimental; `sys._jit` is available in the uv build but off by default) shaves 0.5-1 ms (about 4-6%) from the PDF render and nothing from the rest. Not worth the risk for a pin.
- **CLI `--help`**: +7 ms on 3.14 and 3.15 over 3.12 and 3.13. I isolated it: the same script without `color`/`suggest_on_error` gives 14.4 (3.13), 21.3 (3.14), 22.6 (3.15) ms; with them 21.5 and 22.4. `-X importtime` on 3.14 shows `argparse` pulling in `_colorize` (about 5 ms cumulative, via `dataclasses`, `inspect`, `re`, `shutil`). This is a property of stdlib `argparse` on 3.14+, not of the project's kwargs, so dropping the kwargs does not recover it. The architecture's 05 §8 startup rules (no pydantic etc. on the fast path) are unaffected; its allowed-stdlib list may want a note that `dataclasses`/`inspect` load on 3.14+.
- **Lambda extrapolation (estimate, not measured)**: the in-process import set takes about 165-170 ms on an M4. On Lambda arm64 at 1024 MB I expect 2-3 times that (the existing estimate in 02 §8.3), roughly 350-500 ms of INIT, equal across 3.12-3.15 to within the noise above. AWS publishes no per-version Python cold-start comparison **[not verified]**.

### 3.3 Commands to reproduce

```
SP=/private/tmp/claude-501/-Users-algirdas-Documents-dev-roboviva-next-gen/f5126690-fd79-4e7a-8a23-579916a63c72/scratchpad/pyeval
cd $SP && uv python install 3.12 3.13 3.14 3.15
for v in 3.12 3.13 3.14 3.15; do
  uv venv --python $v venv$v
  VIRTUAL_ENV=$PWD/venv$v uv pip install pydantic==2.14.4 pydantic-settings==2.16.4 \
     reportlab==5.1.3 pillow==13.0.0 boto3==1.44.23 truststore
done
python3 scripts/run.py 3.12,3.13,3.14,3.15,3.15+jit 40 A     # writes results_A.json
python3 scripts/run.py 3.15+jit,3.15,3.14,3.13,3.12 40 B     # reversed order, results_B.json
```
`scripts/run.py` times `python -c pass`, `-I -S -c pass`, `-X importtime` sums, `scripts/cli.py --help`, `scripts/cold.py` (one fresh process timing each import stage with `time.perf_counter`), and `scripts/cpu.py` (in-process loop: 40 iterations of the model benchmark and 15 of the PDF, after warm-up). `+jit` sets `PYTHON_JIT=1`. Other scripts: `cli_nocolor.py`, `cli_color_only.py`, `t.py` (CLI isolation), `lazy_eager.py`, `lazy_lazy.py` and `lazy_one.py` (PEP 810), `rt.py` (deferred annotations), `typed.py` (mypy and ruff).

## 4. Availability of 3.15 (verified 2026-12-13)

| Item | Finding | Source |
|---|---|---|
| CPython 3.15 | GA 2026-10-09, latest 3.15.3 (2026-12-08). Bugfix support to 2028-10-09, security to 2031-10-31. PEP 790. For comparison 3.14.11: bugfix to 2027-10-01, EOL 2030-10-31; 3.13.18: EOL 2029-10-31; 3.12.16: EOL 2028-10-31 | endoflife.date API |
| Lambda managed runtime | `python3.15`, Amazon Linux 2023. Released 2026-11-20. Deprecation 2029-06-30, block create 2029-07-31, block update 2029-08-31 (the same three dates as `python3.14` and `python3.13`) | AWS runtimes page, endoflife.date |
| Lambda arm64 | The runtimes page does not list architecture per row, so arm64 availability of the *managed runtime* is **not directly verified**. The AWS base image repository `public.ecr.aws/lambda/python` has GA tags `3.15.2026.11.13.03-arm64` and `3.15.2026.12.10.00-arm64` as well as `-x86_64` tags (plus months of `3.15-preview` tags), which is strong indirect evidence that both architectures are supported | public ECR tag list |
| Docker | `python:3.15-slim-trixie` and `3.15-slim` exist, updated 2026-12-11. amd64 53.7 MB, arm64 54.4 MB compressed (3.14-slim-trixie: 53.0 / 53.6 MB) | Docker Hub API |
| Homebrew | `python@3.15` is 3.15.3 | formulae.brew.sh |

Note on the earlier report: it called the Aug 31 2029 date the Lambda "EOL". AWS's three dates are deprecation (2029-06-30), block-create (2029-07-31) and block-update (2029-08-31). The practical end of life for 3.13, 3.14 and 3.15 on Lambda is identical, so 3.15 gains **no** Lambda lifetime over 3.13 or 3.14.

If there had been no managed runtime, the alternatives would have been a container-image Lambda or a custom runtime on `provided.al2023`. This is now moot. For the record, I did not measure container-image or custom-runtime cold starts, and I have no credible per-version figures to quote **[unverified]**; the brief and 04 specify zip only, and the managed `python3.15` keeps that.

### 4.1 Wheels (PyPI, latest releases, filenames inspected)

| Package | cp315 / abi3 wheels | Linux x86_64 | Linux aarch64 | macOS arm64 | macOS x86_64 | Windows x64 |
|---|---|---|---|---|---|---|
| pydantic-core 2.50.5 | cp315 (30 files) | yes | yes | yes | yes | yes |
| pillow 13.0.0 | cp315 (21) | yes | yes | yes | yes | yes |
| charset-normalizer 3.5.3 (ReportLab dependency) | cp315 + abi3 + pure | yes | yes | yes | yes | yes |
| reportlab 5.1.3, pydantic 2.14.4, pydantic-settings, boto3/botocore, moto 5.2.7, pytest, pypdf, import-linter, pip-audit | pure `py3-none-any` | n/a | n/a | n/a | n/a | n/a |
| uvloop 0.24.0, httptools 0.9.0, watchfiles 1.3.0 (abi3), websockets 17.4, PyYAML 6.0.4 (the `uvicorn[standard]` extras, if used) | yes | yes | yes | yes | yes | uvloop has no Windows build (as always) |
| mypy 2.4.1 | cp315 (13) plus a pure wheel | yes | yes | yes | no cp315 macOS x86_64 wheel found; falls back to pure Python | yes |
| ruff 0.17.7 | version-independent binary wheels (`py3-none`) | n/a | n/a | n/a | n/a | n/a |
| hypothesis 6.173.2, coverage 7.18.0, fonttools 4.69.1, cryptography 51.0.1 (moto dependency), grimp 3.21 (import-linter), markupsafe, cffi, rpds-py | cp315 and/or abi3 | yes | yes | yes | cryptography: abi3 macOS x86_64 not confirmed by my filter [unverified] | yes |

The architecture's base dependency set (pydantic-core, Pillow, charset-normalizer, plus pure packages) therefore installs from wheels on all five CLI targets and both Lambda architectures on 3.15, and `uv pip install --only-binary :all:` will succeed. Classifiers: boto3/botocore (1.44.23) do not yet list 3.15 and pydantic-core lists only to 3.14, but both worked in my run (import, S3 client creation) with no warning (`-W always` printed no warnings on 3.14 or 3.15 for the import set).

### 4.2 Tooling checks on 3.15 (run here)

- mypy 2.4.1 with the pydantic plugin and `--strict` passes a sample using `StrEnum`, `Self`, a `type` alias and a frozen model on 3.12, 3.13, 3.14 and 3.15 (target equal to the interpreter), and on a 3.15 interpreter with `--python-version 3.12`.
- ruff 0.17.7 accepts `--target-version py312` and `py315`.
- moto 5.2.7 `mock_aws` S3 create, put and head worked on 3.15; hypothesis 6.173.2 and pytest 9.2.0 import fine. I did not run the real test suite (it does not exist yet).

## 5. 3.15 features relevant to this project

Source: the 3.15.3 "What's New" page.

| Feature | Matters here? |
|---|---|
| **PEP 810 `lazy import`** (also `-X lazy_imports=all` / `PYTHON_LAZY_IMPORTS`) | Measured: the Lambda import set takes 159 ms eager and 8.5 ms with `lazy import`; the `-X` flag gives the same. But deferring only moves the cost to first use. On Lambda the init phase is the *cheap* place to pay it (boosted CPU, `preload()` already does so), so lazy imports would worsen the first-request latency for no gain. For the CLI it could replace the hand-written lazy edges (PEP 562 `__getattr__`, imports inside `main()`; 02 §8.1, 05 §8), but `lazy import` is a SyntaxError on 3.12-3.14, so any file using it needs a 3.15 floor. That is incompatible with a 3.12 library floor. `PYTHON_LAZY_IMPORTS=all` could be set for the service only, and would be a behaviour change (errors surface at first use), not worth it. Verdict: do not use; the manual machinery stays. |
| JIT | Experimental; 3.15 claims 7-12% on pyperformance; here about 5% on the PDF render, zero elsewhere. Not for production. |
| Free-threaded build | The architecture is synchronous with a threadpool; no benefit. Official macOS binaries now ship free-threading support by default; irrelevant. |
| **PEP 686 UTF-8 mode by default** | Verified: `sys.flags.utf8_mode` is 1 on 3.15 and 0 on 3.12-3.14 by default; `locale.getencoding()` is UTF-8. Pinning dev and CI to 3.15 would **hide** any `open()` or `read_text()` call without `encoding="utf-8"` that misbehaves on Windows riders with a legacy code page on 3.12-3.14. Rule: every text open names its encoding; run the floor-version leg on Windows too (or enable `-X warn_default_encoding` and treat `EncodingWarning` as an error in tests). For PDFs and golden bytes there is no effect, since the output is binary. |
| PEP 799 `profiling` package, Tachyon sampling profiler | Useful for development profiling (frame pointers on by default, PEP 831). No effect on the shipped code. Measured: no slowdown from frame pointers visible in my numbers. |
| PEP 829 package startup configuration files | Changes `.pth`-style startup handling. Not exercised here; watch for effects on editable installs and the Lambda zip layout **[unverified]**. |
| `frozendict`, `sentinel` builtins | No effect on pydantic models; do not use (floor 3.12). |
| Tail-call interpreter on Windows official binaries | Windows python.org builds only; rider-side, not our pin. |
| argparse changes in 3.15 | Not examined beyond the measured startup. |
| stdlib import-time reductions | None observed: bare startup and the cold set are equal to 3.14. |
| PEP 649 deferred annotations | Same as 3.14 (see 6.3). |
| zlib | 3.15 adds `adler32_combine`/`crc32_combine` only; no change to the deflate implementation noted. |

## 6. Assessment of the split (floor 3.12, pin 3.15)

### 6.1 CI matrix and cost
Test the floor (3.12) and the pin (3.15) on every PR; the in-between 3.13 and 3.14 on a weekly scheduled run. Rider default is also relevant: `uv tool install` picks the newest interpreter, so riders are on 3.15 now and will be on 3.16 in a year; a "latest" scheduled leg is warranted regardless.
- Pin (3.15): everything in 07 as now (`unit`, determinism, `cli-install-smoke` x5, image, `lambda-zip`, harness, mypy).
- Floor (3.12), per PR on Linux: `unit` (about 3 min) plus mypy with `python_version = "3.12"` plus an install smoke of the built wheel with `--python 3.12` on Linux and, because of PEP 686, Windows. That is two or three extra jobs, not a multiplication of the five-leg matrix. Cost for a public repo is minutes only; Windows and macOS minute multipliers apply on private repos **[unverified]**.

### 6.2 Determinism
The guarantee in 07 §12 is already "byte-identical within one environment (same lock, same CPython patch and zlib)". My result is stronger than required: the same SHA on 3.12 through 3.15 with the same zlib build. So the floor leg can even compare the full PDF hash against the pin on Linux when the zlib is the same, but I would keep it to cue sheet plus `pdf_summary` as 07 states, because the zlib differs between uv's builds, Debian's `python:3.15-slim` and Amazon Linux **[not measured]**, and CPython 3.14+ on Windows uses zlib-ng (3.14 What's New). Nothing in the 3.15 notes changes zlib or `hashlib`. Keep determinism tests on the single pin only.

### 6.3 Typing, tooling and pydantic
- mypy: `python_version = "3.12"` (the floor) so that code using newer typing features or syntax is rejected; run mypy on the pin too (cheap). Verified clean with `--python-version 3.12` on a 3.15 interpreter.
- ruff: `target-version = "py312"` (derived from `requires-python` if unset); the new syntax in 3.13-3.15 (unpacking in comprehensions, `lazy import`) is then flagged.
- **Deferred annotations differ and bite the floor**: verified with a model referencing a class defined later in the file with no quotes and no `__future__` import. On 3.12 and 3.13, `model_rebuild()` raises `NameError: name 'B' is not defined`. On 3.14 and 3.15 it works. Developing on 3.15 would therefore *not* catch this, and the 3.12 CI leg will. The fix is either to define classes in dependency order, or `from __future__ import annotations` in model modules (pydantic resolves it from the module namespace; imports under `TYPE_CHECKING` that appear in field annotations must still be real runtime imports). Make it a lint rule (ruff `FA`) plus the floor leg.
- 3.15 deprecations and removals: `-W always` on the import set showed no warnings from pydantic, pydantic-settings, reportlab, PIL, boto3, truststore on 3.14 or 3.15. The "Removed" list in 3.15 covers `ast`, `collections.abc`, `ctypes`, `datetime`, `glob`, `http.server`, `importlib`, `pathlib`, `platform`, `sre_*`, `sysconfig`, `threading`, `types`, `typing`, `wave`, `zipimport`; none is used in the architecture beyond `pathlib` and `typing` basics, and `grep` of the architecture found no use of the removed members (I did not diff the individual removed names against the code, because the code does not exist yet).

## 7. Options

| | Pros | Cons |
|---|---|---|
| **A. Floor 3.12, pin 3.15** | Longest runway (EOL 2031-10); newest rider default; tests the floor and the leading edge | No performance gain; 3.15.3 is 5 weeks old (two or three patch releases fewer than 3.14.11); boto3 and pydantic-core classifiers lack 3.15; UTF-8 default and deferred-annotation differences hide floor bugs unless the floor leg is mandatory |
| **B. Floor 3.12, pin 3.14 now, move to 3.15 later on a trigger** | Mature interpreter (3.14.11) for the first release; same measured performance; the later bump is a one-line change plus a determinism rerun | Another bump to do; 3.14 bugfix support ends 2027-10-01, so the bump falls inside the first year |
| **C. Floor 3.12, pin 3.12 (single version)** | Cheapest CI; floor equals pin; no hidden differences; fastest bare startup and `--help` | 3.12 EOL 2028-10-31 and Lambda deprecation 2029-01-10 shortens the pin's life; forgoes 3.14 niceties (argparse colour and suggestions) |

## 8. Is the 3.12 floor confirmed?
Yes. The measurements contradict no assumption: nothing in the design requires newer than 3.12, all dependencies and wheels exist for 3.12, and on 3.12 the CLI `--help` is 7 ms faster than on 3.14/3.15. It adds Ubuntu 24.04 LTS riders (Python 3.12.3) to the `pipx` audience. The cost is the floor leg, the `from __future__`/ordering rule, the two argparse kwargs behind a version guard, and the explicit `encoding="utf-8"` rule.

## 9. Recommendation

- **Is 3.15 for service, Lambda and dev worth it now, later, or never?** Not for performance: the measurements show none, and Lambda lifetime is identical to 3.13 and 3.14. It is worth it for lifecycle (EOL 2031-10 against 2030-10) and because riders on `uv` will be on 3.15 anyway. It is available and works today (wheels, base image, managed runtime, my smoke tests). So: **later, with a short fuse**, not never. Start the implementation on 3.14 (option B) and bump the pin to 3.15 when all of these hold: (1) 3.15.5 or later is out (about the mid-2027 patch cadence; at least 3.15.4), (2) pydantic-core and boto3 list 3.15 in their classifiers, (3) the first full CI run (harness, determinism, Lambda smoke in `public.ecr.aws/lambda/python:3.15-arm64`) is green on 3.15, and (4) it happens before the first PyPI release, so users never see a pin change. If you prefer to start on 3.15 immediately (option A), nothing I measured blocks it; the risk is only patch-level youth and the two hidden-difference traps, both covered by the mandatory 3.12 leg. Confidence: medium; I have measured the stack, not the project's real code.
- **Floor 3.12:** confirmed (section 8).
- Do not adopt PEP 810, the JIT, or free-threading.

## 10. Architecture sections that would change (list only; none edited)

Common to A and B (floor 3.12; pin per option):
- Brief `.claude/project_prompt.md`: Goal ("Python 3.14+"), the CLI install paragraph ("Python 3.14+ is a real hurdle"), the install-smoke bullet, the Toolchain bullet.
- `01-system-overview.md` Goals (line 17). `README.md` Overview (line 7), decision D26 (line 81).
- `02-core-library.md`: 0 Decision summary (C2 wording, add the encoding and annotation rules), 1.1 repo layout (`.python-version` description, floor versus pin), 1.3 pyproject (`requires-python = ">=3.12"`, `[tool.mypy] python_version = "3.12"`, ruff target, `FA` rule), 1.4 mypy note (line 252), provider base (`type FetchOutcome`, fine on 3.12), 8.2 wheel availability paragraph (extend to cp312 and cp315), 8.3 cost estimates (replace the 3.9-based estimates with the measured table).
- `03-http-service.md` section 5 Docker image (base image tag for the pin: `python:3.15-slim-trixie` or 3.14).
- `04-aws-lambda.md`: 5 Sizing and runtime (runtime row), 6 Deterministic zip build (Makefile `--python-version`, `compileall` interpreter), 6.1 Smoke test (base image tag), 7 SAM template (the two `Runtime:` lines), 11.4 (runtime check note).
- `05-cli.md`: 1 Summary parser row, 2 Module layout (`requires-python`), the `_args.py` listing and 9.3 (guard `color`/`suggest_on_error` by `sys.version_info`), 8 Startup time (add measured 14 ms on 3.12/3.13 and 21-22 ms on 3.14/3.15 and the stdlib allow-list note), 10.1 release channel, 10.3 download note, 10.4 README text (floor 3.12; Ubuntu 24.04 pipx works), 12.4 install smoke (floor leg plus latest leg).
- `06-testing-and-parity.md`: 2.2 Loader (harness venv Python), 7 CLI tests summary.
- `07-build-ci-and-security.md`: 1 Tooling (Python, mypy rows), 2.1 workflow list and the scheduled legs (weekly 3.13/3.14, latest), 2.2 (system-Python note), 2.3 job graph (floor job), 3.3 install-smoke matrix, 5 Lambda zip jobs (smoke image), 9 dependabot (pin bump flow), 12 Reproducibility (cross-version result and the zlib caveat), 13 Parameterised decisions.
- `08-implementation-plan.md`: M10, M14, M24.
- `09-open-questions.md` 3 Known risks (rewrite the "3.14 hurdle" row; add floor-bump risk at 3.12 EOL 2028-10 and the 3.15 trigger).

Only if the pin is **3.14** (option B first phase): the pin sections above keep today's 3.14 text, and the 3.15 trigger is recorded in 09 and 07 §13. Only if the pin is **3.15** (option A): the pin-specific edits go in 02 1.1/1.3, 03 section 5, 04 sections 5/6/6.1/7, 05 10.1/12.4, 06 2.2/7, 07 1/2.2/3.3/5/12 and 08 M24.
