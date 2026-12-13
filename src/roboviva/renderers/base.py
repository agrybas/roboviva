# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The renderer protocol (02 section 5.5): a ``CueSheet`` in, bytes out."""

from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar, Protocol

if TYPE_CHECKING:
    from roboviva.sheet.model import CueSheet

__all__ = ["Renderer"]


class Renderer(Protocol):
    """One output medium. Renderers read the sheet (and the template it carries) only."""

    name: ClassVar[str]  # the medium: registry key, Template.medium and Request.format value
    content_type: ClassVar[str]  # "application/pdf"
    extension: ClassVar[str]  # "pdf"
    revision: ClassVar[str]  # bumped with any layout or output change; part of the fingerprint

    def render(self, sheet: CueSheet) -> bytes:
        """Render the sheet; pure; raises ``RenderFailed`` on any internal error."""
        ...
