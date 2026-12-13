# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The row colour rule, including the legacy "missing comma" behaviour (02 section 2.4)."""

import pytest

from roboviva.model import Color, Instruction
from roboviva.pipeline.colors import color_from_instruction


@pytest.mark.parametrize(
    ("instruction", "expected"),
    [
        ("PIT", Color.YELLOW),
        ("!", Color.YELLOW),
        ("R", Color.GRAY),
        ("", Color.GRAY),  # every Start/End/Generic row is gray
        ("L", Color.NONE),
        ("S", Color.NONE),
        ("X", Color.NONE),
        ("CHC", Color.NONE),
        ("C5", Color.NONE),
        ("^", Color.NONE),
        ("+", Color.NONE),
        ("QR", Color.NONE),  # no substring semantics
        ("Uturn", Color.NONE),
        ("r", Color.NONE),
    ],
)
def test_color_from_instruction(instruction: str, expected: Color) -> None:
    assert color_from_instruction(instruction) is expected


def test_members_and_plain_strings_agree() -> None:
    for member in Instruction:
        assert color_from_instruction(member) is color_from_instruction(member.value)
