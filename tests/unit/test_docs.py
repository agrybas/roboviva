# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""docs/*.md say what the code does: the examples run, the tables match, the names exist."""

import importlib
import re
from pathlib import Path

import pytest

from roboviva.errors import ERROR_TABLE

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"


def _python_blocks(text: str) -> list[str]:
    return re.findall(r"^```python\n(.*?)^```", text, flags=re.MULTILINE | re.DOTALL)


def test_the_examples_in_extending_md_run_in_order_offline() -> None:
    namespace: dict[str, object] = {"__name__": "docs_extending"}
    blocks = _python_blocks((DOCS / "extending.md").read_text(encoding="utf-8"))
    assert len(blocks) >= 4
    for block in blocks:
        exec(compile(block, "docs/extending.md", "exec"), namespace)  # noqa: S102


def test_the_error_table_in_errors_md_is_the_error_table() -> None:
    text = (DOCS / "errors.md").read_text(encoding="utf-8")
    rows = re.findall(
        r"^\| `(\w+)` \| `(\w+)` \| (\d+) \| (\d+) \| (yes|no) \|", text, flags=re.MULTILINE
    )
    assert {r[0] for r in rows} == {c.value for c in ERROR_TABLE}
    for code, exception, http, exit_code, retryable in rows:
        info = next(i for i in ERROR_TABLE.values() if i.code.value == code)
        assert (int(http), int(exit_code), retryable == "yes") == (
            info.http_status,
            info.exit_code,
            info.retryable,
        ), code
        errors = importlib.import_module("roboviva.errors")
        assert getattr(errors, exception).code is info.code


@pytest.mark.parametrize("name", ["architecture.md", "extending.md", "errors.md"])
def test_documented_modules_and_tools_exist(name: str) -> None:
    text = (DOCS / name).read_text(encoding="utf-8")
    for dotted in set(re.findall(r"`(roboviva(?:\.\w+)+)`", text)):
        parts = dotted.split(".")
        for end in range(
            len(parts), 0, -1
        ):  # the longest importable prefix; the rest are attributes
            try:
                obj: object = importlib.import_module(".".join(parts[:end]))
            except ModuleNotFoundError:
                continue
            for attribute in parts[end:]:
                assert hasattr(obj, attribute), f"{name}: {dotted} does not exist"
                obj = getattr(obj, attribute)
            break
        else:
            pytest.fail(f"{name}: {dotted} is not importable")
    for path in set(re.findall(r"`((?:tools|tests/support)/[\w/.]+\.py)`", text)):
        assert (ROOT / path).is_file(), f"{name}: {path}"
