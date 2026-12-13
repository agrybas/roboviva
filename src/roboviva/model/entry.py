# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""One row of a cue sheet."""

from roboviva._base import Model
from roboviva.model.enums import Color, Modifier
from roboviva.model.text import format_entry


class Entry(Model):
    """A cue: what to do (``instruction``), where (``absolute_distance``) and for how long."""

    instruction: str  # printed in Go: an Instruction value or a custom string, never validated
    description: str  # On column, normalised; raw user text, escaped at sheet time
    absolute_distance: float  # At, miles from the start; ints and numeric strings coerce
    note: str = ""  # italic second line
    modifier: Modifier = Modifier.NONE
    for_distance: float | None = None  # For, miles to the next cue
    color: Color = Color.NONE

    def __str__(self) -> str:
        return format_entry(self)
