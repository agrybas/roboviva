# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The operations of the rewrite, JSON in and JSON out (06-testing-and-parity.md section 2.3).

Loaded by NewBackend in sut.py.  The rewrite is the *installed* package: the harness venv
holds pytest, pypdf and the built wheel, never src/ on sys.path.  Operations are added by
the milestone that implements what they call; until then NewBackend raises
NotImplementedError for a missing method, which is the intended failure.
"""

from __future__ import annotations

import sys
from typing import Any

try:
    import roboviva
    from roboviva.model import Color, Entry, Instruction, Modifier, Route
    from roboviva.pipeline.colors import color_from_instruction
except ImportError as exc:  # pragma: no cover - environment error
    raise ImportError(
        "the rewrite is not installed in this environment. Build it and install the wheel: "
        "uv build && uv pip install dist/roboviva-*.whl (see harness/README.md)"
    ) from exc


class Ops:
    """One method per harness operation; public methods are the operation names."""

    def ping(self) -> dict[str, Any]:
        """Report the interpreter and the installed rewrite."""
        return {"python": sys.version, "roboviva": roboviva.__version__}

    def enums(self) -> dict[str, dict[str, str]]:
        """Name -> value of every member of the three model enums."""
        return {
            enum.__name__: {member.name: member.value for member in enum}
            for enum in (Instruction, Modifier, Color)
        }

    def color_from_instruction(self, instruction: str) -> str:
        """The row colour's value for an instruction string."""
        return color_from_instruction(instruction).value

    def entry_repr(self, entry: dict[str, Any]) -> str:
        """The legacy fixed-width text of an entry."""
        return str(Entry.model_validate(entry))

    def route_repr(self, route: dict[str, Any]) -> str:
        """The legacy fixed-width text of a route."""
        return str(Route.model_validate(route))

    def close(self) -> None:
        """Release anything the operations hold (nothing yet)."""
