#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Write (or check) the JSON Schemas of the public models into ``docs/schemas/`` (02 section 2.5).

One file per model, ``docs/schemas/<Model>.json``, from ``Model.model_json_schema(mode=...)`` with
sorted keys and a trailing newline: validation mode for the inbound models, serialisation mode for
the outbound ones. Only these models are snapshotted; internal models (ports, events, settings)
are not. A schema diff in a pull request is a contract change and is reviewed as one.

Usage: gen_schemas.py [--check]
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from pydantic import BaseModel

ROOT = Path(__file__).resolve().parents[1]
SCHEMAS = ROOT / "docs" / "schemas"

Mode = Literal["validation", "serialization"]


def _shown(path: Path) -> str:
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def _models() -> list[tuple[type[BaseModel], Mode]]:
    from roboviva.contract import Artifact, Request, Result, SourceRef, TemplateRef
    from roboviva.model import Entry, Route
    from roboviva.problem import Problem
    from roboviva.sheet.model import CueSheet
    from roboviva.templates.base import Template

    return [
        (Request, "validation"),
        (Result, "serialization"),
        (Artifact, "serialization"),
        (TemplateRef, "serialization"),
        (SourceRef, "serialization"),
        (Problem, "serialization"),
        (Entry, "validation"),
        (Route, "validation"),
        (CueSheet, "serialization"),
        (Template, "validation"),
    ]


def generate() -> dict[str, str]:
    """File name -> exact file text of every schema."""
    return {
        f"{model.__name__}.json": json.dumps(
            model.model_json_schema(mode=mode), indent=2, sort_keys=True, ensure_ascii=False
        )
        + "\n"
        for model, mode in _models()
    }


def main(argv: list[str]) -> int:
    """Write the schemas, or with ``--check`` fail on any difference."""
    check = "--check" in argv
    wanted = generate()
    problems: list[str] = []
    for name, text in wanted.items():
        path = SCHEMAS / name
        current = path.read_text(encoding="utf-8") if path.exists() else None
        if current == text:
            continue
        if check:
            problems.append(f"{_shown(path)} is {'missing' if current is None else 'stale'}")
        else:
            SCHEMAS.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
            print(f"wrote {_shown(path)}")
    if SCHEMAS.is_dir():
        problems += [
            f"{_shown(p)} has no model"
            for p in sorted(SCHEMAS.glob("*.json"))
            if p.name not in wanted and check
        ]
    for problem in problems:
        print(problem, file=sys.stderr)
    if problems:
        print("run: uv run python tools/gen_schemas.py", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
