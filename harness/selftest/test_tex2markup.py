"""Self-tests for the harness's own translation code -- not for any SUT.

tests/tex2markup.py turns legacy LaTeX into ReportLab terms and
tests/cuesheet.py renders and validates cue sheets. Every rendering golden
passes through them, so a bug here would be recorded as legacy behaviour.
These tests pin each construct by hand, and -- just as important -- that
anything unrecognized is refused rather than guessed at.

Kept out of tests/ so the parity suite still has zero passing tests against an
unimplemented rewrite. Needs no container:

    cd harness && .venv/bin/python -m pytest selftest
"""
import pytest

import cuesheet
from tex2markup import TexParseError, background, document, inline, row


# -- inline constructs: every one latex.py emits ------------------------------

@pytest.mark.parametrize("tex,markup", [
    ("Main St", "Main St"),
    (r"\textbf{R}", "<b>R</b>"),
    (r"\emph{x}", "<i>x</i>"),
    (r"\textit{x}", "<i>x</i>"),
    (r"\textbf{\emph{x}}", "<b><i>x</i></b>"),
    (r"\textbf{\textcolor{white}{Go}}", '<b><font color="#FFFFFF">Go</font></b>'),
    (r"a \newline \textit{b}", "a<br/><i>b</i>"),
    # _escape's control words consume exactly one space: theirs, not the user's
    (r"\textbackslash cmd", "\\cmd"),
    (r"\textbackslash \textbackslash ", "\\\\"),
    (r"a\textunderscore b", "a_b"),
    (r"\$ \# \& \% \{ \}", "$ # &amp; % { }"),
    ("$|$ $<$ $\\Rightarrow$", "| &lt; ⇒"),
    (r"a\hspace{0pt}b", "a​b"),
    # glyphs
    (r"$\underset{\textbf{HC}}{\text{\large \Mountain}}$",
     '<glyph name="mountain"/><br/><b>HC</b>'),
    ("\\Large \\danger ", '<glyph name="danger"/>'),
    ("\\raisebox{-0.15em}{\\Plus} ", '<glyph name="first-aid"/>'),
    # unescaped user characters pass through literally
    ("~ ^ \" ` -- [x] *", "~ ^ \" ` -- [x] *"),
    # whitespace: collapsed, trimmed, never around <br/>
    ("  a   b  ", "a b"),
    # empty elements are not part of the contract
    (r"\textbf{}", ""),
    (r"\textbf{\emph{}}", ""),
])
def test_inline(tex, markup):
    assert inline(tex) == markup


@pytest.mark.parametrize("tex", [
    r"\unknown{x}",          # a command latex.py never emits
    r"\textcolor{red}{x}",   # an unknown colour
    r"\hspace{1em}",         # only the zero-width form is known
    "$x^2$",                 # arbitrary math
    r"\@",                   # an unknown control symbol
    "a & b",                 # a bare column separator inside a cell
    "a { b",                 # a bare brace
    "<b>",                   # raw markup can never come out of _escape
    r"\textbf{unclosed",
])
def test_unrecognized_latex_is_refused(tex):
    with pytest.raises(TexParseError):
        inline(tex)


def test_backgrounds():
    assert background(None) is None
    assert background("[gray]{0.8}") == "#CCCCCC"
    assert background("{yellow}") == "#FFFF00"
    with pytest.raises(TexParseError):
        background("{red}")


# -- rows ---------------------------------------------------------------------

def test_row_with_colour_note_and_escapes():
    tex = (r"\rowcolor{yellow} \Large \danger  &   1.0 & "
           r"Smith \& Wesson \newline \textit{watch \textbf{gravel}} &   0.4"
           r" \\ \hline")
    assert row(tex) == {"background": "#FFFF00",
                        "go": '<glyph name="danger"/>', "at": "1.0",
                        "on": "Smith &amp; Wesson<br/><i>watch <b>gravel</b></i>",
                        "for": "0.4"}


def test_row_without_colour_or_for():
    assert row(r" \textbf{} &   0.0 & Start &  \\ \hline") == {
        "background": None, "go": "", "at": "0.0", "on": "Start", "for": ""}


def test_escaped_ampersand_does_not_split_cells():
    r = row(r" \textbf{R\&D} &   1.0 & a \& b & 1.0 \\ \hline")
    assert (r["go"], r["on"]) == ("<b>R&amp;D</b>", "a &amp; b")


@pytest.mark.parametrize("tex", [
    r" \textbf{R} & 1.0 & Foo & 1.0",                 # no row terminator
    r" \textbf{R} & 1.0 & Foo \\ \hline",             # three cells
    r" \textbf{R} & one & Foo & 1.0 \\ \hline",       # At is not a number
    r"\rowcolor{red} \textbf{R} & 1.0 & Foo & \\ \hline",
])
def test_malformed_rows_are_refused(tex):
    with pytest.raises(TexParseError):
        row(tex)


# -- documents ----------------------------------------------------------------

def _doc(lhead, rhead, rows):
    from tex2markup import _BODY_START, _FOOTER, _PREAMBLE
    head = ""
    if lhead is not None:
        head += "\n\\lhead{\\small %s}" % lhead
    head += "\n\\rhead{\\small %s}" % rhead
    return _PREAMBLE + head + _BODY_START + "".join(
        r + "\n" for r in rows) + _FOOTER


def test_document_headers_and_rows():
    sheet = document(_doc(r"\emph{A \& B (1.0 mi)}", r"\emph{Route \#7}",
                          [r" \textbf{L} &   0.0 & Foo &   1.0 \\ \hline"]))
    assert sheet["header"] == {"left": "<i>A &amp; B (1.0 mi)</i>",
                               "right": "<i>Route #7</i>", "size": 10}
    assert sheet["table"]["rows"] == [{"background": None, "go": "<b>L</b>",
                                       "at": "0.0", "on": "Foo",
                                       "for": "1.0"}]
    cuesheet.check(sheet)


def test_document_without_lhead_or_rows():
    sheet = document(_doc(None, r"\emph{Route \#1} \emph{(1.0 mi)}", []))
    assert sheet["header"]["left"] is None
    assert sheet["table"]["rows"] == []


def test_changed_template_is_refused():
    """Layout values are only valid while the LaTeX template is unchanged."""
    doc = _doc(None, r"\emph{Route \#1}", [])
    with pytest.raises(TexParseError):
        document(doc.replace("letterpaper", "a4paper"))
    with pytest.raises(TexParseError):
        document(doc.replace(r"\twocolumn", r"\onecolumn"))


def test_document_constants_are_not_shared():
    a = document(_doc(None, r"\emph{Route \#1}", []))
    a["page"]["size"][0] = 0
    assert document(_doc(None, r"\emph{Route \#1}", []))["page"]["size"] == \
        [612, 792]


# -- cuesheet.py --------------------------------------------------------------

def test_show_makes_invisible_characters_visible():
    assert cuesheet.show("a​b c") == "a\\u{200B}b\\u{00A0}c"
    assert cuesheet.show("\\cmd") == "\\\\cmd"
    assert cuesheet.show(None) == "(none)"


@pytest.mark.parametrize("markup", [
    "<u>x</u>",                      # ReportLab knows <u>; the contract does not
    "a & b",                         # unescaped ampersand
    "a > b",                         # '>' must be the arrow
    '<font color="red">x</font>',    # colours are hex
    '<glyph name="star"/>',
])
def test_markup_outside_the_subset_is_rejected(markup):
    with pytest.raises(cuesheet.CueSheetError):
        cuesheet.check_markup(markup, "cell")


def test_row_shape_is_enforced():
    good = {"background": None, "go": "", "at": "1.0", "on": "", "for": ""}
    cuesheet.check_row(good)
    for bad in (dict(good, at="1"), dict(good, at=1.0),
                dict(good, background="#ccc"), dict(good, extra=1)):
        with pytest.raises(cuesheet.CueSheetError):
            cuesheet.check_row(bad)


def test_visible_words_and_order():
    words = cuesheet.visible_words("<b>Rue</b> de l'&Eacute;glise &amp; Café")
    assert words == ["rue", "de", "l", "eacute", "glise", "cafe"]
    assert cuesheet.words_in_order(["yellow", "1", "0"], "Y ellow 1.0") is None
    assert cuesheet.words_in_order(["b", "a"], "a b") == "a"
