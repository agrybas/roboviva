# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""``to_reportlab``: pure, the identity for covered text, the glyph and replacement rewrites."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from roboviva.renderers.pdf.markup import (
    GLYPHS,
    REPLACEMENT,
    SYMBOL_FONT,
    to_reportlab,
)

ASCII = frozenset(range(0x20, 0x7F)) | {0x200B, 0xA0, 0xC9}
SIZE = 13.75


def rewrite(markup: str, coverage: frozenset[int] = ASCII) -> str:
    return to_reportlab(markup, coverage, SIZE)


_PLAIN = st.text(alphabet=sorted(chr(c) for c in ASCII if chr(c) not in "<>&"), max_size=40)


@given(_PLAIN)
def test_identity_for_covered_text_without_glyphs(text: str) -> None:
    assert rewrite(text) == text


@given(_PLAIN, _PLAIN)
def test_identity_keeps_tags_and_entities(a: str, b: str) -> None:
    markup = f'<b>{a}</b>&amp;<i>{b}</i>&lt;<br/><font color="#FFFFFF">x</font>'
    assert rewrite(markup) == markup


@pytest.mark.parametrize(("name", "char"), sorted(GLYPHS.items()))
def test_a_glyph_becomes_a_symbol_font_run_of_the_given_size(name: str, char: str) -> None:
    assert (
        rewrite(f'<glyph name="{name}"/>')
        == f'<font name="{SYMBOL_FONT}" size="13.75">{char}</font>'
    )


def test_the_glyph_code_points_are_the_documented_ones() -> None:
    assert GLYPHS == {"mountain": "⛰", "danger": "⚠", "first-aid": "✚"}


def test_glyph_then_label_keeps_the_break() -> None:
    out = rewrite('<glyph name="mountain"/><br/><b>1</b>')
    assert out.endswith("</font><br/><b>1</b>")


def test_an_unknown_glyph_is_an_error() -> None:
    with pytest.raises(ValueError, match="unknown glyph"):
        rewrite('<glyph name="nope"/>')


def test_an_uncovered_character_becomes_the_replacement_character() -> None:
    out = rewrite("aタb")
    assert out == f'a<font name="{SYMBOL_FONT}">{REPLACEMENT}</font>b'


def test_the_arrow_is_drawn_by_the_symbol_font_not_replaced() -> None:
    assert rewrite("⇒") == f'<font name="{SYMBOL_FONT}">⇒</font>'


def test_covered_non_ascii_is_kept() -> None:
    assert rewrite("Église") == "Église"


def test_zero_width_space_is_kept_as_a_break_opportunity() -> None:
    assert rewrite("a​b") == "a​b"


def test_controls_are_stripped_and_whitespace_controls_become_spaces() -> None:
    assert rewrite("a\x00b\x07c\x7fd\x85e") == "abcde"
    assert rewrite("a\tb\nc\rd") == "a b c d"


def test_unpaired_surrogates_are_stripped() -> None:
    assert rewrite("a\ud800b") == "ab"


def test_astral_characters_are_replaced_once() -> None:
    assert rewrite("\U0001f600").count(REPLACEMENT) == 1


@given(st.text(max_size=60))
def test_the_output_never_holds_a_control_character_or_a_bare_angle(text: str) -> None:
    escaped = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "")
    out = rewrite(escaped)
    assert not any(ord(c) < 0x20 or 0x7F <= ord(c) < 0xA0 for c in out)
    assert "<" not in out.replace("<font", "").replace("</font>", "").replace("&lt;", "")


def test_it_is_pure() -> None:
    markup = '<b>x</b><glyph name="danger"/>タ'
    assert rewrite(markup) == rewrite(markup)
