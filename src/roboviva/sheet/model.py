# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""A placeholder cue sheet for the M2 contract skeleton.

TODO(M7): replaced by the real ``CueSheet`` (page, font, header, footer, table; 02 section 5.3).
Only what the renderer protocol and ``generate`` need exists here: the text of each row and the
template the sheet was built from.
"""

from pydantic import Field

from roboviva._base import Model
from roboviva.templates.base import Template

__all__ = ["CueSheet"]


class CueSheet(Model):
    """The medium-independent intermediate a renderer consumes."""

    title: str  # the plain route name, or the labelled route number
    rows: tuple[str, ...]  # one line of text per cue
    template: Template = Field(exclude=True)  # presentation parameters; not part of the dump
