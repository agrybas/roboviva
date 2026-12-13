# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Progress and structured-log events (02 section 6.3).

Details never carry secrets, URLs or query strings. The detail keys per stage:

========== ==========================================================
FETCH_START   none
RETRY         ``attempt: int``, ``attempts: int``
FETCH_DONE    ``status: int``, ``validator: str``, ``seconds: float``
NOT_MODIFIED  ``validator: str``
RENDER_START  ``name: str`` (empty if None), ``length_mi: float``, ``entries: int``
RENDER_DONE   ``seconds: float``, ``bytes: int``, optional ``pages: int``
WARNING       ``message: str`` (one line, rider-safe), ``code: str``
========== ==========================================================
"""

from collections.abc import Mapping
from enum import StrEnum

from roboviva._base import Model

__all__ = ["Event", "Stage"]


class Stage(StrEnum):
    """The stages of one ``generate`` call that are reported."""

    FETCH_START = "fetch_start"
    RETRY = "retry"
    FETCH_DONE = "fetch_done"
    NOT_MODIFIED = "not_modified"
    RENDER_START = "render_start"
    RENDER_DONE = "render_done"
    WARNING = "warning"


class Event(Model):
    """One progress notification; ``source`` is always set."""

    stage: Stage
    source: str
    detail: Mapping[str, str | int | float | bool] = {}
    template: str | None = None  # the template id, when the stage knows it
