# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Test node id -> KNOWN_DIVERGENCES.md anchor.  Applied only under --sut=new.

Each entry marks one parity test as a strict xfail against the rewrite (see conftest.py).
Add the matching entry to harness/KNOWN_DIVERGENCES.md in the same change.  Node ids are
"<file>::<test name>[<param id>]", e.g. "test_cue_sheet.py::test_x[case]".
"""

DIVERGENCES: dict[str, str] = {
    # "<file>::<test>[<param id>]": "KNOWN_DIVERGENCES.md#<anchor>",
}
