# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The ReportLab layout (02 section 5.6). Importing this module imports ReportLab.

Every pinned value is read from the ``CueSheet`` (page, margins, font, sizes, columns, grid,
head and row backgrounds); every unpinned presentation value is read from ``sheet.template``
(``layout.column_gap``, ``density.row_padding`` (above and below the text),
``density.column_padding`` (left and right) and ``typography.symbol_scale``). The constants here
are algorithmic only: the line height ratio and the clamps.

Column widths: a column's ``width`` is the width of its *text*, like LaTeX ``p{...}``; the table
cell is that plus ``column_padding`` on both sides. An ``auto`` column takes the width of its
widest cell (the longest unbreakable word if the column wraps, the whole line if it does not)
plus the padding, and every column is then scaled down if the row would not fit the frame.
"""

import io
import re
import unicodedata
from typing import Any, Literal

from reportlab.lib.colors import HexColor
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    BaseDocTemplate,
    Frame,
    KeepInFrame,
    PageTemplate,
    Paragraph,
    Table,
    TableStyle,
)

from roboviva.renderers.pdf.fonts import ensure_fonts, resolve_family
from roboviva.renderers.pdf.markup import to_reportlab
from roboviva.sheet.model import ColumnSpec, CueSheet

__all__ = ["prepare", "render"]

LEADING = 1.2  # line height as a multiple of the font size
_UNBOUNDED = 1e9  # a width no line reaches: the natural width of a line
_SLACK = 0.01  # pt added to a measured width so float rounding cannot wrap its own text
_ALIGN: dict[str, Literal[0, 1, 2]] = {"LEFT": TA_LEFT, "CENTER": TA_CENTER, "RIGHT": TA_RIGHT}
_FOOTER_FIELD = re.compile(r"\{\{|\}\}|\{pages\}|\{page\}")


def prepare() -> None:
    """Register the fonts now (``preload``); ``render`` does it on first use otherwise."""
    ensure_fonts()


def _style(name: str, family: str, size: float, align: str) -> ParagraphStyle:
    return ParagraphStyle(
        name, fontName=family, fontSize=size, leading=size * LEADING, alignment=_ALIGN[align]
    )


def _footer_text(markup: str, page: int, pages: int) -> str:
    """Fill ``{page}`` and ``{pages}`` (and the ``{{``/``}}`` escapes) of the footer markup."""
    values = {"{{": "{", "}}": "}", "{page}": str(page), "{pages}": str(pages)}
    return _FOOTER_FIELD.sub(lambda match: values[match[0]], markup)


def _plain(text: str) -> str:
    """Text for the document info: no control characters, no unpaired surrogates."""
    return "".join(c for c in text if unicodedata.category(c) not in ("Cc", "Cs"))


def _natural_width(paragraph: Paragraph) -> float:
    paragraph.wrap(_UNBOUNDED, _UNBOUNDED)
    return float(max(paragraph.getActualLineWidths0(), default=0.0))


def _column_widths(
    columns: tuple[ColumnSpec, ...], cells: list[list[Paragraph]], padding: float, frame: float
) -> list[float]:
    """The width of each table column, padding included, fitted to the frame."""
    widths: list[float] = []
    for index, column in enumerate(columns):
        if column.width is not None:
            widths.append(column.width + 2 * padding)
        elif column.wrap:
            widths.append(max(float(row[index].minWidth()) for row in cells) + _SLACK + 2 * padding)
        else:
            widths.append(max(_natural_width(row[index]) for row in cells) + _SLACK + 2 * padding)
    total = sum(widths)
    if total <= frame:
        return widths
    auto = [column.width is None for column in columns]
    fixed = sum(width for width, is_auto in zip(widths, auto, strict=True) if not is_auto)
    flexible = total - fixed
    if frame > fixed and flexible > 0:  # shrink the auto columns first
        scale = (frame - fixed) / flexible
        return [w * scale if a else w for w, a in zip(widths, auto, strict=True)]
    return [width * frame / total for width in widths]  # even the fixed ones do not fit


def _fit_cell(paragraph: Paragraph, width: float, height: float) -> Paragraph | KeepInFrame:
    """The cell itself, or, if it is taller than a frame, shrunk to fit (so layout never fails)."""
    _, needed = paragraph.wrap(width, _UNBOUNDED)
    if needed <= height:
        return paragraph
    return KeepInFrame(width, height, [paragraph], mode="shrink")


def render(sheet: CueSheet) -> bytes:
    """Render a cue sheet to PDF bytes; identical sheets give identical bytes in one environment."""
    template = sheet.template
    family = resolve_family(sheet.font.name)
    coverage = ensure_fonts().coverage
    body = sheet.font.size
    symbol_size = body * template.typography.symbol_scale
    pad_x = template.density.column_padding
    pad_y = template.density.row_padding
    width, height = sheet.page.size
    margins = sheet.page.margins
    gap = template.layout.column_gap
    count = sheet.page.columns
    frame_width = (width - margins.left - margins.right - (count - 1) * gap) / count
    frame_height = height - margins.top - margins.bottom

    def para(text: str, style: ParagraphStyle) -> Paragraph:
        return Paragraph(to_reportlab(text, coverage, symbol_size), style)

    column_styles = [
        _style(f"column-{index}", family, body, column.align)
        for index, column in enumerate(sheet.table.columns)
    ]
    table = sheet.table
    texts = [list(table.head.cells)] + [[r.go, r.at, r.on, r.for_] for r in table.rows]
    cells = [[para(t, s) for t, s in zip(row, column_styles, strict=True)] for row in texts]
    widths = _column_widths(table.columns, cells, pad_x, frame_width)
    head_height = max(
        float(p.wrap(w - 2 * pad_x, _UNBOUNDED)[1]) for p, w in zip(cells[0], widths, strict=True)
    )
    # a row must fit a frame together with the head that repeats above it
    limit = frame_height - head_height - 4 * pad_y - 1
    data: list[list[Any]] = [
        [_fit_cell(p, w - 2 * pad_x, limit) for p, w in zip(row, widths, strict=True)]
        for row in cells
    ]

    commands: list[tuple[Any, ...]] = [
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("FONTNAME", (0, 0), (-1, -1), family),  # never ReportLab's default base-14 face
        ("LEFTPADDING", (0, 0), (-1, -1), pad_x),
        ("RIGHTPADDING", (0, 0), (-1, -1), pad_x),
        ("TOPPADDING", (0, 0), (-1, -1), pad_y),
        ("BOTTOMPADDING", (0, 0), (-1, -1), pad_y),
        ("BACKGROUND", (0, 0), (-1, 0), HexColor(table.head.background)),
    ]
    if table.grid.width > 0:
        commands.append(("GRID", (0, 0), (-1, -1), table.grid.width, HexColor(table.grid.color)))
    commands += [
        ("BACKGROUND", (0, index), (-1, index), HexColor(row.background))
        for index, row in enumerate(table.rows, start=1)
        if row.background is not None
    ]
    flowable = Table(
        data,
        colWidths=widths,
        repeatRows=min(table.repeat_rows, len(data)),
        hAlign=table.align,
        splitByRow=1,
        style=TableStyle(commands),
    )

    header_style = _style("header", family, sheet.header.size, "LEFT")
    right_style = _style("header-right", family, sheet.header.size, "RIGHT")
    footer_style = _style("footer", family, sheet.footer.size, "CENTER")
    text_width = width - margins.left - margins.right

    def draw_header(canvas: Canvas, _doc: Any) -> None:  # noqa: ANN401 - ReportLab's callback
        right = para(sheet.header.right, right_style)
        right_width = _natural_width(right) + 1 if sheet.header.right else 0.0  # +1: no re-wrap
        if right_width:
            _draw_centered(canvas, right, margins.left + text_width - right_width, right_width)
        if sheet.header.left:
            left = para(sheet.header.left, header_style)
            _draw_centered(canvas, left, margins.left, text_width - right_width - body)

    def _draw_centered(canvas: Canvas, content: Paragraph, x: float, room: float) -> None:
        """Draw ``content`` in the top margin band, vertically centred, shrunk if too tall."""
        band = margins.top
        box = KeepInFrame(room, band, [content], mode="shrink")
        _, used = box.wrapOn(canvas, room, band)
        box.drawOn(canvas, x, height - band + (band - used) / 2)

    def draw_footer(canvas: Canvas, page: int, pages: int) -> None:
        text = para(_footer_text(sheet.footer.center, page, pages), footer_style)
        _, used = text.wrap(text_width, margins.bottom or _UNBOUNDED)
        text.drawOn(canvas, margins.left, (margins.bottom - used) / 2)

    class Numbered(Canvas):
        """The two-pass canvas: every page is held back until the total is known."""

        def __init__(self, *args: Any, **kwargs: Any) -> None:  # noqa: ANN401
            super().__init__(*args, **kwargs)
            self._held: list[dict[str, Any]] = []

        def showPage(self) -> None:
            self._held.append(dict(self.__dict__))
            self._startPage()  # type: ignore[attr-defined]

        def save(self) -> None:
            pages = len(self._held)
            for state in self._held:
                self.__dict__.update(state)
                draw_footer(self, self._pageNumber, pages)  # type: ignore[attr-defined]
                super().showPage()
            super().save()

    frames = [
        Frame(
            margins.left + index * (frame_width + gap),
            margins.bottom,
            frame_width,
            frame_height,
            leftPadding=0,
            rightPadding=0,
            topPadding=0,
            bottomPadding=0,
            id=f"frame-{index}",
        )
        for index in range(count)
    ]
    buffer = io.BytesIO()
    document = BaseDocTemplate(
        buffer,
        pagesize=(width, height),
        leftMargin=margins.left,
        rightMargin=margins.right,
        topMargin=margins.top,
        bottomMargin=margins.bottom,
        title=_plain(sheet.title),
        author="",
        invariant=1,
        pageCompression=1,
        initialFontName=family,  # not ReportLab's base-14 default
    )
    document.addPageTemplates([PageTemplate(id="sheet", frames=frames, onPage=draw_header)])
    document.build([flowable], canvasmaker=Numbered)
    return buffer.getvalue()
