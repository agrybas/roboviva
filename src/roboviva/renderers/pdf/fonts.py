# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The bundled fonts (02 section 5.6): Liberation Sans and the symbol font, registered once.

Every font ships inside the package (``assets/fonts``); no system font is ever consulted. The
cue sheet names a *logical* family (``CueSheet.font.name``); ``FAMILIES`` maps it to the registered
ReportLab family. Liberation Sans is metric-compatible with Helvetica, which is why the logical
name is "Helvetica" and the column widths stay faithful.
"""

import io
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from importlib import resources
from types import MappingProxyType

from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

from roboviva.errors import RenderFailed, safe_echo
from roboviva.renderers.pdf.markup import SYMBOL_FONT

__all__ = ["FAMILIES", "Fonts", "ensure_fonts", "resolve_family"]

# logical family -> registered ReportLab family. The only place the logical name is spelled.
FAMILIES: Mapping[str, str] = MappingProxyType({"Helvetica": "LiberationSans"})

_FACES = (  # (registered name, file, ReportLab family slot)
    ("LiberationSans", "LiberationSans-Regular.ttf", "normal"),
    ("LiberationSans-Bold", "LiberationSans-Bold.ttf", "bold"),
    ("LiberationSans-Italic", "LiberationSans-Italic.ttf", "italic"),
    ("LiberationSans-BoldItalic", "LiberationSans-BoldItalic.ttf", "boldItalic"),
)
_SYMBOL_FILE = "RobovivaSymbols.ttf"


@dataclass(frozen=True)
class Fonts:
    """What registration leaves behind."""

    coverage: frozenset[int]  # the code points every Liberation face draws


_LOCK = threading.Lock()
_FONTS: Fonts | None = None


def _read(name: str) -> io.BytesIO:
    resource = resources.files("roboviva.renderers.pdf").joinpath("assets", "fonts", name)
    return io.BytesIO(resource.read_bytes())


def ensure_fonts() -> Fonts:
    """Register the faces on first use (idempotent, thread-safe) and return what they cover."""
    global _FONTS
    if _FONTS is not None:
        return _FONTS
    with _LOCK:
        if _FONTS is None:
            faces = {name: TTFont(name, _read(file)) for name, file, _ in _FACES}
            symbols = TTFont(SYMBOL_FONT, _read(_SYMBOL_FILE))
            for font in (*faces.values(), symbols):
                pdfmetrics.registerFont(font)
            slots = {slot: name for name, _, slot in _FACES}
            pdfmetrics.registerFontFamily(_FACES[0][0], **slots)
            # a <b> or <i> around a symbol run must find the one face
            pdfmetrics.registerFontFamily(
                SYMBOL_FONT, normal=SYMBOL_FONT, bold=SYMBOL_FONT, italic=SYMBOL_FONT,
                boldItalic=SYMBOL_FONT,
            )  # fmt: skip
            covered = [set(face.face.charToGlyph) for face in faces.values()]
            _FONTS = Fonts(coverage=frozenset(set.intersection(*covered)))
    return _FONTS


def resolve_family(logical: str) -> str:
    """The registered family of a logical family name, or ``RenderFailed``."""
    try:
        return FAMILIES[logical]
    except KeyError:
        raise RenderFailed(
            f"font family '{safe_echo(logical)}' is not available in the pdf renderer"
        ) from None
