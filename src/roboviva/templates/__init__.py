# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The template layer (02 section 11): lazy re-exports, so importing a submodule stays cheap."""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from roboviva.templates.base import Template
    from roboviva.templates.classic import CLASSIC
    from roboviva.templates.registry import TemplateRegistry

_LAZY_EXPORTS: dict[str, str] = {
    "CLASSIC": "roboviva.templates.classic",
    "Template": "roboviva.templates.base",
    "TemplateRegistry": "roboviva.templates.registry",
}

__all__ = ["CLASSIC", "Template", "TemplateRegistry"]


def __getattr__(name: str) -> Any:  # noqa: ANN401 - PEP 562 hook
    """Import an exported name's module on first access."""
    module_name = _LAZY_EXPORTS.get(name)
    if module_name is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(importlib.import_module(module_name), name)
    globals()[name] = value
    return value
