# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The PDF renderer (02 section 5.6).

This module is deliberately light: obtaining the renderer (``RendererRegistry.get("pdf")``) imports
nothing but the standard library and ``roboviva.errors``, so a cache hit that never renders never
pays for ReportLab. ``PdfRenderer.render`` imports the engine (``roboviva.renderers.pdf.engine``,
which imports ReportLab and registers the fonts) on its first call; ``roboviva.api.preload`` does
the same ahead of time.
"""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING, ClassVar

from roboviva.errors import RenderFailed, RobovivaError

if TYPE_CHECKING:
    from roboviva.sheet.model import CueSheet

__all__ = ["PdfRenderer"]

# ReportLab keeps process-wide state (the font registry, caches, ``rl_config``). Renders are bound
# by the GIL anyway, so one lock costs nothing and removes the hazard under a threadpool.
_RENDER_LOCK = threading.Lock()
_DETAIL_LIMIT = 200  # ReportLab's parser errors quote the whole paragraph: keep log lines short


class PdfRenderer:
    """Renders a ``CueSheet`` to PDF with ReportLab and the bundled fonts."""

    name: ClassVar[str] = "pdf"
    content_type: ClassVar[str] = "application/pdf"
    extension: ClassVar[str] = "pdf"
    revision: ClassVar[str] = "1"  # bumped with any change to the layout or the bytes

    def render(self, sheet: CueSheet) -> bytes:
        """The sheet as a PDF: reproducible bytes, or ``RenderFailed`` (never anything else)."""
        with _RENDER_LOCK:
            try:
                from roboviva.renderers.pdf import engine

                return engine.render(sheet)
            except RobovivaError:
                raise
            except Exception as exc:
                raise RenderFailed(
                    "could not render the pdf sheet",
                    detail=f"{type(exc).__name__}: {str(exc)[:_DETAIL_LIMIT]}",
                ) from exc
