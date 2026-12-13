# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The dependencies ``generate`` is given (02 section 7).

A frozen dataclass: it carries ports and callables, not data. Defaults are built only when the
caller does not supply them, so a test that injects everything touches no real network client.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import roboviva.net
from roboviva.providers.registry import ProviderRegistry
from roboviva.renderers.registry import RendererRegistry
from roboviva.settings import Settings, load_settings
from roboviva.templates.registry import TemplateRegistry

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from roboviva.events import Event
    from roboviva.ports import BlobStore, Cache, HttpClient

__all__ = ["Services"]


@dataclass(frozen=True, slots=True, kw_only=True)
class Services:
    """Injected dependencies; immutable."""

    settings: Settings
    http: HttpClient
    providers: ProviderRegistry = field(default_factory=ProviderRegistry.default)
    renderers: RendererRegistry = field(default_factory=RendererRegistry.default)
    templates: TemplateRegistry = field(default_factory=TemplateRegistry.default)
    cache: Cache | None = None
    blobs: BlobStore | None = None
    clock: Callable[[], float] = time.time  # also the source of stored_at (a frozen clock in tests)
    allow_local_sources: bool = False  # only the CLI sets this (C10)
    on_event: Callable[[Event], None] | None = None  # progress and structured-log hook

    @classmethod
    def from_env(
        cls,
        env: Mapping[str, str] | None = None,
        *,
        settings: Settings | None = None,
        http: HttpClient | None = None,
        providers: ProviderRegistry | None = None,
        renderers: RendererRegistry | None = None,
        templates: TemplateRegistry | None = None,
        cache: Cache | None = None,
        blobs: BlobStore | None = None,
        clock: Callable[[], float] = time.time,
        allow_local_sources: bool = False,
        on_event: Callable[[Event], None] | None = None,
    ) -> Services:
        """Build services from ``ROBOVIVA_*`` variables; any keyword overrides its default.

        The default HTTP client is looked up by attribute at call time
        (``roboviva.net.default_http_client``), which is the sole test seam.
        """
        loaded = settings if settings is not None else load_settings(env, Settings)
        return cls(
            settings=loaded,
            http=http if http is not None else roboviva.net.default_http_client(loaded),
            providers=providers if providers is not None else ProviderRegistry.default(),
            renderers=renderers if renderers is not None else RendererRegistry.default(),
            templates=templates if templates is not None else TemplateRegistry.default(),
            cache=cache,
            blobs=blobs,
            clock=clock,
            allow_local_sources=allow_local_sources,
            on_event=on_event,
        )
