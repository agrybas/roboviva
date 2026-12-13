# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The fake templates against the template contract."""

from collections.abc import Sequence

import pytest
from roboviva_testing.contracts import TemplateContract
from roboviva_testing.fakes import CountingRenderer, FakeRenderer, FakeTemplate

from roboviva.renderers.registry import RendererRegistry
from roboviva.templates.base import Template


@pytest.mark.usefixtures("no_builtins")
class TestFakeTemplates(TemplateContract):
    def templates(self) -> Sequence[Template]:
        return [
            FakeTemplate(),
            FakeTemplate(id="classic"),
            FakeTemplate(id="fake-txt", medium="txt"),
        ]

    def renderers(self) -> RendererRegistry:
        registry = RendererRegistry.default()
        registry.register(CountingRenderer())
        registry.register(FakeRenderer())
        return registry
