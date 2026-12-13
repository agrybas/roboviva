# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""``python -m roboviva``: delegates to the CLI adapter's ``main``."""

from __future__ import annotations

import importlib
import sys


def _run() -> int:
    try:
        cli = importlib.import_module("roboviva.adapters.cli")
    except ModuleNotFoundError as exc:
        if exc.name not in {"roboviva.adapters", "roboviva.adapters.cli"}:
            raise
        # TODO(M11): the CLI adapter is outside the core track; this stub goes away with it.
        sys.stderr.write("roboviva: the command-line interface is not available yet\n")
        return 1
    code: int = cli.main()
    return code


if __name__ == "__main__":
    raise SystemExit(_run())
