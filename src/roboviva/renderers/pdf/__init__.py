# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The PDF renderer (02 section 5.6).

This module is deliberately light: obtaining the renderer (``RendererRegistry.get("pdf")``) imports
nothing but the standard library and ``roboviva.errors``, so a cache hit that never renders never
pays for ReportLab. ``PdfRenderer.render`` imports the engine (``roboviva.renderers.pdf.engine``,
which imports ReportLab and registers the fonts) on its first call; ``roboviva.api.preload`` does
the same ahead of time.
"""
