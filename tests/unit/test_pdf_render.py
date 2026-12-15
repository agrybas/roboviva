# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The PDF renderer end to end with the real ReportLab (02 section 5.6, 06 sections 6.1 and 6.2)."""

import importlib.util
import io
import json
import re
import sys
import threading
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from pypdf import PdfReader
from roboviva_testing.fakes import FakeTemplate, sample_route

from roboviva.errors import RenderFailed
from roboviva.model import Color, Entry, Instruction, Route
from roboviva.renderers.pdf import PdfRenderer
from roboviva.sheet.builder import build_sheet
from roboviva.sheet.model import CueSheet, FooterSpec
from roboviva.templates.base import Template
from roboviva.templates.classic import CLASSIC

HARNESS = Path(__file__).resolve().parents[2] / "harness"
TEMPLATES = {"classic": CLASSIC, "fake": FakeTemplate()}


def variant(template: Template, **sections: dict[str, Any]) -> Template:
    """``template`` with some fields of its sections replaced (validated again)."""
    dumped = template.model_dump()
    for section, changes in sections.items():
        dumped[section] |= changes
    return Template.model_validate(dumped)


def long_route(count: int = 70, **entry: Any) -> Route:
    entries = tuple(
        Entry(
            instruction="",
            description=f"Point number {i}",
            absolute_distance=float(i),
            for_distance=1.0,
            **entry,
        )
        for i in range(count)
    )
    return Route(entries=entries, length_mi=float(count), id=7, name="Long", elevation_gain_ft=1.0)


def render(route: Route, template: Template = CLASSIC) -> bytes:
    return PdfRenderer().render(build_sheet(route, template))


def reader(data: bytes) -> PdfReader:
    return PdfReader(io.BytesIO(data))


def fragments(data: bytes, page: int = 0) -> list[tuple[str, float, float, float]]:
    """(text, x, y, font size) of every text run on a page, in drawing order."""
    found: list[tuple[str, float, float, float]] = []

    def visit(text: str, cm: list[float], tm: list[float], _font: object, size: float) -> None:
        if text.strip():
            found.append((text.strip(), tm[4] * cm[0] + cm[4], tm[5] * cm[3] + cm[5], size))

    reader(data).pages[page].extract_text(visitor_text=visit)
    return found


def text_of(data: bytes) -> str:
    return " ".join(page.extract_text() for page in reader(data).pages)


def colours(data: bytes, operator: str) -> set[tuple[float, ...]]:
    """The colours a page sets with ``rg`` (fill) or ``RG`` (stroke), as rounded triples."""
    content = reader(data).pages[0].get_contents()
    assert content is not None
    pattern = rf"([\d.]+) ([\d.]+) ([\d.]+) {operator}\b"
    stream = content.get_data().decode("latin-1")
    return {tuple(round(float(v), 3) for v in m.groups()) for m in re.finditer(pattern, stream)}


def channel(hex_colour: str) -> tuple[float, ...]:
    return tuple(round(int(hex_colour[i : i + 2], 16) / 255, 3) for i in (1, 3, 5))


# ---------------------------------------------------------------------------
# The renderer object
# ---------------------------------------------------------------------------
def test_class_attributes() -> None:
    renderer = PdfRenderer()
    assert (renderer.name, renderer.content_type, renderer.extension, renderer.revision) == (
        "pdf",
        "application/pdf",
        "pdf",
        "1",
    )


def test_the_output_is_a_pdf() -> None:
    data = render(sample_route())
    assert data.startswith(b"%PDF-")
    assert data.rstrip().endswith(b"%%EOF")


# ---------------------------------------------------------------------------
# Determinism: A-B-A in one process, and two threads, over classic and the fake template
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("which", sorted(TEMPLATES))
def test_render_a_b_a_is_byte_identical(which: str) -> None:
    template = TEMPLATES[which]
    a, b = long_route(), sample_route()
    first = render(a, template)
    other = render(b, template)
    assert other != first
    assert render(a, template) == first


@pytest.mark.parametrize("which", sorted(TEMPLATES))
def test_two_threads_render_the_same_bytes(which: str) -> None:
    template = TEMPLATES[which]
    sheet = build_sheet(long_route(), template)
    expected = PdfRenderer().render(sheet)
    results: list[bytes] = []
    barrier = threading.Barrier(2)

    def work() -> None:
        barrier.wait()
        results.append(PdfRenderer().render(sheet))

    threads = [threading.Thread(target=work) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert results == [expected, expected]


def test_no_timestamp_and_no_random_id() -> None:
    data = render(sample_route())
    info = reader(data).metadata
    assert info is not None
    assert str(info["/CreationDate"]).startswith("D:2000")  # ReportLab's fixed invariant date
    assert str(info["/Author"]) == ""
    assert data == render(sample_route())


# ---------------------------------------------------------------------------
# Page, layout and text layer
# ---------------------------------------------------------------------------
def test_every_font_in_the_pdf_is_an_embedded_subset() -> None:
    """No base-14 reference (ReportLab's default Helvetica) is left in the output."""
    for template in TEMPLATES.values():
        data = render(long_route(5), template)
        names = set(re.findall(rb"/BaseFont /(\S+)", data))
        assert names
        assert all(re.match(rb"[A-Z]{6}\+", n) for n in names), names


def test_classic_is_us_letter() -> None:
    page = reader(render(sample_route())).pages[0]
    assert (round(float(page.mediabox.width)), round(float(page.mediabox.height))) == (612, 792)


def test_the_fake_template_is_a4_with_one_column_and_its_labels() -> None:
    data = render(long_route(), FakeTemplate())
    page = reader(data).pages[0]
    assert (round(float(page.mediabox.width)), round(float(page.mediabox.height))) == (595, 842)
    text = text_of(data)
    for label in ("Tour", "Bei", "Auf", "Fur"):
        assert label in text
    pages = len(reader(data).pages)
    assert f"Seite {pages} von {pages}" in text
    assert "Tour #7" in text
    on_x = {round(x) for t, x, _, _ in fragments(data) if t.startswith("Point")}
    assert len(on_x) == 1  # one text column


def test_classic_flows_into_two_columns() -> None:
    on_x = {round(x) for t, x, _, _ in fragments(render(long_route())) if t.startswith("Point")}
    assert len(on_x) == 2


def test_a_long_route_paginates_and_repeats_the_head() -> None:
    data = render(long_route(200))
    pages = reader(data).pages
    assert len(pages) > 1
    for page in pages:
        assert "Go" in page.extract_text()


def test_page_numbers_count_the_pages() -> None:
    data = render(long_route(200))
    count = len(reader(data).pages)
    for number, page in enumerate(reader(data).pages, start=1):
        assert f"Page {number} of {count}" in page.extract_text()


def test_an_empty_route_is_one_page() -> None:
    route = Route(entries=(), length_mi=0.0, id=1, name=None, elevation_gain_ft=None)
    assert len(reader(render(route)).pages) == 1


def test_the_title_is_the_plain_route_name() -> None:
    info = reader(render(sample_route(name="A & <b>B</b>"))).metadata
    assert info is not None
    assert str(info["/Title"]) == "A & <b>B</b>"
    numbered = reader(render(sample_route(42, name=None))).metadata
    assert numbered is not None
    assert str(numbered["/Title"]) == "Route #42"


def test_page_counts_match_the_legacy_goldens() -> None:
    """The paddings are calibrated so every route legacy rendered has the legacy page count."""
    corpus = {
        c["name"]: c
        for c in json.loads((HARNESS / "corpus/markup/documents.json").read_text(encoding="utf-8"))
    }
    golden = json.loads((HARNESS / "golden/pdf/documents.json").read_text(encoding="utf-8"))
    checked = 0
    for g in golden:
        if not g["ok"] or not g["result"]["rendered"]:
            continue
        data = render(Route.model_validate(corpus[g["name"]]["route"]))
        assert len(reader(data).pages) == g["result"]["page_count"], g["name"]
        checked += 1
    assert checked >= 15


@pytest.fixture(scope="module")
def ops() -> Iterator[Any]:
    """The harness operations, loaded the way the harness loads them (the repo's own tree)."""
    sys.path.insert(0, str(HARNESS / "tests"))
    sys.modules.pop("new_backend", None)
    try:
        import new_backend

        yield new_backend.Ops()
    finally:
        sys.path.remove(str(HARNESS / "tests"))
        sys.modules.pop("new_backend", None)


def _cuesheet() -> ModuleType:
    spec = importlib.util.spec_from_file_location("harness_cuesheet", HARNESS / "tests/cuesheet.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _approval() -> list[dict[str, Any]]:
    return list(json.loads((HARNESS / "golden/approval/index.json").read_text(encoding="utf-8")))


def _approval_route(ops: Any, golden: dict[str, Any]) -> Route:
    recorded = HARNESS / "corpus/approval" / f"{golden['name']}-{golden['route_id']}.json"
    response = json.loads(recorded.read_text(encoding="utf-8"))["response"]
    script = [{"status": 200, "headers": {"ETag": response["etag"]}, "body": response["body"]}]
    fetched = ops.fetch_json(golden["route_id"], None, script)
    assert fetched["ok"]
    return Route.model_validate(fetched["route"])


@pytest.mark.parametrize(
    "golden", [g for g in _approval() if g["pdf"]["rendered"]], ids=lambda g: g["name"]
)
def test_approval_routes_have_the_legacy_page_count(ops: Any, golden: dict[str, Any]) -> None:
    """Derived from the golden: the 8 real routes legacy rendered print on as many pages."""
    data = render(_approval_route(ops, golden))
    assert len(reader(data).pages) == golden["pdf"]["page_count"]


# ---------------------------------------------------------------------------
# Companions of the strict xfails (06 section 3.5): the three approval routes legacy could not
# render keep their PDF checked here, so the xfail on the combined test hides nothing
# ---------------------------------------------------------------------------
UNRENDERABLE = ("calculus-block", "greek-name", "japanese-name-and-body")


def _words_in_order(route: Route, text: str, *, latin_only: bool) -> str | None:
    """The first row word missing, in order, from the text layer (None: all found)."""
    cuesheet = _cuesheet()
    sheet = build_sheet(route).model_dump(mode="json")
    words: list[str] = []
    for row in sheet["table"]["rows"]:
        for cell in ("at", "on", "for"):
            words += cuesheet.visible_words(row[cell])
    if latin_only:  # uncovered characters are replaced by design
        words = [w for w in (re.findall(r"[a-z0-9]+", w) for w in words) for w in w]
    missing = cuesheet.words_in_order(words, text)
    return None if missing is None else str(missing)


@pytest.mark.parametrize("name", UNRENDERABLE)
def test_the_routes_legacy_could_not_render_render_here(ops: Any, name: str) -> None:
    golden = next(g for g in _approval() if g["name"] == name)
    assert golden["pdf"]["rendered"] is False  # the legacy record this companion stands in for
    route = _approval_route(ops, golden)
    data = render(route)
    pdf = reader(data)
    assert {
        (round(float(p.mediabox.width)), round(float(p.mediabox.height))) for p in pdf.pages
    } == {(612, 792)}
    assert _words_in_order(route, text_of(data), latin_only=name.startswith("japanese")) is None


def test_the_japanese_route_shows_replacement_characters_for_what_liberation_lacks(
    ops: Any,
) -> None:
    golden = next(g for g in _approval() if g["name"] == "japanese-name-and-body")
    text = text_of(render(_approval_route(ops, golden)))
    assert "\ufffd" in text
    assert not any("\u3040" <= c <= "\u9fff" for c in text)  # no CJK in the text layer


def test_the_greek_route_keeps_its_greek(ops: Any) -> None:
    golden = next(g for g in _approval() if g["name"] == "greek-name")
    route = _approval_route(ops, golden)
    text = text_of(render(route))
    assert route.name is not None
    assert any("\u0370" <= c <= "\u03ff" for c in route.name)
    assert route.name.split()[0] in text


def test_the_caret_route_prints_its_carets(ops: Any) -> None:
    golden = next(g for g in _approval() if g["name"] == "calculus-block")
    assert "^" in text_of(render(_approval_route(ops, golden)))


# ---------------------------------------------------------------------------
# The renderer reads its style from sheet.template (06 6.2; the style scan relies on this)
# ---------------------------------------------------------------------------
def _clusters(data: bytes) -> list[float]:
    return sorted({round(x, 2) for t, x, _, _ in fragments(data) if t.startswith("Point")})


def test_column_gap_comes_from_the_template() -> None:
    base = _clusters(render(long_route()))
    wider = _clusters(render(long_route(), variant(CLASSIC, layout={"column_gap": 18})))
    assert len(base) == len(wider) == 2
    # the second frame starts at left + frame + gap; the frame shrinks by half the extra gap
    assert (wider[1] - wider[0]) - (base[1] - base[0]) == pytest.approx(4.0, abs=0.02)


def test_row_padding_comes_from_the_template() -> None:
    def pitch(template: Template) -> float:
        ys = sorted(
            {
                y
                for t, _, y, _ in fragments(render(long_route(8), template))
                if t.startswith("Point")
            }
        )
        return ys[-1] - ys[-2]

    base = pitch(CLASSIC)
    roomier = pitch(variant(CLASSIC, density={"row_padding": CLASSIC.density.row_padding + 2}))
    assert roomier - base == pytest.approx(4.0, abs=0.01)  # top and bottom, 2 pt each


def test_column_padding_comes_from_the_template() -> None:
    def left(template: Template) -> float:
        return min(x for t, x, _, _ in fragments(render(long_route(8), template)) if t == "0.0")

    base = left(CLASSIC)
    roomier = left(variant(CLASSIC, density={"column_padding": CLASSIC.density.column_padding + 2}))
    # a centred table grows by 4 x 4 pt (starts 8 pt further left); the Go cell grows 4 pt and the
    # At text sits 2 pt further in: -8 + 4 + 2
    assert roomier - base == pytest.approx(-2.0, abs=0.05)


def test_symbol_scale_comes_from_the_template() -> None:
    route = long_route(3, color=Color.NONE)
    entry = Entry(
        instruction=Instruction.CAT_1, description="Hill", absolute_distance=1.0, for_distance=1.0
    )
    route = route.model_copy(update={"entries": (entry,)})

    def glyph_size(template: Template) -> float:
        sizes = {s for t, _, _, s in fragments(render(route, template)) if "⛰" in t}
        assert len(sizes) == 1
        return sizes.pop()

    fake = FakeTemplate()
    assert glyph_size(fake) == pytest.approx(fake.typography.body_size * 1.5)
    bigger = variant(fake, typography={"symbol_scale": 2.0})
    assert glyph_size(bigger) == pytest.approx(fake.typography.body_size * 2.0)
    assert glyph_size(CLASSIC) == pytest.approx(CLASSIC.typography.body_size * 1.25)


def test_the_printer_palette_is_used_when_the_template_asks_for_it() -> None:
    route = long_route(4, color=Color.YELLOW)
    fake = FakeTemplate()
    palette = fake.colors.printer
    assert palette is not None
    data = render(route, fake)
    fills = colours(data, "rg")
    assert channel(palette.head_background) in fills
    assert channel(palette.yellow_row) in fills
    assert channel(palette.grid) in colours(data, "RG")
    assert channel(fake.colors.yellow_row) not in fills
    # the same template, not printer-friendly, paints the plain colours
    plain = variant(fake, layout={"printer_friendly": False})
    assert channel(fake.colors.yellow_row) in colours(render(route, plain), "rg")


def test_the_column_count_comes_from_the_sheet_page() -> None:
    narrow = [
        {"align": "CENTER", "width": None, "wrap": False},
        {"align": "LEFT", "width": 20.0, "wrap": True},
        {"align": "LEFT", "width": 100.0, "wrap": True},
        {"align": "LEFT", "width": None, "wrap": False},
    ]
    three = variant(CLASSIC, layout={"columns": 3, "table_columns": narrow})
    data = render(long_route(150), three)
    assert len({round(x) for t, x, _, _ in fragments(data) if t.startswith("Point")}) == 3


# ---------------------------------------------------------------------------
# Text that must not break the render, and symbols
# ---------------------------------------------------------------------------
HOSTILE = [
    "caret ^ and tilde ~ and <b>not bold</b> &amp; &lt;",
    "Greek Φα Cyrillic Жд",
    "Japanese タワー 中文",
    "emoji \U0001f600 control \x00\x07 lone \ud800",
    "{braces} [brackets] $dollars$ #hash %percent \\backslash",
    "very" + "long" * 80 + "word",
    "zero​width​space " * 30,
]


@pytest.mark.parametrize("text", HOSTILE)
def test_hostile_rider_text_still_renders(text: str) -> None:
    entry = Entry(
        instruction="", description=text, note=text, absolute_distance=1.0, for_distance=1.0
    )
    route = Route(entries=(entry,), length_mi=1.0, id=1, name=text, elevation_gain_ft=None)
    data = render(route)
    assert data.startswith(b"%PDF-")


def test_literal_markup_characters_reach_the_text_layer_as_text() -> None:
    entry = Entry(
        instruction="",
        description="a ^ b ~ c <i>x</i> & d",
        absolute_distance=1.0,
        for_distance=1.0,
    )
    route = Route(entries=(entry,), length_mi=1.0, id=1, name=None, elevation_gain_ft=None)
    text = text_of(render(route))
    assert "^" in text
    assert "~" in text
    assert "<i" in text  # the angle bracket of a closing tag prints as the arrow, as in legacy
    assert "x</i" in text
    assert "&" in text


def test_greek_and_cyrillic_are_in_the_text_layer() -> None:
    entry = Entry(
        instruction="", description="Φαν Жд", absolute_distance=1.0,
        for_distance=1.0,
    )  # fmt: skip
    route = Route(entries=(entry,), length_mi=1.0, id=1, name=None, elevation_gain_ft=None)
    text = text_of(render(route))
    assert "Φαν" in text
    assert "Жд" in text


def test_uncovered_characters_show_as_the_replacement_character() -> None:
    entry = Entry(instruction="", description="aタb", absolute_distance=1.0, for_distance=1.0)
    route = Route(entries=(entry,), length_mi=1.0, id=1, name=None, elevation_gain_ft=None)
    assert "a�b" in text_of(render(route))


def test_the_symbols_are_real_code_points_in_the_text_layer() -> None:
    entries = tuple(
        Entry(instruction=i, description="x", absolute_distance=float(n), for_distance=1.0)
        for n, i in enumerate((Instruction.CAT_1, Instruction.DANGER, Instruction.FIRST_AID))
    )
    route = Route(entries=entries, length_mi=3.0, id=1, name=None, elevation_gain_ft=None)
    text = text_of(render(route))
    for char in ("⛰", "⚠", "✚"):
        assert char in text


def test_an_enormous_cell_is_shrunk_not_a_layout_error() -> None:
    entry = Entry(
        instruction="", description="word " * 4000, absolute_distance=1.0, for_distance=1.0
    )
    route = Route(entries=(entry,), length_mi=1.0, id=1, name=None, elevation_gain_ft=None)
    assert render(route).startswith(b"%PDF-")


def test_the_footer_fills_only_page_and_pages() -> None:
    sheet = build_sheet(sample_route())
    footer = FooterSpec(center="Pg {page}/{pages} {{x}} {other}", size=sheet.footer.size)
    text = text_of(PdfRenderer().render(sheet.model_copy(update={"footer": footer})))
    assert "Pg 1/1 {x} {other}" in text


# ---------------------------------------------------------------------------
# Failure
# ---------------------------------------------------------------------------
def test_an_unknown_font_family_is_render_failed() -> None:
    sheet = build_sheet(sample_route())
    odd = sheet.model_copy(update={"font": sheet.font.model_copy(update={"name": "Comic"})})
    with pytest.raises(RenderFailed, match="font family 'Comic' is not available"):
        PdfRenderer().render(odd)


def test_an_internal_error_is_render_failed_with_a_detail(monkeypatch: pytest.MonkeyPatch) -> None:
    from roboviva.renderers.pdf import engine

    def boom(_sheet: CueSheet) -> bytes:
        raise ValueError("kaput")

    monkeypatch.setattr(engine, "render", boom)
    with pytest.raises(RenderFailed) as caught:
        PdfRenderer().render(build_sheet(sample_route()))
    assert caught.value.message == "could not render the pdf sheet"
    assert caught.value.detail == "ValueError: kaput"
    assert isinstance(caught.value.__cause__, ValueError)
