# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The provider registry and ``resolve_source`` (02 section 4.2).

Built-in providers are lazy ``"module:Class"`` specs in ``providers.hints.BUILTIN``, read at call
time. There is no entry-point discovery.
"""

import importlib
from collections.abc import Iterator
from typing import Self

from roboviva.contract import SourceRef, normalize_source
from roboviva.errors import ConfigurationError, InvalidRequest, InvalidSource, safe_echo
from roboviva.providers import hints
from roboviva.providers.base import Access, Provider
from roboviva.providers.hints import source_help

__all__ = ["ProviderRegistry", "resolve_source", "source_help"]


class ProviderRegistry:
    """Finds the provider that claims a source string."""

    def __init__(self) -> None:
        self._registered: dict[str, Provider] = {}
        self._loaded: dict[str, Provider] = {}

    @classmethod
    def default(cls) -> Self:
        """A registry over the built-in specs; a provider class is imported on first use."""
        return cls()

    def register(self, provider: Provider) -> None:
        """Add a provider (tests and embedders); a duplicate name is a ``ConfigurationError``.

        Registries are configured before they are shared between threads.
        """
        if provider.name in hints.BUILTIN or provider.name in self._registered:
            raise ConfigurationError(f"provider '{provider.name}' is already registered")
        self._registered[provider.name] = provider

    def _providers(self) -> Iterator[Provider]:
        """Built-ins in declared order, then explicitly registered ones; loaded lazily."""
        for name, (spec, _hints) in hints.BUILTIN.items():
            yield self._load(name, spec)
        yield from self._registered.values()

    def _load(self, name: str, spec: str) -> Provider:
        cached = self._loaded.get(name)
        if cached is not None:
            return cached
        module_name, _, class_name = spec.partition(":")
        try:
            provider: Provider = getattr(importlib.import_module(module_name), class_name)()
        except (ImportError, AttributeError) as exc:
            raise ConfigurationError(
                f"provider '{name}' could not be loaded", detail=f"{spec}: {exc}"
            ) from exc
        self._loaded[name] = provider
        return provider

    def resolve(self, source: str, *, allow_local: bool) -> tuple[Provider, SourceRef]:
        """The first provider that claims ``source``, in a deterministic order.

        ``Access.LOCAL`` providers are skipped unless ``allow_local``, so a file path submitted
        over HTTP is ``invalid_source``, never a configuration error.
        """
        try:
            source = normalize_source(source)
        except ValueError as exc:
            raise InvalidRequest(str(exc)) from exc
        for provider in self._providers():
            if provider.access is Access.LOCAL and not allow_local:
                continue
            ref = provider.match(source)
            if ref is not None:
                return provider, ref
        phrases = [hint for _spec, static in hints.BUILTIN.values() for hint in static]
        phrases += [
            p.hint for p in self._registered.values() if allow_local or p.access is not Access.LOCAL
        ]
        raise InvalidSource(f"'{safe_echo(source, 64)}' is not {' or '.join(phrases)}")

    def get(self, name: str) -> Provider:
        """The provider registered under ``name``."""
        if name in hints.BUILTIN:
            return self._load(name, hints.BUILTIN[name][0])
        try:
            return self._registered[name]
        except KeyError:
            raise ConfigurationError(f"provider '{name}' is not registered") from None


def resolve_source(text: str, *, allow_local: bool = False) -> SourceRef:
    """Resolve a source string to a ``SourceRef``. Pure: no I/O; the path ``generate`` uses."""
    return ProviderRegistry.default().resolve(text, allow_local=allow_local)[1]
