# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The built-in ``classic`` template: the legacy two-column Letter cue sheet (02 section 11.4).

This module is the only home of the legacy geometry and style literals. The page, font, grid,
colour, column and label values are pinned by the parity goldens (``harness/golden/approval``),
which derive from the legacy LaTeX preamble (``legacy/roboviva/latex.py``): ``letterpaper`` with
0.20in side margins, 0.7in top and 0.25in bottom margin, 11 pt helvet, ``\\small`` header and
``\\footnotesize`` footer, ``p{0.30in}`` and ``p{2.25in}`` columns, a 0.4 pt rule, ``\\twocolumn``
(10 pt ``\\columnsep``) and the gray 0.8 / yellow row colours. ``row_padding`` and
``symbol_scale`` are not pinned by a golden; they are the 02 section 11.4 values. M8 calibrated
the paddings against the legacy page counts of the 8 real routes legacy rendered and the two
synthetic long documents (``harness/golden/approval``, ``harness/golden/pdf``): a vertical padding
of 1.5 matches all ten (1.25 and 1.75 each miss one; 4.0 prints three routes on more pages), and
the horizontal one is LaTeX's ``\\tabcolsep`` of 6 pt. A column ``width`` is the width of the
text, like LaTeX ``p{...}``; the table cell adds ``column_padding`` on both sides.

Any edit that changes a value here alters the cue sheet or the PDF and is a behaviour change: bump
``version`` with it, because the version is part of the cache fingerprint.
"""

from roboviva.templates.base import (
    ColorScheme,
    ColumnLayout,
    Density,
    Labels,
    Margins,
    PageLayout,
    Template,
    Typography,
)

__all__ = ["CLASSIC"]

CLASSIC = Template(
    id="classic",
    version="1",
    title="Classic two-column Letter",
    medium="pdf",
    typography=Typography(
        family="Helvetica",
        body_size=11,
        header_size=10,
        footer_size=9,
        header_italic=True,
        footer_italic=True,
        symbol_scale=1.25,
    ),
    colors=ColorScheme(
        head_background="#000000",
        head_text="#FFFFFF",
        grid="#000000",
        gray_row="#CCCCCC",
        yellow_row="#FFFF00",
        printer=None,
    ),
    layout=PageLayout(
        size="letter",
        margins=Margins(left=14.4, right=14.4, top=50.4, bottom=18),
        columns=2,
        column_gap=10,
        printer_friendly=False,
        table_align="CENTER",
        table_columns=(
            ColumnLayout(align="CENTER", width=None, wrap=False),
            ColumnLayout(align="LEFT", width=21.6, wrap=True),
            ColumnLayout(align="LEFT", width=162, wrap=True),
            ColumnLayout(align="LEFT", width=None, wrap=False),
        ),
        grid_width=0.4,
        repeat_rows=1,
    ),
    density=Density(
        level="normal", row_padding=1.5, column_padding=6.0, show_notes=True, show_elevation=True
    ),
    labels=Labels(
        column_heads=("Go", "At", "On", "For"),
        footer="Page {page} of {pages}",
        route_number="Route #{id}",
        distance_unit="mi",
        climb_unit="ft",
    ),
)
