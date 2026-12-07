"""Parity tests for turning cue data into ReportLab Paragraph markup.

The legacy service builds LaTeX and the rewrite builds ReportLab objects, so
these are asserted in the rewrite's terms (cuesheet.py): Paragraph markup for
text, hex colours for row backgrounds. The legacy values are its LaTeX output
translated by tex2markup.py -- observed, never hand-written.

User text is the injection boundary. Descriptions, notes and [tag]
instructions are editable by anyone on RideWithGPS, and are escaped before any
emphasis markup is introduced. The contract therefore takes RAW user text and
covers escape-then-emphasis as one step.
"""
import pytest

from conftest import assert_matches, paired


@pytest.mark.parametrize("case,expected", paired("markup/escape.json"))
def test_escape(sut, case, expected):
    """Characters with a meaning to the renderer must be neutralized.

    In markup terms only '&' and '<' need escaping; '>' becomes the '⇒'
    arrow, a legacy convention. Legacy: latex._escape (latex.py:48-63).
    """
    assert_matches(lambda: sut.paragraph_markup(case["text"]), expected, case)


@pytest.mark.parametrize("case,expected", paired("markup/emphasis.json"))
def test_emphasis(sut, case, expected):
    """**strong** -> <b>, *emphasis* -> <i> (legacy: latex._format, :65-90).

    The two-pass regex approach has well-defined but unobvious behaviour on
    unbalanced and nested delimiters, which is exactly what these cases pin.
    """
    assert_matches(lambda: sut.paragraph_markup(case["text"]), expected, case)


@pytest.mark.parametrize("case,expected", paired("markup/instruction.json"))
def test_instruction_markup(sut, case, expected):
    """The "Go" column (legacy: latex._instructionToLatex, latex.py:24-46).

    Climb categories and Summit become a mountain glyph above a bold label,
    Danger and First Aid become glyphs, and everything else -- including
    arbitrary user-supplied custom instructions -- is escaped and set bold,
    with the modifier prefixed.
    """
    assert_matches(
        lambda: sut.instruction_markup(case["instruction"], case["modifier"]),
        expected, case)


@pytest.mark.parametrize("case,expected", paired("markup/row_background.json"))
def test_row_background(sut, case, expected):
    """cue.Color -> a TableStyle BACKGROUND colour (legacy: latex.py:92-102)."""
    assert_matches(lambda: sut.row_background(case["color"]), expected, case)
