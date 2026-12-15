#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Build ``RobovivaSymbols.ttf``, the symbol font of the PDF renderer (02 section 5.6).

The font holds five glyphs, all Unicode code points so text extraction stays sane:

* U+26A0 (warning sign, the ``danger`` glyph) and U+271A (heavy Greek cross, ``first-aid``): their
  outlines are copied from **Noto Sans Symbols 2** (SIL OFL-1.1, release v2.008).
* U+26F0 (mountain) is **not in Noto Sans Symbols 2**, so, as 02 section 5.6 provides, it is drawn
  here as an outline of our own (CC0 1.0; the file as a whole is OFL-1.1).
* U+21D2 (rightwards double arrow): the cue sheet prints ``>`` in rider text as this arrow, and
  Liberation Sans does not have it either; drawn here as our own outline.
* U+FFFD (replacement character): the stand-in for text the body font cannot draw, and Liberation
  Sans does not have it; drawn here as a solid diamond.

The build is reproducible: the same source font and fontTools give the same bytes (fixed
timestamps, no tool-version strings). ``fonttools`` is a dev-only dependency; the generated font
is the committed artefact and ships in the wheel.

Usage:
    build_symbols_font.py SOURCE.ttf               write the font next to the other fonts
    build_symbols_font.py SOURCE.ttf --check       fail unless the committed font is what this
                                                   script builds from SOURCE.ttf
SOURCE is NotoSansSymbols2-v2.008.zip itself or its member
``NotoSansSymbols2/unhinted/ttf/NotoSansSymbols2-Regular.ttf`` (https://github.com/notofonts/symbols/releases).
"""

from __future__ import annotations

import argparse
import hashlib
import io
import sys
import zipfile
from pathlib import Path

from fontTools.fontBuilder import FontBuilder
from fontTools.pens.recordingPen import DecomposingRecordingPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "src/roboviva/renderers/pdf/assets/fonts/RobovivaSymbols.ttf"

# The files these checksums pin: the zip as released and the one font the build reads from it.
SOURCE_MEMBER = "NotoSansSymbols2/unhinted/ttf/NotoSansSymbols2-Regular.ttf"
SOURCE_ZIP_SHA256 = "346c930bbe8eb946701a05c54e9c11a2094dee1d93c387bf1771c0a3e335688f"
SOURCE_TTF_SHA256 = "c4a0a80f0041ce4be81e2478faad22776d23edb98ae3f0d19bd37044820ecf9d"

UNITS = 1000
EPOCH = 1_767_225_600  # 2026-01-01T00:00:00Z: fixed so the build does not depend on the clock
COPYRIGHT = (
    "Glyphs U+26A0 and U+271A copyright 2022 The Noto Project Authors "
    "(https://github.com/notofonts/symbols), SIL Open Font License 1.1. "
    "Glyphs U+26F0, U+21D2 and U+FFFD by the Roboviva contributors, CC0 1.0."
)
LICENSE_TEXT = "This Font Software is licensed under the SIL Open Font License, Version 1.1."
LICENSE_URL = "https://openfontlicense.org"

# Glyphs copied from Noto Sans Symbols 2: code point -> glyph name.
FROM_NOTO = {0x26A0: "warning", 0x271A: "cross"}

# Our own outlines, clockwise, in a 1000-unit em with the baseline at y = 0.
Contour = list[tuple[int, int]]
DRAWN: dict[int, tuple[str, list[Contour]]] = {
    0x26F0: ("mountain", [[(40, 0), (330, 640), (470, 400), (560, 520), (960, 0)]]),
    0x21D2: (
        "arrow",
        [
            [(80, 190), (80, 260), (700, 260), (700, 190)],  # lower bar
            [(80, 340), (80, 410), (700, 410), (700, 340)],  # upper bar
            [(440, 60), (440, 160), (740, 300), (440, 440), (440, 540), (930, 300)],  # head
        ],
    ),
    0xFFFD: ("replacement", [[(500, 720), (900, 360), (500, 0), (100, 360)]]),
}
ADVANCE_DRAWN = 1000


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_source(path: Path) -> bytes:
    """The pinned Noto font's bytes, from the font itself or from the release zip.

    Raises:
        SystemExit: the file is not the pinned release.
    """
    raw = path.read_bytes()
    if path.suffix == ".zip":
        if _sha256(raw) != SOURCE_ZIP_SHA256:
            raise SystemExit(f"{path}: not the pinned NotoSansSymbols2-v2.008.zip")
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            raw = archive.read(SOURCE_MEMBER)
    if _sha256(raw) != SOURCE_TTF_SHA256:
        raise SystemExit(f"{path}: not the pinned Noto Sans Symbols 2 v2.008 font")
    return raw


def _noto_glyph(source: TTFont, code_point: int) -> tuple[object, int]:
    """The outline (decomposed) and advance width of a code point in the Noto font."""
    name = source.getBestCmap()[code_point]
    recording = DecomposingRecordingPen(source.getGlyphSet())
    source.getGlyphSet()[name].draw(recording)
    pen = TTGlyphPen(None)
    recording.replay(pen)
    return pen.glyph(), int(source["hmtx"][name][0])


def _drawn_glyph(contours: list[Contour]) -> object:
    pen = TTGlyphPen(None)
    for contour in contours:
        pen.moveTo(contour[0])
        for point in contour[1:]:
            pen.lineTo(point)
        pen.closePath()
    return pen.glyph()


def build(source_bytes: bytes) -> bytes:
    """The font file's bytes, built from the bytes of the Noto font."""
    source = TTFont(io.BytesIO(source_bytes))
    if source["head"].unitsPerEm != UNITS:
        raise SystemExit(f"expected {UNITS} units per em")

    glyphs: dict[str, object] = {".notdef": TTGlyphPen(None).glyph()}
    advances: dict[str, int] = {".notdef": ADVANCE_DRAWN}
    cmap: dict[int, str] = {}
    for code_point in sorted({*FROM_NOTO, *DRAWN}):
        if code_point in FROM_NOTO:
            name = FROM_NOTO[code_point]
            glyphs[name], advances[name] = _noto_glyph(source, code_point)
        else:
            name, contours = DRAWN[code_point]
            glyphs[name], advances[name] = _drawn_glyph(contours), ADVANCE_DRAWN
        cmap[code_point] = name

    builder = FontBuilder(UNITS, isTTF=True)
    builder.font.recalcTimestamp = False
    builder.setupGlyphOrder(list(glyphs))
    builder.setupCharacterMap(cmap)
    builder.setupGlyf(glyphs)
    metrics = {}
    for name, glyph in glyphs.items():
        glyph.recalcBounds(builder.font["glyf"])  # type: ignore[attr-defined]
        metrics[name] = (advances[name], getattr(glyph, "xMin", 0))
    builder.setupHorizontalMetrics(metrics)
    builder.setupHorizontalHeader(ascent=900, descent=-250)
    builder.setupNameTable(
        {
            "familyName": "RobovivaSymbols",
            "styleName": "Regular",
            "uniqueFontIdentifier": "RobovivaSymbols-Regular-1",
            "fullName": "RobovivaSymbols Regular",
            "psName": "RobovivaSymbols-Regular",
            "version": "Version 1.000",
            "copyright": COPYRIGHT,
            "licenseDescription": LICENSE_TEXT,
            "licenseInfoURL": LICENSE_URL,
        }
    )
    builder.setupOS2(
        sTypoAscender=900,
        sTypoDescender=-250,
        usWinAscent=900,
        usWinDescent=250,
        achVendID="RBVV",
        fsType=0,
    )
    builder.setupPost(keepGlyphNames=True)
    head = builder.font["head"]
    head.created = head.modified = EPOCH + 2_082_844_800  # TrueType epoch is 1904-01-01
    buffer = io.BytesIO()
    builder.save(buffer)
    return buffer.getvalue()


def main(argv: list[str] | None = None) -> int:
    """Build the font, or with ``--check`` compare it with the committed one."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("source", type=Path, help="the release zip, or its unhinted Regular.ttf")
    parser.add_argument("--check", action="store_true", help="compare, do not write")
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    data = build(load_source(args.source))
    if args.check:
        if args.output.read_bytes() != data:
            print(f"{args.output} is not what this script builds", file=sys.stderr)
            return 1
        print(f"build_symbols_font: {args.output.name} is reproducible ({len(data)} bytes)")
        return 0
    args.output.write_bytes(data)
    print(f"build_symbols_font: wrote {args.output} ({len(data)} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
