# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The built wheel: the fonts and licences ship, no other font does, and it is small."""

import importlib.util
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FONTS = "roboviva/renderers/pdf/assets/fonts/"


@pytest.fixture(scope="module")
def wheel(tmp_path_factory: pytest.TempPathFactory) -> Path:
    uv = shutil.which("uv")
    if uv is None:
        pytest.skip("uv is not installed")
    out = tmp_path_factory.mktemp("wheel")
    subprocess.run(
        [uv, "build", "--wheel", "--out-dir", str(out)],
        cwd=ROOT,
        check=True,
        capture_output=True,
    )
    (built,) = out.glob("roboviva-*.whl")
    return built


def test_fonts_and_licences_are_in_the_wheel_and_no_other_font(wheel: Path) -> None:
    names = zipfile.ZipFile(wheel).namelist()
    fonts = sorted(
        n.removeprefix(FONTS)
        for n in names
        if n.lower().endswith((".ttf", ".otf", ".ttc", ".otc", ".woff", ".woff2", ".pfb", ".pfa"))
        or n.lower().endswith((".afm", ".dfont"))
    )
    assert fonts == [
        "LiberationSans-Bold.ttf",
        "LiberationSans-BoldItalic.ttf",
        "LiberationSans-Italic.ttf",
        "LiberationSans-Regular.ttf",
        "RobovivaSymbols.ttf",
    ]
    for licence in ("LiberationSans-OFL.txt", "NotoSansSymbols2-OFL.txt"):
        assert f"{FONTS}licenses/{licence}" in names
        shipped = f"dist-info/licenses/src/{FONTS}licenses/{licence}"
        assert any(n.endswith(shipped) for n in names)  # also in the metadata's licence files


def test_the_wheel_is_under_the_fixed_ceiling(wheel: Path) -> None:
    spec = importlib.util.spec_from_file_location(
        "check_wheel_size", ROOT / "tools/check_wheel_size.py"
    )
    assert spec is not None
    assert spec.loader is not None
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    assert tool.check(wheel) is None
    assert wheel.stat().st_size < tool.MAX_WHEEL_BYTES // 2  # about 1 MB measured


def test_the_licence_metadata_covers_the_code_and_the_fonts(wheel: Path) -> None:
    with zipfile.ZipFile(wheel) as archive:
        (name,) = [n for n in archive.namelist() if n.endswith(".dist-info/METADATA")]
        metadata = archive.read(name).decode("utf-8")
    assert "License-Expression: AGPL-3.0-or-later AND OFL-1.1" in metadata


def test_the_wheel_passes_the_licence_allow_list(wheel: Path) -> None:
    """Fonts, licence texts, THIRD_PARTY_NOTICES and the licence expression (07 section 7.4)."""
    spec = importlib.util.spec_from_file_location(
        "check_licenses", ROOT / "tools/check_licenses.py"
    )
    assert spec is not None
    assert spec.loader is not None
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    assert tool.check_wheel(wheel) == []
    names = zipfile.ZipFile(wheel).namelist()
    assert any(n.endswith(".dist-info/licenses/THIRD_PARTY_NOTICES") for n in names)
    assert any(n.endswith(".dist-info/licenses/LICENSE") for n in names)
