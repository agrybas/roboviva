#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Write or check the pins of the ``classic`` PDF output (tests/support/.../classic_pdf_pins.json).

  gen_classic_pdf_pins.py            check the committed pins against the current tree
  gen_classic_pdf_pins.py --write    regenerate them (only with a PdfRenderer revision bump)

The pins are the SHA-256 of the decompressed page content streams, so they hold on every platform
and zlib build. Never edit the file by hand.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests" / "support"))

from roboviva_testing.classic_pins import PINS_FILE, compute_pins  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    """Check (default) or write the pins; return the exit code."""
    parser = argparse.ArgumentParser(description="Pins of the classic PDF output")
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args(argv)
    pins = compute_pins()
    if args.write:
        PINS_FILE.write_text(json.dumps(pins, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(f"gen_classic_pdf_pins: wrote {len(pins)} pins to {PINS_FILE}")
        return 0
    committed = json.loads(PINS_FILE.read_text(encoding="utf-8"))
    changed = sorted(n for n in pins.keys() | committed.keys() if pins.get(n) != committed.get(n))
    for name in changed:
        print(f"CHANGED: {name}")
    if changed:
        print("a classic page moved: bump PdfRenderer.revision and rerun with --write")
        return 1
    print(f"gen_classic_pdf_pins: ok ({len(pins)} documents)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
