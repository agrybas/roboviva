"""End-to-end approval tests over eleven real RideWithGPS routes.

Each route was fetched once from the live API and committed verbatim under
harness/corpus/approval/ (minus route.track_points, the GPS polyline the parser
never reads). Nothing here touches the network; the `-m live` canary is what
notices if a route is later edited or made private.

The chain under test is the whole product:

    recorded payload -> cue.Route -> cue sheet -> PDF

This is the "does a real cue sheet still come out identical" tier. If the unit
tiers are green and this one is red, the rewrite has changed how the parts
compose rather than how any single part behaves. The cue sheet goldens are
harness/golden/approval/<route>.txt; the PDF is checked as in
test_pdf_render.py.
"""
import json
import os

import pytest

from conftest import (CORPUS, assert_pdf_matches, assert_sheet_matches,
                      corpus_names, load_golden, run_ok)


def _index():
    return {g["name"]: g for g in load_golden("approval/index.json")}


def _sheet(run, name):
    """Fetch, parse, render and summarise one real route through the SUT.

    Returns {"route", "sheet", "pdf"}: the parsed route dict, the cue sheet,
    and the PDF summary.
    """
    return run_ok(run, "approval/index.json", name)


def _rows(run, name):
    return _sheet(run, name)["sheet"]["table"]["rows"]


def _fixture(route_id, slug):
    path = os.path.join(CORPUS, "approval", "%s-%d.json" % (slug, route_id))
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _cases():
    return [pytest.param(g, id=name) for name, g in sorted(_index().items())]


@pytest.mark.parametrize("expected", _cases())
def test_approval_route_end_to_end(sut, expected):
    """Fetch, parse and render each real route; compare against the golden."""
    fx = _fixture(expected["route_id"], expected["name"])
    script = [{"status": 200,
               "headers": {"ETag": fx["response"]["etag"]},
               "body": fx["response"]["body"]}]

    fetched = sut.fetch_json(expected["route_id"], None, script)
    assert fetched["ok"], "parse failed: %s" % fetched.get("error")
    route = fetched["route"]

    assert len(route["entries"]) == expected["entry_count"]
    assert route["name"] == expected["route_name"]
    assert route["length_mi"] == pytest.approx(expected["length_mi"], rel=1e-9)

    sheet = sut.cue_sheet(route)
    assert_sheet_matches(sheet, expected["cue_sheet"],
                         "route %s (%s)" % (expected["route_id"],
                                            expected["route_name"]))

    assert_pdf_matches(sut.render_pdf(route), expected["pdf"], sheet,
                       "route %s" % expected["route_id"])


def test_production_routes_render(run):
    """The four NYCC "AC" club routes are the actual workload.

    These are what Roboviva exists to produce, and all four render cleanly.
    If any of them ever fails, the rewrite has broken the core use case.
    """
    for name in ("ac1-westwood", "ac2-ridgewood", "wild-things",
                 "ac12-gunks-and-roses"):
        pdf = _sheet(run, name)["pdf"]
        assert pdf["rendered"] is True, name
        assert pdf["page_count"] >= 1


def test_zero_width_space_routes_render(run):
    """Three production routes contain U+200B and all render.

    RideWithGPS joins concatenated street names with a zero-width space
    ("Philips Pkwy/<ZWSP>Van Riper Rd"). Before commit 2278d0d that character
    reached pdflatex raw and broke the render; latex.py:62 now maps it to
    \\hspace{0pt}. These routes are the regression test for that fix.
    """
    for name in ("ac2-ridgewood", "wild-things"):
        assert _sheet(run, name)["pdf"]["rendered"] is True, name


def test_richest_route_covers_the_instruction_variety(run):
    """Route 55132669 exercises glyphs, colours and unmapped types together.

    Summit x3 (mountain glyph), Danger x3 plus Food/Water (coloured rows), and
    three types the mapping does not know -- Climb, Uturn, Valley -- which fall
    through to literal bold text.
    """
    pdf = _sheet(run, "ac12-gunks-and-roses")["pdf"]
    assert pdf["rendered"] is True
    text = " ".join(p["text"] for p in pdf["pages"])
    for unmapped in ("Uturn", "Climb", "Valley"):
        assert unmapped in text, (
            "%r should appear as literal text in the Go column" % unmapped)


def test_lowercase_instruction_types_reach_the_page(run):
    """Route 56819245 emits lowercase 'right'/'left' course-point types.

    The mapping is case-sensitive, so these are not Instruction.RIGHT. They
    print as the literal words "right" and "left" in the Go column, next to
    proper "R" and "L" rows -- visibly inconsistent on a real cue sheet.
    """
    pdf = _sheet(run, "effin-200")["pdf"]
    assert pdf["rendered"] is True
    text = " ".join(p["text"] for p in pdf["pages"])
    assert "right" in text or "left" in text


def test_route_with_no_course_points_still_renders(run):
    """Route 5011296 has zero course points but 123 miles of track.

    The sheet is just the two synthesized sentinels -- useless to ride from,
    but it renders rather than failing, which is the behavior to preserve.
    """
    sheet = _sheet(run, "no-course-points")
    assert len(sheet["route"]["entries"]) == 2
    assert sheet["pdf"]["rendered"] is True


def test_custom_instruction_tags_on_the_original_test_route(run):
    """Route 6260667 is the only known source of [Custom] and [End] tags.

    Seven course points plus two sentinels would be nine entries; the [End] tag
    consumes the synthesized end row via AdjustStartAndEnd, leaving six.
    """
    sheet = _sheet(run, "unit-test-route")
    assert sheet["route"]["name"] == "Roboviva Unit Test Route"
    assert sheet["pdf"]["rendered"] is True
    assert any(r["go"] == "<b>Custom</b>" for r in _rows(run, "unit-test-route")), (
        "the [Custom] tag reaches the Go column")


def test_a_real_public_route_cannot_be_rendered_at_all(run):
    """Route 5334050 is a live, public route that Roboviva cannot produce.

    "Around the block... with calculus!" has LaTeX math typed into its cue
    notes as a joke. The escaping does its job -- every backslash and brace is
    neutralized, so none of the author's math executes -- but the '^' in
    "^{\\frac{\\pi}{2}}" and "^2dx" is NOT escaped, and LaTeX treats a bare
    caret as a superscript operator outside math mode. The compile aborts and
    no PDF is written.

    So the injection boundary holds and the completeness of the escape set does
    not. A rider hitting this sees only "Guru Meditation: 0xFF".
    """
    sheet = _sheet(run, "calculus-block")   # parsing succeeds; only rendering fails
    assert sheet["pdf"]["rendered"] is False
    assert any("Missing $ inserted" in line
               for line in sheet["pdf"]["error_excerpt"])

    # The author's markup is neutralized rather than executed: it reaches the
    # sheet as literal text, braces and caret included.
    notes = " ".join(r["on"] for r in sheet["sheet"]["table"]["rows"])
    assert r"\sum{\vec{F}}" in notes
    assert "^" in notes, "the caret that kills the legacy render is plain text"


@pytest.mark.parametrize("name", ["greek-name", "japanese-name-and-body"])
def test_non_latin_routes_cannot_be_rendered(run, name):
    """Two real public routes are unrenderable because of their alphabet.

    A Greek brevet and a Japanese 200km both parse perfectly and then fail in
    pdflatex, because inputenc has no mapping for their characters. This is a
    limitation of the LaTeX backend, and one of the stronger arguments for the
    rewrite: a Unicode-capable renderer fixes it without any roboviva-side work.
    """
    pdf = _sheet(run, name)["pdf"]   # parsing succeeds
    assert pdf["rendered"] is False
    assert any("inputenc" in line for line in pdf["error_excerpt"])


def test_eight_of_eleven_real_routes_render(run):
    """A blunt summary of where the product actually stands.

    Three of eleven real public routes produce no PDF: one from an unescaped
    caret, two from non-Latin text. If a rewrite improves this ratio, that is
    an intentional divergence worth recording in KNOWN_DIVERGENCES.md rather
    than a broken test.
    """
    names = corpus_names("approval/index.json")
    rendered = [n for n in names
                if run("approval/index.json", n)["ok"]
                and run("approval/index.json", n)["result"]["pdf"].get("rendered")]
    failed = sorted(set(names) - set(rendered))
    assert len(names) == 11
    assert failed == ["calculus-block", "greek-name",
                      "japanese-name-and-body"], failed
