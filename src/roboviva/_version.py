# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The package version (no pydantic: it is on the ``--version`` path).

Duplicated from ``pyproject.toml`` because ``uv_build`` has no dynamic version; a unit test
asserts the two are equal.
"""

__version__ = "0.1.0.dev0"
