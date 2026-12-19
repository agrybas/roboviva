# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The template models: typography, colours, layout, density, labels and the target medium.

A template is plain frozen data validated on construction (02 section 11.2); a malformed one
fails when it is created, never in the middle of a request. There is no subclassing and no
behaviour to override: behaviour that differs by medium belongs to the renderer.
"""

import string
from collections.abc import Mapping
from types import MappingProxyType
from typing import Annotated, Literal, Self

from pydantic import Field, StringConstraints, model_validator

from roboviva._base import Model
from roboviva.model.enums import Color

__all__ = [
    "MIN_AUTO_TEXT_WIDTH",
    "MIN_CELL_HEIGHT",
    "PAGE_SIZES_PT",
    "ColorScheme",
    "ColumnLayout",
    "Density",
    "HexColor",
    "Labels",
    "Margins",
    "PageLayout",
    "PageSizeName",
    "PrinterPalette",
    "Template",
    "Typography",
]

HexColor = Annotated[str, StringConstraints(pattern=r"^#[0-9A-F]{6}$")]
PageSizeName = Literal["letter", "a4"]
Align = Literal["LEFT", "CENTER", "RIGHT"]
PAGE_SIZES_PT: Mapping[PageSizeName, tuple[float, float]] = MappingProxyType(
    {"letter": (612.0, 792.0), "a4": (595.2756, 841.8898)}
)
MIN_CELL_HEIGHT = 1.0  # pt a head row and a body row must each be left with after the padding
MIN_AUTO_TEXT_WIDTH = 1.0  # pt of text an auto column must be left with after the fixed ones
NonEmptyStr = Annotated[str, StringConstraints(min_length=1)]
TemplateId = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{0,31}$")]


class Typography(Model):
    """Font and sizes."""

    family: NonEmptyStr  # logical family; the renderer resolves it ("Helvetica" -> Liberation Sans)
    body_size: float = Field(gt=0, allow_inf_nan=False)  # pt
    header_size: float = Field(gt=0, allow_inf_nan=False)
    footer_size: float = Field(gt=0, allow_inf_nan=False)
    header_italic: bool = True  # content markup choice, applied by the builder
    footer_italic: bool = True
    symbol_scale: float = Field(
        default=1.25, gt=0, allow_inf_nan=False
    )  # glyph size relative to body_size (renderer)


class PrinterPalette(Model):
    """Used instead of ``ColorScheme``'s fields when ``layout.printer_friendly`` is true."""

    head_background: HexColor
    head_text: HexColor
    gray_row: HexColor
    yellow_row: HexColor
    grid: HexColor


class ColorScheme(Model):
    """Head, grid and row colours, with an optional printer-friendly palette."""

    head_background: HexColor
    head_text: HexColor
    grid: HexColor
    gray_row: HexColor
    yellow_row: HexColor
    printer: PrinterPalette | None = None

    def palette(self, *, printer: bool) -> "ColorScheme | PrinterPalette":
        """The colours in force: the printer palette when asked for and present, else these."""
        return self.printer if printer and self.printer is not None else self

    def row_background(self, color: Color, *, printer: bool) -> HexColor | None:
        """The background of a row of this colour; ``None`` for ``Color.NONE``."""
        palette = self.palette(printer=printer)
        match color:
            case Color.GRAY:
                return palette.gray_row
            case Color.YELLOW:
                return palette.yellow_row
            case _:
                return None


class Margins(Model):
    """Page margins in points."""

    left: float = Field(ge=0, allow_inf_nan=False)
    right: float = Field(ge=0, allow_inf_nan=False)
    top: float = Field(ge=0, allow_inf_nan=False)
    bottom: float = Field(ge=0, allow_inf_nan=False)


class ColumnLayout(Model):
    """One table column; ``width`` None means auto."""

    align: Align
    width: float | None = Field(gt=0, allow_inf_nan=False)
    wrap: bool


class PageLayout(Model):
    """Page size, margins, columns and table geometry."""

    size: PageSizeName
    margins: Margins
    columns: int = Field(ge=1)  # text columns (frames) per page
    column_gap: float = Field(ge=0, allow_inf_nan=False)  # pt between frames (read by the renderer)
    printer_friendly: bool  # true: the builder uses colors.printer, which must then be present
    table_align: Align
    table_columns: tuple[ColumnLayout, ColumnLayout, ColumnLayout, ColumnLayout]  # Go, At, On, For
    grid_width: float = Field(ge=0, allow_inf_nan=False)
    repeat_rows: int = Field(default=1, ge=0)


class Density(Model):
    """How much information a row carries."""

    level: Literal["compact", "normal", "relaxed"]
    row_padding: float = Field(
        ge=0, allow_inf_nan=False
    )  # pt of cell padding above and below the text (read by the renderer)
    column_padding: float = Field(
        ge=0, allow_inf_nan=False
    )  # pt of cell padding left and right of the text (read by the renderer)
    show_notes: bool = True  # false: the italic second line is omitted from the On cell
    show_elevation: bool = True  # false: the climb figure is omitted from the header


def _fields(text: str, what: str) -> list[str]:
    """The replacement fields of a format string; anything but a bare name is an error."""
    names: list[str] = []
    try:
        parsed = list(string.Formatter().parse(text))
    except ValueError as exc:
        raise ValueError(f"{what} is not a valid format string: {exc}") from exc
    for _, name, spec, conversion in parsed:
        if name is None:
            continue
        if spec or conversion is not None:
            raise ValueError(f"{what} may not use a format spec or conversion in '{{{name}}}'")
        names.append(name)
    return names


class Labels(Model):
    """The wording of a sheet.

    Labels are plain text, not markup: the builder escapes them like rider text, so ``&`` and
    ``<`` print as themselves and ``>`` prints as the arrow.
    """

    column_heads: tuple[str, str, str, str]  # ("Go", "At", "On", "For")
    footer: str  # must contain "{page}" and "{pages}"
    route_number: str  # "Route #{id}"
    distance_unit: str  # "mi"
    climb_unit: str  # "ft"

    @model_validator(mode="after")
    def _placeholders(self) -> Self:
        """Only the documented fields: ``{id}`` in the route number, ``{page}``/``{pages}``."""
        footer = _fields(self.footer, "labels.footer")
        route = _fields(self.route_number, "labels.route_number")
        if sorted(set(footer)) != ["page", "pages"]:
            raise ValueError("labels.footer must use {page} and {pages}, and no other field")
        if set(route) - {"id"}:
            raise ValueError("labels.route_number may only use the field {id}")
        return self


class Template(Model):
    """How a cue sheet is laid out and presented, and which medium it targets."""

    id: TemplateId  # the registry key and the artifact-key segment
    version: NonEmptyStr  # bumped with ANY change to the parameters; part of the cache fingerprint
    title: NonEmptyStr  # human name for future pickers
    medium: NonEmptyStr  # renderer name this template targets ("pdf")
    typography: Typography
    colors: ColorScheme
    layout: PageLayout
    density: Density
    labels: Labels

    @model_validator(mode="after")
    def _coherent(self) -> Self:
        layout = self.layout
        if layout.printer_friendly and self.colors.printer is None:
            raise ValueError("a printer-friendly template needs colors.printer")
        page_width, page_height = PAGE_SIZES_PT[layout.size]
        margins = layout.margins
        if page_height - margins.top - margins.bottom <= 0:
            raise ValueError("the top and bottom margins leave no room on the page")
        frame = (
            page_width - margins.left - margins.right - (layout.columns - 1) * layout.column_gap
        ) / layout.columns
        # A column's width is its text width; every cell adds the padding on both sides, and an
        # auto column needs a little text width of its own. A template that passes here renders.
        fixed = sum(c.width for c in layout.table_columns if c.width is not None)
        auto = sum(1 for c in layout.table_columns if c.width is None)
        needed = fixed + 2 * self.density.column_padding * len(layout.table_columns)
        needed += MIN_AUTO_TEXT_WIDTH * auto
        # vertically a head row and a body row must each have MIN_CELL_HEIGHT left after the padding
        room = page_height - margins.top - margins.bottom - 4 * self.density.row_padding - 1
        if room < 2 * MIN_CELL_HEIGHT:
            raise ValueError("the margins and the row padding leave no room for a table row")
        if frame <= 0 or needed > frame:
            raise ValueError(
                "the column widths and cell padding do not fit in one frame of the page"
            )
        return self
