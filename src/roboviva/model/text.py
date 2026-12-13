# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The fixed-width debug format of Entry and Route (legacy ``__repr__``, pinned by the harness).

``harness/tests/test_cue_model.py`` (test_entry_repr, test_route_repr) is the contract.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from roboviva.model.entry import Entry
    from roboviva.model.route import Route


def format_entry(entry: Entry) -> str:
    """Return ``Entry[QR |  1.25 |  2.50 | Foo St. | note | Gray]``."""
    # Truthiness, not "is not None": a for_distance of exactly 0.0 prints blank, like None
    # (harness test_entry_repr[for_distance_zero]).
    for_str = f"{entry.for_distance:5.2f}" if entry.for_distance else " " * 5
    return (
        f"Entry[{entry.modifier}{entry.instruction} | {entry.absolute_distance:5.2f} | {for_str} | "
        f"{entry.description} | {entry.note} | {entry.color}]"
    )


def format_route(route: Route) -> str:
    """Return the header line followed by one indented line per entry."""
    lines = [
        f'Route:\n  Name:  "{route.name}"  Id:    {route.id}  Climb: {route.elevation_gain_ft} ft'
        f"  Length: {route.length_mi} mi\n"
    ]
    lines.extend(f"    {entry}\n" for entry in route.entries)
    return "".join(lines)
