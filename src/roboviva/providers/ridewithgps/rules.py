# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""RideWithGPS text interpretation: a faithful port of the legacy string rules.

Provider-private (02-core-library.md section 4.3).  Each function is a harness operation.
The order of the substitutions, the case sensitivity of each pattern and the truthiness tests
are the contract; the goldens pin them.  The legacy patterns ran on Python 2 unicode strings
without ``re.UNICODE``, so ``\\s`` and case folding were ASCII only: ``re.ASCII`` keeps that.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from roboviva.model import Color, Entry, Instruction, Modifier
from roboviva.pipeline.colors import color_from_instruction

__all__ = [
    "QUICK_THRESHOLD_MI",
    "RwgpsPoint",
    "clean_description",
    "map_instruction",
    "parse_custom_tag",
    "to_entry",
    "turn_modifier",
]

_A = re.ASCII
_AI = re.ASCII | re.IGNORECASE

# The ten legacy substitutions, in order.  Rule 1 is case sensitive, the rest ignore case.
# "Sharp left onto ..." is deliberately not stripped (a "needs judgement" item).
_CLEAN_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^\s*\[[^\]]+\]\s*", _A), ""),
    (re.compile(r"^At the traffic circle,", _AI), "@ Circle,"),
    (re.compile(r"^(Slight|Turn|Bear|Keep) (left|right) (toward|onto|on) ", _AI), ""),
    (re.compile(r"^(Slight|Turn|Bear|Keep) (left|right) to stay on", _AI), "TRO"),
    (re.compile(r"to stay on", _AI), "TRO"),
    (re.compile(r"to remain on", _AI), "TRO"),
    (re.compile(r"^(Slight|Turn|Bear|Keep) (left|right) ", _AI), ""),
    (re.compile(r"^(Left|Right) onto ", _AI), ""),
    (re.compile(r"^Continue onto ", _AI), ""),
    (re.compile(r"^Continue straight (onto|on) ", _AI), ""),
)

_CUSTOM_TAG = re.compile(r"^\s*\[([^\]]+)\]", _A)
QUICK_THRESHOLD_MI = 0.1  # the legacy hard-coded value, now the default
_SLIGHT = re.compile(r"^(Keep|Bear|Slight) ", _A)  # case sensitive, unlike every cleaning rule

_INSTRUCTIONS: dict[str, Instruction] = {
    "Left": Instruction.LEFT,
    "Slight Left": Instruction.LEFT,
    "Sharp Left": Instruction.LEFT,
    "Right": Instruction.RIGHT,
    "Slight Right": Instruction.RIGHT,
    "Sharp Right": Instruction.RIGHT,
    "Straight": Instruction.STRAIGHT,
    "Food": Instruction.PIT,
    "Water": Instruction.PIT,
    "Danger": Instruction.DANGER,
    "Start": Instruction.NONE,
    "End": Instruction.NONE,
    "Generic": Instruction.NONE,
    "Control": Instruction.NONE,
    "Summit": Instruction.SUMMIT,
    "4th Category": Instruction.CAT_4,
    "3rd Category": Instruction.CAT_3,
    "2nd Category": Instruction.CAT_2,
    "1st Category": Instruction.CAT_1,
    "Hors Category": Instruction.CAT_HC,
    "First Aid": Instruction.FIRST_AID,
}


@dataclass(frozen=True, slots=True)
class RwgpsPoint:
    """The RideWithGPS-provided data of one cue, before conversion to an ``Entry``.

    ``description_str`` is RideWithGPS's short turn text (``n``) and ``note_str`` its longer
    ``description``; the names follow the legacy ``RWGPS_Entry``.
    """

    instruction_str: str
    description_str: str
    absolute_distance: float
    prev_absolute_distance: float | None = None
    next_absolute_distance: float | None = None
    note_str: str | None = None


def clean_description(text: str) -> str:
    """Strip the redundant turn verb and any leading ``[tag]`` from a RideWithGPS description."""
    for pattern, replacement in _CLEAN_RULES:
        text = pattern.sub(replacement, text)
    return text


def parse_custom_tag(text: str) -> str | None:
    """The text of a leading ``[tag]`` (first non-blank text only), else ``None``."""
    match = _CUSTOM_TAG.match(text)
    return match.group(1) if match else None


def map_instruction(instruction_str: str) -> str:
    """Map a RideWithGPS type to an ``Instruction`` value; unknown types pass through verbatim.

    The lookup is exact and case sensitive (lowercase ``right`` is not a turn).
    """
    mapped = _INSTRUCTIONS.get(instruction_str)
    return instruction_str if mapped is None else mapped.value


def turn_modifier(point: RwgpsPoint, quick_threshold_mi: float = QUICK_THRESHOLD_MI) -> Modifier:
    """``SLIGHT`` by wording, else ``QUICK`` when close to the previous cue, else ``NONE``.

    ``quick_threshold_mi`` is honoured (legacy accepted and ignored it, hard-coding 0.1; see
    KNOWN_DIVERGENCES.md).  Only turns (``L``/``R``) qualify.
    A previous distance of exactly 0 is falsy and skips the quick check, as in legacy (a "needs
    judgement" item).
    """
    if map_instruction(point.instruction_str) in (Instruction.LEFT, Instruction.RIGHT):
        if _SLIGHT.match(point.description_str):
            return Modifier.SLIGHT
        if point.prev_absolute_distance:
            gap = point.absolute_distance - point.prev_absolute_distance
            if gap < quick_threshold_mi:
                return Modifier.QUICK
    return Modifier.NONE


def to_entry(point: RwgpsPoint) -> Entry:
    """Convert one point to an ``Entry`` in the legacy order.

    The colour comes from the mapped instruction *before* a ``[tag]`` overrides it, and is not
    recomputed; a tag also clears the modifier.
    """
    instruction = map_instruction(point.instruction_str)
    modifier = turn_modifier(point)
    color: Color = color_from_instruction(instruction)

    tag = parse_custom_tag(point.description_str)
    if tag:
        instruction = tag
        modifier = Modifier.NONE

    for_distance = None
    if point.next_absolute_distance:
        for_distance = point.next_absolute_distance - point.absolute_distance

    return Entry(
        instruction=instruction,
        description=clean_description(point.description_str),
        absolute_distance=point.absolute_distance,
        note="" if point.note_str is None else point.note_str,
        modifier=modifier,
        for_distance=for_distance,
        color=color,
    )
