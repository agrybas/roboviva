# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Services: from_env, the call-time HTTP client seam, immutability."""

import dataclasses
import sys

import pytest
from roboviva_testing.fakes import FakeClock
from roboviva_testing.scripted_http import ScriptedHttpClient

import roboviva.net
from roboviva.errors import ConfigurationError
from roboviva.net.urllib_client import UrllibHttpClient
from roboviva.providers.registry import ProviderRegistry
from roboviva.services import Services
from roboviva.settings import Settings


def test_from_env_reads_settings_and_builds_default_registries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = ScriptedHttpClient([])
    monkeypatch.setattr(roboviva.net, "default_http_client", lambda settings: client)
    svc = Services.from_env({"ROBOVIVA_HTTP_ATTEMPTS": "4"})
    assert svc.settings.http_attempts == 4
    assert svc.http is client
    assert isinstance(svc.providers, ProviderRegistry)
    assert svc.cache is None
    assert svc.blobs is None
    assert svc.allow_local_sources is False
    assert svc.on_event is None


def test_the_http_client_is_looked_up_at_call_time(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[Settings] = []

    def shim(settings: Settings) -> ScriptedHttpClient:
        seen.append(settings)
        return ScriptedHttpClient([])

    monkeypatch.setattr(roboviva.net, "default_http_client", shim)
    Services.from_env({})
    assert len(seen) == 1


def test_an_injected_client_means_no_default_client_is_built(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def boom(settings: Settings) -> None:
        raise AssertionError("must not be called")

    monkeypatch.setattr(roboviva.net, "default_http_client", boom)
    client = ScriptedHttpClient([])
    assert Services.from_env({}, http=client).http is client


def test_overrides_replace_defaults() -> None:
    clock = FakeClock()
    svc = Services.from_env(
        {},
        http=ScriptedHttpClient([]),
        clock=clock,
        allow_local_sources=True,
        on_event=lambda event: None,
        settings=Settings.from_env({"ROBOVIVA_HTTP_TIMEOUT": "9"}),
    )
    assert svc.clock is clock
    assert svc.allow_local_sources is True
    assert svc.settings.http_timeout == 9.0
    assert svc.on_event is not None


def test_from_env_raises_one_configuration_error_for_bad_variables() -> None:
    with pytest.raises(ConfigurationError, match="ROBOVIVA_HTTP_TIMEOUT must be"):
        Services.from_env({"ROBOVIVA_HTTP_TIMEOUT": "fast"}, http=ScriptedHttpClient([]))


def test_services_are_immutable() -> None:
    svc = Services.from_env({}, http=ScriptedHttpClient([]))
    with pytest.raises(dataclasses.FrozenInstanceError):
        svc.cache = None  # type: ignore[misc]
    assert dataclasses.replace(svc, allow_local_sources=True).allow_local_sources


def test_the_default_http_client_is_the_urllib_client() -> None:
    assert isinstance(roboviva.net.default_http_client(Settings.from_env({})), UrllibHttpClient)
    assert isinstance(Services.from_env({}).http, UrllibHttpClient)


def test_an_unloadable_default_client_is_a_configuration_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "roboviva.net.urllib_client", None)  # import fails
    with pytest.raises(ConfigurationError, match="default HTTP client could not be loaded"):
        roboviva.net.default_http_client(Settings.from_env({}))
    with pytest.raises(ConfigurationError):
        Services.from_env({})  # adapters call this at startup: still a RobovivaError
