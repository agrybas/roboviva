# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The markup rewrite between the cue sheet and ReportLab (02 section 5.6).

``to_reportlab`` is a pure function: no I/O, no font registration, no ReportLab import. The font
coverage is an explicit argument, so the rewrite can be tested without any font loaded.

For text that holds no glyph tag, no character the body font lacks and no control character the
result is the argument itself, so the cue sheet is exactly what is handed to ReportLab in every
case the harness compares.

Rewrites:

* ``<glyph name="x"/>`` becomes a run of the symbol font at the given size, written as the real
  Unicode code point (so the text layer of the PDF is sane).
* A character the body font cannot draw becomes U+FFFD, drawn by the symbol font, so ReportLab
  never meets a missing glyph and the text layer stays honest.
* The cue sheet prints ``>`` as the arrow U+21D2, which the body font lacks. The symbol font has
  it, and it is drawn at the surrounding size instead of being replaced.
* C0 and C1 control characters and unpaired surrogates are removed (tab, newline and carriage
  return become a space, so words do not run together). U+200B stays: it is a place to break.
"""

import re
import unicodedata
from collections.abc import Container

__all__ = ["GLYPHS", "REPLACEMENT", "SYMBOL_FONT", "SYMBOL_ONLY", "to_reportlab"]

SYMBOL_FONT = "RobovivaSymbols"  # the name the engine registers the symbol font under
REPLACEMENT = "�"
# glyph name (the contract's ``<glyph name=.../>``) -> the code point the symbol font draws it as
GLYPHS: dict[str, str] = {"mountain": "⛰", "danger": "⚠", "first-aid": "✚"}
# characters only the symbol font draws, at the surrounding size
SYMBOL_ONLY = frozenset({"⇒", REPLACEMENT})

_TOKEN = re.compile(
    r'<glyph name="(?P<glyph>[a-z-]+)"/>'  # a glyph
    r"|<[^<>]*>"  # any other tag, kept as written
    r"|&[a-z]+;"  # an entity, kept as written
    r"|(?P<char>.)",  # a character of text
    re.DOTALL,
)
_SPACES = frozenset("\t\n\r")


def _run(char: str, size: float | None) -> str:
    """``char`` drawn by the symbol font (at ``size`` points, or the surrounding size)."""
    attribute = "" if size is None else f' size="{size:g}"'
    return f'<font name="{SYMBOL_FONT}"{attribute}>{char}</font>'


def to_reportlab(markup: str, coverage: Container[int], symbol_size: float) -> str:
    """Rewrite cue-sheet markup into the string handed to a ReportLab ``Paragraph``.

    Args:
        markup: a validated ``Markup`` string (tags and entities are passed through untouched).
        coverage: the code points the body font draws.
        symbol_size: the size in points of a ``<glyph/>`` (body size times the template's
            ``symbol_scale``; the caller multiplies, so this function needs no style).

    Raises:
        ValueError: a glyph name the symbol font does not have.
    """
    out: list[str] = []
    for token in _TOKEN.finditer(markup):
        glyph, char = token["glyph"], token["char"]
        if glyph is not None:
            if glyph not in GLYPHS:
                raise ValueError(f"unknown glyph {glyph!r}")
            out.append(_run(GLYPHS[glyph], symbol_size))
        elif char is None:
            out.append(token[0])
        elif char in _SPACES:
            out.append(" ")
        elif unicodedata.category(char) in ("Cc", "Cs"):
            continue  # a control character or an unpaired surrogate
        elif char in SYMBOL_ONLY:
            out.append(_run(char, None))
        elif ord(char) in coverage:
            out.append(char)
        else:
            out.append(_run(REPLACEMENT, None))
    return "".join(out)
