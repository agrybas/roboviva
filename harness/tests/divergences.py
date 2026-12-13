# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Test node id -> KNOWN_DIVERGENCES.md anchor.  Applied only under --sut=new.

Each entry marks one parity test as a strict xfail against the rewrite (see conftest.py).
Add the matching entry to harness/KNOWN_DIVERGENCES.md in the same change.  Node ids are
"<file>::<test name>[<param id>]", e.g. "test_cue_sheet.py::test_x[case]".
"""

STRING_ROUTE_ID = "KNOWN_DIVERGENCES.md#a-string-route-id-is-rejected-even-by-the-debug-text"

QUICK_THRESHOLD = "KNOWN_DIVERGENCES.md#quick_threshold_mi-is-honoured"

DIVERGENCES: dict[str, str] = {
    # Model (M1)
    "test_cue_model.py::test_route_repr[string_id]": STRING_ROUTE_ID,
    # RideWithGPS rules (M3)
    "test_rwgps_parsing.py::test_quick_modifier_from_proximity": QUICK_THRESHOLD,
    # "<file>::<test>[<param id>]": "KNOWN_DIVERGENCES.md#<anchor>",
}
