# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Every first-party .py file carries the AGPL-3.0-or-later header (D22)."""

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_every_python_file_has_the_header() -> None:
    spec = importlib.util.spec_from_file_location(
        "check_headers", ROOT / "tools" / "check_headers.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    missing = [str(p) for p in module.collect(ROOT) if not module.has_header(p)]
    assert missing == []
