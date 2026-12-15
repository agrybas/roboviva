# 05: The `roboviva` command-line tool

This document is the specification of the CLI adapter, which is the primary
use of the PyPI library deployment. It builds on:

- [02-core-library.md](02-core-library.md): `generate`, `Request`
  (including `Request.template` and `Request.from_params`), `Result`
  (including `Result.template`), `Services`, `SettingsBase`/`Settings`/
  `load_settings`, `ErrorCode`/`ERROR_TABLE`/`RobovivaError`, events, the
  template registry, stores, `roboviva.providers.hints.source_help`, and the
  `_fsutil`/`_userdirs` helpers.
- [06-testing-and-parity.md](06-testing-and-parity.md): the harness, the
  divergence map, the KNOWN_DIVERGENCES entries and the shared test doubles.
- [07-build-ci-and-security.md](07-build-ci-and-security.md): the canonical
  CI job definitions and the release workflow. This document specifies what
  the CLI's CI steps must prove; 07 holds the workflow YAML.

Names used here are the core's.

The person the CLI is built for is a rider who has never used Python. They copy
two lines from a README, type a route number, and expect a PDF in the folder
they are in. It must also work for someone who pipes the PDF into `lpr`, and
it must cost the HTTP service and Lambda nothing.

The CLI is an **adapter**. It does four things:

1. Turns argv and the environment into a core `Request` and `Services`.
2. Calls `generate`.
3. Turns the `Result` into a file or stdout, or a `RobovivaError` into one
   stderr line.
4. Exits with a code.

It holds no validation, no defaults, no error table, no provider knowledge and
no template knowledge of its own.

---

## 1. Summary

| Topic | Specification |
|---|---|
| Module | `src/roboviva/adapters/cli/`, a package containing `__init__.py` (`main`), `_args.py` (parser; help path), `_run.py` (generate path), `_output.py` and `_report.py`. `python -m roboviva` runs through `src/roboviva/__main__.py`. |
| Entry point | `[project.scripts] roboviva = "roboviva.adapters.cli:main"` |
| Parser | stdlib `argparse` with `allow_abbrev=False`. On Python 3.14+ the parser also turns on `color`, behind a version guard (§3.3). |
| Options | `SOURCE`, `-o/--output`, `-q/--quiet`, `-v/--verbose`, `--cache/--no-cache`, `--debug`, `-V/--version`, `-h/--help`. No template option on this branch. |
| Request | `Request.from_params({"source": [SOURCE]}, delivery=Delivery.BYTES)`. The template is the core default, `classic`. |
| Default output | `./<Result.filename>`, for example `54079314.pdf`. The CLI never parses a route ID, names a provider or names a template. |
| Overwrite | The default-named file is **always** overwritten, as `make_pdf.py` did (H4). A path named with `-o` is always overwritten. The CLI writes to no other path the user did not name. |
| Writes | Atomic. A temp file in the target's folder is fsynced and then `os.replace`d over the target. The final path component is replaced, never written through. |
| Exit codes | `exc.info.exit_code` from `ERROR_TABLE`. The CLI owns only 0 (ok), 7 (local output I/O) and 130 (SIGINT). |
| Configuration | Precedence is flags, then `ROBOVIVA_*` environment variables, then defaults. One `load_settings(env, Settings, CliSettings)` call raises one combined `ConfigurationError`. There is no config file and no credential flags. |
| Cache | Opt-in. The core's `FileSystemCache` + `FileSystemBlobStore`, rooted at `ROBOVIVA_CACHE_DIR` or `user_cache_dir("roboviva")`. |
| Startup | No pydantic, ReportLab, PIL, provider, `ssl`, `truststore`, `http.client`, `importlib.metadata` or extras on the `--help`/`--version`/usage-error path. Pydantic loads on the generate path only. A deterministic module-set gate runs in the install smoke job on every OS. |
| Install | Python 3.12 or newer (`requires-python = ">=3.12"`, H9). `uv tool install roboviva` from PyPI is recommended and brings its own Python. `uvx roboviva …` gives a one-off run. `pipx install roboviva` works with any OS Python ≥ 3.12, for example Ubuntu 24.04's. Wheels only, on five targets. The roboviva wheel has a fixed 4 MB hard ceiling. |
| Test seam | A test-only `sitecustomize.py` patches `roboviva.net.default_http_client` and the renderer `_BUILTIN` spec. There is no production hook. |

---

## 2. Module layout and entry points

```
src/roboviva/
  __init__.py            # core: lazy PEP 562 exports (generate, Request, Result, Services,
                         #       RobovivaError, resolve_source, __version__); imports no pydantic
  __main__.py            # from roboviva.adapters.cli import main; raise SystemExit(main())
  _version.py            # core: __version__ constant, equal to pyproject's static version (unit-tested)
  _fsutil.py             # core: atomic_write()   (shared by CLI output and the filesystem store)
  _userdirs.py           # core: user_cache_dir() (stdlib only)
  errors.py              # core: ErrorCode, ERROR_TABLE, RobovivaError family (pydantic-free)
  providers/hints.py     # core: static provider hints, source_help() (pydantic-free)
  stores/filesystem.py   # core: FileSystemCache, FileSystemBlobStore
  adapters/
    __init__.py          # EMPTY: never imports an adapter
    cli/
      __init__.py        # main(argv=None) -> int; the CLI-owned exit codes; the only public name.
                         #   Stdlib only at module level.
      _args.py           # parse_args(), build_parser(), exit_lines(). HELP PATH: imports argparse,
                         #   roboviva._version, roboviva._userdirs, roboviva.errors, roboviva.providers.hints
      _run.py            # run(args) -> int, CliSettings, _load(). GENERATE PATH: imports roboviva.contract,
                         #   roboviva.settings (pydantic), roboviva.services; imported only inside main()
      _output.py         # plan(), write(), UsageError, OutputError (stdlib + roboviva._fsutil)
      _report.py         # Reporter: events -> stderr lines; error lines; --debug dump (stdlib only)
```

- The CLI is a package so that the help path (`_args.py`) and the generate
  path (`_run.py`) are separate modules. The one edge from the help path to
  pydantic is the `import` of `_run` inside `main()`, after `parse_args` has
  returned. `_output.py`, which holds the platform edge cases, is unit-tested
  in isolation. The adapter is about 350 lines.
- The core owns `_fsutil.py` and `_userdirs.py`. The CLI's requirements on
  them are in §14.
- Every `.py` file carries the AGPL-3.0-or-later SPDX header plus a copyright
  line.
- Static import rules (import-linter, contracts in
  [02 §1.3](02-core-library.md#13-pyprojecttoml) and 07):
  - `roboviva.adapters.cli` must not import `fastapi`, `starlette`,
    `uvicorn`, `boto3`, `botocore`, `roboviva.adapters.http`,
    `roboviva.adapters.v1`, `roboviva.adapters.aws_lambda` or
    `roboviva.adapters.s3_store`. Pydantic is **not** on this list: the
    generate path uses the core's pydantic models.
  - `roboviva.adapters.cli._args` and the core modules it imports must not
    import `pydantic`, `pydantic_settings`, `pydantic_core` or any core module
    that does.
  - §8 adds the runtime check, which is authoritative.

`pyproject.toml`, CLI-relevant parts only. The core owns the file
([02 §1.3](02-core-library.md#13-pyprojecttoml)).

```toml
[project]
name = "roboviva"
version = "X.Y.Z"                                  # static; mirrored in roboviva/_version.py
requires-python = ">=3.12"                         # H9: library floor; service, Lambda and dev pin 3.14.x
dependencies = [
  "reportlab>=5.1,<6",                             # pulls Pillow and charset-normalizer
  "pydantic>=2.12,<3",                             # pulls pydantic-core (compiled), annotated-types, typing-inspection, typing-extensions
  "pydantic-settings>=2.10,<3",                    # pulls python-dotenv (installed, never imported)
  "truststore>=0.10",
]

[project.optional-dependencies]
server = ["fastapi>=0.115", "uvicorn>=0.34"]
aws    = ["boto3>=1.35"]

[project.scripts]
roboviva = "roboviva.adapters.cli:main"
```

`prog="roboviva"` is set explicitly, so `python -m roboviva --help` never
shows `__main__.py`.

---

## 3. Command shape

### 3.1 `roboviva --help`

The `SOURCE` lines come from `roboviva.providers.hints.source_help()`. It
reads the static hints in the core's built-in provider table and imports no
provider and no pydantic, so adding a provider changes this text without
touching the CLI. The numbers in "exit status" are generated from
`ERROR_TABLE` plus the CLI's own codes. The cache path is the real one for the
platform.

```
usage: roboviva [-h] [-V] [-o PATH] [-q | -v] [--cache | --no-cache] [--debug] SOURCE

Make a printable cycling cue sheet (PDF) from a route.

positional arguments:
  SOURCE              the route to use. One of:
                        a RideWithGPS route number
                        a ridewithgps.com/routes/<id> link

options:
  -h, --help          show this help and exit
  -V, --version       show the version and exit
  -o, --output PATH   where to save the PDF. Default: <route>.pdf in the current
                      folder, e.g. 54079314.pdf (replaced if it exists). If PATH is
                      a folder, the PDF is saved inside it. Use "-" to write the
                      PDF to standard output.
  -q, --quiet         print nothing except errors and warnings
  -v, --verbose       print more detail: what was fetched, cache use, timings
  --cache, --no-cache keep a copy of each cue sheet and skip re-rendering when the
                      route has not changed (default: off)
  --debug             on an unexpected error, print full details for a bug report

examples:
  roboviva 54079314                          saves 54079314.pdf here
  roboviva https://ridewithgps.com/routes/54079314
  roboviva 54079314 -o ~/Desktop/club-ride.pdf
  roboviva 54079314 -o - | lpr               print it directly (macOS, Linux)

environment:
  ROBOVIVA_CACHE=1           same as --cache
  ROBOVIVA_CACHE_DIR=PATH    cache folder (now: /Users/you/Library/Caches/roboviva)
  ROBOVIVA_HTTP_TIMEOUT=SEC  how long to wait for each network step (default: 5)
  ROBOVIVA_DEBUG=1           same as --debug
  NO_COLOR=1                 no colour in this help

exit status:
  0 done   2 bad command line or setting   3 route not found
  4 route provider error   5 network problem   6 could not make the PDF
  7 could not save the PDF   1 internal error (please report it)   130 interrupted

Roboviva only contacts the route provider. It sends no usage data and makes no
update checks. Report problems at https://github.com/<org>/roboviva/issues
```

### 3.2 Options

| Option | Env | Behaviour |
|---|---|---|
| `SOURCE` (required, exactly one) | — | Passed **verbatim** to the core as `Request.from_params({"source": [args.source]}, …)`. The CLI never strips it, converts it to an integer, or pattern-matches it. |
| `-o, --output PATH` | — | Where to save the PDF. `-` means stdout. If `PATH` is a folder, the PDF is saved inside it under the default name. See §5. |
| `-q, --quiet` | — | Silences progress and the final "Saved" line. Errors and warnings still print. Mutually exclusive with `-v`. |
| `-v, --verbose` | — | Adds the HTTP status, validator (ETag), retries, cache hit or miss and the cache folder, timings, the template id and version, and the absolute output path. |
| `--cache / --no-cache` | `ROBOVIVA_CACHE` | Turns the opt-in cache on or off (§7). `--no-cache` exists so that a flag can override `ROBOVIVA_CACHE=1`. Implemented with `argparse.BooleanOptionalAction`. |
| `--debug` | `ROBOVIVA_DEBUG` | Applies to internal errors (exit 1) only. Prints the traceback, including `__cause__`, and an environment dump: roboviva, Python, platform, the template id and version when known, dependency versions (reportlab, pillow, pydantic, pydantic-core, pydantic-settings, truststore) via `importlib.metadata`, imported lazily on this path only, and the value of `PYDANTIC_DISABLE_PLUGINS`. User errors never print a traceback. Implies `-v`. |
| `-V, --version` | — | Prints `roboviva X.Y.Z` from `roboviva._version`. Does not use `importlib.metadata`. |

Deliberately absent:

- `--timeout`: use the env var `ROBOVIVA_HTTP_TIMEOUT` instead.
- `--force`: not needed, because default output is always overwritten.
- A `--cache-dir` flag: `ROBOVIVA_CACHE_DIR` covers it.
- A cache-clearing command: the README gives the folder and says deleting it is
  safe.
- Credential flags: never, see §6.
- `--template` and any template option: `classic` is fixed on this branch
  (H5). §3.5 describes how a future flag plugs in.
- Subcommands. `SOURCE` will later be a file path, so `roboviva cache` would be
  ambiguous with a file called `cache`. Any future maintenance actions are
  flags, such as `--clear-cache`.

### 3.3 Parser skeleton

```python
# src/roboviva/adapters/cli/_args.py
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
from __future__ import annotations

import argparse
import sys

from roboviva._version import __version__


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    from roboviva._userdirs import user_cache_dir
    from roboviva.providers.hints import source_help      # static hints; imports no provider and no pydantic
    return build_parser(source_help(), str(user_cache_dir("roboviva")), exit_lines()).parse_args(argv)


def build_parser(source_help: list[str], cache_dir: str, exit_lines: str) -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="roboviva",
        description="Make a printable cycling cue sheet (PDF) from a route.",
        epilog=EPILOG.format(cache_dir=cache_dir, exit_lines=exit_lines),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        allow_abbrev=False,          # --out must not silently mean --output; keeps future options safe
    )
    if sys.version_info >= (3, 14):  # a 3.14+ constructor argument, stored as a same-named attribute
        p.color = True               # honours NO_COLOR / FORCE_COLOR / PYTHON_COLORS / TTY
    p.add_argument("source", metavar="SOURCE",
                   help="the route to use. One of:\n" + "\n".join(source_help))
    p.add_argument("-o", "--output", metavar="PATH", help=OUTPUT_HELP)
    talk = p.add_mutually_exclusive_group()
    talk.add_argument("-q", "--quiet", action="store_true",
                      help="print nothing except errors and warnings")
    talk.add_argument("-v", "--verbose", action="store_true",
                      help="print more detail: what was fetched, cache use, timings")
    p.add_argument("--cache", action=argparse.BooleanOptionalAction, default=None, help=CACHE_HELP)
    p.add_argument("--debug", action="store_true", default=None,
                   help="on an unexpected error, print full details for a bug report")
    p.add_argument("-V", "--version", action="version", version=f"roboviva {__version__}")
    return p


def exit_lines() -> str:
    """The 'exit status' epilog, generated from ERROR_TABLE plus the CLI-owned codes."""
    from roboviva.errors import ERROR_TABLE          # pydantic-free module; allowed on the help path
    ...
```

`default=None` on `--cache` and `--debug` means "not given on the command
line", so the value falls through to the environment (§6).

The library supports Python 3.12 and later (H9), so `_args.py` uses nothing
newer than 3.12 without a guard. `color` is an `ArgumentParser` keyword
argument only from 3.14. It is set as an attribute after construction, inside
a `sys.version_info` check, because the parser reads it when it formats help
and reports errors. That keeps the constructor call valid on every version and
the branch type-checked by mypy under `python_version = "3.12"` (mypy does
not report version-guarded branches as unreachable). On 3.12 and 3.13 the help
is plain; nothing else differs. A unit test pins both sides: with
`FORCE_COLOR=1`, `--help` contains ANSI escapes on 3.14+ and none on 3.12.

`suggest_on_error` is deliberately not used (D53). It only suggests for
`choices` values and subcommands; this CLI has neither, so a misspelled option
such as `--quite` gets no suggestion either way, and the setting would add a
version-dependent branch for no rider benefit.

### 3.4 How SOURCE is resolved

The CLI does not resolve `SOURCE`. `generate` calls the core's provider
registry, which is the same code `roboviva.resolve_source` exposes. An
unrecognised or invalid source raises `InvalidSource` (exit 2) **before any
network access**. The registry matches a bare route ID, an
`http(s)://ridewithgps.com/routes/<id>` URL, or a scheme-less
`ridewithgps.com/routes/<id>`.

The CLI sets `allow_local_sources=True` on `Services`. A future file provider
(`Access.LOCAL`) will therefore work from the CLI without any CLI change,
while it stays unreachable from HTTP and Lambda.

### 3.5 Templates

The core has a template layer (02 §11) with exactly one built-in template,
`classic`, which reproduces the legacy two-column Letter PDF. On this branch
the CLI exposes no way to choose a template:

- The CLI builds the request with `Request.from_params({"source": [...]})`,
  so `Request.template` takes the core default `"classic"`. The CLI never
  writes the string `classic` anywhere.
- `roboviva 123 --template x` is an argparse usage error (exit 2,
  "unrecognized arguments"), made before any network access. A test pins this
  and flips deliberately when selection lands.
- There is no `ROBOVIVA_TEMPLATE` variable (02 §7).
- `Result.template` (`TemplateRef(id, version)`) is shown by `-v` on the
  "Saved" line and in the `--debug` dump, so bug reports say which layout
  produced the sheet.

How a future `--template NAME` flag plugs in, with no template logic in the
CLI:

1. **Core, when selection is enabled** (02 §11.6): `Request.from_params`
   accepts `template`, and `format` becomes optional, defaulting to the
   template's medium. For `--help` to list the names without importing
   pydantic, the core adds a pydantic-free static table of template ids and
   titles next to its registry, as `providers/hints.py` does for providers.
2. **CLI**: one `add_argument("--template", metavar="NAME", help=…)` whose
   help lines come from that core table, and one line in `_run.py` that adds
   `"template": [args.template]` to the `from_params` mapping when the flag is
   given. There is no default, no name list and no validation in the CLI.
3. **Everything else already works.** An unknown name is `InvalidRequest`
   from `TemplateRegistry.get` (`unknown template 'x'; available: classic`,
   exit 2). `Result.filename` is template-qualified for non-`classic`
   templates (`54079314.compact-a4.pdf`), so two layouts never overwrite each
   other's default file. The cache key and fingerprint are template-aware in
   the core.
4. The one CLI change a non-PDF **medium** would need is wording: "PDF" in
   the help text and in the terminal-refusal message (§5.2).

---

## 4. `main()`

```python
# src/roboviva/adapters/cli/__init__.py   (abridged; stdlib only at module level)
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
import os, sys

EXIT_OK, EXIT_OUTPUT, EXIT_INTERRUPTED = 0, 7, 130        # CLI-owned; all others come from ERROR_TABLE


def main(argv: list[str] | None = None) -> int:
    from roboviva.adapters.cli._args import parse_args
    args = parse_args(argv)
    # ^ exits 0 on --help/--version and 2 on a usage error. Nothing on the §8.1 list has been imported.
    os.environ.setdefault("PYDANTIC_DISABLE_PLUGINS", "__all__")   # D43: before the first core model import
    try:
        from roboviva.adapters.cli._run import run         # the single lazy edge to pydantic and the core models
        return run(args)
    except KeyboardInterrupt:                              # also covers Ctrl-C while the generate path imports
        sys.stderr.write("roboviva: interrupted\n")
        return EXIT_INTERRUPTED
    except Exception as e:                                 # _run failed to import: a broken install or a CLI bug
        from roboviva.adapters.cli._report import internal_error
        return internal_error(e, debug=bool(args.debug))   # hint line, or traceback + env dump; returns 1
```

```python
# src/roboviva/adapters/cli/_run.py   (abridged; the generate path)
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
import argparse, os, sys
from collections.abc import Mapping
from pathlib import Path

from pydantic import Field

import roboviva
from roboviva.adapters.cli import EXIT_OK, EXIT_OUTPUT, _output, _report
from roboviva.contract import Delivery, Request
from roboviva.errors import ERROR_TABLE, ErrorCode, RobovivaError
from roboviva.settings import Settings, SettingsBase, load_settings


class CliSettings(SettingsBase):            # env prefix ROBOVIVA_, env-only sources: inherited from SettingsBase
    cache: bool = Field(False, description="1/0/yes/no/true/false/on/off")      # ROBOVIVA_CACHE
    cache_dir: Path | None = Field(None, description="a folder path")           # ROBOVIVA_CACHE_DIR
    debug: bool = Field(False, description="1/0/yes/no/true/false/on/off")      # ROBOVIVA_DEBUG


def run(args: argparse.Namespace) -> int:
    rep = _report.Reporter(stream=sys.stderr, quiet=args.quiet, verbose=args.verbose or bool(args.debug))
    try:
        core, cli = _load(args, os.environ)                 # ConfigurationError (every bad variable) -> exit 2
        rep.debug, rep.verbose = cli.debug, rep.verbose or cli.debug   # ROBOVIVA_DEBUG=1 implies -v, like --debug
        plan = _output.plan(args.output, stdout=sys.stdout) # UsageError (exit 2) or OutputError (exit 7), before the fetch
        services = roboviva.Services.from_env(
            os.environ,
            settings=core,
            allow_local_sources=True,
            on_event=rep.event,
            **_stores(cli),                                 # {} or {"cache": FileSystemCache(root), "blobs": FileSystemBlobStore(root)}
        )
        request = Request.from_params({"source": [args.source]}, delivery=Delivery.BYTES)
        result = roboviva.generate(request, services)
        assert result.data is not None                      # BYTES delivery guarantees data, including UNCHANGED
        written = _output.write(plan, result.filename, result.data)   # OutputError
        rep.saved(written, result)                          # -v adds the path, cache folder and result.template
        return EXIT_OK
    except RobovivaError as e:
        rep.error(e.message)                                # one line; the text is owned by the core
        if e.code is ErrorCode.INTERNAL_ERROR:
            rep.internal(e)                                 # hint line, or traceback + env dump with --debug
        return e.info.exit_code
    except _output.UsageError as e:
        rep.error(str(e)); return ERROR_TABLE[ErrorCode.INVALID_REQUEST].exit_code   # 2
    except _output.OutputError as e:
        rep.error(str(e)); return EXIT_OUTPUT
    except Exception as e:                                  # a bug in the CLI itself
        rep.internal(e); return ERROR_TABLE[ErrorCode.INTERNAL_ERROR].exit_code      # 1


_FLAG_ENV = {"cache": "ROBOVIVA_CACHE", "debug": "ROBOVIVA_DEBUG"}   # flag attribute -> variable it overrides


def _load(args: argparse.Namespace, env: Mapping[str, str]) -> tuple[Settings, CliSettings]:
    overrides = {var: "1" if value else "0"
                 for attr, var in _FLAG_ENV.items() if (value := getattr(args, attr)) is not None}
    merged = {k: v for k, v in env.items() if k.upper() not in overrides} | overrides     # flags > env > defaults
    return load_settings(merged, Settings, CliSettings)    # ONE ConfigurationError listing core and CLI problems
```

- `KeyboardInterrupt` is handled in one place, `main`. `generate` catches
  `Exception`, never `BaseException`, so Ctrl-C reaches `main` unchanged and
  exits 130; `atomic_write` has already removed its temp file in a `finally`.
- If an `on_event` callback raises an `Exception`, the core wraps it as
  `InternalError`. The CLI's `Reporter.event` never raises.
- Flag precedence follows 02 §7: the CLI builds the mapping
  `env | flag_overrides` before calling `load_settings`. Any existing key that
  differs only in case from an override is dropped first, so the core's
  case-folding cannot let `roboviva_cache=1` beat `--no-cache`. A flag also
  masks a bad value of the variable it overrides
  (`ROBOVIVA_CACHE=maybe roboviva 1 --no-cache` succeeds), because the bad
  value is never used.
- The CLI never builds a `Problem` body; that model is for HTTP and Lambda.
- `CliSettings` annotations name only types imported at module level in
  `_run.py` (`Path`, `bool`), never `TYPE_CHECKING`-only names, so pydantic
  resolves them on 3.12, where annotations are evaluated eagerly, as well as
  on 3.14+. The subprocess suite runs on the 3.12 floor leg of `unit` (07)
  as well as on the pin.

---

## 5. Output: paths, overwrite, atomic writes, stdout

### 5.1 The file name

The CLI never computes a name. After `generate` returns, it uses
`Result.filename`, for example `"54079314.pdf"`. The core builds that name
from `SourceRef.key`, the template (unqualified for `classic`) and the
renderer's extension.

### 5.2 Target planning

`_output.plan(args.output, stdout)` runs **before** `generate`. That way a
mistake on the command line is reported before any waiting on the network.

```
-o -    → STDOUT.
          If stdout is a TTY, refuse (exit 2):
          "roboviva: refusing to write a PDF to the terminal; use -o FILE or redirect (> file.pdf)"
-o PATH → expanduser(PATH), then:
          PATH is an existing directory, or ends with os.sep or os.altsep
              → FOLDER target <PATH>/<Result.filename>
                (if the folder does not exist: exit 7, before the fetch)
          otherwise
              → NAMED target PATH, used exactly as given (no extension is added)
                (if the parent folder does not exist: exit 7, before the fetch)
no -o   → DEFAULT target ./<Result.filename>
```

The CLI never creates folders, so a typo in a path can't silently create a
directory tree. A missing folder is reported like this:
`roboviva: cannot save to 'rides/x.pdf': the folder 'rides' does not exist`.

### 5.3 Overwrite rule

| Existing entry at the target | NAMED (`-o FILE`) | DEFAULT or FOLDER (`<route>.pdf`) |
|---|---|---|
| nothing | create | create |
| regular file, any content | replace | **replace** (as `make_pdf.py` did; H4) |
| symlink | replace **the link itself** with a regular file; the link's target is untouched | same |
| directory, FIFO, device | refuse, exit 7: `'<name>' exists and is not a file` | same |

- The final path component is replaced, never written through. A symlink in a
  **parent** folder resolves normally.
- Hard links behave the same way. The named entry gets a new file, and other
  names linked to the old file keep the old content.
- Both behaviours follow from "the CLI never writes to a path the user did not
  name" (D38).

### 5.4 Atomic writes (`roboviva._fsutil.atomic_write`)

1. Create a temp file in **the target's folder**:
   `mkstemp(dir=…, prefix=f".{name}.roboviva-", suffix=".tmp")`.
2. Write, `flush`, `os.fsync`, and close it.
3. Set its mode. When replacing a file, use the replaced file's mode;
   otherwise use `0o666 & ~umask`. The CLI is single-threaded and reads the
   umask once. The filesystem store passes `mode=0o600` explicitly.
4. `os.replace(tmp, target)`.

Behaviour on failure:

- A `finally` removes the temp file on any `BaseException`, including
  `KeyboardInterrupt`. A failed or interrupted run leaves any previous PDF
  untouched.
- The hidden temp file is part of writing the named file atomically. It is not
  "another path". A hard kill (`kill -9`) or a power loss mid-write can leave
  `.<name>.roboviva-*.tmp` behind. `docs/cli.md` documents this (D39).
- There is no startup sweep of stale temp files, because deleting files this
  run did not create would itself break the overwrite rule.

Windows and OS errors:

- On Windows, a PDF viewer holding the target open makes `os.replace` raise
  `PermissionError` (winerror 5 or 32). This gets its own message:
  `roboviva: cannot save 54079314.pdf: it is open in another program. Close it and try again.`
- A full disk, a read-only folder, or any other `OSError` exits 7, with
  `e.strerror` in the message and no traceback.

### 5.5 stdout, Windows, pipes

- The PDF is written with `sys.stdout.buffer.write(result.data)` followed by
  `flush()`. Python 3 opens the standard streams in binary mode at the
  `buffer` level on Windows too, so no `msvcrt.setmode` call is needed.
  Windows CI verifies the bytes round-trip (§12.4).
- Windows PowerShell 5.1 re-encodes native-command output on `>` and `|`.
  PowerShell 7.4+ preserves bytes. The README tells Windows riders to use
  `-o file.pdf`.
- `BrokenPipeError`, for example from `| head -c 100`, is handled by pointing
  fd 1 at `os.devnull` (the pattern the Python docs recommend) and exiting 7
  without a message.
- Refusing to write to a TTY happens before the fetch (§5.2).

---

## 6. Configuration

Precedence is **flags, then `ROBOVIVA_*` environment variables, then
defaults**. Settings are resolved once, in `_run._load` (§4), with a single
`load_settings(env, Settings, CliSettings)` call (02 §7).

| Variable | Declared by | Default | Meaning |
|---|---|---|---|
| `ROBOVIVA_CACHE` | `CliSettings` | off | same as `--cache` |
| `ROBOVIVA_CACHE_DIR` | `CliSettings` (the HTTP service declares the same variable for the same store) | `user_cache_dir("roboviva")` | cache root |
| `ROBOVIVA_DEBUG` | `CliSettings` | off | same as `--debug` |
| `ROBOVIVA_HTTP_TIMEOUT` | core `Settings` | 5 | seconds per socket operation |
| `ROBOVIVA_HTTP_ATTEMPTS` | core `Settings` | 3 | attempts on timeout |
| `ROBOVIVA_HTTP_TOTAL_TIMEOUT` | core `Settings` | 20 | wall-clock budget across attempts |
| `ROBOVIVA_MAX_RESPONSE_BYTES` | core `Settings` | 32 MiB | upstream body cap |
| `ROBOVIVA_RWGPS_API_KEY` | core `Settings` (`SecretStr`) | unset | future private routes; env only, never echoed |
| `ROBOVIVA_USER_AGENT` | core `Settings` | `roboviva/<version>` | outbound User-Agent |

The closed list of variables is in [02 §7](02-core-library.md#7-settings-robovivasettings).

- Boolean values use the core's single grammar (pydantic's): `1/0`,
  `true/false`, `yes/no`, `on/off` and `t/f/y/n`, case-insensitive.
- A bad value in any variable, core or CLI, is collected by `load_settings`,
  which raises **one** `ConfigurationError` (`invalid_configuration`, exit 2)
  whose one-line message lists every problem, joined by `"; "`. The message
  text comes from each field's `description`; `SecretStr` fields never echo
  their input.
- Unknown `ROBOVIVA_*` variables are ignored, as everywhere in the core.
- There is no config file. pydantic-settings' env-file and secrets-directory
  sources are disabled in `SettingsBase`.
- No core setting has a flag. A future flag would be one more entry in
  `_FLAG_ENV`, mapping it onto its variable.
- Credentials never come from flags, because flags end up in shell history and
  `ps`. `ROBOVIVA_RWGPS_API_KEY` is a `SecretStr`, redacted from `-v` and
  `--debug` output, and events never carry it.
- `HTTPS_PROXY`, `HTTP_PROXY` and `NO_PROXY` are honoured by the stdlib HTTP
  client.

---

## 7. The opt-in cache

- **Implementation.** The core's `roboviva.stores.filesystem.FileSystemCache`
  and `FileSystemBlobStore`, both constructed on the same `root`. The CLI has
  no cache code of its own.
- **Root.** `ROBOVIVA_CACHE_DIR` if set, otherwise
  `roboviva._userdirs.user_cache_dir("roboviva")`. The default is never next
  to the output.

  | Platform | Path |
  |---|---|
  | Windows | `%LOCALAPPDATA%\roboviva\Cache` |
  | macOS | `~/Library/Caches/roboviva` |
  | Linux and other | `$XDG_CACHE_HOME/roboviva` if that is absolute, else `~/.cache/roboviva` |

  These are stdlib-only and are the same paths `platformdirs` would return.
  A parametrised unit test pins them. The store creates the root, with mode
  0700, on first write.
- **Wiring.** `--cache` passes `cache=` and `blobs=` to `Services.from_env`.
  Without it, both are `None` and the run is stateless.
- **Behaviour (core).** The artifact key is `ridewithgps/<id>.pdf` for
  `classic`. `generate` sends a conditional request only when the stored
  fingerprint (roboviva version, renderer revision, template id and version)
  matches, so a new release, renderer revision or template version never
  reuses an old PDF. A match returns `Outcome.UNCHANGED`, with `data` read
  from the blob and nothing rendered.
- **Store failures.** A store write failure under `Delivery.BYTES` becomes a
  `WARNING` event and the run still succeeds. The CLI prints
  `roboviva: warning: <message>` and carries on. Store read errors are cache
  misses.
- **Concurrency.** Simultaneous runs each write atomically, and the last
  writer wins. There are no locks.

---

## 8. Startup time

### 8.1 Modules that must not load on `--help` or `--version`

The fast path is every run that argparse ends: `--help`, `--version`, and
usage errors such as a missing `SOURCE`. Pydantic is the core's modelling
library (H7), so the rule is about **where** it loads: never on the fast
path, freely on the generate path.

**roboviva modules: allow-list.** On the fast path, the only `roboviva`
modules that may load are:

`roboviva`, `roboviva._version`, `roboviva._userdirs`, `roboviva.errors`,
`roboviva.providers`, `roboviva.providers.hints`, `roboviva.adapters`,
`roboviva.adapters.cli`, `roboviva.adapters.cli._args`.

Anything else under `roboviva.` fails the gate. That covers, among others,
the pydantic-bearing modules (`_base`, `contract`, `model`, `settings`,
`problem`, `events`, `ports`, `services`, `templates`, `providers.registry`,
`providers.base`, `adapters.cli._run`) and the lazy-by-contract modules
(`api`, `pipeline`, `sheet`, `renderers`, `providers.ridewithgps`, `net`,
`stores`), as well as the other adapters.

**Third-party and stdlib modules: deny-list.**

| Forbidden | Why |
|---|---|
| `pydantic`, `pydantic_core`, `pydantic_settings`, `annotated_types`, `typing_inspection`, `typing_extensions`, `dotenv` | Pydantic stack (H7): generate path only |
| `reportlab`, `PIL`, `charset_normalizer` | Rendering stack; tens of ms |
| `truststore`, `ssl`, `http.client`, `urllib.request`, `email` | Needed only when fetching |
| `importlib.metadata` | `--version` reads `_version.py`, and there is no entry-point discovery |
| `fastapi`, `starlette`, `uvicorn`, `boto3`, `botocore` | Extras; never on any CLI path |

Expected stdlib on the fast path: `argparse`, `os`, `sys`, `pathlib`, `enum`,
`typing`; on 3.14+ also `_colorize` and what it pulls in (`dataclasses`,
`inspect`, `re`, `shutil`). The rules above are the same on every supported
version.

The `--version` action exits inside `parse_args`, before `main` imports
anything else.

On the generate path, everything in the core may load, including pydantic,
ReportLab and the network stack. Pydantic's plugin loader reads installed
entry points through `importlib.metadata` when the first model is built; that
is outside the CLI's code. Every adapter disables pydantic plugins (D43):
`main()` runs `os.environ.setdefault("PYDANTIC_DISABLE_PLUGINS", "__all__")`
before it imports `_run`, so the generate path does no entry-point scan and no
third-party plugin can hook validation. `setdefault` respects a value the
rider has set; library callers of `generate` are untouched.

**Lazy imports and the floor.** Every mechanism that keeps the fast path
light is a manual one, because it must hold on Python 3.12–3.14, where PEP 810
does not exist: `_args.py` imports only the allow-listed modules, `main()`
imports `_run` inside the function, `source_help()` comes from
`providers.hints`, and `roboviva.errors` serves `problem*` through a module
`__getattr__` (02 §8.4). None of these mechanisms exists only for speed, so
none is replaced. **The CLI declares no `__lazy_modules__`** in any of its
modules. `__init__.py` and `_args.py` need everything they import. `_run` is
reached lazily already and always needs the API (02 §8.4 table). On 3.15
installs, the CLI still gains from the core's own declaration in
`roboviva/api.py`: a cache-hit run (`--cache`, upstream unchanged) does not
load the sheet builder. On every version it does not load ReportLab, thanks to
the light `renderers/pdf/__init__`. The CLI never calls `preload()`; that is
for long-lived processes (HTTP service, Lambda INIT), and a one-shot run would
only pay for imports a cache hit does not need.

### 8.2 Budget and enforcement

- **Gate 1 (enforcing, deterministic, every install-smoke leg).** The
  module-set check runs inside the `cli-install-smoke` job ([07 §3.3](07-build-ci-and-security.md#33-cli-install-smoke-install-smoke-test-matrix)) against the
  console script that job just installed, on every OS leg. There is no
  separate startup job. For each of `--help` (exit 0), `--version` (exit 0)
  and no arguments (exit 2), it runs the script with
  `PYTHONPROFILEIMPORTTIME=1`, parses the module names from stderr, and fails
  on any module outside the §8.1 rules. The executable form of §8.1 is one
  stdlib-only file, `tests/support/startup_gate.py`. The smoke job runs it as
  a script, and `tests/packaging/test_import_time.py` (06) imports its
  constants, so there is one list. The import-linter contracts (§2) are the
  static complement.

  The gate runs on the 3.12 floor legs and on the 3.14 pin legs (§12.4), and
  the same assertions must hold on both. Neither version has PEP 810, so every
  import is eager on both legs and the gate sees the full module set. On 3.15
  and later, a module bound through `__lazy_modules__` but never used does not
  appear in the `PYTHONPROFILEIMPORTTIME` output (it appears as its own line
  only when reified), exactly as it is absent from `sys.modules`. Lazy listing
  can therefore only hide an import, never add one, so the 3.12 leg stays the
  authoritative one on every pin. The gate removes every `PYTHON*` variable from the child
  environment, so `PYTHON_LAZY_IMPORTS=all` on a runner cannot make the fast
  path look lighter than a rider's.

  ```python
  # tests/support/startup_gate.py   (stdlib only; never packaged)
  # SPDX-License-Identifier: AGPL-3.0-or-later
  import os, subprocess, sys

  ALLOWED_ROBOVIVA = {"roboviva", "roboviva._version", "roboviva._userdirs", "roboviva.errors",
                      "roboviva.providers", "roboviva.providers.hints", "roboviva.adapters",
                      "roboviva.adapters.cli", "roboviva.adapters.cli._args"}
  FORBIDDEN = {"pydantic", "pydantic_core", "pydantic_settings", "annotated_types", "typing_inspection",
               "typing_extensions", "dotenv", "reportlab", "PIL", "charset_normalizer", "truststore", "ssl",
               "http.client", "urllib.request", "email", "importlib.metadata",
               "fastapi", "starlette", "uvicorn", "boto3", "botocore"}
  CASES = ((["--help"], 0), (["--version"], 0), ([], 2))

  def violations(mods: set[str]) -> set[str]:
      bad = {m for m in mods if any(m == f or m.startswith(f + ".") for f in FORBIDDEN)}
      return bad | {m for m in mods if (m == "roboviva" or m.startswith("roboviva.")) and m not in ALLOWED_ROBOVIVA}

  def check(script: str) -> list[str]:
      problems = []
      for argv, want in CASES:
          env = {k: v for k, v in os.environ.items() if not k.startswith(("ROBOVIVA_", "PYTHON"))}
          p = subprocess.run([script, *argv], capture_output=True, text=True, env=env | {"PYTHONPROFILEIMPORTTIME": "1"})
          mods = {l.rsplit("|", 1)[-1].strip() for l in p.stderr.splitlines() if l.startswith("import time:")}
          if p.returncode != want or (bad := violations(mods)):
              problems.append(f"{argv}: exit {p.returncode} (want {want}), forbidden: {sorted(bad)}")
      return problems

  if __name__ == "__main__":                        # python startup_gate.py <path to roboviva console script>
      sys.exit("\n".join(check(sys.argv[1])) or 0)
  ```

- **Gate 2 (informational, `ubuntu-24.04` 3.14 pin leg of the smoke job).** Takes the median of
  9 runs of `roboviva --version`, minus the median of 9 runs of
  `python -c pass` on the same runner. The **target is ≤ 30 ms** of overhead
  over a bare interpreter start. Above 60 ms the job emits a warning
  annotation, but it never fails the build, because wall-clock times on shared
  runners are noisy. Measured on a laptop (02 §8.3), `--help` costs about
  14 ms in total on 3.12/3.13 and 21–22 ms on 3.14/3.15. The difference is
  stdlib `argparse` importing `_colorize` on 3.14+, not the project's
  kwargs. The first implementation milestone records a runner baseline.
- **Gate 3 (informational).** Prints the top 10 cumulative `-X importtime`
  entries for a scripted render on the 3.14 pin leg, so regressions on the
  generate path show up in review. On 3.15 and later a lazily imported module
  is listed where it is reified, not under its importer; a report from such an
  interpreter is read with that in mind.

### 8.3 Generate-path cost

Measured on an Apple M4 with uv-managed CPython 3.12–3.15 (02 §8.3). The
totals agree within a few percent across versions. Gate 3 records runner
figures at M14:

| Step | Measured |
|---|---|
| Interpreter start, parser, help-path modules | ~14 ms (3.12/3.13), ~21–22 ms (3.14/3.15) |
| `pydantic` + `pydantic_settings` import | ~45–50 ms |
| Core model classes built | ~5–6 ms |
| `urllib.request` (plus `ssl`, `truststore` on the first fetch) | ~12 ms and up |
| ReportLab + Pillow import | ~30 ms, plus font registration on the first render |
| **Local overhead around the network** | **~0.1–0.15 s** |

Pydantic accounts for about half of that. The fetch (0.3–1.5 s) dominates
what the rider waits for, and a two-page render takes about 15 ms, so a run
takes about one to two seconds in total. A cache-hit run skips ReportLab and
Pillow on every version. No gate fails on these numbers.

---

## 9. Errors, exit codes, messages, progress

### 9.1 Exit codes

The CLI has **no** error dictionary of its own. For a `RobovivaError` it exits
with `exc.info.exit_code` from `ERROR_TABLE`, which is defined in
[02 §6.2](02-core-library.md#62-errors-errorspy-and-the-canonical-mapping-d4).
The core's own test checks that the table covers every `ErrorCode`. The table
below shows the resulting codes for readers.

| Exit | Source | Cause | Example |
|---:|---|---|---|
| 0 | CLI | success | |
| 1 | core | `internal_error`. Also any non-`RobovivaError` raised in the CLI's own code, or a failure to import the generate path (a CLI bug or a broken install). | |
| 2 | core | `invalid_request`, `invalid_source`, `invalid_configuration` | `roboviva ""`; `roboviva abc`; `ROBOVIVA_HTTP_TIMEOUT=fast` |
| 2 | argparse / CLI | usage errors, including unknown options such as `--template`; `-o -` to a terminal | `roboviva` with no SOURCE |
| 3 | core | `route_not_found` | 404, or a private route |
| 4 | core | `upstream_unavailable`, `upstream_invalid_response` | HTTP 503; malformed JSON |
| 5 | core | `upstream_unreachable` (reason: dns, connect, tls, timeout, budget) | offline; 3 timeouts |
| 6 | core | `render_failed` | the renderer raised |
| 7 | core | `storage_failed` (not reachable from the CLI, which uses BYTES delivery) | |
| 7 | **CLI** | local output I/O: missing folder, target is a directory, Windows lock, disk full, broken pipe | |
| 130 | **CLI** | `KeyboardInterrupt` (128 + SIGINT) | Ctrl-C |

Exit 7 is shared on purpose: both meanings are "could not save the PDF". A
CLI test checks that the help epilog lists every distinct `exit_code` in
`ERROR_TABLE`, and that the CLI-owned codes are exactly 0, 7 and 130.

### 9.2 Messages

- Every error is **one line** on stderr: `roboviva: <message>`. The core owns
  `RobovivaError.message`, and every adapter shows it verbatim. The CLI adds
  only the prefix.
- Error text never contains URLs with query strings, file paths of the
  installation, or exception reprs.
- The canonical wording is the core's message table
  ([02 §6.2](02-core-library.md#62-errors-errorspy-and-the-canonical-mapping-d4)):

  | Code (reason) | Message |
  |---|---|
  | `invalid_source` | `'abc' is not a RideWithGPS route number or a ridewithgps.com/routes/<id> link` (built by the core from the provider's static hints, the same phrases `--help` lists) |
  | `invalid_source` (host) | `links from example.com are not supported; use a RideWithGPS route number or link` |
  | `route_not_found` | `route 54079314 was not found on RideWithGPS; check the number` / `route 54079314 is private on RideWithGPS` |
  | `upstream_unavailable` | `RideWithGPS had a problem (HTTP 503); try again later` |
  | `upstream_invalid_response` | `RideWithGPS sent a response Roboviva could not read; try again later` |
  | `upstream_unreachable` (dns) | `could not look up ridewithgps.com; check your internet connection` |
  | `upstream_unreachable` (connect) | `could not connect to ridewithgps.com; check your internet connection` |
  | `upstream_unreachable` (timeout, budget) | `ridewithgps.com did not respond in time (3 tries); try again later` |
  | `upstream_unreachable` (tls) | `secure connection to ridewithgps.com failed (certificate problem); see "Network errors" in the README` |
  | `render_failed` | `could not make the PDF for route 54079314; please report this route number` |
  | `invalid_configuration` | `ROBOVIVA_HTTP_TIMEOUT must be a number of seconds, got 'fast'; ROBOVIVA_CACHE must be 1/0/yes/no/true/false/on/off, got 'maybe'` |

- An internal error without `--debug` prints the core's message plus one hint
  line:
  `roboviva: internal error. This is a bug: please run again with --debug and report the output at https://github.com/<org>/roboviva/issues`.
  With `--debug`, the traceback and the environment dump follow.

### 9.3 Progress, quiet, verbose

Progress goes to stderr as one plain ASCII line per stage. There are no
spinners and no `\r` tricks: a run takes a second or two, and plain lines
survive logs, CI and `2>file`. Python's stderr uses
`errors="backslashreplace"`, so a route name in Greek can't crash on a cp1252
redirect.

The `Reporter` maps core `Event`s to lines, using the core's fixed detail keys:

| Stage | Detail keys | Default output | Extra with `-v` |
|---|---|---|---|
| `FETCH_START` | — | `Fetching {source.display}...` (for example `Fetching RideWithGPS route 54079314...`) | |
| `RETRY` | `attempt`, `attempts` | — | `  retry {attempt}/{attempts}` |
| `FETCH_DONE` | `status`, `validator`, `seconds` | — | `  HTTP {status}, ETag {validator}, {seconds:.2f} s` |
| `NOT_MODIFIED` | `validator` | `Route unchanged since last run; using the saved cue sheet` | |
| `RENDER_START` | `name`, `length_mi`, `entries` | `Rendering "{name}" ({length_mi:.1f} mi, {entries} cues)...` (`Rendering route...` if `name` is empty) | |
| `RENDER_DONE` | `seconds`, `bytes`, optional `pages` | — | `  {pages} pages, {bytes} bytes, {seconds:.2f} s` |
| `WARNING` | `message`, `code` | `roboviva: warning: {message}` (also under `-q`) | |
| (CLI, after write) | — | `Saved 54079314.pdf` | absolute path, `template {id} v{version}` from `Result.template`, cache folder |

- `-q` prints nothing on success except warnings. A warning can explain why
  the next run is slow, so it is never silenced.
- Our own lines use no colour. On 3.14+ the help text uses argparse's
  colour, which already honours `NO_COLOR`, `FORCE_COLOR`, `PYTHON_COLORS` and
  TTY detection.
- The core never prints and never configures logging. With `--debug`, the CLI
  attaches a stderr handler at DEBUG to `logging.getLogger("roboviva")`.

---

## 10. Installation, release channel, wheels, fonts

### 10.1 Release channel

- Riders install from **PyPI**, project `roboviva`. That is the only channel
  the README names. Versions follow SemVer, `0.x` until cutover; release notes
  are on the GitHub Releases page.
- Publishing is specified in [07 §11](07-build-ci-and-security.md#11-release-and-deployment-pipeline): trusted publishing from
  the tagged build, after the other deployments are verified, behind a manual
  gate. The published wheel is the exact file the `cli-install-smoke` job
  tested.
- **First release: install from TestPyPI.** The first release is published to
  TestPyPI before PyPI. The release workflow then runs these CLI-owned steps
  on `macos-15`, `ubuntu-24.04` and `windows-2025`, with `enable-cache: false`
  and a fresh `UV_CACHE_DIR`. Later releases skip this stage unless they
  change packaging metadata. PyPI publish is the last release step, behind the
  `pypi` environment.

  1. Wait until `roboviva==X.Y.Z` appears on the TestPyPI simple index, for
     up to 10 minutes.
  2. Check that the SHA-256 of the TestPyPI wheel, read from
     `https://test.pypi.org/pypi/roboviva/X.Y.Z/json`, equals the CI wheel's
     SHA-256.
  3. Install by name, as a rider will:
     `uv tool install --managed-python --python 3.14 --no-build --index-url https://test.pypi.org/simple/ --extra-index-url https://pypi.org/simple/ "roboviva==X.Y.Z"`.

     In uv, `--extra-index-url` takes priority over `--index-url`, and the
     default `first-index` strategy takes each package from the first index
     that has it. Dependencies therefore come from PyPI, never from TestPyPI
     uploads under the same names. `roboviva` comes from TestPyPI because PyPI
     has no `roboviva` yet. If PyPI already has the project, the pinned
     install fails loudly rather than installing a different file.
  4. Run `roboviva --version` (it must print `roboviva X.Y.Z`), Gate 1, and
     the offline render (§12.4).

  The legs and the YAML are in 07.

### 10.2 Wheel availability

Every supported interpreter, 3.12 through 3.15, gets wheels on every target
(02 §8.2, and [reports/python-3.15-evaluation.md](reports/python-3.15-evaluation.md) for cp315).

| Package | Wheel(s) | Coverage of the five targets (macOS arm64/x86_64, Linux x86_64/arm64, Windows x86_64) | Licence |
|---|---|---|---|
| `roboviva` | `py3-none-any`, with fonts as package data | all | AGPL-3.0-or-later |
| `reportlab` 5.1.x | `py3-none-any` only (the C accelerators are the optional `rl_accel`, which is not used) | all | BSD-3 |
| `pillow` ≥ 13 (required by ReportLab 5) | cp312, cp313, cp314, cp315: macOS x86_64 and arm64, manylinux_2_28 x86_64/aarch64, win_amd64 | all | MIT-CMU |
| `charset-normalizer` (required by ReportLab) | cp312–cp315 for all targets, plus `py3-none-any` | all | MIT |
| `pydantic` | `py3-none-any` | all | MIT |
| `pydantic-core` (required by pydantic) | cp312, cp313, cp314, cp315: `macosx_11_0_arm64`, `macosx_10_12_x86_64`, `manylinux_2_17_x86_64`, `manylinux_2_17_aarch64`, `win_amd64` | all | MIT |
| `pydantic-settings` | `py3-none-any` | all | MIT |
| `annotated-types`, `typing-inspection`, `typing-extensions` (required by pydantic) | `py3-none-any` | all | MIT / MIT / PSF-2.0 |
| `python-dotenv` (required by pydantic-settings; installed, never imported) | `py3-none-any` | all | BSD-3 |
| `truststore` | `py3-none-any` | all | MIT |

- Pillow and pydantic-core are the only compiled dependencies.
- Pillow's Linux wheels set the floor at **glibc ≥ 2.28**: Debian 10+,
  Ubuntu 20.04+, RHEL 8+. Alpine and Windows arm64 are not tested targets.
- The guarantee is enforced by CI, not by this table. The `build` job's
  wheel-availability step resolves every dependency wheels-only for each
  target (02 §8.2). The install smoke installs with `--no-build`, so falling
  back to an sdist fails loudly instead of trying to compile.

### 10.3 Fonts and wheel size

The fonts and their licence files ship in the wheel under
`roboviva/renderers/pdf/assets/fonts/` and are read with
`importlib.resources`. The sheet never uses fonts installed on the user's
machine.

| Font | Faces | Coverage | Licence |
|---|---|---|---|
| Liberation Sans 2.1.x | Regular, Bold, Italic, BoldItalic (about 1.6 MB) | Latin, Greek, Cyrillic | SIL OFL-1.1 |
| `RobovivaSymbols.ttf`, a five-glyph font built from Noto Sans Symbols 2 | — (about 2 KB) | mountain, danger, first aid, double arrow, replacement | SIL OFL-1.1 |

- Characters outside Liberation Sans's coverage (Japanese, Chinese, Korean,
  Arabic, Hebrew, Thai, Indic scripts and so on) print as the replacement
  character `�`. The PDF is still produced, this is not an error, and the
  README says so. A future template may bundle more fonts.
- The roboviva wheel is expected to be 2.0–2.5 MB. CI enforces a **hard
  4 MB ceiling**, a single constant in `tools/check_wheel_size.py` that
  changes only in a reviewed PR. There is no baseline file and no ratchet. The
  gate runs in the `build` job ([07 §3.2](07-build-ci-and-security.md#32-build-build-once-and-the-size-gate)).
  The compiled dependencies (Pillow, pydantic-core) are not counted here; they
  count against the Lambda and image size gates. Wheel size is download time
  on a rider's connection.
- A first install downloads roughly 15 MB of wheels (roboviva, Pillow,
  pydantic-core, ReportLab and the small pure-Python packages). If the rider
  has no Python 3.12 or newer (or runs `uv tool install` without one), uv also
  downloads a managed interpreter once. M15
  measures both, and `docs/cli.md` states the measured figures.

### 10.4 README install section (draft for riders)

> ## Install
>
> Roboviva runs on macOS, Windows and Linux. You don't need Python: the
> installer below fetches a suitable version for you. If you already have
> Python 3.12 or newer, Roboviva uses that.
>
> **1. Install `uv`**, a small installer for Python tools. You only do this once.
>
> - macOS or Linux: open **Terminal** and paste:
>   ```
>   curl -LsSf https://astral.sh/uv/install.sh | sh
>   ```
> - Windows: open **PowerShell** and paste:
>   ```
>   powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
>   ```
>
> Then **close the window and open a new one**.
>
> **2. Install Roboviva:**
> ```
> uv tool install roboviva
> ```
> This downloads the latest release of Roboviva from PyPI, the Python package
> index (https://pypi.org/project/roboviva/). That is the only official place
> Roboviva is published. What changed in each release is listed at
> https://github.com/<org>/roboviva/releases.
>
> **3. Make a cue sheet.** The route number is in the RideWithGPS address bar
> (`ridewithgps.com/routes/54079314` → `54079314`):
> ```
> roboviva 54079314
> ```
> That saves `54079314.pdf` in the current folder. If the file is already
> there, it is replaced with the latest version of the route.
>
> To save it somewhere else: `roboviva 54079314 -o ~/Desktop/club-ride.pdf`.
> You can also paste the whole link: `roboviva https://ridewithgps.com/routes/54079314`.
>
> **Just trying it once?** `uvx roboviva 54079314` runs it without installing.
>
> **Update:** `uv tool upgrade roboviva` · **Remove:** `uv tool uninstall roboviva`
>
> **Go back to an earlier version:** `uv tool install roboviva==0.3.0`
> (use the version number from the releases page). Until version 1.0, a new
> release may change how the command or the sheet behaves.
>
> **"command not found" or "not recognized"?** Run `uv tool update-shell`,
> then open a new window.
>
> **Already use pipx?** `pipx install roboviva` works with Python 3.12 or
> newer, including the system Python of Ubuntu 24.04 (`sudo apt install pipx`).
> Older systems (for example Ubuntu 22.04, Debian 12, the macOS system Python)
> need the `uv` steps above.
>
> **Windows:** save with `-o file.pdf`. Don't use `>`: Windows PowerShell 5
> corrupts binary files that way.
>
> **Languages:** route names and notes in Latin, Greek and Cyrillic scripts
> print correctly. Other scripts (for example Japanese, Chinese, Korean,
> Arabic, Hebrew, Thai) print as `�`.
>
> **Network errors.** Roboviva only talks to RideWithGPS. It sends no usage
> data and doesn't check for updates. It trusts the same certificates as your
> operating system, so it works wherever your web browser does. Behind a
> company proxy, set `HTTPS_PROXY` as you would for other tools. If you see
> "certificate problem", ask your IT department: the proxy's certificate isn't
> trusted by your system.
>
> **Linux:** needs glibc 2.28 or newer (Ubuntu 20.04+, Debian 10+, RHEL 8+).

### 10.5 `docs/cli.md` outline

`docs/cli.md` is the user reference. It covers:

- every option and environment variable
- the exit-code table (§9.1)
- output and overwrite rules (§5), including the note that a hard kill can
  leave a hidden `.<name>.roboviva-*.tmp` file, which is safe to delete
- the cache folder per platform, and that deleting it is safe
- the script coverage of the bundled font
- the release channel, versioning, and how to pin or go back to a version
- the measured download size of a first install
- troubleshooting: PATH, certificates, proxies, PowerShell redirection

---

## 11. Network behaviour

- The only outbound traffic is the provider's requests. They go through
  `roboviva.net.default_http_client(settings)`: stdlib urllib, TLS verified by
  `truststore` against the OS trust store, per-operation timeouts
  (`ROBOVIVA_HTTP_TIMEOUT`), a total budget (`ROBOVIVA_HTTP_TOTAL_TIMEOUT`),
  and a response-size cap.
- ReportLab, Pillow and pydantic do no network I/O.
- There is no telemetry, no update check, no font download, and no version
  lookup on `--version`.
- The fetch URL stays `http://ridewithgps.com/…` on this branch (H1).
  RideWithGPS redirects it to https, so TLS roots matter today. The nightly
  live job (§12.4) verifies them.
- `User-Agent: roboviva/<version>`. It carries no user or host details.
- Failures are classified by the core. `upstream_unreachable` carries a
  `reason`: dns, connect, tls, timeout or budget. The CLI prints `e.message`
  and exits with `e.info.exit_code`.
- Being offline and a DNS failure can't be told apart without probing other
  hosts, which would itself be extra traffic. The DNS message therefore says
  "check your internet connection".

---

## 12. Tests

### 12.1 The scripted provider in a subprocess: the `sitecustomize` shim

The CLI is tested as a real subprocess of the **installed console script**,
with no network. A test-only shim, `tests/support/cli_shim/sitecustomize.py`
(never packaged), is placed first on `PYTHONPATH`, together with
`tests/support`:

```python
# tests/support/cli_shim/sitecustomize.py
# SPDX-License-Identifier: AGPL-3.0-or-later
import json, os
from roboviva_testing.scripted_http import ScriptedHttpClient
import roboviva.net as _net

_script = json.loads(open(os.environ["ROBOVIVA_TEST_HTTP_SCRIPT"], encoding="utf-8").read())
_record = os.environ.get("ROBOVIVA_TEST_HTTP_RECORD")
_net.default_http_client = lambda settings: ScriptedHttpClient(_script, record_to=_record)

_renderer = os.environ.get("ROBOVIVA_TEST_RENDERER")          # render-failure / internal-error tests only
if _renderer:
    from roboviva.renderers import registry as _r
    _r._BUILTIN["pdf"] = {"fail": "roboviva_testing.fakes:FailingRenderer",
                          "crash": "roboviva_testing.fakes:CrashingRenderer"}[_renderer]
```

The shim imports `roboviva.net` and `roboviva_testing` at interpreter start,
so it is **never** active when Gate 1 runs; the gate runs the script with a
clean `PYTHONPATH` (§8.2).

Why this design:

- **There is no production backdoor.** Only the shim reads the
  `ROBOVIVA_TEST_*` variables. A response-replay variable or a base-URL
  override in production would ship a response-forging knob to every rider and
  to the service.
- **It uses the core's designated seams.** `Services.from_env` looks up
  `roboviva.net.default_http_client` at call time. `RendererRegistry.default()`
  reads `_BUILTIN` at call time. `FailingRenderer` raises `RenderFailed`
  (exit 6). `CrashingRenderer` raises a plain `RuntimeError`, which the core
  wraps as `internal_error` (exit 1).
- **It exercises what a rider runs.** The launcher, the `[project.scripts]`
  entry and the lazy imports all run as installed. Console-script launchers
  don't pass `-I` or `-E`, and `PYTHONPATH` precedes site-packages, so the shim
  wins.
- **It matches the legacy oracle.** `harness/oracle/bridge.py::op_cli` drives
  `make_pdf.py` the same way.
- The script format is the corpus format: `status`/`headers`/`body`, plus
  `raise: timeout|http`, plus the first-party `dns`, `connect`, `tls` and
  `delay` verbs. Translating urllib errors into `RobovivaError` is tested in
  the core against a loopback server, not here.

**Locating the console script.** Tests and the harness use
`Path(sys.executable).parent / ("roboviva.exe" if os.name == "nt" else "roboviva")`,
never `shutil.which`. A rider's own global `uv tool install roboviva` on
`PATH` would otherwise be tested instead of the wheel under test.

### 12.2 Subprocess suite

```python
# tests/cli/conftest.py
ROUTE_123 = {"status": 200, "headers": {"ETag": 'W/"v1"'}, "body": json.dumps(PROBE_ROUTE)}
SUPPORT = REPO / "tests" / "support"

def console_script() -> Path:
    exe = Path(sys.executable).parent / ("roboviva.exe" if os.name == "nt" else "roboviva")
    assert exe.exists(), f"install the wheel into this venv first ({exe})"
    return exe

@pytest.fixture
def roboviva(tmp_path):
    def run(*argv, script=(ROUTE_123,), env=None, cwd=None, renderer=None):
        sp = tmp_path / "script.json"; sp.write_text(json.dumps(list(script)))
        rec = tmp_path / "requests.json"
        e = {k: v for k, v in os.environ.items() if not k.startswith("ROBOVIVA_")}
        e |= {"PYTHONPATH": os.pathsep.join([str(SUPPORT / "cli_shim"), str(SUPPORT)]),
              "ROBOVIVA_TEST_HTTP_SCRIPT": str(sp), "ROBOVIVA_TEST_HTTP_RECORD": str(rec),
              "NO_COLOR": "1"} | ({"ROBOVIVA_TEST_RENDERER": renderer} if renderer else {}) | (env or {})
        where = cwd or tmp_path
        p = subprocess.run([str(console_script()), *argv], cwd=where, env=e,
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
        return Run(p.returncode, p.stdout, p.stderr.decode(), sorted(f.name for f in where.glob("*.pdf")),
                   json.loads(rec.read_text()) if rec.exists() else [])
    return run
```

```python
# tests/cli/test_happy.py
def test_default_writes_route_pdf_in_cwd(roboviva):
    r = roboviva("123")
    assert (r.code, r.stdout, r.pdfs) == (0, b"", ["123.pdf"])
    assert r.stderr.splitlines()[-1] == "Saved 123.pdf"

def test_url_source_resolves_like_id(roboviva):
    assert roboviva("https://ridewithgps.com/routes/123").pdfs == ["123.pdf"]

def test_dash_writes_pdf_bytes_to_stdout_and_nothing_to_cwd(roboviva):
    r = roboviva("123", "-o", "-")
    assert r.code == 0 and r.stdout.startswith(b"%PDF-") and r.pdfs == []

def test_quiet_prints_nothing_on_success(roboviva):
    assert roboviva("123", "-q").stderr == ""

def test_verbose_names_the_template(roboviva):
    assert "template classic v1" in roboviva("123", "-v").stderr

def test_same_environment_output_is_byte_identical(roboviva):   # byte identity holds within one environment
    assert roboviva("123", "-o", "-").stdout == roboviva("123", "-o", "-").stdout
```

```python
# tests/cli/test_errors.py
@pytest.mark.parametrize("argv,script,code,fragment", [
    (["abc"], [], 2, "not a RideWithGPS route number"),
    (["https://example.com/routes/1"], [], 2, "not supported"),
    ([""], [], 2, "source"),
    (["123"], [{"raise": "http", "status": 404}], 3, "was not found"),
    (["123"], [{"raise": "http", "status": 503}], 4, "HTTP 503"),
    (["123"], [{"status": 200, "body": "not json"}], 4, "could not read"),
    (["123"], [{"raise": "timeout"}] * 3, 5, "did not respond"),
    (["123"], [{"raise": "dns"}], 5, "check your internet connection"),
    (["123"], [{"raise": "tls"}], 5, "certificate problem"),
])
def test_failures_are_one_line_with_table_exit_code(roboviva, argv, script, code, fragment):
    r = roboviva(*argv, script=script)
    assert r.code == code and fragment in r.stderr
    assert r.stderr.strip().count("\n") == 0 and "Traceback" not in r.stderr
    assert r.stdout == b"" and r.pdfs == []

@pytest.mark.parametrize("argv,fragment", [([], "usage: roboviva"), (["1", "2"], "unrecognized arguments")])
def test_usage_errors_exit_2(roboviva, argv, fragment):
    r = roboviva(*argv, script=[]); assert r.code == 2 and fragment in r.stderr

def test_template_is_not_a_cli_option(roboviva):   # H5: classic is fixed; flips deliberately when selection lands
    r = roboviva("123", "--template", "classic", script=[])
    assert r.code == 2 and "--template" in r.stderr and r.requests == [] and r.pdfs == []

def test_invalid_source_makes_no_request(roboviva):
    assert roboviva("abc", script=[]).requests == []

def test_render_failure_exits_6_and_keeps_previous_pdf(roboviva, tmp_path):
    (tmp_path / "123.pdf").write_bytes(b"%PDF-old")
    r = roboviva("123", renderer="fail")
    assert r.code == 6 and (tmp_path / "123.pdf").read_bytes() == b"%PDF-old"

def test_bad_env_lists_every_problem_and_exits_2(roboviva):
    r = roboviva("123", env={"ROBOVIVA_HTTP_TIMEOUT": "fast", "ROBOVIVA_CACHE": "maybe"}, script=[])
    assert r.code == 2 and "ROBOVIVA_HTTP_TIMEOUT" in r.stderr and "ROBOVIVA_CACHE" in r.stderr
    assert r.stderr.strip().count("\n") == 0

def test_flag_overrides_env(roboviva, tmp_path):
    r = roboviva("123", "--no-cache", env={"ROBOVIVA_CACHE": "1", "ROBOVIVA_CACHE_DIR": str(tmp_path / "c")})
    assert r.code == 0 and not (tmp_path / "c").exists()

def test_internal_error_hint_and_debug_traceback(roboviva):
    r = roboviva("123", renderer="crash")
    assert r.code == 1 and "please run again with --debug" in r.stderr and "Traceback" not in r.stderr
    d = roboviva("123", "--debug", renderer="crash").stderr
    assert "Traceback" in d and "pydantic" in d                  # env dump lists dependency versions

def test_refuses_pdf_to_a_tty(): ...                       # POSIX: pty.openpty() as stdout; exit 2; no request
def test_ctrl_c_exits_130_and_leaves_no_temp_file(): ...   # POSIX: SIGINT during a "delay" script step
```

```python
# tests/cli/test_output.py
def test_default_name_replaces_any_existing_file(roboviva, tmp_path):
    (tmp_path / "123.pdf").write_text("my notes")
    assert roboviva("123").code == 0
    assert (tmp_path / "123.pdf").read_bytes().startswith(b"%PDF-")

def test_default_symlink_is_replaced_not_written_through(roboviva, tmp_path):   # POSIX
    (tmp_path / "elsewhere.txt").write_text("keep"); (tmp_path / "123.pdf").symlink_to("elsewhere.txt")
    assert roboviva("123").code == 0
    assert (tmp_path / "elsewhere.txt").read_text() == "keep" and not (tmp_path / "123.pdf").is_symlink()

def test_named_output_overwrites(roboviva, tmp_path):
    (tmp_path / "x.pdf").write_text("old"); assert roboviva("123", "-o", "x.pdf").code == 0

def test_output_folder_gets_default_name(roboviva, tmp_path):
    (tmp_path / "out").mkdir()
    assert roboviva("123", "-o", "out").code == 0 and (tmp_path / "out" / "123.pdf").exists()

def test_missing_parent_folder_is_exit_7_before_fetch(roboviva):
    r = roboviva("123", "-o", "nope/x.pdf"); assert r.code == 7 and r.requests == []

def test_directory_at_target_is_exit_7(roboviva, tmp_path):
    (tmp_path / "123.pdf").mkdir(); assert roboviva("123").code == 7

def test_no_temp_files_left_behind_on_failure(roboviva, tmp_path):
    roboviva("123", script=[{"raise": "http", "status": 503}])
    assert not [p for p in tmp_path.iterdir() if ".roboviva-" in p.name]
```

The cache tests run `--cache` twice with `ROBOVIVA_CACHE_DIR=<tmp>/c`; the
second run's script is `[{"status": 304}]`. They assert that:

- the second request carried `If-None-Match: W/"v1"`;
- stderr reports the route as unchanged;
- the output bytes are identical;
- the cwd contains only the PDF;
- `--no-cache` with `ROBOVIVA_CACHE=1` sends no `If-None-Match`;
- an unwritable cache dir still exits 0, with a `warning:` line.

Unit tests cover:

- `_output.plan` over the §5.2 and §5.3 tables;
- `Reporter` formatting for every `Stage`, and the `-v` "Saved" line with
  `Result.template`;
- `_run._load`: flags over env over defaults, the case-folding rule, a flag
  masking a bad value of its own variable, and one `ConfigurationError`
  listing core and CLI problems together;
- the help epilog listing every `ERROR_TABLE` exit code, and the CLI-owned
  codes being exactly 0, 7 and 130 (the CLI's exhaustiveness test over
  `ErrorCode`, 06 §6.2);
- `main()` in-process with `roboviva.net.default_http_client` monkeypatched to
  a `ScriptedHttpClient`, including Ctrl-C raised during the import of `_run`
  (exit 130) and a failing import of `_run` (exit 1 with the hint line);
- `tests/support/startup_gate.py` itself: `violations()` flags a planted
  forbidden module and a planted non-allow-listed `roboviva` module.

The `_fsutil` and `_userdirs` unit tests live with the core.

### 12.3 Harness integration and divergences

`harness/tests/new_backend_cli.py` implements the harness `cli` operation:

- `make_pdf.py` runs the installed console script with the corpus `argv`, in a
  fresh temporary cwd, with the shim and the case's `script`. It returns
  `{returncode, stdout, stderr_tail (last line), files_created (*.pdf)}` using
  exactly the capture rules of `bridge.op_cli`. The console script is located
  next to `sys.executable` (§12.1).
- `make_latex.py` raises
  `SutError("Retired", "make_latex.py has no equivalent: the rewrite has no LaTeX")`.

Against `harness/tests/test_cli.py`, the new SUT gives:

- **1 pass:** `test_make_pdf_writes_route_id_pdf_into_the_cwd` (exit 0,
  `files_created == ["123.pdf"]`). This is the parity that matters to riders,
  and it runs through the `classic` template.
- **15 strict xfails:**
  - the six `test_cli_invocation[…]` cases
  - the three `test_wrong_argument_count_prints_usage_and_exits_1[…]` cases
  - `test_non_numeric_route_id_is_an_uncaught_traceback`
  - the three `test_make_latex_*` tests
  - `test_cli_uses_the_json_api_not_the_csv_one`
  - `test_make_pdf_progress_is_not_comment_escaped`

These xfails are entries in `harness/tests/divergences.py`. They apply only
under `--sut=new`, so `--sut=legacy` stays green. `paired()` and the test
bodies are not edited. The full map, the mechanism, and the KNOWN_DIVERGENCES
entry texts are in [06 §4](06-testing-and-parity.md). The CLI divergences, by
title:

1. **make_latex.py is retired**: 11 xfails.
2. **make_pdf.py becomes `roboviva`; progress moves to stderr**:
   `test_cli_invocation[make_pdf_happy]` and
   `test_make_pdf_progress_is_not_comment_escaped`.
3. **Usage errors exit 2 and print argparse usage to stderr**:
   `test_cli_invocation[make_pdf_no_args]` and
   `test_wrong_argument_count_prints_usage_and_exits_1[make_pdf_no_args]`.
4. **A mistyped route id, or any other failure, is a one-line error with a
   specific exit code**: no parity test. The legacy `ValueError` case runs
   through the retired `make_latex.py`. New behaviour is pinned by
   `tests/cli/test_errors.py`.
5. **The output file is written atomically**: a failed run no longer
   truncates the previous PDF, and a symlink or hard link at the target is
   replaced rather than written through. No parity test; pinned by
   `tests/cli/test_output.py`.

Overwriting the default `<route_id>.pdf` is legacy behaviour (H4), so it needs
no entry.

### 12.4 CI: install smoke test and nightly live run

The workflow, path filters and YAML are canonical in
[07 §3.3](07-build-ci-and-security.md#33-cli-install-smoke-install-smoke-test-matrix), and the job
graph in [07 §2.3](07-build-ci-and-security.md#23-ciyml-job-graph-and-the-aggregator); jobs are
referred to by name. This section specifies what the CLI's jobs must prove.

**Per-PR install smoke: `cli-install-smoke`.** It depends on `build` and
installs the wheel artifact that `build` produced; it never builds its own.
Most legs simulate a rider with no suitable Python; the floor legs simulate
riders on the oldest supported one:

- uv runs with `enable-cache: false`. A fresh `UV_CACHE_DIR`, `UV_TOOL_DIR`,
  `UV_TOOL_BIN_DIR` and `UV_PYTHON_INSTALL_DIR` are set under the runner's
  temp directory, so nothing from a previous job makes the install look
  better than a rider's.
- Checker scripts (`startup_gate.py`, `check_pdf.py`) run outside the rider's
  tool environment, so they never add packages to it.

The CLI-owned steps, in order:

1. Clean install, per the leg's Python (table below):
   - pin legs: `uv tool install --managed-python --python 3.14 --no-build <wheel>`.
     `--python 3.14` deliberately takes the latest 3.14.x, which is what a
     uv rider who asks for the pin minor gets. The exact pin in
     `.python-version` governs the `determinism` job, not this one. A rider
     who lets uv choose gets the newest stable CPython; the scheduled legs in
     [07](07-build-ci-and-security.md) cover that interpreter.
   - floor leg, Linux: `pipx install <wheel>` with the runner's system
     `/usr/bin/python3` (Ubuntu 24.04's 3.12) and pip arguments
     `--only-binary=:all: --no-cache-dir`. This is the pipx-on-Ubuntu rider,
     and the pip equivalent of `--no-build`.
   - floor leg, Windows: `uv tool install --managed-python --python 3.12 --no-build <wheel>`.
     It covers 3.12 semantics where the UTF-8 default differs most (PEP 686).
   Each leg asserts the interpreter's major.minor version before going on.
2. **Gate 1** (§8.2): `startup_gate.py <installed roboviva>` for `--help`,
   `--version` and no arguments.
3. `roboviva --version` prints the wheel's version. `roboviva --help` exits 0.
4. `roboviva abc` under the shim with an empty script exits 2 with one line,
   no traceback and no request.
5. An offline render of the Greek approval route 56811933
   (`tests/support/scripts/greek_route.json`, derived from the corpus case
   `greek-name-56811933`) through the shim (§12.1).
   `check_pdf.py` checks the `%PDF-` header, the page count, and that the text
   layer holds the Greek route name. This proves on every platform that the
   bundled Liberation Sans is found and that non-Latin text inside its
   coverage renders. Byte equality is never checked across platforms.
6. `roboviva <id> -o - > piped.pdf` is byte-equal to the file from step 5, in
   the same environment.
7. `uvx --from <wheel> roboviva --version` (pin legs).
8. `ubuntu-24.04` 3.14 pin leg only, informational: Gate 2 and Gate 3 (§8.2).

Legs:

| Runner | Target | Python | Installer | Runs when |
|---|---|---|---|---|
| `macos-15` | macOS arm64 | 3.14 (uv-managed) | uv | every PR |
| `ubuntu-24.04` | Linux x86_64 | 3.14 (uv-managed) | uv | every PR |
| `windows-2025` | Windows x86_64 | 3.14 (uv-managed) | uv | every PR |
| `ubuntu-24.04` (floor) | Linux x86_64 | **3.12** (system Python, 3.12.x) | pipx | every PR |
| `macos-15-intel` | macOS x86_64. After that image is retired, run under Rosetta on arm64 (`arch -x86_64` with an x86_64 uv-managed Python). | 3.14 (uv-managed) | uv | PRs touching `src/**`, `pyproject.toml`, `uv.lock` or `tests/support/**`; every push to `master`; tags; nightly |
| `ubuntu-24.04-arm` | Linux arm64 | 3.14 (uv-managed) | uv | same as above |
| `windows-2025` (floor) | Windows x86_64 | **3.12** (uv-managed) | uv | same as above |

- `--no-build` makes "wheels only" a tested guarantee.
- `--managed-python` simulates a rider with no suitable Python installed.
- Gate 1 and the offline render run on every leg, so the module-set
  assertions and the font path are proven on 3.12 and on 3.14.
- The Linux floor leg runs on every PR, so the 3.12 floor is always covered
  (H9). The five pin legs and the Windows floor leg run wherever the code,
  the dependencies or the test fixtures can have changed. Every other PR runs
  the three pin OS families plus the Linux floor leg.
- 3.13 and 3.15 are not smoke-tested per PR. The scheduled legs, including
  the weekly non-blocking 3.15 "next" leg, are defined in
  [07](07-build-ci-and-security.md), not here.

**Nightly live job: `live-canary`** (not per-PR; [07 §8.2](07-build-ci-and-security.md#82-install-canary-and-live-fixtures)). On macOS, Linux and
Windows, with uv-managed Python and `enable-cache: false`, it runs
`uv tool install` of the latest `master` wheel and then `roboviva 54079314`
against the real RideWithGPS. This validates the http → https redirect, the
truststore roots and the font path. Failures open an issue.

**First release:** the install-from-TestPyPI steps in §10.1.

---

## 13. Implementation milestones

The single plan is [`08-implementation-plan.md`](08-implementation-plan.md)
(CLI track). It covers the CLI work as follows. Every milestone's PRs are
reviewed by the `code-reviewer` agent before merge, and its findings are
addressed or recorded as not applicable (H8); that review is part of each
"done when".

| 08 milestone | CLI scope | Done when |
|---|---|---|
| M11 | `__main__.py`, `adapters/cli/{__init__,_args}.py` (`--help`/`--version`; `SOURCE` accepted, then exit 1 "not implemented"), `tests/support/startup_gate.py`, `cli-install-smoke` with Gate 1 for `--version`/`--help`/no arguments, SPDX headers | smoke and Gate 1 green on all five legs; Gate 2 baseline recorded; code-reviewer pass |
| M12 | `_output.py` (`plan`, `write`, stdout, BrokenPipe, Windows lock message) and its unit tests | green on all 3 OS families; code-reviewer pass |
| M13 | `_run.py` (`run`, `CliSettings`, `_load` via `load_settings`), `_report.py`, `main()` wired to `Services.from_env`, `Request.from_params` and `generate`; settings precedence | in-process tests green; Gate 1 still green (pydantic stays off the fast path); code-reviewer pass |
| M14 | Shim, subprocess suite (including the template-option rejection), offline Greek render in the smoke job; `new_backend_cli.py`, the CLI rows in `divergences.py` and the CLI KNOWN_DIVERGENCES entries **in the same PR**; Gate 3 measurements replace the §8.3 estimates | suite green; Greek route renders on all five legs; `test_cli.py`: 1 pass + 15 strict xfails under `--sut=new`; `--sut=legacy` green; code-reviewer pass |
| M15 | `--cache/--no-cache`, `ROBOVIVA_CACHE*`, cache tests; README install section with the release channel, `docs/cli.md` with measured download sizes, nightly live job | cache tests green; docs reviewed, ideally by a non-developer rider; code-reviewer pass |
| M28 (release) | The install-from-TestPyPI steps of §10.1 in the release workflow (07) | first release installs by name from TestPyPI on three OS families, with the hash equal to the CI wheel, before PyPI publish |

Dependencies on core milestones are listed in 08.

---

## 14. What the CLI relies on from the core

All of these are specified in [02-core-library.md](02-core-library.md). This
list exists so a change to any of them is recognised as a CLI change too.

1. **Import hygiene.**
   - `roboviva`, `roboviva._version`, `roboviva._userdirs`, `roboviva.errors`,
     `roboviva.providers` (the package `__init__`),
     `roboviva.providers.hints` and `roboviva.adapters` (the package
     `__init__`) import nothing outside the §8.1 allow-list and nothing on
     its deny-list. In particular, none imports pydantic.
   - `roboviva.errors` serves `problem*`/`Problem` through a lazy module
     `__getattr__`, never at import.
   - `source_help()` imports no provider and no model.
   - Pydantic, the core models and settings load on the generate path only,
     through `roboviva.contract`, `roboviva.settings` and
     `roboviva.services`.
   - ReportLab and the fonts load inside the renderer.
   - `truststore`, `ssl` and urllib load on the HTTP client's first `get`.
2. **Entry point and request.**
   - `generate(request, services=None) -> Result`.
   - `Request.from_params(Mapping[str, Sequence[str]], *, delivery)` accepts
     `source` (and `format`), rejects unknown keys including `template`, and
     raises `InvalidRequest`, never `ValidationError`.
   - `Request.template` defaults to `classic`.
   - Under BYTES delivery, `Result.data` is set, including when the outcome is
     UNCHANGED. `Result.filename`, `Result.outcome` and `Result.template`
     (`TemplateRef(id, version)`) are always set.
   - `Result.filename` is unqualified for `classic` and template-qualified
     otherwise.
3. **Services.**
   - `Services.from_env(env, **overrides)` accepts `settings`, `cache`,
     `blobs`, `on_event` and `allow_local_sources`. `templates` defaults to
     `TemplateRegistry.default()`.
   - It looks up the HTTP client through `roboviva.net.default_http_client`
     at call time.
   - The registries read `_BUILTIN` at call time.
4. **Sources and events.**
   - `SourceRef.display` is the whole provider-authored phrase, for example
     `"RideWithGPS route 54079314"`.
   - Event detail keys are fixed as in §9.3.
   - `Event.source` is always set.
   - Events carry no URLs, query strings or secrets.
5. **Errors.**
   - `RobovivaError` has `.message` (one line), `.code`, `.reason` and
     `.info.exit_code`.
   - `ERROR_TABLE` is importable on the help path, without pydantic.
   - `generate` catches `Exception`, never `BaseException`.
   - An exception raised by a callback becomes `InternalError`.
6. **Settings.**
   - `SettingsBase` (env prefix `ROBOVIVA_`, environment-only sources, no env
     file, no secrets directory, unknown variables ignored) can be subclassed
     by adapters.
   - `load_settings(env, Settings, CliSettings)` reads the given mapping,
     returns one instance per class, and raises one `ConfigurationError` with
     a one-line message built from field descriptions.
   - The bool grammar is single and shared.
7. **Stores.**
   - `FileSystemCache(root)` and `FileSystemBlobStore(root)` share one root,
     created lazily with mode 0700.
   - A store write failure raises `OSError`. `generate` turns it into a
     `WARNING` under BYTES delivery.
   - A fingerprint mismatch, including a template version change, is a cache
     miss.
8. **Utilities.**
   - `atomic_write(path, data, *, mode=None)`: same-folder temp file, fsync,
     `os.replace`. It keeps the replaced file's mode when `mode` is None,
     removes the temp file on any `BaseException`, replaces (never follows) a
     final-component symlink, and raises `OSError` on a directory target.
   - `user_cache_dir(app)`: the three platform branches in §7.
9. **Test doubles** in `tests/support/roboviva_testing/`:
   - `ScriptedHttpClient(script, record_to=…)`, which supports the
     `dns`/`connect`/`tls`/`delay` verbs.
   - `FailingRenderer`, which raises `RenderFailed`.
   - `CrashingRenderer`, which raises `RuntimeError`.
10. **Packaging.**
    - The wheel is `py3-none-any`, with Liberation Sans, the symbol font and
      their licences under `roboviva/renderers/pdf/assets/fonts/`.
    - CI enforces a fixed 4 MB ceiling on the roboviva wheel.
    - Every runtime dependency, including pydantic-core and Pillow, resolves
      wheels-only on the five targets for every Python from 3.12 to 3.15.

The other adapters agree on the following:

- The HTTP service uses the same filesystem stores, rooted at
  `ROBOVIVA_CACHE_DIR`. Only the default location and the opt-in differ.
  `ROBOVIVA_CACHE` and `ROBOVIVA_DEBUG` are CLI-only.
- Every adapter maps errors only through `ERROR_TABLE` and shows
  `RobovivaError.message` verbatim.
- No adapter accepts a template parameter on this branch.
- No adapter imports another. The import-linter contracts enforce this.
