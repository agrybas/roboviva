# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""One entry to one table row (02 section 5.4)."""

from roboviva.model import Entry
from roboviva.sheet.markup import instruction_markup, on_markup
from roboviva.sheet.model import CueRow
from roboviva.templates.base import Template

__all__ = ["build_row"]


def build_row(entry: Entry, template: Template) -> CueRow:
    """The row of ``entry``: the template decides the background and whether the note shows.

    ``at`` and ``for`` print as ``%.1f``; ``for`` is blank for a missing or exactly zero distance
    (a truthiness test, as legacy: a ``0.04`` leg still prints ``0.0``).
    """
    return CueRow(
        background=template.colors.row_background(
            entry.color, printer=template.layout.printer_friendly
        ),
        go=instruction_markup(entry.instruction, entry.modifier),
        at=f"{entry.absolute_distance:.1f}",
        on=on_markup(entry.description, entry.note, show_notes=template.density.show_notes),
        for_=f"{entry.for_distance:.1f}" if entry.for_distance else "",
    )
