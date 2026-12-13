# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Events: the model, and its place in the stage vocabulary."""

import pytest
from pydantic import ValidationError

from roboviva.events import Event, Stage


def test_stage_values() -> None:
    assert {s.name for s in Stage} == {
        "FETCH_START", "RETRY", "FETCH_DONE", "NOT_MODIFIED", "RENDER_START", "RENDER_DONE",
        "WARNING",
    }  # fmt: skip


def test_event_is_frozen_with_a_detail_mapping() -> None:
    event = Event(stage=Stage.RETRY, source="fake/1", detail={"attempt": 1, "attempts": 3})
    assert event.detail["attempts"] == 3
    assert event.template is None
    with pytest.raises(ValidationError):
        event.source = "x"  # type: ignore[misc]


def test_stage_is_required_and_validated() -> None:
    with pytest.raises(ValidationError):
        Event(stage="exploded", source="x")  # type: ignore[arg-type]
