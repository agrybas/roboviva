# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Font registration: once, from the package, with the coverage ``to_reportlab`` needs."""

import pytest
from reportlab.pdfbase import pdfmetrics  # noqa: TID251 - the registry is what is under test

from roboviva.errors import RenderFailed
from roboviva.renderers.pdf.fonts import FAMILIES, ensure_fonts, resolve_family
from roboviva.renderers.pdf.markup import GLYPHS, SYMBOL_FONT


def test_registration_is_idempotent_and_shared() -> None:
    assert ensure_fonts() is ensure_fonts()


def test_every_face_and_the_symbol_font_is_registered() -> None:
    ensure_fonts()
    names = set(pdfmetrics.getRegisteredFontNames())
    assert {"LiberationSans", "LiberationSans-Bold", "LiberationSans-Italic"} <= names
    assert {"LiberationSans-BoldItalic", SYMBOL_FONT} <= names


def test_coverage_spans_latin_greek_and_cyrillic_but_not_cjk() -> None:
    covered = ensure_fonts().coverage
    for char in "Rue de l'Église Φα Жд ​":
        assert ord(char) in covered, char
    for char in "タ中한ก⇒�":
        assert ord(char) not in covered, char


def test_the_symbol_font_draws_every_glyph_the_markup_can_ask_for() -> None:
    ensure_fonts()
    face = pdfmetrics.getFont(SYMBOL_FONT).face  # type: ignore[attr-defined]
    for char in (*GLYPHS.values(), "⇒", "�"):
        assert ord(char) in face.charToGlyph


def test_the_logical_family_maps_to_liberation_sans() -> None:
    assert dict(FAMILIES) == {"Helvetica": "LiberationSans"}
    assert resolve_family("Helvetica") == "LiberationSans"


def test_an_unknown_family_is_render_failed() -> None:
    with pytest.raises(RenderFailed, match="font family 'Comic' is not available"):
        resolve_family("Comic")
