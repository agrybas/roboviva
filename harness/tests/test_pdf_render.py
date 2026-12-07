"""Parity tests for PDF rendering.

Legacy renders through pdflatex (roboviva/tex.py); the rewrite through
ReportLab. Two typesetters never agree on line breaks, kerning or text-layer
order, and PDFs are not byte-reproducible anyway, so the PDF tier compares a
structural summary, split by what can honestly be compared:

  across implementations   whether a PDF is produced at all, and page size
  within an implementation  every row's words appear, in order, in that PDF's
                            text layer -- checked against the SUT's OWN cue
                            sheet, so a renderer cannot drop or reorder what
                            its sheet says

The cue sheet (test_cue_sheet.py) remains the byte-exact contract for content.
This tier catches what the renderer decides for itself, including whether it
produces a file at all -- which is where most legacy LaTeX quirks live.
"""
import pytest

from conftest import (assert_pdf_matches, load_corpus, load_golden, run_ok)


def _by_name():
    return {g["name"]: g for g in load_golden("pdf/documents.json")}


def _pdf(run, name):
    return run_ok(run, "pdf/documents.json", name)


def _cases():
    idx = _by_name()
    out = []
    for c in load_corpus("markup/documents.json"):
        if c["name"] in idx:
            out.append(pytest.param(c, idx[c["name"]], id=c["name"]))
    return out


@pytest.mark.parametrize("case,expected", _cases())
def test_pdf_matches_golden(sut, case, expected):
    """Render each document; compare what typesetting cannot change."""
    if not expected["ok"]:
        # The route fails before anything is rendered (e.g. a string id).
        # Assert the error TYPE: a bare pytest.raises(Exception) would also be
        # satisfied by NotImplementedError from an unwritten rewrite.
        with pytest.raises(Exception) as ei:
            sut.render_pdf(case["route"])
        got = getattr(ei.value, "type_name", type(ei.value).__name__)
        assert got == expected["error"]["type"], (
            "case %s (%s): expected %s, got %s"
            % (case["name"], case["why"], expected["error"]["type"], got))
        return
    assert_pdf_matches(sut.render_pdf(case["route"]), expected["result"],
                       sut.cue_sheet(case["route"]), case["name"])


def test_pages_are_us_letter(run):
    """612x792pt from \\geometry{letterpaper} (latex.py:170).

    A cue sheet is printed and folded into a handlebar bag, so paper size is a
    real product decision rather than an incidental default.
    """
    page = _pdf(run, "minimal")["pages"][0]
    assert (page["width_pt"], page["height_pt"]) == (612, 792)


def test_long_route_paginates(run):
    """120 cues spill past one page, with the table head repeated.

    Legacy fits them on exactly two pages; the exact count is a typesetting
    detail, so only "more than one" is contracted.
    """
    pdf = _pdf(run, "multipage")
    assert pdf["page_count"] > 1
    assert all("Go" in p["text"] for p in pdf["pages"]), \
        "the Go/At/On/For head repeats on every page"


def test_rendered_text_contains_the_cue_data(run):
    """The text layer carries the actual cue content, not just chrome."""
    text = _pdf(run, "named_route")["pages"][0]["text"]
    assert "Test Route" in text
    assert "Foo St." in text
    for column in ("Go", "At", "On", "For"):
        assert column in text


def test_caret_in_a_description_produces_no_pdf_at_all(run):
    """LEGACY BUG: one unescaped '^' anywhere destroys the whole cue sheet.

    _escape (latex.py:48-63) handles # & $ _ | < > % { } and U+200B but not
    '^'. LaTeX reads a bare caret as the superscript operator outside math
    mode, raises "Missing $ inserted", and -halt-on-error means NO output file
    is produced -- not a garbled cell, no PDF.

    Through the web layer this surfaces as "Guru Meditation: 0xFF" with no
    indication of which cue caused it. See test_approval_routes.py for a real
    public route this actually breaks. A ReportLab renderer has no reason to
    fail here: an expected KNOWN_DIVERGENCES.md entry.
    """
    result = _pdf(run, "caret_in_description")
    assert result["rendered"] is False
    assert any("Missing $ inserted" in line
               for line in result["error_excerpt"]), result["error_excerpt"]


def test_tilde_renders_but_is_silently_wrong(run):
    """LEGACY: '~' is unescaped, but it is valid LaTeX -- a non-breaking space.

    So it degrades quietly instead of failing loudly: the character the rider
    typed simply is not in the output. The cue sheet records the '~' the rider
    meant; this pins what pdflatex did with it.
    """
    result = _pdf(run, "tilde_in_description")
    assert result["rendered"] is True
    assert "~" not in result["pages"][0]["text"], (
        "the tilde is consumed as a non-breaking space, not printed")


@pytest.mark.parametrize("name,char", [
    ("unicode_greek_name", "Φ"),
    ("unicode_cjk", "タ"),
])
def test_non_latin_text_cannot_be_rendered(run, name, char):
    """LEGACY: Greek and CJK are fatal -- inputenc has no mapping for them.

    pdflatex with the fourier/helvet 8-bit font stack simply has no glyph, and
    inputenc raises rather than dropping the character. Any RideWithGPS route
    with a non-Latin name or description is unrenderable -- and there are
    plenty of public ones.

    This is a hard limitation of the LaTeX backend, not a bug in roboviva's
    own code. ReportLab with a Unicode TTF font fixes it for free, which makes
    it a good argument for the rewrite rather than something to preserve.
    """
    result = _pdf(run, name)
    assert result["rendered"] is False
    assert any("inputenc" in line and char in line
               for line in result["error_excerpt"]), result["error_excerpt"]


def test_accented_latin_does_render(run):
    """Latin-1 accents are fine -- the limit is the 8-bit encoding, not accents."""
    result = _pdf(run, "unicode_latin")
    assert result["rendered"] is True
    assert "glise" in result["pages"][0]["text"], (
        "expected 'Rue de l'Église' to survive into the text layer")


def test_all_instruction_glyphs_render(run):
    """Every Instruction value produces output, including the glyph ones.

    Legacy draws \\Mountain (ifsym), \\danger (fourier) and \\Plus (bbding),
    the reason the oracle image needs texlive-fonts-extra at all. The rewrite
    has to supply its own mountain, danger and first-aid glyphs.
    """
    result = _pdf(run, "all_instruction_glyphs")
    assert result["rendered"] is True
    assert result["page_count"] == 1


def test_empty_route_still_produces_a_pdf(run):
    """A cue sheet with no cues is a valid, if useless, one-page document."""
    result = _pdf(run, "empty_route")
    assert result["rendered"] is True
    assert result["page_count"] == 1
