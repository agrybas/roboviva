# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Per-rule tests of the RideWithGPS text rules (02-core-library.md section 4.3)."""

import pytest

from roboviva.model import Color, Entry, Modifier
from roboviva.providers.ridewithgps.rules import (
    RwgpsPoint,
    clean_description,
    map_instruction,
    parse_custom_tag,
    to_entry,
    turn_modifier,
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("", ""),
        ("Main St", "Main St"),
        ("[L/QR] Foo Bar", "Foo Bar"),  # rule 1
        ("  [L] Foo", "Foo"),
        ("[] Foo", "[] Foo"),  # an empty tag is not a tag
        ("Foo [QR] Bar", "Foo [QR] Bar"),  # only a leading tag
        ("At the traffic circle, take the 2nd exit", "@ Circle, take the 2nd exit"),  # rule 2
        ("at the TRAFFIC circle,x", "@ Circle,x"),  # case-insensitive
        ("Turn right onto Foo St.", "Foo St."),  # rule 3
        ("BEAR LEFT toward Foo", "Foo"),
        ("Keep left on Foo", "Foo"),
        ("Slight right to stay on Foo", "TRO Foo"),  # rule 4
        ("Turn left to stay on Foo", "TRO Foo"),
        ("Foo to stay on Bar", "Foo TRO Bar"),  # rule 5
        ("Foo to remain on Bar", "Foo TRO Bar"),  # rule 6
        ("Bear right Foo", "Foo"),  # rule 7
        ("Right onto Foo", "Foo"),  # rule 8
        ("left ONTO Foo", "Foo"),
        ("Continue onto Foo", "Foo"),  # rule 9
        ("Continue straight on Foo", "Foo"),  # rule 10
        ("Continue straight onto Foo", "Foo"),
        ("Sharp left onto Foo", "Sharp left onto Foo"),  # Sharp is deliberately not stripped
        (
            "Turn right onto Turn left onto Foo",
            "onto Foo",
        ),  # rule 3 once, then rule 7 on the result
    ],
)
def test_clean_description(text: str, expected: str) -> None:
    assert clean_description(text) == expected


def test_clean_description_is_ascii_only() -> None:
    # legacy patterns had no re.UNICODE: a no-break space is not whitespace
    nbsp, kelvin = chr(0xA0), chr(0x212A)
    assert clean_description(nbsp + "[L] Foo") == nbsp + "[L] Foo"
    assert clean_description(kelvin + "eep left onto Foo") == kelvin + "eep left onto Foo"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("", None),
        ("[L/QR] Foo Bar", "L/QR"),
        ("   [L/QR] Foo", "L/QR"),
        ("[] Foo", None),
        ("Foo [QR]", None),
        ("[A][B] Foo", "A"),
        ("[ ] x", " "),
        ("[unclosed", None),
    ],
)
def test_parse_custom_tag(text: str, expected: str | None) -> None:
    assert parse_custom_tag(text) == expected


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ("Left", "L"),
        ("Slight Left", "L"),
        ("Sharp Left", "L"),
        ("Right", "R"),
        ("Slight Right", "R"),
        ("Sharp Right", "R"),
        ("Straight", "S"),
        ("Food", "PIT"),
        ("Water", "PIT"),
        ("Danger", "!"),
        ("Start", ""),
        ("End", ""),
        ("Generic", ""),
        ("Control", ""),
        ("Summit", "^"),
        ("4th Category", "C4"),
        ("3rd Category", "C3"),
        ("2nd Category", "C2"),
        ("1st Category", "C1"),
        ("Hors Category", "CHC"),
        ("First Aid", "+"),
        ("Uturn", "Uturn"),  # unknown types pass through
        ("right", "right"),  # case sensitive
        ("left", "left"),
        ("", ""),
    ],
)
def test_map_instruction(given: str, expected: str) -> None:
    assert map_instruction(given) == expected


def _point(
    kind: str = "Right",
    desc: str = "",
    at: float = 1.0,
    prev: float | None = None,
    nxt: float | None = None,
    note: str | None = None,
) -> RwgpsPoint:
    return RwgpsPoint(kind, desc, at, prev, nxt, note)


@pytest.mark.parametrize("prefix", ["Keep ", "Bear ", "Slight "])
def test_slight_by_wording(prefix: str) -> None:
    assert turn_modifier(_point(desc=prefix + "right")) is Modifier.SLIGHT


@pytest.mark.parametrize("desc", ["bear right", "keep left", "Bearright", "Turn right"])
def test_slight_is_case_sensitive_and_needs_the_space(desc: str) -> None:
    assert turn_modifier(_point(desc=desc, at=5.0)) is Modifier.NONE


def test_slight_wins_over_quick() -> None:
    assert turn_modifier(_point(desc="Keep left", at=1.05, prev=1.0)) is Modifier.SLIGHT


def test_quick_below_the_default_threshold() -> None:
    assert turn_modifier(_point(at=1.05, prev=1.0)) is Modifier.QUICK
    assert turn_modifier(_point(at=1.2, prev=1.0)) is Modifier.NONE


def test_quick_gap_of_exactly_the_threshold_is_not_quick() -> None:
    assert turn_modifier(_point(at=1.5, prev=1.0), 0.5) is Modifier.NONE


def test_quick_threshold_is_honoured() -> None:
    point = _point(at=1.3, prev=1.0)
    assert turn_modifier(point) is Modifier.NONE
    assert turn_modifier(point, 0.5) is Modifier.QUICK
    assert turn_modifier(point, quick_threshold_mi=0.2) is Modifier.NONE
    assert turn_modifier(_point(at=1.05, prev=1.0), 0.01) is Modifier.NONE


def test_zero_previous_distance_skips_the_quick_check() -> None:
    assert turn_modifier(_point(at=0.01, prev=0.0)) is Modifier.NONE
    assert turn_modifier(_point(at=0.01, prev=None)) is Modifier.NONE


@pytest.mark.parametrize("kind", ["Straight", "Danger", "Generic", "Uturn", "right"])
def test_only_turns_get_a_modifier(kind: str) -> None:
    assert turn_modifier(_point(kind=kind, desc="Keep left", at=1.01, prev=1.0)) is Modifier.NONE


def test_sharp_turns_are_turns() -> None:
    assert turn_modifier(_point(kind="Sharp Left", at=1.01, prev=1.0)) is Modifier.QUICK


def test_to_entry_plain() -> None:
    entry = to_entry(_point("Left", "Turn left onto Foo St.", 2.0, 1.0, 3.5, "Bring cash"))
    assert entry == Entry(
        instruction="L",
        description="Foo St.",
        absolute_distance=2.0,
        note="Bring cash",
        modifier=Modifier.NONE,
        for_distance=1.5,
        color=Color.NONE,
    )


def test_to_entry_tag_overrides_instruction_and_modifier_but_not_colour() -> None:
    entry = to_entry(_point("Danger", "[U] Sharp bend", 2.0, 1.0, 3.0))
    assert entry.instruction == "U"
    assert entry.modifier is Modifier.NONE
    assert entry.color is Color.YELLOW  # computed before the override
    assert entry.description == "Sharp bend"


def test_to_entry_tag_clears_a_slight_modifier() -> None:
    entry = to_entry(_point("Right", "[QR] Keep right", 2.0))
    assert (entry.instruction, entry.modifier, entry.color) == ("QR", Modifier.NONE, Color.GRAY)


def test_to_entry_modifier_and_colour_of_a_right_turn() -> None:
    entry = to_entry(_point("Right", "Bear right on Foo", 2.0))
    assert (entry.modifier, entry.color, entry.description) == (Modifier.SLIGHT, Color.GRAY, "Foo")


def test_to_entry_for_distance_needs_a_truthy_next_distance() -> None:
    assert to_entry(_point(nxt=None)).for_distance is None
    assert to_entry(_point(nxt=0.0)).for_distance is None
    assert to_entry(_point(at=1.0, nxt=2.0)).for_distance == 1.0


def test_to_entry_missing_note_is_empty() -> None:
    assert to_entry(_point(note=None)).note == ""


def test_to_entry_unmapped_type_passes_through_without_colour() -> None:
    entry = to_entry(_point("right", "x"))
    assert (entry.instruction, entry.color) == ("right", Color.NONE)


def test_to_entry_start_row_is_gray() -> None:
    assert to_entry(_point("Generic", "Start of route", 0.0, None, 1.0)).color is Color.GRAY


def test_to_entry_whitespace_only_tag_overrides_the_instruction() -> None:
    entry = to_entry(_point("Right", "[ ] x"))
    assert (entry.instruction, entry.modifier, entry.color) == (" ", Modifier.NONE, Color.GRAY)


def test_to_entry_keeps_quick_without_a_tag() -> None:
    assert to_entry(_point("Left", "Foo", 1.05, 1.0)).modifier is Modifier.QUICK


def test_non_ascii_text_passes_through() -> None:
    assert (
        clean_description("Turn left onto \u039f\u03b4\u03cc\u03c2") == "\u039f\u03b4\u03cc\u03c2"
    )
    assert parse_custom_tag("[\u03a9] x") == "\u03a9"


def test_file_separator_is_not_whitespace_for_the_tag() -> None:
    assert parse_custom_tag(chr(0x1C) + "[L] x") is None
