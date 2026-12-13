# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The ordered provider-neutral stages applied to every fetched route (02 section 5.1).

TODO(M5): the stage list is empty in M2 (the contract skeleton); ``apply_start_end_tags`` joins it
with the ``[start]``/``[end]`` port.
"""

from roboviva.model import Route

__all__ = ["finalize_route"]


def finalize_route(route: Route) -> Route:
    """Run every neutral stage over a route; today there are none."""
    return route
