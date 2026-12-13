# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The row colour rule, reproducing the legacy "missing comma" behaviour (02 section 2.4)."""

from roboviva.model.enums import Color, Instruction

# Legacy tested `instruction in (Instruction.RIGHT)`, a substring test, so "" and "R" were both
# gray.  We keep the behaviour, not the accident: see harness test_color_from_instruction
# [none_empty_string].
_GRAY = frozenset({Instruction.RIGHT, Instruction.NONE})


def color_from_instruction(instruction: str) -> Color:
    """Return the row colour for an instruction string (custom strings get ``Color.NONE``)."""
    if instruction in (Instruction.PIT, Instruction.DANGER):
        return Color.YELLOW
    if instruction in _GRAY:
        return Color.GRAY
    return Color.NONE
