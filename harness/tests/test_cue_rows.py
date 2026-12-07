"""Parity tests for a single cue sheet row.

One cue entry becomes one table row with four columns -- Go, At, On, For --
reported in ReportLab terms (cuesheet.py):

    {"background": "#CCCCCC" | None, "go": markup, "at": "1.0",
     "on": markup, "for": "2.0" | ""}

Legacy: latex._entryToLatex (latex.py:104-137), one supertabular row,
translated by tex2markup.py.

The escape-then-format order matters and is a security boundary: user text is
escaped first so it cannot inject markup, and emphasis is applied second so
the <b>/<i> it introduces is trusted output rather than input.
"""
import pytest

import cuesheet
from conftest import assert_matches, paired, run_ok


def _row(run, name):
    return run_ok(run, "markup/rows.json", name)


@pytest.mark.parametrize("case,expected", paired("markup/rows.json"))
def test_cue_row(sut, case, expected):
    """Exact row parity for every entry shape in the corpus."""
    assert_matches(lambda: sut.cue_row(case["entry"]), expected, case)


def test_note_is_appended_as_italic_newline(run):
    """A note goes on its own line, in italics (latex.py:125).

    The in-repo latex_tests.py:139 still expects a bold 'Note:' label, which
    the code stopped producing in commit 69ee4d1. The golden reflects the code,
    not that test.
    """
    on = _row(run, "with_note")["on"]
    assert on == "Foo St.<br/><i>watch for gravel</i>"
    assert "Note:" not in on, "the 'Note:' label was removed in 69ee4d1"


def test_note_replaces_a_blank_description(run):
    """With no description, the note fills the On column outright.

    latex.py:121-123. Without this a note-only cue -- "regroup here", with no
    turn -- would render an empty On column.
    """
    on = _row(run, "note_without_description")["on"]
    assert on == "Regroup here", "promoted, not appended -- and not italic"


def test_whitespace_description_also_promotes_the_note(run):
    """The blank check is .strip(), so a spaces-only description counts."""
    assert "<br/>" not in _row(run, "whitespace_only_description")["on"]


def test_zero_for_distance_renders_as_empty(run):
    """A for_distance of exactly 0.0 leaves the For column blank.

    `if entry.for_distance:` (latex.py:126) is a truthiness test, so a genuine
    zero-length leg is indistinguishable from a missing one -- the same quirk
    Entry.__repr__ has.
    """
    assert _row(run, "for_distance_zero")["for"] == ""


def test_small_for_distance_still_renders(run):
    """0.04mi is truthy, so it prints -- rounded to 0.0 by %5.1f.

    So the For column can legitimately show "0.0" for a short leg while a true
    zero shows nothing at all.
    """
    assert _row(run, "for_distance_rounding")["for"] == "0.0"


def test_row_colours(run):
    """Row backgrounds in context (latex.py:98-101, 117)."""
    assert _row(run, "yellow_row")["background"] == "#FFFF00"
    assert _row(run, "gray_row")["background"] == "#CCCCCC"
    assert _row(run, "minimal")["background"] is None


def test_modifiers_concatenate_onto_the_instruction(run):
    """Modifier and instruction are simply concatenated (latex.py:46)."""
    assert _row(run, "modifier_quick")["go"] == "<b>QR</b>"
    assert _row(run, "modifier_slight")["go"] == "<b>BL</b>"


def test_climb_and_symbol_glyphs(run):
    """Climb categories, summit and first aid are glyphs, not letters."""
    assert _row(run, "climb_glyph")["go"] == \
        '<glyph name="mountain"/><br/><b>1</b>'
    assert _row(run, "summit_glyph")["go"] == \
        '<glyph name="mountain"/><br/><b>End</b>', "summit is labelled 'End'"
    assert _row(run, "first_aid_glyph")["go"] == '<glyph name="first-aid"/>'


def test_user_text_cannot_inject_markup(run):
    """Every character with a meaning to the renderer is neutralized.

    Descriptions come from RideWithGPS, which anyone can edit. In the legacy
    service they were compiled by pdflatex; in the rewrite they become
    ReportLab Paragraph markup. Either way, user text must arrive as text: a
    bare '<' would open a tag and a bare '&' would start an entity.
    """
    row = _row(run, "escaping_in_description")
    cuesheet.check_row(row)   # nothing outside the contract's markup subset
    assert row["on"] == "# &amp; $ _ | &lt; ⇒ { } \\cmd %"


def test_ampersand_and_percent_survive_in_real_street_names(run):
    """The two that broke the legacy table, in realistic text."""
    assert _row(run, "ampersand_would_break_the_table")["on"] == \
        "Smith &amp; Wesson Ave"
    assert _row(run, "percent_would_comment_the_row")["on"] == "50% grade"


def test_custom_instruction_is_escaped_too(run):
    """The [tag] is user input and reaches the Go column (latex.py:46)."""
    assert _row(run, "custom_instruction_with_specials")["go"] == \
        "<b>R&amp;D</b>"


def test_emphasis_survives_escaping(run):
    """**bold** and *italic* become <b>/<i> in descriptions and notes."""
    on = _row(run, "emphasis_in_description")["on"]
    assert "<b>big</b>" in on and "<i>barn</i>" in on
    assert "<b>Do not</b>" in _row(run, "emphasis_in_note")["on"]


def test_zero_width_space_is_preserved(run):
    """U+200B stays in the text as a zero-width line-break opportunity.

    RideWithGPS joins concatenated street names with a zero-width space.
    pdflatex could not typeset the character itself, so the legacy code wrote
    \\hspace{0pt} instead (latex.py:62, commit 2278d0d); ReportLab can carry
    the character directly.
    """
    on = _row(run, "zwsp_in_description")["on"]
    assert on == "Richardsville Rd/​Sagamore Rd"


def test_unmapped_instruction_renders_as_literal_text(run):
    """Route 55132669's 'Uturn' becomes a bold word in the Go column."""
    assert _row(run, "unmapped_uturn")["go"] == "<b>Uturn</b>"
