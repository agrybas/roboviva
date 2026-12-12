"""Parity tests for the pure string functions of the RideWithGPS layer.

These are the functions a rewrite is most likely to "clean up" without
noticing: the ordered regex substitutions that normalize RideWithGPS
description strings, the [tag] extension, and the instruction mapping. Every
case here is pinned to observed legacy output, not to the repo's own (stale)
tests. Escaping and emphasis -- the rendering side -- are in test_markup.py.
"""
import pytest

from conftest import assert_matches, paired


@pytest.mark.parametrize("case,expected",
                         paired("strings/clean_description.json"))
def test_clean_description(sut, case, expected):
    """ridewithgps._cleanDescription -- ten ordered re.sub calls (:252-261).

    Strips the redundant turn verb RideWithGPS puts in every description, so
    the "On" column reads "Foo St." rather than "Turn right onto Foo St.".
    Rule order matters and is part of the contract.
    """
    assert_matches(lambda: sut.clean_description(case["description"]),
                   expected, case)


@pytest.mark.parametrize("case,expected",
                         paired("strings/parse_custom_instruction.json"))
def test_parse_custom_instruction(sut, case, expected):
    """ridewithgps._parseCustomInstruction -- the [tag] extension (:346-371).

    RideWithGPS is the only editing UI, so the user's only way to override an
    instruction is a bracketed prefix inside the description text.
    """
    assert_matches(lambda: sut.parse_custom_instruction(case["description"]),
                   expected, case)


@pytest.mark.parametrize("case,expected",
                         paired("strings/instruction_str_to_cue.json"))
def test_instruction_str_to_cue(sut, case, expected):
    """ridewithgps._instructionStrToCueInstruction (:264-296).

    Case-sensitive lookup with a passthrough fallback. Real routes rely on the
    fallback more than you would expect -- 'Uturn', 'Climb', 'Valley' and even
    lowercase 'right'/'left' all appear in public routes today.
    """
    assert_matches(lambda: sut.instruction_str_to_cue(case["instruction_str"]),
                   expected, case)


@pytest.mark.parametrize("case,expected",
                         paired("strings/color_from_instruction.json"))
def test_color_from_instruction(sut, case, expected):
    """cue.ColorFromInstruction -- row colour from instruction (cue.py:47-56).

    Includes the missing-comma substring quirk that makes every Start/End/
    Generic row gray. See the 'none_empty_string' case.
    """
    assert_matches(lambda: sut.color_from_instruction(case["instruction"]),
                   expected, case)
