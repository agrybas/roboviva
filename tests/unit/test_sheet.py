# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The cue sheet model, the rows and the builder (02 sections 5.3 and 11.4, 06 section 6.2).

Parity values are read from the harness goldens; the consumption table derives what a changed
template field must change from the template itself, never from hand-written sheet values.
"""

import importlib.util
import json
import re
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from pydantic import ValidationError
from roboviva_testing.fakes import FakeTemplate, sample_route

from roboviva.model import Color, Entry, Instruction, Modifier, Route
from roboviva.sheet.builder import build_sheet
from roboviva.sheet.model import CueRow, CueSheet, FooterSpec, HeaderSpec, HeadRow
from roboviva.sheet.rows import build_row
from roboviva.templates.base import PAGE_SIZES_PT, Template
from roboviva.templates.classic import CLASSIC

HARNESS = Path(__file__).resolve().parents[2] / "harness"
GOLDEN = HARNESS / "golden"


def _load_cuesheet() -> ModuleType:
    """The harness's own contract module (pure stdlib), loaded without touching ``sys.path``."""
    spec = importlib.util.spec_from_file_location("harness_cuesheet", HARNESS / "tests/cuesheet.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


cuesheet = _load_cuesheet()


def _dump(sheet: CueSheet) -> dict[str, Any]:
    return sheet.model_dump(mode="json")


def _text(sheet: CueSheet) -> str:
    return str(cuesheet.to_text(_dump(sheet)))


def _golden_text(relative: str) -> str:
    return (GOLDEN / relative).read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# The goldens through classic, including the float-versus-int page-size guard (06 section 6.2)
# ---------------------------------------------------------------------------
def _documents() -> list[Any]:
    corpus = json.loads((HARNESS / "corpus/markup/documents.json").read_text(encoding="utf-8"))
    golden = {
        g["name"]: g
        for g in json.loads((GOLDEN / "markup/documents.json").read_text(encoding="utf-8"))
    }
    return [
        pytest.param(case, golden[case["name"]], id=case["name"])
        for case in corpus
        if golden[case["name"]]["ok"]
    ]


def _approval() -> list[Any]:
    index = json.loads((GOLDEN / "approval/index.json").read_text(encoding="utf-8"))
    return [pytest.param(g, id=g["name"]) for g in sorted(index, key=lambda g: g["name"])]


def _page_size(text: str) -> tuple[float, float]:
    found = re.search(r"^page\.size\s+(\S+) x (\S+)$", text, re.MULTILINE)
    assert found is not None
    return float(found[1]), float(found[2])


def _assert_matches_the_golden(sheet: CueSheet, relative: str) -> None:
    dumped = _dump(sheet)
    cuesheet.check(dumped)  # the harness's own shape check
    golden = _golden_text(relative)
    # The model carries float page sizes; the golden (and cuesheet._num, "%g") say 612, not 612.0.
    assert tuple(dumped["page"]["size"]) == _page_size(golden)
    assert _text(sheet) == golden  # byte-identical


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


class TestGoldens:
    @pytest.mark.parametrize(("case", "golden"), _documents())
    def test_corpus_documents(self, case: dict[str, Any], golden: dict[str, Any]) -> None:
        sheet = build_sheet(Route.model_validate(case["route"]))
        _assert_matches_the_golden(sheet, golden["file"])

    @pytest.mark.parametrize("golden", _approval())
    def test_the_eleven_approval_routes(self, ops: Any, golden: dict[str, Any]) -> None:
        recorded = HARNESS / "corpus/approval" / f"{golden['name']}-{golden['route_id']}.json"
        response = json.loads(recorded.read_text(encoding="utf-8"))["response"]
        script = [{"status": 200, "headers": {"ETag": response["etag"]}, "body": response["body"]}]
        fetched = ops.fetch_json(golden["route_id"], None, script)
        assert fetched["ok"]
        route = Route.model_validate(fetched["route"])
        _assert_matches_the_golden(build_sheet(route), golden["cue_sheet"])

    def test_there_are_eleven_approval_sheets(self) -> None:
        assert len(_approval()) == 11

    def test_page_sizes_are_floats_that_print_as_integers(self) -> None:
        sheet = build_sheet(sample_route())
        assert all(isinstance(v, float) for v in sheet.page.size)
        assert list(sheet.page.size) == [612, 792]  # 612.0 == 612
        assert "page.size          612 x 792" in _text(sheet)


# ---------------------------------------------------------------------------
# The model
# ---------------------------------------------------------------------------
class TestModel:
    def test_the_dump_has_the_harness_key_sets(self) -> None:
        dumped = _dump(build_sheet(sample_route()))
        assert set(dumped) == {"page", "font", "header", "footer", "table"}
        assert set(dumped["table"]) == {
            "align",
            "columns",
            "grid",
            "repeat_rows",
            "head",
            "rows",
        }
        assert set(dumped["table"]["rows"][0]) == {"background", "go", "at", "on", "for"}
        assert set(dumped["table"]["grid"]) == {"width", "color"}
        assert set(dumped["page"]) == {"size", "margins", "columns"}
        assert set(dumped["page"]["margins"]) == {"left", "right", "top", "bottom"}
        assert set(dumped["table"]["columns"][0]) == {"align", "width", "wrap"}
        assert set(dumped["table"]["head"]) == {"background", "cells"}

    def test_the_template_is_not_in_any_dump(self) -> None:
        sheet = build_sheet(sample_route(), FakeTemplate())
        assert "template" not in sheet.model_dump()
        assert "template" not in _dump(sheet)
        assert "template" not in json.loads(sheet.model_dump_json())
        assert sheet.template == FakeTemplate()

    def test_round_trips_with_its_template_and_title(self) -> None:
        sheet = build_sheet(sample_route(), FakeTemplate())
        attached = {"template": sheet.template, "title": sheet.title}
        assert CueSheet.model_validate(sheet.model_dump() | attached) == sheet
        wire = _dump(sheet) | {"template": sheet.template.model_dump(), "title": sheet.title}
        assert CueSheet.model_validate(wire) == sheet

    def test_the_title_is_plain_and_not_in_any_dump(self) -> None:
        named = build_sheet(sample_route(name="A & <b>B</b>"))
        assert named.title == "A & <b>B</b>"  # text, not markup: ReportLab sets it as is
        assert "title" not in _dump(named)
        numbered = build_sheet(sample_route(42, name=None))
        assert numbered.title == "Route #42"
        assert build_sheet(sample_route(None, name=None)).title == ""

    def test_for_is_the_serialisation_alias_and_the_attribute_name_works(self) -> None:
        row = CueRow(background=None, go="", at="1.0", on="", for_="2.0")
        assert row.model_dump(mode="json")["for"] == "2.0"
        assert CueRow.model_validate(row.model_dump(mode="json")) == row

    def test_it_is_frozen_and_hashable(self) -> None:
        sheet = build_sheet(sample_route())
        with pytest.raises(ValidationError):
            sheet.font = sheet.font  # type: ignore[misc]
        assert hash(sheet) == hash(build_sheet(sample_route()))

    @pytest.mark.parametrize(
        "bad",
        [
            "<script>",
            "&a<b>mp;",
            "&&amp;lt;",
            "&l&amp;t;",
            "&<i>lt;",
            "&am<br/>p;x",
            "</b>",
            '<font color="#000000">x',
            "a & b",
            "a < b",
            "a > b",
            "&gt;",
            "<u>x</u>",
            '<font color="red">x</font>',
            '<font color="#ffffff">x</font>',
            "<glyph name='danger'/>",
            '<glyph name="evil"/>',
        ],
    )
    def test_markup_fields_fail_closed(self, bad: str) -> None:
        row = {"background": None, "go": "", "at": "1.0", "on": "", "for": ""}
        with pytest.raises(ValidationError, match="contract subset"):
            CueRow.model_validate(row | {"go": bad})
        with pytest.raises(ValidationError, match="contract subset"):
            CueRow.model_validate(row | {"on": bad})
        with pytest.raises(ValidationError, match="contract subset"):
            HeaderSpec(left=bad, right="", size=1)
        with pytest.raises(ValidationError, match="contract subset"):
            HeaderSpec(left=None, right=bad, size=1)
        with pytest.raises(ValidationError, match="contract subset"):
            FooterSpec(center=bad, size=1)
        with pytest.raises(ValidationError, match="contract subset"):
            HeadRow(background="#000000", cells=("", "", "", bad))

    @pytest.mark.parametrize(
        ("field", "bad"),
        [("at", "inf"), ("at", "1.25"), ("at", ""), ("for", "nan"), ("for", "2"), ("for", " 2.0")],
    )
    def test_distances_are_one_decimal_strings(self, field: str, bad: str) -> None:
        row = {"background": None, "go": "", "at": "1.0", "on": "", "for": ""}
        with pytest.raises(ValidationError):
            CueRow.model_validate(row | {field: bad})

    def test_a_background_is_an_upper_case_hex_colour_or_none(self) -> None:
        row = {"background": "#CCCCCC", "go": "", "at": "1.0", "on": "", "for": ""}
        assert CueRow.model_validate(row).background == "#CCCCCC"
        for bad in ("#cccccc", "gray", "#CCC"):
            with pytest.raises(ValidationError):
                CueRow.model_validate(row | {"background": bad})

    def test_unknown_keys_are_rejected(self) -> None:
        with pytest.raises(ValidationError):
            CueRow.model_validate(
                {"background": None, "go": "", "at": "1.0", "on": "", "for": "", "x": 1}
            )


# ---------------------------------------------------------------------------
# Rows
# ---------------------------------------------------------------------------
def _entry(**changes: Any) -> Entry:
    base: dict[str, Any] = {"instruction": "R", "description": "Foo St.", "absolute_distance": 1.0}
    return Entry.model_validate(base | changes)


class TestRows:
    def test_a_plain_row(self) -> None:
        row = build_row(_entry(for_distance=2.5, color=Color.GRAY), CLASSIC)
        assert row.model_dump(mode="json") == {
            "background": CLASSIC.colors.gray_row,
            "go": "<b>R</b>",
            "at": "1.0",
            "on": "Foo St.",
            "for": "2.5",
        }

    def test_for_is_a_truthiness_test(self) -> None:
        assert build_row(_entry(for_distance=0.0), CLASSIC).for_ == ""
        assert build_row(_entry(for_distance=None), CLASSIC).for_ == ""
        assert build_row(_entry(for_distance=0.04), CLASSIC).for_ == "0.0"

    def test_distances_print_with_one_decimal(self) -> None:
        assert build_row(_entry(absolute_distance=12.345), CLASSIC).at == "12.3"
        assert build_row(_entry(absolute_distance=-0.04), CLASSIC).at == "-0.0"
        assert build_row(_entry(absolute_distance=1e6), CLASSIC).at == "1000000.0"

    def test_a_non_finite_distance_fails_closed(self) -> None:
        for bad in (float("inf"), float("nan")):
            with pytest.raises(ValidationError):
                build_row(_entry(absolute_distance=bad), CLASSIC)

    def test_colours_come_from_the_template(self) -> None:
        fake = FakeTemplate()
        for color in Color:
            expected = fake.colors.row_background(color, printer=True)
            assert build_row(_entry(color=color), fake).background == expected
            plain = CLASSIC.colors.row_background(color, printer=False)
            assert build_row(_entry(color=color), CLASSIC).background == plain
        assert build_row(_entry(color=Color.GRAY), fake).background != (
            build_row(_entry(color=Color.GRAY), CLASSIC).background
        )

    def test_notes_follow_the_template(self) -> None:
        entry = _entry(note="mind the gravel")
        assert build_row(entry, CLASSIC).on == "Foo St.<br/><i>mind the gravel</i>"
        assert build_row(entry, FakeTemplate()).on == "Foo St."

    def test_instruction_and_modifier_reach_the_go_cell(self) -> None:
        assert build_row(_entry(modifier=Modifier.QUICK), CLASSIC).go == "<b>QR</b>"
        row = build_row(_entry(instruction=Instruction.DANGER), CLASSIC)
        assert row.go == '<glyph name="danger"/>'

    def test_rider_text_is_escaped(self) -> None:
        row = build_row(_entry(instruction="R&D", description="<b>x</b>", note="a & b"), CLASSIC)
        assert (row.go, row.on) == ("<b>R&amp;D</b>", "&lt;b⇒x&lt;/b⇒<br/><i>a &amp; b</i>")


# ---------------------------------------------------------------------------
# The builder
# ---------------------------------------------------------------------------
def _route(**changes: Any) -> Route:
    entries = (
        _entry(color=Color.GRAY, for_distance=1.0, note="mind the gravel"),
        _entry(description="Bar Rd", absolute_distance=1.0, color=Color.YELLOW, for_distance=2.0),
        _entry(instruction="C2", description="", absolute_distance=3.0, note="the climb"),
        _entry(instruction="!", description="Danger", absolute_distance=4.0),
    )
    base: dict[str, Any] = {
        "entries": entries,
        "length_mi": 12.34,
        "id": 42,
        "name": "A Route",
        "elevation_gain_ft": 999.9,
    }
    return Route.model_validate(base | changes)


class TestBuilder:
    def test_the_default_template_is_classic(self) -> None:
        route = _route()
        assert build_sheet(route) == build_sheet(route, CLASSIC)
        assert build_sheet(route).template is CLASSIC

    def test_the_sheet_carries_the_template_it_was_built_from(self) -> None:
        fake = FakeTemplate()
        assert build_sheet(_route(), fake).template is fake

    def test_a_named_route(self) -> None:
        header = build_sheet(_route()).header
        assert header.left == "<i>A Route (12.3 mi / 999 ft)</i>"  # truncated, not rounded
        assert header.right == "<i>Route #42</i>"

    def test_an_unnamed_route_puts_the_stats_on_the_right(self) -> None:
        for name in (None, ""):
            header = build_sheet(_route(name=name)).header
            assert header.left is None
            assert header.right == "<i>Route #42</i> <i>(12.3 mi / 999 ft)</i>"

    def test_zero_and_missing_climb_are_left_out(self) -> None:
        for gain in (None, 0, 0.0):
            assert build_sheet(_route(elevation_gain_ft=gain)).header.left == (
                "<i>A Route (12.3 mi)</i>"
            )

    def test_the_name_is_escaped_and_not_given_emphasis(self) -> None:
        left = build_sheet(_route(name="**a** & <b>")).header.left
        assert left == "<i>**a** &amp; &lt;b⇒ (12.3 mi / 999 ft)</i>"

    def test_a_route_without_an_id_has_no_route_number(self) -> None:
        named = build_sheet(_route(id=None)).header
        assert (named.left, named.right) == ("<i>A Route (12.3 mi / 999 ft)</i>", "")
        unnamed = build_sheet(_route(id=None, name=None)).header
        assert (unnamed.left, unnamed.right) == (None, "<i>(12.3 mi / 999 ft)</i>")

    def test_the_footer_keeps_its_placeholders(self) -> None:
        assert build_sheet(_route()).footer.center == "<i>Page {page} of {pages}</i>"

    def test_an_empty_route_has_a_head_and_no_rows(self) -> None:
        sheet = build_sheet(_route(entries=()))
        assert sheet.table.rows == ()
        assert len(sheet.table.head.cells) == 4

    def test_labels_are_escaped_too(self) -> None:
        fake = FakeTemplate()
        data = fake.model_dump()
        data["labels"] = {
            "column_heads": ("<b>G&o", "A", "O", "F"),
            "footer": "<i>{page}</i> & {pages}",
            "route_number": "<#{id}>",
            "distance_unit": "<mi>",
            "climb_unit": "&ft",
        }
        sheet = build_sheet(_route(), Template.model_validate(data))
        assert sheet.table.head.cells[0] == (f'<b><font color="{fake.colors.printer.head_text}">'  # type: ignore[union-attr]
                                             "&lt;b⇒G&amp;o</font></b>")  # fmt: skip
        assert sheet.footer.center == "&lt;i⇒{page}&lt;/i⇒ &amp; {pages}"
        assert sheet.header.right == "&lt;#42⇒"
        assert sheet.header.left == "A Route (12.3 &lt;mi⇒)"  # the fake shows no climb

    def test_the_pages_are_built_from_the_route_only_once_per_entry(self) -> None:
        route = _route()
        assert len(build_sheet(route).table.rows) == len(route.entries)


# ---------------------------------------------------------------------------
# The builder consumption table (02 section 11.4; 06 section 6.2)
# ---------------------------------------------------------------------------
def _flatten(value: Any, path: str = "") -> dict[str, Any]:
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for key, item in value.items():
            out |= _flatten(item, f"{path}.{key}" if path else key)
        return out
    if isinstance(value, list):
        out = {}
        for index, item in enumerate(value):
            out |= _flatten(item, f"{path}[{index}]")
        return out
    return {path: value}


_ROW_INDEX = re.compile(r"(table\.rows|table\.head\.cells)\[\d+\]")


def _changed(before: CueSheet, after: CueSheet) -> set[str]:
    """Dotted paths of every leaf that differs; row and head-cell indexes become ``[*]``.

    Column and page-size indexes stay, so a builder that applied column 2's width to column 1
    would not pass.
    """
    old, new = _flatten(_dump(before)), _flatten(_dump(after))
    assert old.keys() == new.keys()  # no variant changes the shape of this fixture
    return {_ROW_INDEX.sub(r"\1[*]", key) for key in old if old[key] != new[key]}


def _variant(base: Template, **dotted: Any) -> Template:
    """``base`` with dotted-path fields replaced, rebuilt through validation."""
    data = base.model_dump()
    for path, value in dotted.items():
        *parents, leaf = path.split(".")
        node = data
        for parent in parents:
            node = node[parent]
        node[leaf] = value
    return Template.model_validate(data)


_PRINTER = {
    "head_background": "#111111",
    "head_text": "#EEEEEE",
    "gray_row": "#DDDDDD",
    "yellow_row": "#BBBBBB",
    "grid": "#222222",
}
_COLUMNS = CLASSIC.model_dump()["layout"]["table_columns"]


def _columns(index: int, **changes: Any) -> list[dict[str, Any]]:
    return [{**c, **changes} if i == index else c for i, c in enumerate(_COLUMNS)]


# (changed template fields, CueSheet leaves that must change; nothing else may)
NAMED_TABLE: list[tuple[str, dict[str, Any], set[str]]] = [
    ("family", {"typography.family": "Other"}, {"font.name"}),
    ("body_size", {"typography.body_size": 12}, {"font.size"}),
    ("header_size", {"typography.header_size": 12}, {"header.size"}),
    ("footer_size", {"typography.footer_size": 12}, {"footer.size"}),
    ("header_italic", {"typography.header_italic": False}, {"header.left", "header.right"}),
    ("footer_italic", {"typography.footer_italic": False}, {"footer.center"}),
    ("symbol_scale", {"typography.symbol_scale": 2.0}, set()),
    ("head_background", {"colors.head_background": "#123456"}, {"table.head.background"}),
    ("head_text", {"colors.head_text": "#123456"}, {"table.head.cells[*]"}),
    ("grid_colour", {"colors.grid": "#123456"}, {"table.grid.color"}),
    ("gray_row", {"colors.gray_row": "#123456"}, {"table.rows[*].background"}),
    ("yellow_row", {"colors.yellow_row": "#123456"}, {"table.rows[*].background"}),
    ("unused_palette", {"colors.printer": _PRINTER}, set()),  # not printer-friendly: not read
    (
        "printer_friendly",
        {"colors.printer": _PRINTER, "layout.printer_friendly": True},
        {
            "table.head.background",
            "table.head.cells[*]",
            "table.grid.color",
            "table.rows[*].background",
        },
    ),
    ("page_size", {"layout.size": "a4"}, {"page.size[0]", "page.size[1]"}),
    ("margin_left", {"layout.margins.left": 20}, {"page.margins.left"}),
    ("margin_right", {"layout.margins.right": 20}, {"page.margins.right"}),
    ("margin_top", {"layout.margins.top": 20}, {"page.margins.top"}),
    ("margin_bottom", {"layout.margins.bottom": 20}, {"page.margins.bottom"}),
    ("columns", {"layout.columns": 1}, {"page.columns"}),
    ("column_gap", {"layout.column_gap": 3}, set()),
    ("table_align", {"layout.table_align": "LEFT"}, {"table.align"}),
    ("column_align", {"layout.table_columns": _columns(0, align="RIGHT")},
     {"table.columns[0].align"}),
    ("column_width", {"layout.table_columns": _columns(2, width=100)}, {"table.columns[2].width"}),
    ("column_wrap", {"layout.table_columns": _columns(0, wrap=True)}, {"table.columns[0].wrap"}),
    ("grid_width", {"layout.grid_width": 1}, {"table.grid.width"}),
    ("repeat_rows", {"layout.repeat_rows": 2}, {"table.repeat_rows"}),
    ("row_padding", {"density.row_padding": 9}, set()),
    ("column_padding", {"density.column_padding": 9}, set()),
    ("level", {"density.level": "relaxed"}, set()),
    ("show_notes", {"density.show_notes": False}, {"table.rows[*].on"}),
    ("show_elevation", {"density.show_elevation": False}, {"header.left"}),
    ("column_heads", {"labels.column_heads": ["A", "B", "C", "D"]}, {"table.head.cells[*]"}),
    ("footer", {"labels.footer": "{page}/{pages}"}, {"footer.center"}),
    ("route_number", {"labels.route_number": "No. {id}"}, {"header.right"}),
    ("distance_unit", {"labels.distance_unit": "km"}, {"header.left"}),
    ("climb_unit", {"labels.climb_unit": "m"}, {"header.left"}),
    ("id", {"id": "other"}, set()),
    ("version", {"version": "2"}, set()),
    ("title", {"title": "Other"}, set()),
    ("medium", {"medium": "txt"}, set()),
]  # fmt: skip

UNNAMED_TABLE: list[tuple[str, dict[str, Any], set[str]]] = [
    ("header_italic", {"typography.header_italic": False}, {"header.right"}),
    ("show_elevation", {"density.show_elevation": False}, {"header.right"}),
    ("route_number", {"labels.route_number": "No. {id}"}, {"header.right"}),
    ("distance_unit", {"labels.distance_unit": "km"}, {"header.right"}),
    ("climb_unit", {"labels.climb_unit": "m"}, {"header.right"}),
    ("footer_italic", {"typography.footer_italic": False}, {"footer.center"}),
]


_FAKE = FakeTemplate()
_FAKE_COLUMNS = _FAKE.model_dump()["layout"]["table_columns"]


def _fake_columns(index: int, width: float) -> list[dict[str, Any]]:
    return [{**c, "width": width} if i == index else c for i, c in enumerate(_FAKE_COLUMNS)]


_PRINTER_LEAVES = {
    "head_background": "table.head.background",
    "head_text": "table.head.cells[*]",
    "grid": "table.grid.color",
    "gray_row": "table.rows[*].background",
    "yellow_row": "table.rows[*].background",
}
_PLAIN_COLOURS = ("head_background", "head_text", "grid", "gray_row", "yellow_row")
# A printer-friendly, A4, one-column base: the plain palette is not read, the printer one is, and
# every switch is off, so turning it on must change exactly its own fields.
FAKE_TABLE: list[tuple[str, dict[str, Any], set[str]]] = [
    *[(f"plain_{n}", {f"colors.{n}": "#123456"}, set()) for n in _PLAIN_COLOURS],
    *[
        (f"printer_{n}", {f"colors.printer.{n}": "#123456"}, {leaf})
        for n, leaf in _PRINTER_LEAVES.items()
    ],
    (
        "printer_off",
        {"layout.printer_friendly": False},
        # the fake's two head texts are both white, so the cells do not change
        {"table.head.background", "table.grid.color", "table.rows[*].background"},
    ),
    ("show_notes", {"density.show_notes": True}, {"table.rows[*].on"}),
    ("show_elevation", {"density.show_elevation": True}, {"header.left"}),
    ("header_italic", {"typography.header_italic": True}, {"header.left", "header.right"}),
    ("footer_italic", {"typography.footer_italic": True}, {"footer.center"}),
    ("family", {"typography.family": "Other"}, {"font.name"}),
    ("body_size", {"typography.body_size": 12}, {"font.size"}),
    ("header_size", {"typography.header_size": 12}, {"header.size"}),
    ("footer_size", {"typography.footer_size": 12}, {"footer.size"}),
    ("symbol_scale", {"typography.symbol_scale": 2.0}, set()),
    ("page_size", {"layout.size": "letter"}, {"page.size[0]", "page.size[1]"}),
    ("margin_left", {"layout.margins.left": 20}, {"page.margins.left"}),
    ("margin_right", {"layout.margins.right": 20}, {"page.margins.right"}),
    ("margin_top", {"layout.margins.top": 20}, {"page.margins.top"}),
    ("margin_bottom", {"layout.margins.bottom": 20}, {"page.margins.bottom"}),
    ("column_gap", {"layout.column_gap": 3}, set()),
    ("table_align", {"layout.table_align": "RIGHT"}, {"table.align"}),
    (
        "column_width",
        {"layout.table_columns": _fake_columns(2, 100)},
        {"table.columns[2].width"},
    ),
    (
        "columns",  # two frames need narrower fixed columns to stay coherent
        {"layout.columns": 2, "layout.table_columns": _fake_columns(2, 200)},
        {"page.columns", "table.columns[2].width"},
    ),
    ("climb_unit", {"labels.climb_unit": "x"}, set()),  # the climb is hidden in this base
    ("grid_width", {"layout.grid_width": 1}, {"table.grid.width"}),
    ("repeat_rows", {"layout.repeat_rows": 2}, {"table.repeat_rows"}),
    ("row_padding", {"density.row_padding": 9}, set()),
    ("column_padding", {"density.column_padding": 9}, set()),
    ("level", {"density.level": "relaxed"}, set()),
    ("column_heads", {"labels.column_heads": ["A", "B", "C", "D"]}, {"table.head.cells[*]"}),
    ("footer", {"labels.footer": "{page}/{pages}"}, {"footer.center"}),
    ("route_number", {"labels.route_number": "No. {id}"}, {"header.right"}),
    ("distance_unit", {"labels.distance_unit": "mi"}, {"header.left"}),
    ("id", {"id": "other"}, set()),
    ("version", {"version": "2"}, set()),
    ("title", {"title": "Other"}, set()),
    ("medium", {"medium": "txt"}, set()),
]  # fmt: skip

BASES: list[tuple[str, Template, list[tuple[str, dict[str, Any], set[str]]]]] = [
    ("classic", CLASSIC, NAMED_TABLE),
    ("fake", _FAKE, FAKE_TABLE),
]


def _cases(index: int) -> list[Any]:
    return [
        pytest.param(base, changes, expected, id=f"{label}-{name}")
        for label, base, table in BASES
        for name, changes, expected in table
        if index == 0 or label == "classic"
    ]


class TestConsumption:
    """Each template field changes exactly the CueSheet fields 02 section 11.4 names."""

    @pytest.mark.parametrize(("base", "changes", "expected"), _cases(0))
    def test_named_route(self, base: Template, changes: dict[str, Any], expected: set[str]) -> None:
        route = _route()
        variant = _variant(base, **changes)
        after = build_sheet(route, variant)
        assert _changed(build_sheet(route, base), after) == expected
        assert after.template == variant  # the renderer reads the rest from here

    @pytest.mark.parametrize(
        ("changes", "expected"),
        [pytest.param(c, e, id=name) for name, c, e in UNNAMED_TABLE],
    )
    def test_unnamed_route(self, changes: dict[str, Any], expected: set[str]) -> None:
        route = _route(name=None)
        after = build_sheet(route, _variant(CLASSIC, **changes))
        assert _changed(build_sheet(route), after) == expected

    @pytest.mark.parametrize(("label", "base", "table"), BASES)
    def test_the_table_covers_every_template_field(
        self, label: str, base: Template, table: list[tuple[str, dict[str, Any], set[str]]]
    ) -> None:
        covered = {path for _, changes, _ in table for path in changes}
        leaves = {re.sub(r"\[\d+\]", "", leaf) for leaf in _flatten(base.model_dump())}
        uncovered = {
            leaf
            for leaf in leaves
            if not any(leaf == path or leaf.startswith(path + ".") for path in covered)
        }
        assert uncovered == set(), (label, sorted(uncovered))

    def test_the_fake_template_reads_through_to_the_sheet(self) -> None:
        for template in (CLASSIC, FakeTemplate()):
            sheet = build_sheet(_route(), template)
            layout, typography, labels = template.layout, template.typography, template.labels
            palette = template.colors.palette(printer=layout.printer_friendly)
            assert sheet.page.size == PAGE_SIZES_PT[layout.size]
            assert sheet.page.margins == layout.margins
            assert sheet.page.columns == layout.columns
            assert (sheet.font.name, sheet.font.size) == (typography.family, typography.body_size)
            assert (sheet.header.size, sheet.footer.size) == (
                typography.header_size,
                typography.footer_size,
            )
            assert sheet.table.align == layout.table_align
            assert [(c.align, c.width, c.wrap) for c in sheet.table.columns] == [
                (c.align, c.width, c.wrap) for c in layout.table_columns
            ]
            assert (sheet.table.grid.width, sheet.table.grid.color) == (
                layout.grid_width,
                palette.grid,
            )
            assert sheet.table.repeat_rows == layout.repeat_rows
            assert sheet.table.head.background == palette.head_background
            assert palette.head_text in sheet.table.head.cells[0]
            assert [re.sub(r"<[^>]*>", "", c) for c in sheet.table.head.cells] == list(
                labels.column_heads
            )

    def test_a_fake_template_changes_a_lot_and_stays_valid(self) -> None:
        classic, fake = build_sheet(_route()), build_sheet(_route(), FakeTemplate())
        changed = _changed(classic, fake)
        assert {
            "page.size[0]",
            "page.size[1]",
            "page.columns",
            "font.size",
            "table.align",
            "footer.size",
        } <= changed
        CueSheet.model_validate(_dump(fake) | {"template": FakeTemplate()})
