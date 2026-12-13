# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Static provider specs and their human hints.

No pydantic and no roboviva imports: this module is on the CLI ``--help`` path, so the help text
and the ``invalid_source`` message are built from the same table and cannot drift.
"""

from __future__ import annotations

__all__ = ["BUILTIN", "source_help"]

# provider name -> ("module:Class", static hints). Read at call time (never copied at import), so a
# test that patches an entry takes effect. A new built-in provider is one module plus one line here.
BUILTIN: dict[str, tuple[str, tuple[str, ...]]] = {
    "ridewithgps": (
        "roboviva.providers.ridewithgps:RideWithGpsProvider",
        ("a RideWithGPS route number", "a ridewithgps.com/routes/<id> link"),
    ),
}


def source_help() -> list[str]:
    """The hints of every built-in provider, in declared order; imports no provider."""
    return [hint for _spec, hints in BUILTIN.values() for hint in hints]
