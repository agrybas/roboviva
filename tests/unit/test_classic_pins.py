# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The ``classic`` PDF output does not move unless the renderer revision does."""

import json
from typing import Any

import pytest
from roboviva_testing.classic_pins import PINS_FILE, compute_pins

from roboviva.renderers.pdf import PdfRenderer, engine
from roboviva.sheet.model import ColumnSpec
from roboviva.templates.base import MIN_AUTO_TEXT_WIDTH


def test_every_pinned_classic_document_renders_as_pinned() -> None:
    """The pins come from ``tools/gen_classic_pdf_pins.py``; they hash the decompressed content."""
    committed = json.loads(PINS_FILE.read_text(encoding="utf-8"))
    pins = compute_pins()
    assert len(pins) >= 30
    moved = sorted(
        name for name in pins.keys() | committed.keys() if pins.get(name) != committed.get(name)
    )
    assert not moved, (
        f"a classic page moved for {moved}: bump PdfRenderer.revision "
        "(now %r) and regenerate with tools/gen_classic_pdf_pins.py --write" % PdfRenderer.revision
    )


class _Cell:
    """The two measurements ``_column_widths`` asks a Paragraph for."""

    def __init__(self, minimum: float, natural: float) -> None:
        self._minimum, self._natural = minimum, natural

    def minWidth(self) -> float:
        return self._minimum

    def wrap(self, width: float, height: float) -> tuple[float, float]:
        return width, height

    def getActualLineWidths0(self) -> list[float]:
        return [self._natural]


def _widths(
    wanted: list[tuple[float | None, bool, float]], padding: float, frame: float
) -> list[float]:
    columns = tuple(ColumnSpec(align="LEFT", width=w, wrap=wrap) for w, wrap, _ in wanted)
    cells: list[list[Any]] = [[_Cell(text, text) for _, _, text in wanted]]
    return engine._column_widths(columns, cells, padding, frame)


def test_wanted_widths_are_used_when_they_fit() -> None:
    got = _widths([(None, False, 20.0), (30.0, True, 0.0), (None, True, 10.0)], 3.0, 500.0)
    slack = engine._SLACK
    assert got == pytest.approx([20.0 + slack + 6, 36.0, 10.0 + slack + 6])


@pytest.mark.parametrize(
    ("frame", "padding"), [(286.6, 6.0), (250.0, 6.0), (230.0, 2.0), (200.0, 0.0)]
)
def test_an_overflowing_row_shrinks_the_auto_cells_in_proportion_as_it_always_has(
    frame: float, padding: float
) -> None:
    """The rule every classic sheet has been laid out with; the pins above rest on it."""
    spec = [(None, False, 80.0), (21.6, True, 0.0), (162.0, True, 0.0), (None, False, 60.0)]
    wanted = [80.0 + engine._SLACK + 2 * padding, 21.6 + 2 * padding, 162.0 + 2 * padding,
              60.0 + engine._SLACK + 2 * padding]  # fmt: skip
    fixed = wanted[1] + wanted[2]
    scale = (frame - fixed) / (wanted[0] + wanted[3])
    proportional = [wanted[0] * scale, wanted[1], wanted[2], wanted[3] * scale]
    leaves_text = all(
        w - 2 * padding >= MIN_AUTO_TEXT_WIDTH for w in (proportional[0], proportional[3])
    )
    got = _widths(spec, padding, frame)
    if leaves_text:
        assert got == pytest.approx(
            proportional
        )  # the rule classic has always used, to the last bit
    assert sum(got) <= frame + 1e-9
    assert all(got[i] - 2 * padding >= MIN_AUTO_TEXT_WIDTH - 1e-9 for i in (0, 3))


def test_at_the_edge_the_auto_columns_keep_their_padding_and_a_minimum_of_text() -> None:
    spec = [(None, False, 80.0), (100.0, True, 0.0), (None, False, 60.0)]
    got = _widths(spec, 10.0, 100.0 + 20.0 + 2 * (20.0 + MIN_AUTO_TEXT_WIDTH) + 0.5)
    assert got[1] == 120.0
    assert got[0] - 20.0 >= MIN_AUTO_TEXT_WIDTH - 1e-9
    assert got[2] - 20.0 >= MIN_AUTO_TEXT_WIDTH - 1e-9
