# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The fake renderers against the renderer contract."""

from roboviva_testing.contracts import RendererContract
from roboviva_testing.fakes import CountingRenderer, FakeRenderer

from roboviva.renderers.base import Renderer
from roboviva.renderers.pdf import PdfRenderer


class TestFakeRenderer(RendererContract):
    def make_renderer(self) -> Renderer:
        return FakeRenderer()


class TestCountingRenderer(RendererContract):
    def make_renderer(self) -> Renderer:
        return CountingRenderer()


class TestCountingRendererWrapping(RendererContract):
    def make_renderer(self) -> Renderer:
        return CountingRenderer(FakeRenderer())


class TestPdfRenderer(RendererContract):
    def make_renderer(self) -> Renderer:
        return PdfRenderer()
