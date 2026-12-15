# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Fakes that plug into the core through its public interfaces (06 section 5).

They prove the extension points: a new provider, template or renderer is one module registered
through the public registries, with no core change.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import ClassVar

from roboviva.contract import SourceRef
from roboviva.errors import InvalidSource, RenderFailed
from roboviva.events import Event, Stage
from roboviva.model import Color, Entry, Route
from roboviva.providers.base import Access, FetchContext, Fetched, FetchOutcome, NotModified
from roboviva.sheet.model import CueSheet
from roboviva.templates.base import (
    ColorScheme,
    ColumnLayout,
    Density,
    Labels,
    Margins,
    PageLayout,
    PrinterPalette,
    Template,
    Typography,
)

__all__ = [
    "FAKE_A4",
    "CountingRenderer",
    "CrashingRenderer",
    "FailingRenderer",
    "FakeClock",
    "FakeProvider",
    "FakeRenderer",
    "FakeTemplate",
    "LocalFakeProvider",
    "sample_route",
]

PDF_STUB = b"%PDF-1.4 stub\n%%EOF\n"  # the oracle's exact 20-byte stub


class FakeClock:
    """A callable epoch clock that only moves when told to."""

    def __init__(self, start: float = 1_700_000_000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        """Move the clock forward."""
        self.now += seconds


def sample_route(route_id: int | None = 1, *, name: str | None = "Sample route") -> Route:
    """A small valid route: a start, one turn and an end."""
    entries = (
        Entry(instruction="", description="Start of route", absolute_distance=0.0,
              for_distance=1.25, color=Color.GRAY),
        Entry(instruction="L", description="Main St.", absolute_distance=1.25,
              note="watch the gravel", for_distance=1.25),
        Entry(instruction="", description="End of route", absolute_distance=2.5,
              color=Color.GRAY),
    )  # fmt: skip
    return Route(entries=entries, length_mi=2.5, id=route_id, name=name, elevation_gain_ft=120.0)


class FakeProvider:
    """Claims ``fake:<n>``; fetches a scripted route and honours the validator."""

    name: ClassVar[str] = "fake"
    label: ClassVar[str] = "Fake"
    access: ClassVar[Access] = Access.REMOTE
    hint: ClassVar[str] = "a fake route"
    hints: ClassVar[tuple[str, ...]] = ("a fake route",)
    prefix: ClassVar[str] = "fake"

    def __init__(
        self,
        routes: Mapping[str, Route] | None = None,
        *,
        validator: str = "v1",
    ) -> None:
        self.routes = dict(routes or {})
        self.validator = validator  # the "upstream" validator; assign to change it
        self.fetches: list[str | None] = []  # the validator each fetch was given

    def match(self, source: str) -> SourceRef | None:
        """Claim ``<prefix>:<digits>``; ``<prefix>:<anything else>`` is invalid."""
        head, sep, tail = source.partition(":")
        if not sep or head != self.prefix:
            return None
        if re.fullmatch(r"\d{1,12}", tail) is None:
            raise InvalidSource(f"fake route ids are positive numbers, got '{tail[:20]}'")
        return SourceRef(provider=self.name, key=tail, display=f"{self.label} route {tail}")

    def fetch(self, ref: SourceRef, *, validator: str | None, ctx: FetchContext) -> FetchOutcome:
        """Count the fetch; unchanged validator means ``NotModified``."""
        self.fetches.append(validator)
        source = f"{ref.provider}/{ref.key}"
        ctx.emit(Event(stage=Stage.FETCH_START, source=source))
        if validator and validator == self.validator:
            ctx.emit(
                Event(stage=Stage.NOT_MODIFIED, source=source, detail={"validator": validator})
            )
            return NotModified(validator=validator)
        route = self.routes.get(ref.key) or sample_route(int(ref.key))
        ctx.emit(
            Event(
                stage=Stage.FETCH_DONE,
                source=source,
                detail={"status": 200, "validator": self.validator, "seconds": 0.0},
            )
        )
        return Fetched(route=route, validator=self.validator)


class LocalFakeProvider(FakeProvider):
    """Claims ``local:<n>`` and touches the "local machine": proves the local-source gate."""

    name: ClassVar[str] = "localfake"
    label: ClassVar[str] = "LocalFake"
    access: ClassVar[Access] = Access.LOCAL
    hint: ClassVar[str] = "a local fake file"
    hints: ClassVar[tuple[str, ...]] = ("a local fake file",)
    prefix: ClassVar[str] = "local"


def FakeTemplate(
    *,
    id: str = "fake-a4",
    version: str = "1",
    medium: str = "pdf",
) -> Template:
    """A valid template unlike ``classic`` in every way: A4, one column, printer-friendly, compact,
    9 pt, labels in another language, no notes.
    """
    return Template(
        id=id,
        version=version,
        title="Fake A4 single column",
        medium=medium,
        typography=Typography(
            family="Helvetica", body_size=9, header_size=8, footer_size=7,
            header_italic=False, footer_italic=False, symbol_scale=1.5,
        ),
        colors=ColorScheme(
            head_background="#000000", head_text="#FFFFFF", grid="#000000",
            gray_row="#CCCCCC", yellow_row="#FFFF00",
            printer=PrinterPalette(
                head_background="#333333", head_text="#FFFFFF", gray_row="#EEEEEE",
                yellow_row="#DDDDDD", grid="#666666",
            ),
        ),
        layout=PageLayout(
            size="a4", margins=Margins(left=36, right=36, top=54, bottom=36), columns=1,
            column_gap=0, printer_friendly=True, table_align="LEFT",
            table_columns=(
                ColumnLayout(align="CENTER", width=None, wrap=False),
                ColumnLayout(align="LEFT", width=28.8, wrap=True),
                ColumnLayout(align="LEFT", width=240, wrap=True),
                ColumnLayout(align="LEFT", width=None, wrap=False),
            ),
            grid_width=0.25, repeat_rows=1,
        ),
        density=Density(
            level="compact", row_padding=2.0, column_padding=3.0, show_notes=False,
            show_elevation=False,
        ),
        labels=Labels(
            column_heads=("Tour", "Bei", "Auf", "Fur"),
            footer="Seite {page} von {pages}",
            route_number="Tour #{id}",
            distance_unit="km",
            climb_unit="m",
        ),
    )  # fmt: skip


# Module attributes, so registry specs like "roboviva_testing.fakes:FAKE_A4" work.
FAKE_A4 = FakeTemplate()


class FakeRenderer:
    """Medium ``txt``: the header lines and one text line per row (Go, At, On, For)."""

    name: ClassVar[str] = "txt"
    content_type: ClassVar[str] = "text/plain; charset=utf-8"
    extension: ClassVar[str] = "txt"
    revision: ClassVar[str] = "1"

    def render(self, sheet: CueSheet) -> bytes:
        """The sheet as UTF-8 text."""
        header = sheet.header
        rows = (" | ".join((r.go, r.at, r.on, r.for_)) for r in sheet.table.rows)
        lines = [header.left or "", header.right, *rows]
        return "\n".join(lines).encode("utf-8")


class CountingRenderer:
    """Medium ``pdf``: counts calls; wraps a renderer, else returns the oracle's stub bytes."""

    name: ClassVar[str] = "pdf"
    content_type: ClassVar[str] = "application/pdf"
    extension: ClassVar[str] = "pdf"
    revision: ClassVar[str] = "1"

    def __init__(self, inner: FakeRenderer | None = None) -> None:
        self.inner = inner
        self.calls = 0

    def render(self, sheet: CueSheet) -> bytes:
        """Count the call, then render."""
        self.calls += 1
        return PDF_STUB if self.inner is None else self.inner.render(sheet)


class FailingRenderer:
    """Medium ``pdf``: always raises ``RenderFailed`` (plain class: registry specs take no args)."""

    name: ClassVar[str] = "pdf"
    content_type: ClassVar[str] = "application/pdf"
    extension: ClassVar[str] = "pdf"
    revision: ClassVar[str] = "1"

    def render(self, sheet: CueSheet) -> bytes:
        """Always fail."""
        raise RenderFailed("could not make the PDF for this route; please report it")


class CrashingRenderer:
    """Medium ``pdf``: always raises ``RuntimeError`` (the internal-error tests)."""

    name: ClassVar[str] = "pdf"
    content_type: ClassVar[str] = "application/pdf"
    extension: ClassVar[str] = "pdf"
    revision: ClassVar[str] = "1"

    def render(self, sheet: CueSheet) -> bytes:
        """Always crash."""
        raise RuntimeError("boom")
