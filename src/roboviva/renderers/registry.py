# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The renderer registry (02 section 5.5): a lazy spec table plus ``register`` for tests."""

import importlib
from typing import Self

from roboviva.errors import ConfigurationError, InvalidRequest, safe_echo
from roboviva.renderers.base import Renderer

__all__ = ["RendererRegistry"]

# medium name -> "module:Class", instantiated with no arguments. Read at call time, never copied
# at import, so a test (or the CLI subprocess shim) that patches an entry takes effect.
_BUILTIN: dict[str, str] = {"pdf": "roboviva.renderers.pdf:PdfRenderer"}


class RendererRegistry:
    """Resolves a medium name to a renderer."""

    def __init__(self) -> None:
        self._registered: dict[str, Renderer] = {}
        self._loaded: dict[str, Renderer] = {}

    @classmethod
    def default(cls) -> Self:
        """A registry over the built-in specs; a renderer's module loads on its first ``get``."""
        return cls()

    def register(self, renderer: Renderer) -> None:
        """Add a renderer (tests and embedders); a duplicate name is a ``ConfigurationError``.

        Registries are configured before they are shared between threads.
        """
        if renderer.name in self.names():
            raise ConfigurationError(f"renderer '{renderer.name}' is already registered")
        self._registered[renderer.name] = renderer

    def names(self) -> list[str]:
        """Every available medium name, built-ins first."""
        return [*_BUILTIN, *(n for n in self._registered if n not in _BUILTIN)]

    def get(self, name: str) -> Renderer:
        """The renderer, or ``InvalidRequest`` naming the available formats."""
        if name in self._registered:
            return self._registered[name]
        spec = _BUILTIN.get(name)
        if spec is None:
            raise InvalidRequest(
                f"unknown format '{safe_echo(name)}'; available: {', '.join(self.names())}"
            )
        loaded = self._loaded.get(name)
        if loaded is None:
            loaded = self._loaded[name] = _load(name, spec)
        return loaded


def _load(name: str, spec: str) -> Renderer:
    module_name, _, class_name = spec.partition(":")
    try:
        renderer: Renderer = getattr(importlib.import_module(module_name), class_name)()
    except (ImportError, AttributeError) as exc:
        raise ConfigurationError(
            f"renderer '{name}' could not be loaded", detail=f"{spec}: {exc}"
        ) from exc
    if renderer.name != name:
        raise ConfigurationError(f"renderer '{name}' is not a renderer with that name", detail=spec)
    return renderer
