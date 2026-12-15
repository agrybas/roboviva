# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Route and template to ``CueSheet`` (02 sections 5.3 and 11.4).

Every page, font, colour, width and label value comes from the template; this module holds the
content rules only (which header text goes where, the number formats, the quirks the goldens pin).
"""

from roboviva.model import Route
from roboviva.sheet.markup import (
    Markup,
    bold,
    colored,
    escape_user_text,
    italic,
    join,
    render_markup,
)
from roboviva.sheet.model import (
    ColumnSpec,
    CueSheet,
    FontSpec,
    FooterSpec,
    GridSpec,
    HeaderSpec,
    HeadRow,
    PageSpec,
    TableSpec,
)
from roboviva.sheet.rows import build_row
from roboviva.templates.base import PAGE_SIZES_PT, Template
from roboviva.templates.classic import CLASSIC

__all__ = ["build_sheet"]


def _header(route: Route, template: Template) -> HeaderSpec:
    """The running header.

    A named route carries its distance and climb on the left and its number on the right; an
    unnamed one puts both on the right. The name is escaped but not emphasis-formatted (a legacy
    quirk the goldens pin). The climb prints only when truthy (0 counts as unknown) and is
    truncated, never rounded.
    """
    labels, typography = template.labels, template.typography
    stats = f"{route.length_mi:.1f} {labels.distance_unit}"
    if route.elevation_gain_ft and template.density.show_elevation:
        stats += f" / {int(route.elevation_gain_ft)} {labels.climb_unit}"
    is_italic = typography.header_italic
    # route_number is formatted before escaping: safe only because Labels allows nothing but {id}
    # (templates/base.py) and the id is an int. Relax that validator and review this call with it.
    number = (
        []
        if route.id is None
        else [italic(escape_user_text(labels.route_number.format(id=route.id)), when=is_italic)]
    )
    left: Markup | None = None
    if route.name:
        left = render_markup(italic(escape_user_text(f"{route.name} ({stats})"), when=is_italic))
    else:
        number.append(italic(escape_user_text(f"({stats})"), when=is_italic))
    return HeaderSpec(left=left, right=render_markup(join(*number)), size=typography.header_size)


def _title(route: Route, template: Template) -> str:
    """The plain document title: the route name, else its number, else nothing (never markup)."""
    if route.name:
        return route.name
    if route.id is None:
        return ""
    return template.labels.route_number.format(id=route.id)


def build_sheet(route: Route, template: Template = CLASSIC) -> CueSheet:
    """The cue sheet of ``route`` as styled by ``template`` (``classic`` by default)."""
    typography, layout, labels = template.typography, template.layout, template.labels
    palette = template.colors.palette(printer=layout.printer_friendly)
    go, at, on, for_ = (
        render_markup(bold(colored(escape_user_text(head), palette.head_text)))
        for head in labels.column_heads
    )
    return CueSheet(
        page=PageSpec(
            size=PAGE_SIZES_PT[layout.size], margins=layout.margins, columns=layout.columns
        ),
        font=FontSpec(name=typography.family, size=typography.body_size),
        header=_header(route, template),
        footer=FooterSpec(
            center=render_markup(
                italic(escape_user_text(labels.footer), when=typography.footer_italic)
            ),
            size=typography.footer_size,
        ),
        table=TableSpec(
            align=layout.table_align,
            columns=tuple(
                ColumnSpec(align=c.align, width=c.width, wrap=c.wrap) for c in layout.table_columns
            ),
            grid=GridSpec(width=layout.grid_width, color=palette.grid),
            repeat_rows=layout.repeat_rows,
            head=HeadRow(background=palette.head_background, cells=(go, at, on, for_)),
            rows=tuple(build_row(entry, template) for entry in route.entries),
        ),
        template=template,
        title=_title(route, template),
    )
