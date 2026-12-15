# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The fast path's module set (02 section 8.1, 05 section 8.1) and the plugin rule (07 section 1.1).

`roboviva.adapters.cli` does not exist in the core track. What the CLI's `--help`, `--version` and
usage-error path may load from the core is the set `_version`, `_userdirs`, `errors` and
`providers.hints`; these tests pin that set directly, which is the part of the gate the core owns.
The three `import roboviva.adapters.cli` assertions and `startup_gate.py` arrive with the CLI
adapter (M11).
"""

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

# 05 section 8.1: the only roboviva modules a help or version run may load (the CLI's own two
# modules, `adapters` and `adapters.cli._args`, are added by the CLI track)
HELP_PATH_ROBOVIVA = {
    "roboviva",
    "roboviva._version",
    "roboviva._userdirs",
    "roboviva.errors",
    "roboviva.providers",
    "roboviva.providers.hints",
}

# 05 section 8.1: the third-party and stdlib deny-list
HELP_PATH_DENIED = (
    "pydantic",
    "pydantic_core",
    "pydantic_settings",
    "annotated_types",
    "typing_inspection",
    "typing_extensions",
    "dotenv",
    "reportlab",
    "PIL",
    "charset_normalizer",
    "truststore",
    "ssl",
    "http.client",
    "urllib.request",
    "email",
    "importlib.metadata",
    "fastapi",
    "starlette",
    "uvicorn",
    "boto3",
    "botocore",
)

HELP_PATH_CODE = (
    "import roboviva, roboviva._version, roboviva._userdirs, roboviva.errors;"
    "import roboviva.providers.hints as hints;"
    "hints.source_help();"
    "roboviva.errors.ErrorCode.INVALID_REQUEST;"
    "roboviva._userdirs.user_cache_dir('roboviva');"
    "roboviva._version.__version__"
)


def _run(
    code: str, *flags: str, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-I", *flags, "-c", code],
        capture_output=True,
        encoding="utf-8",
        check=True,
        cwd=ROOT,
        env={**os.environ, **(env or {})},
    )


def _denied_in(modules: set[str]) -> list[str]:
    return sorted(
        m for m in modules if any(m == n or m.startswith(f"{n}.") for n in HELP_PATH_DENIED)
    )


def test_the_help_path_loads_only_the_allow_listed_roboviva_modules() -> None:
    out = _run(f"import sys; {HELP_PATH_CODE}; print('\\n'.join(sys.modules))").stdout
    loaded = set(out.split())
    assert {m for m in loaded if m.split(".")[0] == "roboviva"} <= HELP_PATH_ROBOVIVA
    assert HELP_PATH_ROBOVIVA - {"roboviva.providers"} <= loaded  # the test touched what it names


def test_the_help_path_loads_no_denied_module() -> None:
    out = _run(f"import sys; {HELP_PATH_CODE}; print('\\n'.join(sys.modules))").stdout
    assert _denied_in(set(out.split())) == []


def _import_profile(code: str) -> dict[str, int]:
    """Cumulative import time (microseconds) per module from ``-X importtime``."""
    stderr = _run(code, "-X", "importtime").stderr
    found: dict[str, int] = {}
    for line in stderr.splitlines():
        match = re.match(r"import time:\s+(\d+)\s+\|\s+(\d+)\s+\|(\s*)(\S+)$", line)
        if match:
            found[match.group(4)] = int(match.group(2))
    return found


def test_the_import_profile_names_no_denied_module_and_stays_cheap() -> None:
    """Gate 1 as the CLI track will run it, on the core's part of the path.

    The time ceiling is deliberately generous (about 25 times the measured cost): it catches an
    accidental heavy import, not a slow runner (07 section 3.1: no wall-clock budgets).
    """
    profile = _import_profile(HELP_PATH_CODE)
    assert _denied_in(set(profile)) == []
    roboviva = {m: us for m, us in profile.items() if m.split(".")[0] == "roboviva"}
    assert set(roboviva) <= HELP_PATH_ROBOVIVA
    assert max(roboviva.values()) < 250_000, roboviva


@pytest.mark.parametrize(
    "statement",
    [
        "import roboviva.errors as e; e.RobovivaError; e.StorageFailed",
        "import roboviva.providers.hints as h; h.source_help(); h.BUILTIN",
    ],
)
def test_the_two_core_modules_of_the_help_path_do_not_need_the_models(statement: str) -> None:
    out = _run(f"import sys; {statement}; print('\\n'.join(sys.modules))").stdout
    loaded = set(out.split())
    assert {"roboviva.contract", "roboviva.model", "roboviva._base", "roboviva.problem"}.isdisjoint(
        loaded
    )
    assert _denied_in(loaded) == []


_ENTRY_POINT_SPY = """
import importlib.metadata as md
groups = []
real = md.entry_points
def spy(*args, **kwargs):
    groups.append(kwargs.get("group"))
    return real(*args, **kwargs)
md.entry_points = spy
import roboviva
roboviva.Request(source="fake:1")
from roboviva.settings import Settings
Settings.from_env({})
import roboviva.model
print(groups)
"""


def test_no_pydantic_plugin_entry_points_are_read_when_plugins_are_disabled() -> None:
    """07 section 1.1: an adapter sets PYDANTIC_DISABLE_PLUGINS; the generate path then scans no
    entry points. The second half proves the spy would see the scan, so the test can fail."""
    disabled = _run(_ENTRY_POINT_SPY, env={"PYDANTIC_DISABLE_PLUGINS": "__all__"}).stdout
    assert disabled.strip() == "[]"
    enabled_env = {k: v for k, v in os.environ.items() if k != "PYDANTIC_DISABLE_PLUGINS"}
    enabled = subprocess.run(
        [sys.executable, "-I", "-c", _ENTRY_POINT_SPY],
        capture_output=True,
        encoding="utf-8",
        check=True,
        cwd=ROOT,
        env=enabled_env,
    ).stdout
    assert "pydantic" in enabled
