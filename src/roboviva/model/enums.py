# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Instruction, Modifier and Color: members are plain strings with the legacy values.

The harness pins these values in ``environment.json``.  ``CROSSES`` and ``CAT_5`` are kept on
purpose (removal needs an owner decision).
"""

from enum import StrEnum


class Instruction(StrEnum):
    """What the Go column prints for a turn or a point of interest."""

    LEFT = "L"
    RIGHT = "R"
    STRAIGHT = "S"
    PIT = "PIT"
    DANGER = "!"
    CROSSES = "X"
    CAT_HC = "CHC"
    CAT_1 = "C1"
    CAT_2 = "C2"
    CAT_3 = "C3"
    CAT_4 = "C4"
    CAT_5 = "C5"
    SUMMIT = "^"
    FIRST_AID = "+"
    NONE = ""


class Modifier(StrEnum):
    """Prefix of the instruction: slight (``B``) or quick (``Q``)."""

    NONE = ""
    SLIGHT = "B"
    QUICK = "Q"


class Color(StrEnum):
    """Row colour by name; the mapping to a background is the renderer's business."""

    NONE = "None"
    GRAY = "Gray"
    YELLOW = "Yellow"
