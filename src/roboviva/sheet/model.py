# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The cue sheet: what a renderer is handed (02 section 5.3).

``model_dump(mode="json")`` has exactly the key set and nested shapes of the harness contract
(``harness/tests/cuesheet.py``): ``{page, font, header, footer, table}``, the row key ``for``
coming from the alias. Every text field is ``Markup``, validated on construction, so a builder bug
that emitted a disallowed tag fails closed instead of reaching a renderer.

This module must not declare ``__lazy_modules__`` (annotations force reification).
"""

from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from roboviva._base import Model
from roboviva.sheet.markup import Markup
from roboviva.templates.base import HexColor, Margins, Template

__all__ = [
    "ColumnSpec",
    "CueRow",
    "CueSheet",
    "FontSpec",
    "FooterSpec",
    "GridSpec",
    "HeadRow",
    "HeaderSpec",
    "Markup",
    "PageSpec",
    "TableSpec",
]

Align = Literal["LEFT", "CENTER", "RIGHT"]
# What is printed, as legacy "%5.1f" printed it: a number with one decimal.
Distance = Annotated[str, StringConstraints(pattern=r"^-?\d+\.\d$")]
OptionalDistance = Annotated[str, StringConstraints(pattern=r"^(-?\d+\.\d)?$")]


class CueRow(Model):
    """One cue: the background and the four cells."""

    background: HexColor | None
    go: Markup
    at: Distance
    on: Markup
    for_: OptionalDistance = Field(alias="for")  # "" when there is no distance to the next cue


class HeadRow(Model):
    """The table head, repeated on every page."""

    background: HexColor
    cells: tuple[Markup, Markup, Markup, Markup]


class ColumnSpec(Model):
    """One table column; ``width`` None means auto."""

    align: Align
    width: float | None
    wrap: bool


class GridSpec(Model):
    """The table rules."""

    width: float
    color: HexColor


class TableSpec(Model):
    """The table: geometry, head and rows."""

    align: Align
    columns: tuple[ColumnSpec, ...]
    grid: GridSpec
    repeat_rows: int
    head: HeadRow
    rows: tuple[CueRow, ...]


class PageSpec(Model):
    """Page size and margins in points, and the text columns (frames) per page."""

    size: tuple[float, float]
    margins: Margins
    columns: int


class FontSpec(Model):
    """The logical body font family and size; the renderer resolves the family."""

    name: str
    size: float


class HeaderSpec(Model):
    """The running header: ``left`` is absent for an unnamed route."""

    left: Markup | None
    right: Markup
    size: float


class FooterSpec(Model):
    """The running footer; ``center`` holds the page-number placeholders."""

    center: Markup
    size: float


class CueSheet(Model):
    """The medium-independent intermediate a renderer consumes."""

    page: PageSpec
    font: FontSpec
    header: HeaderSpec
    footer: FooterSpec
    table: TableSpec
    template: Template = Field(exclude=True)  # presentation parameters (02 11.5); not in the dump
    # The plain route name (or number) for the document title: text, never markup; not in the dump
    title: str = Field(default="", exclude=True)
