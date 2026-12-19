# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Template models and the template registry (the builder arrives with M7)."""

import ast
import math
import re
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError
from roboviva_testing.fakes import FakeTemplate, sample_route

from roboviva.errors import ConfigurationError, InvalidRequest
from roboviva.model.enums import Color
from roboviva.renderers.pdf import PdfRenderer
from roboviva.sheet.builder import build_sheet
from roboviva.templates import registry as registry_module
from roboviva.templates.base import PAGE_SIZES_PT, Template
from roboviva.templates.classic import CLASSIC
from roboviva.templates.registry import TemplateRegistry

APPROVAL = Path(__file__).resolve().parents[2] / "harness" / "golden" / "approval"
SRC = Path(__file__).resolve().parents[2] / "src" / "roboviva"


def _num(text: str) -> float:
    return float(text)


def _goldens() -> list[Path]:
    return sorted(APPROVAL.glob("*.txt"))


def _golden_values(path: Path | None = None) -> dict[str, Any]:
    """The template-owned values of a golden cue sheet, read from its canonical text form."""
    text = (path or _goldens()[0]).read_text(encoding="utf-8")
    lines = text.splitlines()

    def one(pattern: str) -> re.Match[str]:
        found = [m for line in lines if (m := re.fullmatch(pattern, line))]
        assert len(found) == 1, pattern
        return found[0]

    size = one(r"page\.size\s+(\S+) x (\S+)")
    margins = one(r"page\.margins\s+left (\S+)\s+right (\S+)\s+top (\S+)\s+bottom (\S+)")
    font = one(r"font\s+(\S+) (\S+)")
    columns = []
    for index in range(1, 5):
        spec = one(rf"table\.column {index}\s+(\w+)\s+width (\S+)( +wrap)?")
        width = None if spec[2] == "auto" else _num(spec[2])
        columns.append((spec[1], width, spec[3] is not None))
    grid = one(r"table\.grid\s+(\S+) (#\w+)")
    head = one(r"table\.head\s+background (#\w+)")
    cells = [
        re.fullmatch(r'  \w+\s+<b><font color="(#\w+)">(\w+)</font></b>', line)
        for line in lines[lines.index(head[0]) + 1 : lines.index(head[0]) + 5]
    ]
    assert all(cells)
    footer = one(r"footer\.center\s+size (\S+)\s+<i>(.*)</i>")
    route = one(r"header\.right\s+size \S+\s+<i>(.*)</i>")
    backgrounds = {
        m[1] for line in lines if (m := re.fullmatch(r"row \d+\s+background (#\w+)", line))
    }
    return {
        "size": (_num(size[1]), _num(size[2])),
        "margins": tuple(_num(margins[i]) for i in range(1, 5)),
        "columns": int(one(r"page\.columns\s+(\d+)")[1]),
        "font": (font[1], _num(font[2])),
        "header_size": _num(one(r"header\.left\s+size (\S+)\s+.*")[1]),
        "footer_size": _num(footer[1]),
        "align": one(r"table\.align\s+(\w+)")[1],
        "columns_spec": columns,
        "grid": (_num(grid[1]), grid[2]),
        "repeat_rows": int(one(r"table\.repeat_rows\s+(\d+)")[1]),
        "head_background": head[1],
        "head_text": cells[0][1],  # type: ignore[index]
        "heads": tuple(m[2] for m in cells),  # type: ignore[index]
        "footer": footer[2],
        "route": re.sub(r"\d+", "{id}", route[1]),
        "row_backgrounds": frozenset(backgrounds),
    }


def _with(template: Template, **changes: Any) -> Template:
    """Rebuild a template through validation with changed top-level sections."""
    return Template.model_validate({**template.model_dump(), **changes})


def _layout(template: Template, **changes: Any) -> dict[str, Any]:
    return {**template.layout.model_dump(), **changes}


class TestModel:
    def test_the_fake_template_is_valid_and_unlike_classic(self) -> None:
        fake = FakeTemplate()
        assert (fake.id, fake.version, fake.medium) == ("fake-a4", "1", "pdf")
        assert fake.layout.size == "a4"
        assert fake.layout.columns == 1
        assert fake.layout.printer_friendly
        assert fake.colors.printer is not None
        assert fake.density.show_notes is False

    def test_variants(self) -> None:
        assert FakeTemplate(medium="txt").medium == "txt"
        assert FakeTemplate(id="classic").id == "classic"
        assert FakeTemplate(version="2").version == "2"

    def test_round_trips_through_json(self) -> None:
        fake = FakeTemplate()
        assert Template.model_validate(fake.model_dump(mode="json")) == fake
        assert Template.model_validate_json(fake.model_dump_json()) == fake

    def test_is_frozen_and_hashable(self) -> None:
        fake = FakeTemplate()
        with pytest.raises(ValidationError):
            fake.id = "x"  # type: ignore[misc]
        assert hash(fake) == hash(FakeTemplate())

    def test_unknown_keys_are_rejected(self) -> None:
        with pytest.raises(ValidationError):
            _with(FakeTemplate(), surprise=1)

    @pytest.mark.parametrize("bad_id", ["", "Classic", "-x", "a" * 33, "a.b", "a_b", "é"])
    def test_bad_id_grammar(self, bad_id: str) -> None:
        with pytest.raises(ValidationError):
            _with(FakeTemplate(), id=bad_id)

    def test_printer_friendly_requires_a_palette(self) -> None:
        fake = FakeTemplate()
        colors = {**fake.colors.model_dump(), "printer": None}
        with pytest.raises(ValidationError, match=r"needs colors\.printer"):
            _with(fake, colors=colors)

    @pytest.mark.parametrize(
        "footer",
        [
            "Page {page}",
            "of {pages}",
            "none",
            "{page} of {pages} {x}",  # unknown field
            "{page}{pages}{",  # bad syntax
            "{page} {pages} {}",  # positional field
            "{page:>3} {pages}",  # format spec
            "{page!r} {pages}",  # conversion
            "{page.real} {pages}",  # attribute access
            "{page[0]} {pages}",  # indexing
            "{pages} }",  # stray brace
        ],
    )
    def test_footer_uses_exactly_page_and_pages(self, footer: str) -> None:
        fake = FakeTemplate()
        with pytest.raises(ValidationError, match=r"labels\.footer"):
            _with(fake, labels={**fake.labels.model_dump(), "footer": footer})

    @pytest.mark.parametrize(
        "route_number",
        [
            "Route {x}",
            "Route {",
            "Route #{id:d}x{}",
            "{id.__class__}",
            "{id!s}",
            "{id[0]}",
            "{id} {page}",
            "}",
        ],
    )
    def test_route_number_allows_only_the_id_field(self, route_number: str) -> None:
        fake = FakeTemplate()
        with pytest.raises(ValidationError, match=r"labels\.route_number"):
            _with(fake, labels={**fake.labels.model_dump(), "route_number": route_number})

    @pytest.mark.parametrize(
        ("footer", "route_number"),
        [
            ("{page}/{pages}", "No. {id}"),
            ("{{x}} {page} {pages}", "{{literal}} no field"),  # escaped braces are literal text
            ("{pages} {page} {page}", "{id}{id}"),
        ],
    )
    def test_good_format_strings_are_accepted(self, footer: str, route_number: str) -> None:
        fake = FakeTemplate()
        labels = {**fake.labels.model_dump(), "footer": footer, "route_number": route_number}
        built = _with(fake, labels=labels)
        assert built.labels.footer == footer
        assert built.labels.route_number.format(id=7)  # never raises on an accepted template
        assert built.labels.footer.format(page=1, pages=2)

    @pytest.mark.parametrize("field", ["version", "title", "medium"])
    def test_empty_identity_strings_are_rejected(self, field: str) -> None:
        with pytest.raises(ValidationError):
            _with(FakeTemplate(), **{field: ""})

    def test_an_empty_font_family_is_rejected(self) -> None:
        fake = FakeTemplate()
        with pytest.raises(ValidationError):
            _with(fake, typography={**fake.typography.model_dump(), "family": ""})

    @pytest.mark.parametrize("value", [float("inf"), float("nan")])
    @pytest.mark.parametrize(
        ("section", "field"),
        [
            ("typography", "body_size"),
            ("typography", "symbol_scale"),
            ("layout", "column_gap"),
            ("layout", "grid_width"),
            ("density", "row_padding"),
            ("density", "column_padding"),
        ],
    )
    def test_non_finite_numbers_are_rejected(self, section: str, field: str, value: float) -> None:
        template = FakeTemplate()
        part = getattr(template, section).model_dump() | {field: value}
        with pytest.raises(ValidationError):
            _with(template, **{section: part})

    def test_margins_must_leave_room_on_the_page(self) -> None:
        fake = FakeTemplate()
        margins = {**fake.layout.margins.model_dump(), "top": 800.0, "bottom": 100.0}
        with pytest.raises(ValidationError, match="no room on the page"):
            _with(fake, layout=_layout(fake, margins=margins))

    def test_fixed_columns_must_fit_the_frame(self) -> None:
        fake = FakeTemplate()
        columns = [dict(c) for c in (c.model_dump() for c in fake.layout.table_columns)]
        columns[2]["width"] = 5000
        with pytest.raises(ValidationError, match="do not fit"):
            _with(fake, layout=_layout(fake, table_columns=columns))

    def test_frame_width_accounts_for_the_gap(self) -> None:
        fake = FakeTemplate()  # one column; widths sum to 268.8; a 2-column frame is 261.6 wide
        wide = (PAGE_SIZES_PT["a4"][0] - 72 - 10) / 2
        assert wide < 268.8
        with pytest.raises(ValidationError, match="do not fit"):
            _with(fake, layout=_layout(fake, columns=2, column_gap=10))

    @pytest.mark.parametrize(
        ("section", "field"),
        [("typography", "body_size"), ("typography", "header_size"), ("typography", "footer_size")],
    )
    @pytest.mark.parametrize("value", [0, -1])
    def test_sizes_must_be_positive(self, section: str, field: str, value: float) -> None:
        fake = FakeTemplate()
        with pytest.raises(ValidationError):
            _with(fake, **{section: {**getattr(fake, section).model_dump(), field: value}})

    def test_a_colour_must_be_upper_case_hex(self) -> None:
        fake = FakeTemplate()
        for bad in ("#ccc", "CCCCCC", "#cccccc", "#GGGGGG", "red"):
            with pytest.raises(ValidationError):
                _with(fake, colors={**fake.colors.model_dump(), "gray_row": bad})

    def test_columns_must_be_at_least_one(self) -> None:
        fake = FakeTemplate()
        with pytest.raises(ValidationError):
            _with(fake, layout=_layout(fake, columns=0))

    def test_unknown_page_size(self) -> None:
        fake = FakeTemplate()
        with pytest.raises(ValidationError):
            _with(fake, layout=_layout(fake, size="tabloid"))

    def test_row_background(self) -> None:
        colors = FakeTemplate().colors
        assert colors.row_background(Color.NONE, printer=False) is None
        assert colors.row_background(Color.GRAY, printer=False) == "#CCCCCC"
        assert colors.row_background(Color.YELLOW, printer=False) == "#FFFF00"
        assert colors.row_background(Color.GRAY, printer=True) == "#EEEEEE"
        assert colors.row_background(Color.YELLOW, printer=True) == "#DDDDDD"
        assert colors.row_background(Color.NONE, printer=True) is None

    def test_page_sizes(self) -> None:
        assert PAGE_SIZES_PT["letter"] == (612.0, 792.0)
        assert PAGE_SIZES_PT["a4"] == (595.2756, 841.8898)
        with pytest.raises(TypeError):
            PAGE_SIZES_PT["x"] = (1.0, 1.0)  # type: ignore[index]


class TestBuiltinSpec:
    def test_classic_is_the_one_built_in_spec(self) -> None:
        assert registry_module._BUILTIN == {"classic": "roboviva.templates.classic:CLASSIC"}

    def test_classic_loads_through_the_default_registry(self) -> None:
        registry = TemplateRegistry.default()
        assert registry.ids() == ["classic"]
        assert registry.get("classic") is CLASSIC
        assert registry.get("classic") is TemplateRegistry.default().get("classic")

    def test_an_unknown_id_names_classic(self) -> None:
        with pytest.raises(InvalidRequest) as caught:
            TemplateRegistry.default().get("fancy")
        assert caught.value.message == "unknown template 'fancy'; available: classic"

    def test_classic_is_registered_by_the_lazy_export(self) -> None:
        from roboviva import templates

        assert templates.CLASSIC is CLASSIC
        assert "CLASSIC" in templates.__all__

    def test_importing_the_package_or_the_registry_does_not_load_classic(self) -> None:
        code = (
            "import sys\n"
            "import roboviva.templates, roboviva.templates.registry as r\n"
            "assert 'roboviva.templates.classic' not in sys.modules\n"
            "r.TemplateRegistry.default().ids()\n"
            "assert 'roboviva.templates.classic' not in sys.modules\n"
            "r.TemplateRegistry.default().get('classic')\n"
            "assert 'roboviva.templates.classic' in sys.modules\n"
        )
        done = subprocess.run([sys.executable, "-c", code], check=False, capture_output=True)
        assert done.returncode == 0, done.stderr.decode()


class TestClassic:
    """``CLASSIC`` is valid and equals what the parity goldens and the legacy LaTeX pin."""

    def test_is_valid_and_aimed_at_pdf(self) -> None:
        assert (CLASSIC.id, CLASSIC.version, CLASSIC.medium) == ("classic", "1", "pdf")
        assert Template.model_validate(CLASSIC.model_dump()) == CLASSIC
        assert Template.model_validate(CLASSIC.model_dump(mode="json")) == CLASSIC

    def test_geometry_and_style_equal_the_golden_sheets(self) -> None:
        pinned = _golden_values()
        layout = CLASSIC.layout
        assert PAGE_SIZES_PT[layout.size] == pinned["size"]
        margins = layout.margins
        assert (margins.left, margins.right, margins.top, margins.bottom) == pinned["margins"]
        assert layout.columns == pinned["columns"]
        assert (CLASSIC.typography.family, CLASSIC.typography.body_size) == pinned["font"]
        assert CLASSIC.typography.header_size == pinned["header_size"]
        assert CLASSIC.typography.footer_size == pinned["footer_size"]
        assert layout.table_align == pinned["align"]
        assert [(c.align, c.width, c.wrap) for c in layout.table_columns] == pinned["columns_spec"]
        assert (layout.grid_width, CLASSIC.colors.grid) == pinned["grid"]
        assert layout.repeat_rows == pinned["repeat_rows"]
        assert CLASSIC.colors.head_background == pinned["head_background"]
        assert CLASSIC.colors.head_text == pinned["head_text"]
        assert CLASSIC.labels.column_heads == pinned["heads"]
        assert CLASSIC.labels.footer == pinned["footer"]
        assert CLASSIC.labels.route_number == pinned["route"]
        used = set().union(*(_golden_values(p)["row_backgrounds"] for p in _goldens()))
        assert used == {
            CLASSIC.colors.row_background(Color.GRAY, printer=False),
            CLASSIC.colors.row_background(Color.YELLOW, printer=False),
        }
        assert CLASSIC.colors.row_background(Color.NONE, printer=False) is None

    def test_the_golden_sheets_agree_with_each_other(self) -> None:
        everything = [_golden_values(path) for path in _goldens()]
        assert len(everything) == 11
        for values in everything:
            values.pop("row_backgrounds")
        assert all(values == everything[0] for values in everything)

    def test_italics_units_notes_and_elevation_equal_the_golden_sheets(self) -> None:
        texts = [path.read_text(encoding="utf-8") for path in _goldens()]
        headers = [
            line
            for text in texts
            for line in text.splitlines()
            if line.startswith(("header.left", "header.right"))
        ]
        stats = [
            m for line in headers if (m := re.search(r"\(([\d.]+) (\w+)(?: / \d+ (\w+))?\)", line))
        ]
        assert {m[2] for m in stats} == {CLASSIC.labels.distance_unit}
        assert {m[3] for m in stats if m[3]} == {CLASSIC.labels.climb_unit}
        assert any(m[3] for m in stats)  # a climb figure is present in some golden header
        assert CLASSIC.density.show_elevation
        assert all(re.search(r"<i>.*</i>$", line) for line in headers if "None" not in line)
        assert CLASSIC.typography.header_italic
        assert all(re.search(r"<i>.*</i>$", line) for text in texts for line in text.splitlines()
                   if line.startswith("footer.center"))  # fmt: skip
        assert CLASSIC.typography.footer_italic
        assert any("<br/><i>" in text for text in texts)  # a note line under the On cell
        assert CLASSIC.density.show_notes

    def test_unpinned_parameters(self) -> None:
        # In no golden. column_gap is LaTeX's default \columnsep (the legacy preamble sets none);
        # the paddings (calibrated in M8 against the legacy page counts, see classic.py and
        # test_pdf_render.py) and symbol_scale are not in any golden.
        assert CLASSIC.layout.column_gap == 10
        assert CLASSIC.density.row_padding == 1.5
        assert CLASSIC.density.column_padding == 6.0
        assert CLASSIC.typography.symbol_scale == 1.25
        assert CLASSIC.density.level == "normal"
        assert not CLASSIC.layout.printer_friendly
        assert CLASSIC.colors.printer is None

    def test_fixed_columns_fit_the_frame(self) -> None:
        layout = CLASSIC.layout
        width = PAGE_SIZES_PT[layout.size][0] - layout.margins.left - layout.margins.right
        frame = (width - layout.column_gap) / layout.columns
        assert sum(c.width or 0 for c in layout.table_columns) < frame


def _leaves(value: Any) -> Iterator[Any]:
    """Every scalar leaf of a dumped template."""
    if isinstance(value, dict):
        for item in value.values():
            yield from _leaves(item)
    elif isinstance(value, list | tuple):
        for item in value:
            yield from _leaves(item)
    elif value is not None:
        yield value


_HEX6 = re.compile(r"^#[0-9a-f]{6}$", re.IGNORECASE)
# Any spelling of a hex colour as text: #rgb, #rrggbb, #rrggbbaa, 0xrrggbb.
_HEX_COLOUR = re.compile(r"^(?:#[0-9a-f]{3}|#[0-9a-f]{6}(?:[0-9a-f]{2})?|0x[0-9a-f]{6})$", re.I)
# Small numbers that are structure (column counts, indexes), not style. A hard-coded 4.0 padding,
# 2 columns, repeat_rows 1 or a black/white/yellow channel tuple hides here; the M8 test that the
# PDF for FakeTemplate honours row_padding, column count and the printer palette covers them.
_STRUCTURAL = {0, 1, 2, 3, 4}
_NAMED_COLOUR_OK = {"HexColor", "Color", "toColor"}  # reportlab.lib.colors: anything else is a name
_FORBIDDEN_IMPORTS = ("reportlab.lib.pagesizes", "reportlab.lib.units")
_COMMON_WORDS = {"of"}  # label words too common to be evidence
# (path under src/roboviva, literal): where a literal may stay. A string entry allows any constant
# of that file containing it (06 section 3: the Helvetica family table in the PDF font module,
# with its Bold/Oblique variants); a number entry allows that value.
ALLOWED_LITERALS: frozenset[tuple[str, object]] = frozenset(
    {("renderers/pdf/fonts.py", "Helvetica")}
)


def _named_colours() -> set[str]:
    from reportlab.lib import colors  # noqa: TID251 - names only, never rendered

    return {name.lower() for name in colors.getAllNamedColors()}


def _style_literals() -> tuple[set[str], re.Pattern[str], list[float]]:
    """What only ``templates/classic.py`` may spell, derived from CLASSIC.

    Returns the whole-constant strings, a whole-word pattern of the label tokens and the family,
    and the numbers.
    """
    dumped = CLASSIC.model_dump()
    labels = [str(leaf) for leaf in _leaves(dumped["labels"])]
    words = {
        word
        for label in labels
        for word in re.findall(r"\w+", re.sub(r"\{[^}]*\}", " ", label))
        if len(word) >= 2 and word not in _COMMON_WORDS
    }
    pattern = re.compile(r"\b(?:" + "|".join(sorted(map(re.escape, words))) + r")\b")
    strings = {CLASSIC.typography.family.lower(), CLASSIC.layout.size.lower()}
    numbers: list[float] = []
    for leaf in _leaves(dumped):
        if isinstance(leaf, bool):
            continue
        if isinstance(leaf, int | float) and leaf not in _STRUCTURAL:
            numbers.append(float(leaf))
            numbers.append(round(leaf / 72, 6))  # the inch spelling of a point value
    numbers += [value for size in PAGE_SIZES_PT.values() for value in size]
    for leaf in _leaves(dumped["colors"]):
        if isinstance(leaf, str) and _HEX6.match(leaf):
            numbers.append(int(leaf[1:], 16))  # 0xCCCCCC
            numbers.append(round(int(leaf[1:3], 16) / 255, 6))  # a 0..1 channel, e.g. 0.8
    return strings, pattern, numbers


def _string_finding(value: str, name: str) -> str | None:
    strings, words, _ = _style_literals()
    if any(
        path == name and isinstance(lit, str) and lit in value for path, lit in ALLOWED_LITERALS
    ):
        return None
    folded = value.lower()
    if folded in strings or CLASSIC.typography.family.lower() in folded:
        return f"style literal {value!r}"
    if _HEX_COLOUR.match(value) or folded in _named_colours():
        return f"colour literal {value!r}"
    if words.search(value) or any(part in folded for part in ("route #", "page {", "page %")):
        return f"label text {value!r}"
    return None


def _constant_finding(value: object, name: str, *, structural_slot: bool) -> str | None:
    if isinstance(value, str):
        return _string_finding(value, name)
    if (
        isinstance(value, int | float)
        and not isinstance(value, bool)
        and value not in _STRUCTURAL
        and not structural_slot
        and (name, value) not in ALLOWED_LITERALS
        and any(math.isclose(value, n) for n in _style_literals()[2])
    ):
        return f"style number {value!r}"
    return None


def _import_finding(node: ast.AST) -> str | None:
    if isinstance(node, ast.ImportFrom) and node.module:
        for alias in node.names:
            if f"{node.module}.{alias.name}".startswith(_FORBIDDEN_IMPORTS):
                return f"import {node.module}.{alias.name}"
        if node.module == "reportlab.lib.colors":
            named = {alias.name for alias in node.names} - _NAMED_COLOUR_OK
            return f"named colours {sorted(named)}" if named else None
    if isinstance(node, ast.Import):
        for alias in node.names:
            if alias.name.startswith(_FORBIDDEN_IMPORTS):
                return f"import {alias.name}"
    return None


def _colour_modules(tree: ast.AST) -> set[str]:
    """Names bound to ``reportlab.lib.colors`` in a module (``colors`` itself always counts)."""
    bound = {"colors"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            bound |= {a.asname for a in node.names if a.name == "reportlab.lib.colors" and a.asname}
        elif isinstance(node, ast.ImportFrom) and node.module == "reportlab.lib":
            bound |= {a.asname or a.name for a in node.names if a.name == "colors"}
    return bound


def _structural_slots(tree: ast.AST) -> set[int]:
    """Constants used as ``range()`` arguments or slice bounds: indexes, not style."""
    slots: set[int] = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "range"
        ):
            slots |= {id(arg) for arg in node.args}
        elif isinstance(node, ast.Slice):
            slots |= {id(part) for part in (node.lower, node.upper, node.step) if part}
    return slots


def scan_for_style_literals(source: str, name: str) -> list[str]:
    """Findings in one module (``name`` is its path under ``src/roboviva``).

    Flags constants (f-string fragments included) that spell a ``CLASSIC`` value: the family and
    its variants, page size names, label words, colours as hex, ``0x`` or ReportLab names, numbers
    in points, inches or channel form; imports of ``reportlab.lib.pagesizes``/``units`` in any form;
    and ReportLab named colours. A syntactic scan cannot follow data flow, so deliberate
    obfuscation (``"Route " + "#"``, ``6 * 2.4``, ``float("612")``) is out of reach, and the
    structural numbers 0-4 are exempt.
    """
    tree = ast.parse(source)
    docstrings = {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef)
        and node.body
        and isinstance(node.body[0], ast.Expr)
    }
    slots = _structural_slots(tree)
    colour_modules = _colour_modules(tree)
    findings: list[str] = []
    for node in ast.walk(tree):
        found: str | None = None
        if isinstance(node, ast.Constant):
            if id(node) not in docstrings:
                found = _constant_finding(node.value, name, structural_slot=id(node) in slots)
        elif (
            isinstance(node, ast.Attribute)
            and node.attr not in _NAMED_COLOUR_OK
            and (
                (isinstance(node.value, ast.Name) and node.value.id in colour_modules)
                or ast.unparse(node.value) == "reportlab.lib.colors"
            )
        ):
            found = f"named colour {ast.unparse(node)}"
        else:
            found = _import_finding(node)
        if found:
            findings.append(f"{name}:{getattr(node, 'lineno', 0)}: {found}")
    return findings


class TestLiteralsLiveInClassicOnly:
    """No page, colour or label literal in ``sheet/`` or ``renderers/`` (06 section 3)."""

    def test_no_style_literal_outside_classic(self) -> None:
        offenders: list[str] = []
        for folder in ("sheet", "renderers"):
            for path in sorted((SRC / folder).rglob("*.py")):
                name = path.relative_to(SRC).as_posix()
                offenders += scan_for_style_literals(path.read_text(encoding="utf-8"), name)
        assert offenders == []

    @pytest.mark.parametrize(
        "line",
        [
            "x = 612.0",
            "margins = 14.40",
            'FONT = "Helvetica"',
            'PAGE = "letter"',
            "from reportlab.lib.pagesizes import LETTER",
            "from reportlab.lib.units import inch",
            "import reportlab.lib.pagesizes",
            "m = (0.2, 0.7, 0.25)",
            "w = 162",
            "gap = 10",
            "grid = 0.4",
            "SIZE = 11",
            'heads = ("Go", "At", "On", "For")',
            'unit = "mi"',
            "gray = colors.Color(0.8, 0.8, 0.8)",
            "yellow = colors.yellow",
            "from reportlab.lib.colors import yellow",
            'c = "#ccccccff"',
            'c = "#cccccc"',
            "c = 0xCCCCCC",
            'footer = "Page %d of %d"',
            'footer = "Page {page} of {pages}"',
            'label = f"Route #{rid}"',
            'label = "Route #{id}"',
            'f"{distance:.1f} mi / {climb} ft"',
            'x = "<b>Go</b>"',
            "f'<b><font color=\"{c}\">Go</font></b>'",
            'f"Page {page} of {pages}"',
            'f = "Helvetica-Bold"',
            'f = "Helvetica-Oblique"',
            "from reportlab.lib import pagesizes",
            "from reportlab.lib import units",
            "from reportlab.lib.pagesizes import A4 as paper",
            "import reportlab.lib.colors as rlc\nx = rlc.yellow",
            "from reportlab.lib import colors as c\nx = c.yellow",
            "x = reportlab.lib.colors.yellow",
            'x = toColor("yellow")',
            'x = colors.toColor("gray")',
            'x = HexColor("0xCCCCCC")',
            'x = "#ff0"',
            'x = "red"',
        ],
    )
    def test_the_scan_catches_the_spellings(self, line: str) -> None:
        assert scan_for_style_literals(line, "sheet/x.py") != []

    @pytest.mark.parametrize(
        "line",
        [
            "n = len(rows) + 1",
            "cols = range(4)",
            'key = "for"',
            "h = colors.HexColor(value)",
            "from reportlab.lib.colors import HexColor",
            'name = "pdf"',
            '"""Docstring mentioning Route # and 612."""',
            "xs = list(range(10))",
            "head = rows[:11]",
            'msg = "unknown source"',
            "import reportlab.lib.colors as rlc\nx = rlc.HexColor(value)",
        ],
    )
    def test_the_scan_leaves_structure_alone(self, line: str) -> None:
        assert scan_for_style_literals(line, "sheet/x.py") == []

    def test_an_allow_listed_literal_passes_only_in_its_file(self) -> None:
        assert scan_for_style_literals('F = "Helvetica"', "renderers/pdf/fonts.py") == []
        assert scan_for_style_literals('F = "Helvetica-Bold"', "renderers/pdf/fonts.py") == []
        assert scan_for_style_literals('F = "Helvetica"', "renderers/pdf/other.py") != []


@pytest.mark.usefixtures("no_builtins")
class TestRegistry:
    def test_a_registry_starts_empty_without_built_ins(self) -> None:
        assert TemplateRegistry.default().ids() == []

    def test_register_and_get(self) -> None:
        registry = TemplateRegistry.default()
        fake = FakeTemplate()
        registry.register(fake)
        assert registry.get("fake-a4") is fake
        assert registry.ids() == ["fake-a4"]

    def test_unknown_id_is_invalid_request_naming_the_available_ids(self) -> None:
        registry = TemplateRegistry.default()
        registry.register(FakeTemplate())
        with pytest.raises(InvalidRequest) as caught:
            registry.get("nope")
        assert caught.value.message == "unknown template 'nope'; available: fake-a4"

    def test_duplicate_register_is_rejected(self) -> None:
        registry = TemplateRegistry.default()
        registry.register(FakeTemplate())
        with pytest.raises(ConfigurationError, match="already registered"):
            registry.register(FakeTemplate(version="2"))

    def test_builtin_specs_are_read_at_call_time(self, monkeypatch: pytest.MonkeyPatch) -> None:
        registry = TemplateRegistry.default()
        monkeypatch.setitem(registry_module._BUILTIN, "fake-a4", "roboviva_testing.fakes:FAKE_A4")
        assert registry.ids() == ["fake-a4"]
        assert registry.get("fake-a4") == FakeTemplate()
        assert registry.get("fake-a4") is registry.get("fake-a4")  # loaded once

    def test_a_builtin_id_cannot_be_registered_again(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setitem(registry_module._BUILTIN, "classic", "roboviva_testing.fakes:FAKE_A4")
        with pytest.raises(ConfigurationError, match="already registered"):
            TemplateRegistry.default().register(FakeTemplate(id="classic"))

    @pytest.mark.parametrize(
        "spec",
        [
            "roboviva_testing.fakes:NOPE",  # no such attribute
            "roboviva_testing.nope:X",  # no such module
            "roboviva_testing.fakes:PDF_STUB",  # not a Template
            "roboviva_testing.fakes:FAKE_A4",  # a Template whose id differs from the key
        ],
    )
    def test_a_bad_spec_is_a_configuration_error(
        self, spec: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setitem(registry_module._BUILTIN, "other", spec)
        with pytest.raises(ConfigurationError, match="template 'other'"):
            TemplateRegistry.default().get("other")

    def test_registries_are_independent(self) -> None:
        one, two = TemplateRegistry.default(), TemplateRegistry.default()
        one.register(FakeTemplate())
        assert two.ids() == []


_HEX = st.from_regex(r"#[0-9A-F]{6}", fullmatch=True)
_SIZE = st.floats(min_value=-1, max_value=60, allow_nan=False)
_WIDTH = st.one_of(st.none(), st.floats(min_value=-1, max_value=700, allow_nan=False))
_FINITE_OR_NOT = st.one_of(
    st.floats(),  # includes nan, inf and negatives
    st.sampled_from([0.0, 1.25, 4.0]),
)
_PLACEHOLDERS = st.sampled_from(
    ["{page}", "{pages}", "{id}", "{x}", "{", "}", "{{", "}}", "{id:d}", "{page!r}", "{}", " ", "a"]
)
_TEXT = st.lists(_PLACEHOLDERS, max_size=5).map("".join)
_MARGIN = st.floats(min_value=0, max_value=900, allow_nan=False)


def page_height_fits(template: Template) -> bool:
    margins = template.layout.margins
    return PAGE_SIZES_PT[template.layout.size][1] - margins.top - margins.bottom > 0


@st.composite
def _template_parameters(draw: st.DrawFn) -> dict[str, Any]:
    """Template parameters that may or may not be valid, as a plain dict."""
    base = FakeTemplate().model_dump()
    base["typography"] |= {
        "body_size": draw(_SIZE),
        "header_size": draw(_SIZE),
        "footer_size": draw(_SIZE),
        "symbol_scale": draw(_FINITE_OR_NOT),
    }
    base["colors"] |= {
        "head_background": draw(_HEX),
        "grid": draw(_HEX),
        "gray_row": draw(_HEX),
        "yellow_row": draw(_HEX),
        "head_text": draw(_HEX),
    }
    columns = draw(st.integers(0, 4))
    base["layout"] |= {
        "margins": {k: draw(_MARGIN) for k in ("left", "right", "top", "bottom")},
        "grid_width": draw(_FINITE_OR_NOT),
        "repeat_rows": draw(st.integers(-1, 3)),
        "columns": columns,
        "column_gap": draw(st.floats(min_value=0, max_value=50, allow_nan=False)),
        "printer_friendly": draw(st.booleans()),
        "size": draw(st.sampled_from(["letter", "a4"])),
        "table_columns": tuple(
            {"align": "LEFT", "width": draw(_WIDTH), "wrap": draw(st.booleans())} for _ in range(4)
        ),
    }
    if draw(st.booleans()):
        base["colors"]["printer"] = None
    base["density"] |= {
        "row_padding": draw(_FINITE_OR_NOT),
        "column_padding": draw(_FINITE_OR_NOT),
    }
    base["labels"] |= {
        "footer": draw(_TEXT),
        "route_number": draw(_TEXT),
        "column_heads": tuple(draw(st.text(max_size=4)) for _ in range(4)),
        "distance_unit": draw(st.text(max_size=3)),
        "climb_unit": draw(st.text(max_size=3)),
    }
    return base


@settings(max_examples=150)
@given(_template_parameters())
def test_every_accepted_template_is_coherent_and_every_other_fails_at_construction(
    parameters: dict[str, Any],
) -> None:
    try:
        template = Template.model_validate(parameters)
    except ValidationError:
        return  # rejected at construction, never later
    layout = template.layout
    assert template.labels.footer.format(page=1, pages=2)  # never raises once accepted
    template.labels.route_number.format(id=7)
    assert "{page}" in template.labels.footer
    assert "{pages}" in template.labels.footer
    assert not layout.printer_friendly or template.colors.printer is not None
    typography = template.typography
    assert min(typography.body_size, typography.header_size, typography.footer_size) > 0
    assert page_height_fits(template)
    page_width = PAGE_SIZES_PT[layout.size][0]
    margins = layout.margins
    frame = (
        page_width - margins.left - margins.right - (layout.columns - 1) * layout.column_gap
    ) / layout.columns
    padding = 2 * template.density.column_padding * len(layout.table_columns)
    assert sum(c.width or 0 for c in layout.table_columns) + padding <= frame
    for route in (sample_route(), sample_route(name=None), sample_route(None, name=None)):
        sheet = build_sheet(route, template)
        assert sheet.template == template
    assert Template.model_validate(template.model_dump(mode="json")) == template
    # 02 section 11.2: a template that validates renders; it never fails in the middle of a request
    for route in (sample_route(), sample_route(name=None)):
        data = PdfRenderer().render(build_sheet(route, template))
        assert data.startswith(b"%PDF-")


@st.composite
def _near_the_limit(draw: st.DrawFn) -> dict[str, Any]:
    """Templates built to sit on both sides of the validity boundary: wide margins, wide fixed
    columns, big padding, large type, several columns and tall paddings."""
    base = CLASSIC.model_dump()
    size = draw(st.floats(min_value=4, max_value=40))
    base["typography"] |= {"body_size": size, "header_size": size, "footer_size": size}
    base["layout"] |= {
        "size": draw(st.sampled_from(["letter", "a4"])),
        "columns": draw(st.integers(1, 4)),
        "column_gap": draw(st.floats(min_value=0, max_value=60)),
        "margins": {
            k: draw(st.floats(min_value=0, max_value=400))
            for k in ("left", "right", "top", "bottom")
        },
        "table_columns": tuple(
            {
                "align": "LEFT",
                "width": draw(st.one_of(st.none(), st.floats(1, 300))),
                "wrap": draw(st.booleans()),
            }
            for _ in range(4)
        ),
    }
    base["density"] |= {
        "row_padding": draw(st.floats(min_value=0, max_value=40)),
        "column_padding": draw(st.floats(min_value=0, max_value=60)),
    }
    return base


@settings(max_examples=300, deadline=None)
@given(_near_the_limit())
def test_a_template_that_validates_renders_a_minimal_sheet(parameters: dict[str, Any]) -> None:
    """02 section 11.2: validation is the only gate; nothing an accepted template says can make
    a render fail (checked on the boundary, where the padding and the margins matter)."""
    try:
        template = Template.model_validate(parameters)
    except ValidationError:
        return
    for route in (sample_route(), sample_route(name=None), sample_route(None, name=None)):
        assert PdfRenderer().render(build_sheet(route, template)).startswith(b"%PDF-")


class TestValidMeansRenderable:
    """02 section 11.2: the boundary of the validator is the boundary of the renderer."""

    @staticmethod
    def _classic_with(margin: float | None = None, **density: float) -> dict[str, Any]:
        data = CLASSIC.model_dump()
        if margin is not None:
            data["layout"]["margins"] |= {"left": margin, "right": margin}
        data["density"] |= density
        return data

    @pytest.mark.parametrize("margin", [0.0, 14.4, 54.0, 60.0, 66.0])
    def test_margins_that_leave_room_validate_and_render(self, margin: float) -> None:
        template = Template.model_validate(self._classic_with(margin))
        data = PdfRenderer().render(build_sheet(sample_route(), template))
        assert data.startswith(b"%PDF-")

    @pytest.mark.parametrize("margin", [68.0, 72.0, 90.0, 300.0])
    def test_margins_that_leave_no_room_fail_at_construction(self, margin: float) -> None:
        with pytest.raises(ValidationError, match="do not fit in one frame"):
            Template.model_validate(self._classic_with(margin))

    def test_the_padding_counts_toward_the_width(self) -> None:
        Template.model_validate(self._classic_with(column_padding=6.0))
        with pytest.raises(ValidationError, match="do not fit in one frame"):
            Template.model_validate(self._classic_with(column_padding=60.0))

    def test_the_padding_counts_toward_the_height(self) -> None:
        template = Template.model_validate(self._classic_with(row_padding=100.0))
        assert PdfRenderer().render(build_sheet(sample_route(), template)).startswith(b"%PDF-")
        with pytest.raises(ValidationError, match="no room for a table row"):
            Template.model_validate(self._classic_with(row_padding=200.0))
