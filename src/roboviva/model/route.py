# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""A route: the entries plus the header metadata."""

from pydantic import field_validator

from roboviva._base import Model
from roboviva.model.entry import Entry
from roboviva.model.text import format_route


class Route(Model):
    """A list of entries with a name, an id and the totals; every field is keyword-only."""

    entries: tuple[Entry, ...]
    length_mi: float
    id: int | None  # int or None; bool and str raise TypeError
    name: str | None = None
    elevation_gain_ft: float | None = None  # 0 behaves like None in the header (harness-pinned)

    @field_validator("id", mode="before")
    @classmethod
    def _id_is_int(cls, value: object) -> object:
        """Reject anything but an int or None with a plain TypeError (not wrapped by pydantic)."""
        if value is None or (isinstance(value, int) and not isinstance(value, bool)):
            return value
        raise TypeError(f"route id must be an int, got {type(value).__name__}")

    def __str__(self) -> str:
        return format_route(self)
