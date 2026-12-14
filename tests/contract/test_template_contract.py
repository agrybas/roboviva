# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The built-in and the fake templates against the template contract."""

from collections.abc import Sequence

import pytest
from roboviva_testing.contracts import TemplateContract
from roboviva_testing.fakes import CountingRenderer, FakeRenderer, FakeTemplate

from roboviva.renderers.registry import RendererRegistry
from roboviva.templates.base import Template
from roboviva.templates.classic import CLASSIC
from roboviva.templates.registry import TemplateRegistry


@pytest.mark.usefixtures("no_builtins")
class TestFakeTemplates(TemplateContract):
    def templates(self) -> Sequence[Template]:
        return [
            FakeTemplate(),
            FakeTemplate(id="fake-txt", medium="txt"),
        ]

    def renderers(self) -> RendererRegistry:
        registry = RendererRegistry.default()
        registry.register(CountingRenderer())
        registry.register(FakeRenderer())
        return registry


@pytest.mark.usefixtures("no_builtins")
class TestClassicTemplate(TemplateContract):
    def templates(self) -> Sequence[Template]:
        return [CLASSIC]

    def renderers(self) -> RendererRegistry:
        registry = RendererRegistry.default()
        registry.register(CountingRenderer())
        return registry


class TestRegisteredTemplates(TemplateContract):
    """Every id the default registry offers; the ``pdf`` renderer spec is patched to a double."""

    @pytest.fixture(autouse=True)
    def _pdf_double(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from roboviva.renderers import registry as renderers

        monkeypatch.setitem(renderers._BUILTIN, "pdf", "roboviva_testing.fakes:CountingRenderer")

    def templates(self) -> Sequence[Template]:
        registry = TemplateRegistry.default()
        return [registry.get(template_id) for template_id in registry.ids()]

    def renderers(self) -> RendererRegistry:
        return RendererRegistry.default()

    def test_classic_is_among_them(self) -> None:
        assert [t.id for t in self.templates()] == ["classic"]
