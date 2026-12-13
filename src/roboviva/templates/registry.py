# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The template registry (02 section 11.3): a lazy spec table plus ``register`` for tests."""

import importlib
from typing import Self

from roboviva.errors import ConfigurationError, InvalidRequest, safe_echo
from roboviva.templates.base import Template

__all__ = ["TemplateRegistry"]

# template id -> "module:ATTRIBUTE" naming a Template instance. Read at call time, never copied at
# import, so a test that patches an entry takes effect. The module arrives with M6; until then
# resolving `classic` is a ConfigurationError, like any built-in that cannot be loaded.
_BUILTIN: dict[str, str] = {"classic": "roboviva.templates.classic:CLASSIC"}


class TemplateRegistry:
    """Resolves a template id to a validated ``Template``."""

    def __init__(self) -> None:
        self._registered: dict[str, Template] = {}
        self._loaded: dict[str, Template] = {}

    @classmethod
    def default(cls) -> Self:
        """A registry over the built-in specs; a spec's module is imported on its first ``get``."""
        return cls()

    def register(self, template: Template) -> None:
        """Add a template (tests and embedders); a duplicate id is a ``ConfigurationError``.

        Registries are configured before they are shared between threads.
        """
        if template.id in self.ids():
            raise ConfigurationError(f"template '{template.id}' is already registered")
        self._registered[template.id] = template

    def ids(self) -> list[str]:
        """Every available id, built-ins first, in declared order."""
        return [*_BUILTIN, *(i for i in self._registered if i not in _BUILTIN)]

    def get(self, template_id: str) -> Template:
        """The template, or ``InvalidRequest`` naming the available ids."""
        if template_id in self._registered:
            return self._registered[template_id]
        spec = _BUILTIN.get(template_id)
        if spec is None:
            raise InvalidRequest(
                f"unknown template '{safe_echo(template_id)}'; available: {', '.join(self.ids())}"
            )
        loaded = self._loaded.get(template_id)
        if loaded is None:
            loaded = self._loaded[template_id] = _load(template_id, spec)
        return loaded


def _load(template_id: str, spec: str) -> Template:
    module_name, _, attribute = spec.partition(":")
    try:
        value = getattr(importlib.import_module(module_name), attribute)
    except (ImportError, AttributeError) as exc:
        raise ConfigurationError(
            f"template '{template_id}' could not be loaded", detail=f"{spec}: {exc}"
        ) from exc
    if not isinstance(value, Template) or value.id != template_id:
        raise ConfigurationError(
            f"template '{template_id}' is not a template with that id", detail=spec
        )
    return value
