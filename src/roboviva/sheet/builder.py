# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Route and template to ``CueSheet``.

TODO(M7): the placeholder below only names the route and lists its cues; the real builder (escape,
format, rows, header, footer, geometry from the template) replaces it.
"""

from roboviva.model import Route
from roboviva.sheet.model import CueSheet
from roboviva.templates.base import Template

__all__ = ["build_sheet"]


def build_sheet(route: Route, template: Template) -> CueSheet:
    """Build the sheet of ``route`` as styled by ``template``."""
    title = route.name or (
        "" if route.id is None else template.labels.route_number.format(id=route.id)
    )
    return CueSheet(
        title=title, rows=tuple(str(entry) for entry in route.entries), template=template
    )
