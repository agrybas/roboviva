# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The provider and renderer registries and the static hints."""

import subprocess
import sys

import pytest
from roboviva_testing.fakes import (
    CountingRenderer,
    FakeProvider,
    FakeRenderer,
    LocalFakeProvider,
)

from roboviva.errors import ConfigurationError, InvalidRequest, InvalidSource
from roboviva.providers import hints
from roboviva.providers import registry as providers_module
from roboviva.providers.hints import source_help
from roboviva.providers.registry import ProviderRegistry, resolve_source
from roboviva.renderers import registry as renderers_module
from roboviva.renderers.registry import RendererRegistry


class TestHints:
    def test_source_help_lists_the_static_hints_in_order(self) -> None:
        assert source_help() == [
            "a RideWithGPS route number",
            "a ridewithgps.com/routes/<id> link",
        ]

    def test_hints_module_imports_nothing_heavy(self) -> None:
        code = (
            "import sys, roboviva.providers.hints as h; h.source_help(); print(sorted(sys.modules))"
        )
        out = subprocess.run(
            [sys.executable, "-c", code], capture_output=True, encoding="utf-8", check=True
        ).stdout
        assert "pydantic" not in out
        assert "roboviva.contract" not in out
        assert "roboviva.model" not in out

    def test_a_patched_table_changes_the_help(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(hints, "BUILTIN", {"x": ("m:C", ("an x",))})
        assert source_help() == ["an x"]


@pytest.mark.usefixtures("no_builtins")
class TestProviderRegistry:
    def test_first_match_wins_in_registration_order(self) -> None:
        registry = ProviderRegistry.default()
        first, second = FakeProvider(), FakeProvider()
        registry.register(first)
        with pytest.raises(ConfigurationError, match="already registered"):
            registry.register(second)
        provider, ref = registry.resolve("fake:7", allow_local=False)
        assert provider is first
        assert (ref.provider, ref.key, ref.display) == ("fake", "7", "Fake route 7")

    def test_unclaimed_source_message_is_built_from_the_hints(self) -> None:
        registry = ProviderRegistry.default()
        registry.register(FakeProvider())
        with pytest.raises(InvalidSource) as caught:
            registry.resolve("abc", allow_local=False)
        assert caught.value.message == "'abc' is not a fake route"

    def test_the_message_joins_every_hint_with_or(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            hints, "BUILTIN", {"x": ("roboviva_testing.fakes:FakeProvider", ("an x", "a y"))}
        )
        registry = ProviderRegistry.default()
        with pytest.raises(InvalidSource) as caught:
            registry.resolve("abc", allow_local=False)
        assert caught.value.message == "'abc' is not an x or a y"

    def test_a_long_or_hostile_source_is_shortened_in_the_message(self) -> None:
        registry = ProviderRegistry.default()
        registry.register(FakeProvider())
        with pytest.raises(InvalidSource) as caught:
            registry.resolve("x" * 500, allow_local=False)
        assert len(caught.value.message) < 120

    def test_resolve_normalises_the_source_like_request(self) -> None:
        registry = ProviderRegistry.default()
        registry.register(FakeProvider())
        assert registry.resolve("  fake:1 \n", allow_local=False)[1].key == "1"
        for bad in ("a\x00b", "", "  ", "1" * 2049):
            with pytest.raises(InvalidRequest):
                registry.resolve(bad, allow_local=False)

    def test_provider_that_looks_like_mine_but_invalid_propagates(self) -> None:
        registry = ProviderRegistry.default()
        registry.register(FakeProvider())
        with pytest.raises(InvalidSource, match="positive numbers"):
            registry.resolve("fake:abc", allow_local=False)

    def test_local_providers_are_skipped_unless_allowed(self) -> None:
        registry = ProviderRegistry.default()
        registry.register(FakeProvider())
        registry.register(LocalFakeProvider())
        with pytest.raises(InvalidSource) as caught:
            registry.resolve("local:1", allow_local=False)
        assert "local fake" not in caught.value.message  # the hint of a hidden provider
        provider, ref = registry.resolve("local:1", allow_local=True)
        assert provider.name == "localfake"
        assert ref.key == "1"

    def test_local_hints_appear_when_local_is_allowed(self) -> None:
        registry = ProviderRegistry.default()
        registry.register(LocalFakeProvider())
        with pytest.raises(InvalidSource, match="a local fake file"):
            registry.resolve("zzz", allow_local=True)

    def test_get_by_name(self) -> None:
        registry = ProviderRegistry.default()
        provider = FakeProvider()
        registry.register(provider)
        assert registry.get("fake") is provider
        with pytest.raises(ConfigurationError, match="'nope' is not registered"):
            registry.get("nope")

    def test_builtin_specs_are_read_at_call_time_and_loaded_once(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        registry = ProviderRegistry.default()
        monkeypatch.setattr(
            hints,
            "BUILTIN",
            {"fake": ("roboviva_testing.fakes:FakeProvider", ("a fake route",))},
        )
        first, _ = registry.resolve("fake:1", allow_local=False)
        second, _ = registry.resolve("fake:2", allow_local=False)
        assert first is second
        assert registry.get("fake") is first

    def test_a_builtin_name_cannot_be_registered_again(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(hints, "BUILTIN", {"fake": ("roboviva_testing.fakes:FakeProvider", ())})
        with pytest.raises(ConfigurationError, match="already registered"):
            ProviderRegistry.default().register(FakeProvider())

    @pytest.mark.parametrize("spec", ["roboviva_testing.nope:X", "roboviva_testing.fakes:Nope"])
    def test_an_unloadable_builtin_is_a_configuration_error(
        self, spec: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(hints, "BUILTIN", {"broken": (spec, ("a broken one",))})
        with pytest.raises(ConfigurationError, match="provider 'broken' could not be loaded"):
            ProviderRegistry.default().resolve("x", allow_local=False)

    def test_no_entry_points_are_consulted(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import importlib.metadata

        def boom(*_args: object, **_kwargs: object) -> None:
            raise AssertionError("entry points must not be consulted")

        monkeypatch.setattr(importlib.metadata, "entry_points", boom)
        registry = ProviderRegistry.default()
        registry.register(FakeProvider())
        registry.resolve("fake:1", allow_local=False)

    def test_resolve_source_is_pure_and_uses_the_default_registry(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            hints, "BUILTIN", {"fake": ("roboviva_testing.fakes:FakeProvider", ("a fake route",))}
        )
        ref = resolve_source("fake:42")
        assert ref.key == "42"
        with pytest.raises(InvalidSource):
            resolve_source("local:1")  # not a built-in, and local gating is off by default

    def test_resolve_source_re_exports_source_help(self) -> None:
        assert providers_module.source_help is source_help


@pytest.mark.usefixtures("no_builtins")
class TestRendererRegistry:
    def test_register_and_get(self) -> None:
        registry = RendererRegistry.default()
        renderer = FakeRenderer()
        registry.register(renderer)
        assert registry.get("txt") is renderer
        assert registry.names() == ["txt"]

    def test_a_renderer_whose_name_differs_from_its_key_is_a_configuration_error(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setitem(
            renderers_module._BUILTIN, "html", "roboviva_testing.fakes:FakeRenderer"
        )
        with pytest.raises(ConfigurationError, match="renderer 'html' is not a renderer"):
            RendererRegistry.default().get("html")

    def test_unknown_format_names_the_available_ones(self) -> None:
        registry = RendererRegistry.default()
        registry.register(FakeRenderer())
        registry.register(CountingRenderer())
        with pytest.raises(InvalidRequest) as caught:
            registry.get("html")
        assert caught.value.message == "unknown format 'html'; available: txt, pdf"

    def test_duplicate_is_rejected(self) -> None:
        registry = RendererRegistry.default()
        registry.register(CountingRenderer())
        with pytest.raises(ConfigurationError, match="already registered"):
            registry.register(CountingRenderer())

    def test_builtin_specs_are_read_at_call_time_and_instantiated_once(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        registry = RendererRegistry.default()
        monkeypatch.setitem(
            renderers_module._BUILTIN, "pdf", "roboviva_testing.fakes:FailingRenderer"
        )
        first = registry.get("pdf")
        assert type(first).__name__ == "FailingRenderer"
        assert registry.get("pdf") is first

    def test_the_default_table_names_the_pdf_renderer(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.undo()  # no_builtins emptied the table; look at the real one
        assert renderers_module._BUILTIN == {"pdf": "roboviva.renderers.pdf:PdfRenderer"}

    @pytest.mark.parametrize("spec", ["roboviva_testing.nope:X", "roboviva_testing.fakes:Nope"])
    def test_an_unloadable_builtin_is_a_configuration_error(
        self, spec: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setitem(renderers_module._BUILTIN, "pdf", spec)
        with pytest.raises(ConfigurationError, match="renderer 'pdf' could not be loaded"):
            RendererRegistry.default().get("pdf")
