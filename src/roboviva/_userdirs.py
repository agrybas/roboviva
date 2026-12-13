# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Per-user directories (stdlib only, no pydantic: it is on the ``--help`` path).

The three branches return the paths ``platformdirs`` returns with ``appauthor=False``
(05-cli.md section 7).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def _platform() -> str:
    """Return ``sys.platform`` (a seam for tests; mypy narrows a direct comparison statically)."""
    return sys.platform


def user_cache_dir(app: str) -> Path:
    """Return the per-user cache directory for ``app`` (not created).

    * Windows: ``%LOCALAPPDATA%\\<app>\\Cache`` (``~/AppData/Local`` if the variable is unset).
    * macOS: ``~/Library/Caches/<app>``.
    * Linux and others: ``$XDG_CACHE_HOME/<app>`` if that is an absolute path, else
      ``~/.cache/<app>``.
    """
    if _platform() == "win32":
        base = os.environ.get("LOCALAPPDATA")
        root = Path(base) if base else Path.home() / "AppData" / "Local"
        return root / app / "Cache"
    if _platform() == "darwin":
        return Path.home() / "Library" / "Caches" / app
    xdg = os.environ.get("XDG_CACHE_HOME", "")
    if xdg and Path(xdg).is_absolute():
        return Path(xdg) / app
    return Path.home() / ".cache" / app
