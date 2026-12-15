# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The bundled font files: what ships, its checksums, its licences and the symbol font (H6)."""

import hashlib
from pathlib import Path

from fontTools.ttLib import TTFont

FONTS = Path(__file__).resolve().parents[2] / "src/roboviva/renderers/pdf/assets/fonts"
LIBERATION = {f"LiberationSans-{s}.ttf" for s in ("Regular", "Bold", "Italic", "BoldItalic")}


def _sums() -> dict[str, str]:
    lines = (FONTS / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
    return {name: digest for digest, name in (line.split("  ", 1) for line in lines)}


def test_only_liberation_sans_and_the_symbol_font_ship() -> None:
    assert {p.name for p in FONTS.glob("*.ttf")} == {*LIBERATION, "RobovivaSymbols.ttf"}
    assert {p.name for p in FONTS.iterdir() if p.suffix not in (".ttf", "")} == set()


def test_every_font_and_licence_matches_its_recorded_checksum() -> None:
    sums = _sums()
    shipped = {
        p.relative_to(FONTS).as_posix() for p in FONTS.rglob("*") if p.suffix in (".ttf", ".txt")
    }
    assert set(sums) == shipped
    for name, digest in sums.items():
        assert hashlib.sha256((FONTS / name).read_bytes()).hexdigest() == digest, name


def test_the_licence_texts_are_the_ofl() -> None:
    for name in ("LiberationSans-OFL.txt", "NotoSansSymbols2-OFL.txt"):
        text = (FONTS / "licenses" / name).read_text(encoding="utf-8")
        assert "SIL OPEN FONT LICENSE Version 1.1" in text
    assert (FONTS / "licenses/RobovivaSymbols-NOTICE.txt").is_file()


def test_liberation_is_the_unmodified_2_1_5_release() -> None:
    for name in LIBERATION:
        font = TTFont(FONTS / name)
        assert font["name"].getDebugName(5) == "Version 2.1.5"
        assert font["name"].getDebugName(1) == "Liberation Sans"


def test_the_symbol_font_has_exactly_its_glyphs() -> None:
    font = TTFont(FONTS / "RobovivaSymbols.ttf")
    assert set(font.getBestCmap()) == {0x26F0, 0x26A0, 0x271A, 0x21D2, 0xFFFD}
    assert (FONTS / "RobovivaSymbols.ttf").stat().st_size < 10_000
