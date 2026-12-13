# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The template models: typography, colours, layout, density, labels and the target medium.

A template is plain frozen data validated on construction (02 section 11.2); a malformed one
fails when it is created, never in the middle of a request. There is no subclassing and no
behaviour to override: behaviour that differs by medium belongs to the renderer.
"""

from collections.abc import Mapping
from types import MappingProxyType
from typing import Annotated, Literal, Self

from pydantic import Field, StringConstraints, model_validator

from roboviva._base import Model
from roboviva.model.enums import Color

__all__ = [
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
TemplateId = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{0,31}$")]


class Typography(Model):
    """Font and sizes."""

    family: str  # logical family; the renderer resolves it ("Helvetica" -> bundled Liberation Sans)
    body_size: float = Field(gt=0)  # pt
    header_size: float = Field(gt=0)
    footer_size: float = Field(gt=0)
    header_italic: bool = True  # content markup choice, applied by the builder
    footer_italic: bool = True
    symbol_scale: float = Field(default=1.25, gt=0)  # glyph size relative to body_size (renderer)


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

    def row_background(self, color: Color, *, printer: bool) -> HexColor | None:
        """The background of a row of this colour; ``None`` for ``Color.NONE``."""
        palette: ColorScheme | PrinterPalette = (
            self.printer if printer and self.printer is not None else self
        )
        match color:
            case Color.GRAY:
                return palette.gray_row
            case Color.YELLOW:
                return palette.yellow_row
            case _:
                return None


class Margins(Model):
    """Page margins in points."""

    left: float = Field(ge=0)
    right: float = Field(ge=0)
    top: float = Field(ge=0)
    bottom: float = Field(ge=0)


class ColumnLayout(Model):
    """One table column; ``width`` None means auto."""

    align: Align
    width: float | None = Field(gt=0)
    wrap: bool


class PageLayout(Model):
    """Page size, margins, columns and table geometry."""

    size: PageSizeName
    margins: Margins
    columns: int = Field(ge=1)  # text columns (frames) per page
    column_gap: float = Field(ge=0)  # pt between frames (read by the renderer)
    printer_friendly: bool  # true: the builder uses colors.printer, which must then be present
    table_align: Align
    table_columns: tuple[ColumnLayout, ColumnLayout, ColumnLayout, ColumnLayout]  # Go, At, On, For
    grid_width: float = Field(ge=0)
    repeat_rows: int = Field(default=1, ge=0)


class Density(Model):
    """How much information a row carries."""

    level: Literal["compact", "normal", "relaxed"]
    row_padding: float = Field(ge=0)  # pt of cell padding (read by the renderer)
    show_notes: bool = True  # false: the italic second line is omitted from the On cell
    show_elevation: bool = True  # false: the climb figure is omitted from the header


class Labels(Model):
    """The wording of a sheet."""

    column_heads: tuple[str, str, str, str]  # ("Go", "At", "On", "For")
    footer: str  # must contain "{page}" and "{pages}"
    route_number: str  # "Route #{id}"
    distance_unit: str  # "mi"
    climb_unit: str  # "ft"


class Template(Model):
    """How a cue sheet is laid out and presented, and which medium it targets."""

    id: TemplateId  # the registry key and the artifact-key segment
    version: str  # bumped with ANY change to the parameters; part of the cache fingerprint
    title: str  # human name for future pickers
    medium: str  # renderer name this template targets ("pdf")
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
        for placeholder in ("{page}", "{pages}"):
            if placeholder not in self.labels.footer:
                raise ValueError(f"labels.footer must contain {placeholder}")
        page_width = PAGE_SIZES_PT[layout.size][0]
        margins = layout.margins
        frame = (
            page_width - margins.left - margins.right - (layout.columns - 1) * layout.column_gap
        ) / layout.columns
        fixed = sum(c.width for c in layout.table_columns if c.width is not None)
        if frame <= 0 or fixed > frame:
            raise ValueError("the fixed column widths do not fit in one frame of the page")
        return self
