"""Parity tests for whole cue sheets.

A cue sheet is the full rendering contract in ReportLab terms (cuesheet.py):
page geometry, font, header and footer, table layout and every row. Goldens
are text files under harness/golden/markup/documents/, so a failure is a
unified diff you can read, and a golden change in review reads as one.

Legacy: latex.makeLatex (latex.py:139-241), translated by tex2markup.py, which
verifies the fixed LaTeX template verbatim before mapping it to the layout
values asserted here.
"""
import pytest

from conftest import (assert_sheet_matches, load_corpus, load_golden,
                      run_ok)


def _index():
    return {g["name"]: g for g in load_golden("markup/documents.json")}


def _cases():
    idx = _index()
    out = []
    for c in load_corpus("markup/documents.json"):
        if c["name"] not in idx:
            raise RuntimeError(
                "document case %r has no golden -- run "
                "harness/oracle/run.sh generate" % c["name"])
        out.append(pytest.param(c, idx[c["name"]], id=c["name"]))
    return out


@pytest.mark.parametrize("case,expected", _cases())
def test_cue_sheet_matches_golden(sut, case, expected):
    """Exact whole-sheet parity, compared as text."""
    if not expected["ok"]:
        with pytest.raises(Exception) as ei:
            sut.cue_sheet(case["route"])
        got = getattr(ei.value, "type_name", type(ei.value).__name__)
        assert got == expected["error"]["type"], (
            "case %s (%s): expected %s, got %s"
            % (case["name"], case["why"], expected["error"]["type"], got))
        return
    assert_sheet_matches(sut.cue_sheet(case["route"]), expected["file"],
                         case["why"])


def _sheet(run, name):
    return run_ok(run, "markup/documents.json", name)


def test_body_font_is_helvetica_11pt(run):
    """Helvetica at 11pt (latex.py:168, 174, 214).

    The legacy sheet is set entirely in the sans family (helvet +
    \\familydefault=\\sfdefault) at the article class's 11pt option.
    """
    assert _sheet(run, "minimal")["font"] == {"name": "Helvetica", "size": 11}


def test_page_geometry_and_two_column_layout(run):
    """Letter paper, narrow margins, two columns (latex.py:169-170, 218).

    A cue sheet is meant to be folded and clipped to a handlebar bag, which is
    what the 0.20in side margins and two-column flow are for. In ReportLab
    terms: pagesize=letter, margins in points, two Frames per page.
    """
    page = _sheet(run, "minimal")["page"]
    assert page["size"] == [612, 792]
    assert page["margins"] == {"left": 14.4, "right": 14.4,
                               "top": 50.4, "bottom": 18.0}
    assert page["columns"] == 2


def test_column_headers_are_go_at_on_for(run):
    """The four-column vocabulary (latex.py:219-231).

    Go = the instruction, At = distance from start, On = street/description,
    For = distance until the next cue. Standard randonneuring cue sheet
    layout: white bold on black, repeated on every page.
    """
    table = _sheet(run, "minimal")["table"]
    assert table["head"] == {
        "background": "#000000",
        "cells": ['<b><font color="#FFFFFF">%s</font></b>' % c
                  for c in ("Go", "At", "On", "For")]}
    assert table["repeat_rows"] == 1
    assert [c["width"] for c in table["columns"]] == [None, 21.6, 162.0, None]
    assert [c["align"] for c in table["columns"]] == [
        "CENTER", "LEFT", "LEFT", "LEFT"]


def test_named_route_puts_stats_in_the_left_header(run):
    """With a title, distance and climb join it on the left (latex.py:195-196)."""
    header = _sheet(run, "named_route")["header"]
    assert header["left"] == "<i>Test Route (1.0 mi / 1000 ft)</i>"
    assert header["right"] == "<i>Route #42</i>"


def test_unnamed_route_moves_stats_to_the_right_header(run):
    """With no title there is nothing to attach the stats to, so they follow
    the route number instead (latex.py:197-199)."""
    header = _sheet(run, "minimal")["header"]
    assert header["left"] is None
    assert header["right"] == "<i>Route #1</i> <i>(1.0 mi)</i>"


def test_zero_climb_is_indistinguishable_from_unknown_climb(run):
    """`if elevation_gain_ft:` is falsy for 0 (latex.py:190).

    A genuinely flat route and a route whose climb was never computed produce
    identical headers. Minor, but it is a real information loss and a rewrite
    using `is not None` would change user-visible output.
    """
    assert _sheet(run, "zero_elevation")["header"]["left"] == \
        "<i>Flat (12.3 mi)</i>"
    assert _sheet(run, "no_elevation")["header"]["left"] == \
        "<i>No Climb (12.3 mi)</i>"


def test_climb_is_truncated_not_rounded(run):
    """'%d' truncates, so 999.9ft prints as 999 (latex.py:191)."""
    assert "(12.3 mi / 999 ft)" in \
        _sheet(run, "elevation_truncated")["header"]["left"]


def test_route_name_is_escaped(run):
    """Route names are user-controlled and reach the header (latex.py:196)."""
    left = _sheet(run, "name_with_latex_specials")["header"]["left"]
    assert "\\terrible" in left
    assert "&amp;oute" in left
    assert "%%%" in left


def test_emphasis_does_not_work_in_route_names(run):
    """QUIRK: _makeHeader escapes the name but never calls _format.

    So '**bold**' in a route title renders as literal asterisks, even though
    the same markup works inside cue descriptions and notes. tips.html
    advertises emphasis without mentioning it stops at the header.
    """
    left = _sheet(run, "name_with_emphasis")["header"]["left"]
    assert "A **bold** title" in left
    assert "<b>bold</b>" not in left


def test_string_route_id_raises(run):
    """_makeHeader does '%d' % route_id (latex.py:186), so a str id is fatal.

    ridewithgps stores whatever route_id it was handed without coercion, and
    the in-repo tests assert route.id is a STRING -- so the two halves of the
    codebase disagree about the type. The Flask layer papers over it because
    its <int:route_id> converter guarantees an int.
    """
    outcome = run("markup/documents.json", "string_route_id")
    assert not outcome["ok"], "expected cue_sheet to raise"
    assert outcome["error"]["type"] == "TypeError"


def test_empty_route_still_produces_a_valid_sheet(run):
    """Zero entries -> a table with its head and no rows."""
    table = _sheet(run, "empty_route")["table"]
    assert table["rows"] == []
    assert len(table["head"]["cells"]) == 4


def test_footer_is_page_x_of_y(run):
    """Every page says 'Page x of y', in small italics (latex.py:210).

    The total needs to be known while the first page is drawn: legacy got it
    from \\pageref{LastPage} and a second pdflatex pass (tex.py:151-158).
    ReportLab needs the equivalent -- a two-pass build, e.g. a canvasmaker
    that counts pages before drawing the footers.
    """
    footer = _sheet(run, "minimal")["footer"]
    assert footer == {"center": "<i>Page {page} of {pages}</i>", "size": 9}


def test_multipage_document_has_all_rows(run):
    """120 entries all reach the sheet (latex.py:150-151)."""
    rows = _sheet(run, "multipage")["table"]["rows"]
    assert len(rows) == 120
    assert rows[-1]["on"] == "Street number 119"


def test_unicode_passes_through_to_the_cue_sheet(run):
    """Non-ASCII is not escaped -- it reaches the sheet as Unicode text.

    Whether the renderer can then find a glyph is a separate question, covered
    by the PDF tests (legacy pdflatex cannot; ReportLab with a Unicode font
    can).
    """
    assert any(r["on"] == "Rue de l'Église"
               for r in _sheet(run, "unicode_latin")["table"]["rows"])
    assert "ポケモンマンホール巡り200" in \
        _sheet(run, "unicode_cjk")["header"]["left"]
    assert "Φθινοπωρινός" in \
        _sheet(run, "unicode_greek_name")["header"]["left"]
