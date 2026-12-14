# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The ordered provider-neutral stages applied to every fetched route (02 section 5.1)."""

from roboviva.model import Route
from roboviva.pipeline.start_end import apply_start_end_tags

__all__ = ["finalize_route"]


def finalize_route(route: Route) -> Route:
    """Run every neutral stage over a route (today: the ``[start]``/``[end]`` tags).

    Call it exactly once per fetched route: the stages are not idempotent.
    """
    return route.model_copy(update={"entries": apply_start_end_tags(route.entries)})
