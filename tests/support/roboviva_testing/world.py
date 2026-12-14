# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""A complete fake world for ``generate``: services wired to doubles and in-memory stores."""

from __future__ import annotations

from dataclasses import dataclass, field

from roboviva.events import Event
from roboviva.providers.registry import ProviderRegistry
from roboviva.renderers.registry import RendererRegistry
from roboviva.services import Services
from roboviva.settings import Settings
from roboviva.stores.memory import InMemoryBlobStore, InMemoryCache
from roboviva.templates.classic import CLASSIC
from roboviva.templates.registry import TemplateRegistry
from roboviva_testing.fakes import (
    CountingRenderer,
    FakeClock,
    FakeProvider,
    FakeTemplate,
    LocalFakeProvider,
)
from roboviva_testing.scripted_http import ScriptedHttpClient

__all__ = ["World", "make_world"]


@dataclass
class World:
    """The services of one test and every double inside them."""

    svc: Services
    provider: FakeProvider
    renderer: CountingRenderer
    cache: InMemoryCache
    blobs: InMemoryBlobStore
    clock: FakeClock
    events: list[Event] = field(default_factory=list)


def make_world() -> World:
    """Services with a ``FakeProvider``, a ``CountingRenderer`` (``pdf``) and stores.

    Registered: provider ``fake`` and ``localfake``, templates ``classic`` (the real ``CLASSIC``)
    and ``fake-a4`` (a ``FakeTemplate``). Use together with the ``no_builtins`` fixture so no
    built-in spec is consulted.
    """
    provider = FakeProvider()
    renderer = CountingRenderer()
    cache, blobs, clock = InMemoryCache(), InMemoryBlobStore(), FakeClock()
    events: list[Event] = []
    providers = ProviderRegistry.default()
    providers.register(provider)
    providers.register(LocalFakeProvider())
    renderers = RendererRegistry.default()
    renderers.register(renderer)
    templates = TemplateRegistry.default()
    templates.register(CLASSIC)
    templates.register(FakeTemplate())
    svc = Services(
        settings=Settings.from_env({}),
        http=ScriptedHttpClient([]),
        providers=providers,
        renderers=renderers,
        templates=templates,
        cache=cache,
        blobs=blobs,
        clock=clock,
        on_event=events.append,
    )
    return World(svc, provider, renderer, cache, blobs, clock, events)
