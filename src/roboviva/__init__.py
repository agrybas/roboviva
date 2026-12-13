# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Roboviva: cycling cue sheets from navigation routes.

Public names are exported lazily (PEP 562), so ``import roboviva`` never imports pydantic,
ReportLab or the network stack (02-core-library.md section 8.1).
"""

from __future__ import annotations

import importlib
from typing import Any

from roboviva._version import __version__

# Public name -> defining module. The modules arrive with later milestones; until then
# touching one of these names raises ModuleNotFoundError from the import below.
_LAZY_EXPORTS: dict[str, str] = {
    "generate": "roboviva.api",
    "resolve_source": "roboviva.api",
    "Request": "roboviva.contract",
    "Result": "roboviva.contract",
    "RobovivaError": "roboviva.errors",
    "Services": "roboviva.services",
}

__all__ = ["__version__", *sorted(_LAZY_EXPORTS)]


def __getattr__(name: str) -> Any:  # noqa: ANN401 - PEP 562 hook
    """Import an exported name's module on first access."""
    module_name = _LAZY_EXPORTS.get(name)
    if module_name is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(importlib.import_module(module_name), name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted({*globals(), *_LAZY_EXPORTS})
