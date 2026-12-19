# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The licence allow-list and wheel-availability tools (02 section 8.2, 07 section 7.4)."""

import importlib.util
import tomllib
from collections.abc import Callable
from email import message_from_string
from email.message import Message
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _tool(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools" / f"{name}.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


licences = _tool("check_licenses")
availability = _tool("check_wheel_availability")


def _meta(**fields: str) -> Message:
    text = "".join(f"{key.replace('_', '-')}: {value}\n" for key, value in fields.items())
    return message_from_string(text + "\n")


def _lock(base: list[str], extras: dict[str, list[str]] | None = None) -> dict[str, object]:
    def entry(name: str, deps: list[str] | None = None) -> dict[str, object]:
        return {"name": name, "dependencies": [{"name": d} for d in deps or []]}

    names = {*base, *(n for deps in (extras or {}).values() for n in deps)}
    return {
        "package": [
            {
                "name": "roboviva",
                "source": {"editable": "."},
                "dependencies": [{"name": n} for n in base],
                "optional-dependencies": {
                    extra: [{"name": n} for n in deps] for extra, deps in (extras or {}).items()
                },
            },
            *(entry(n) for n in sorted(names)),
        ]
    }


_GOOD = {name: next(iter(sorted(ok))) for name, ok in licences.EXPECTED_BASE.items()}


def _metadata_of(
    overrides: dict[str, Message | None] | None = None,
) -> Callable[[str], Message | None]:
    table: dict[str, Message | None] = {n: _meta(License_Expression=v) for n, v in _GOOD.items()}
    table.update(overrides or {})
    return lambda name: table.get(name)


class TestExpressions:
    @pytest.mark.parametrize(
        ("expression", "ok"),
        [
            ("MIT", True),
            ("MIT-CMU", True),
            ("MIT AND BSD-3-Clause", True),
            ("Apache-2.0 OR BSD-3-Clause", True),
            ("GPL-3.0-only OR MIT", True),
            ("(GPL-3.0-only OR MIT) AND BSD-2-Clause", True),
            ("GPL-3.0-only", False),
            ("MIT AND GPL-3.0-only", False),
            ("OFL-1.1", False),  # fonts only
            ("MPL-2.0", False),  # data files only, and none ship
            ("LicenseRef-Proprietary", False),
            ("", False),
            ("MIT MIT", False),
            ("MIT OR", False),
            ("MIT AND", False),
            ("(MIT", False),
        ],
    )
    def test_the_allow_list(self, expression: str, ok: bool) -> None:
        assert licences.accepts(expression, licences.PACKAGE_ALLOWED) is ok

    def test_fonts_take_ofl_only(self) -> None:
        assert licences.accepts("OFL-1.1", licences.FONT_ALLOWED)
        assert not licences.accepts("MIT", licences.FONT_ALLOWED)

    @pytest.mark.parametrize(
        ("fields", "expected"),
        [
            ({"License_Expression": "MIT"}, "MIT"),
            ({"License": "MIT"}, "MIT"),
            ({"License": "BSD license (see license.txt for details), Copyright"}, "BSD-3-Clause"),
            ({"License": "Apache License 2.0"}, "Apache-2.0"),
            ({"License": "Dual License", "Classifier": "License :: OSI Approved :: BSD License"},
             "BSD-3-Clause"),
            ({"License": "Something proprietary"}, None),
            ({"License": "BSD 4-Clause with advertising clause"}, None),
            ({"License": "BSD-4-Clause"}, None),
            ({"License": "BSD 3-Clause License"}, "BSD-3-Clause"),
            # a classifier that does not map is never overruled by the free text
            (
                {
                    "License": "MIT",
                    "Classifier": "License :: OSI Approved :: GNU General Public License v2",
                },
                None,
            ),
            ({}, None),
        ],
    )  # fmt: skip
    def test_reading_the_metadata(self, fields: dict[str, str], expected: str | None) -> None:
        assert licences.licence_expression(_meta(**fields)) == expected

    def test_classifiers_are_anded_so_a_dual_licence_needs_both_allowed(self) -> None:
        text = (
            "Classifier: License :: OSI Approved :: BSD License\n"
            "Classifier: License :: OSI Approved :: Apache Software License\n\n"
        )
        assert (
            licences.licence_expression(message_from_string(text)) == "BSD-3-Clause AND Apache-2.0"
        )


class TestPackages:
    def test_the_closure_follows_the_extras_and_labels_them(self) -> None:
        lock = _lock(["a"], {"server": ["b"], "aws": ["c"]})
        assert licences.runtime_closure(lock) == {"a": "base", "b": "server", "c": "aws"}

    def test_the_real_lock_names_the_whole_pydantic_stack_as_base(self) -> None:
        with (ROOT / "uv.lock").open("rb") as handle:
            origin = licences.runtime_closure(tomllib.load(handle))
        for name in licences.EXPECTED_BASE:
            assert origin[name] == "base", name
        assert "pytest" not in origin  # the dev group never ships

    def test_the_expected_set_passes(self) -> None:
        problems, notes = licences.check_packages(_lock(list(_GOOD)), _metadata_of())
        assert (problems, notes) == ([], [])

    def test_a_licence_off_the_list_fails(self) -> None:
        metadata = _metadata_of({"truststore": _meta(License_Expression="GPL-3.0-only")})
        problems, _ = licences.check_packages(_lock(list(_GOOD)), metadata)
        assert problems == ["truststore (base): licence 'GPL-3.0-only' is not on the allow-list"]

    def test_an_allowed_licence_that_is_not_the_expected_one_fails(self) -> None:
        metadata = _metadata_of({"pydantic": _meta(License_Expression="Apache-2.0")})
        (problem,) = licences.check_packages(_lock(list(_GOOD)), metadata)[0]
        assert problem.startswith("pydantic: licence 'Apache-2.0' is not the expected")

    def test_a_missing_stack_member_fails(self) -> None:
        names = [n for n in _GOOD if n != "pydantic-core"]
        problems, _ = licences.check_packages(_lock(names), _metadata_of())
        assert "pydantic-core: expected in the resolved runtime set but missing from uv.lock" in (
            problems
        )

    def test_an_unnamed_base_dependency_fails(self) -> None:
        lock = _lock([*_GOOD, "newdep"])
        metadata = _metadata_of({"newdep": _meta(License_Expression="MIT")})
        (problem,) = licences.check_packages(lock, metadata)[0]
        assert problem.startswith("newdep: a new base dependency")

    def test_a_dependencys_extras_are_followed(self) -> None:
        lock = {
            "package": [
                {
                    "name": "roboviva",
                    "source": {"editable": "."},
                    "dependencies": [{"name": "a", "extra": ["fast"]}],
                },
                {"name": "a", "optional-dependencies": {"fast": [{"name": "b"}]}},
                {"name": "b"},
            ]
        }
        assert licences.runtime_closure(lock) == {"a": "base", "b": "base"}

    def test_a_package_only_a_marker_reaches_is_a_note_when_it_is_not_installed(self) -> None:
        marker = {"name": "colorama", "marker": "sys_platform == 'win32'"}
        lock = {
            "package": [
                {
                    "name": "roboviva",
                    "source": {"editable": "."},
                    "dependencies": [{"name": n} for n in _GOOD] + [marker],
                },
                *({"name": n} for n in _GOOD),
                {"name": "colorama"},
            ]
        }
        problems, notes = licences.check_packages(lock, _metadata_of(), require_installed=True)
        assert any("colorama" in p and "new base dependency" in p for p in problems)
        assert "colorama: not installed here (a platform marker), not checked" in notes
        assert not any("not installed, so" in p for p in problems)

    def test_an_unreadable_licence_fails(self) -> None:
        metadata = _metadata_of({"reportlab": _meta(Name="reportlab")})
        (problem,) = licences.check_packages(_lock(list(_GOOD)), metadata)[0]
        assert problem == "reportlab: no licence could be read from its metadata"

    def test_a_transitive_extra_package_needs_only_an_allowed_licence(self) -> None:
        lock = _lock(list(_GOOD), {"server": ["anyio", "weird"]})
        metadata = _metadata_of(
            {"anyio": _meta(License_Expression="MIT"), "weird": _meta(License="GPL-3.0")}
        )
        problems, _ = licences.check_packages(lock, metadata)
        assert [p.split(":")[0] for p in problems] == ["weird"]

    def test_an_uninstalled_package_is_a_note_unless_installation_is_required(self) -> None:
        lock = _lock(list(_GOOD), {"server": ["fastapi"]})
        problems, notes = licences.check_packages(lock, _metadata_of())
        assert problems == []
        assert notes == ["fastapi: not installed here, checked by name only"]
        required, _ = licences.check_packages(lock, _metadata_of(), require_installed=True)
        assert required == ["fastapi: not installed, so its licence cannot be read"]

    def test_the_real_environment_passes(self, capsys: pytest.CaptureFixture[str]) -> None:
        assert licences.main([]) == 0
        assert "check_licenses: ok" in capsys.readouterr().out


def _reader(data: bytes) -> Callable[[], bytes]:
    return lambda: data


class TestFonts:
    @staticmethod
    def _files() -> dict[str, Callable[[], bytes]]:
        ofl = b"SIL OPEN FONT LICENSE Version 1.1 - 26 February 2007"
        files = dict.fromkeys(licences.EXPECTED_FONT_FILES, b"font")
        files["licenses/LiberationSans-OFL.txt"] = ofl
        files["licenses/NotoSansSymbols2-OFL.txt"] = ofl
        files["licenses/RobovivaSymbols-NOTICE.txt"] = b"under the  SIL Open Font\nLicense 1.1"
        return {n: _reader(data) for n, data in files.items()}

    def test_the_bundled_set_is_accepted(self) -> None:
        assert licences.check_fonts(self._files()) == []

    def test_the_real_tree_is_accepted(self) -> None:
        assert licences.check_fonts(licences._tree_files()) == []

    def test_a_stray_font_fails(self) -> None:
        files = self._files()
        files["DejaVuSans.TTF"] = _reader(b"x")
        (problem,) = licences.check_fonts(files)
        assert "DejaVuSans.TTF" in problem

    def test_a_missing_face_or_licence_fails(self) -> None:
        files = self._files()
        del files["LiberationSans-Bold.ttf"]
        del files["licenses/NotoSansSymbols2-OFL.txt"]
        problems = licences.check_fonts(files)
        assert len(problems) == 2
        assert any("LiberationSans-Bold.ttf" in p for p in problems)
        assert any("NotoSansSymbols2-OFL.txt" in p for p in problems)

    def test_a_licence_file_that_is_not_the_ofl_fails(self) -> None:
        files = self._files()
        files["licenses/LiberationSans-OFL.txt"] = _reader(b"All rights reserved.")
        (problem,) = licences.check_fonts(files)
        assert "LiberationSans-OFL.txt" in problem


class TestWheelAvailability:
    def test_the_command_resolves_wheels_only_with_every_extra(self) -> None:
        cmd = availability.command("uv", "3.14", "aarch64-manylinux_2_34")
        assert cmd[:3] == ["uv", "pip", "compile"]
        assert cmd[cmd.index("--only-binary") + 1] == ":all:"
        assert cmd[cmd.index("--python-version") + 1] == "3.14"
        assert cmd[cmd.index("--python-platform") + 1] == "aarch64-manylinux_2_34"
        assert [cmd[i + 1] for i, c in enumerate(cmd) if c == "--extra"] == ["server", "aws"]
        assert "-c" not in cmd

    def test_the_locked_leg_constrains_to_the_lock_and_the_sdist_leg_drops_only_binary(
        self, tmp_path: Path
    ) -> None:
        locked = availability.command("uv", "3.12", "x", constraints=tmp_path / "locked.txt")
        assert locked[locked.index("-c") + 1] == str(tmp_path / "locked.txt")
        assert "--only-binary" in locked
        assert "--only-binary" not in availability.command("uv", "3.12", "x", only_binary=False)

    def test_the_matrix_is_the_one_in_02_section_8_2(self) -> None:
        assert availability.PYTHON_VERSIONS == ("3.12", "3.14")
        assert availability.NEXT_VERSION == "3.15"
        assert set(availability.PLATFORMS) == {
            "aarch64-apple-darwin",
            "x86_64-apple-darwin",
            "x86_64-unknown-linux-gnu",
            "aarch64-unknown-linux-gnu",
            "x86_64-pc-windows-msvc",
            "aarch64-manylinux_2_34",
            "x86_64-manylinux_2_34",
        }

    @staticmethod
    def _scripted(monkeypatch: pytest.MonkeyPatch, replies: dict[str, tuple[bool, str]]) -> None:
        def compile_(cmd: list[str]) -> tuple[bool, str]:
            if "-c" in cmd:
                return replies["locked"]
            return replies["binary" if "--only-binary" in cmd else "anything"]

        monkeypatch.setattr(availability, "_compile", compile_)

    def test_every_leg_agreeing_passes(self, monkeypatch: pytest.MonkeyPatch) -> None:
        ok = (True, "pillow==13.0\n")
        self._scripted(monkeypatch, {"locked": ok, "binary": ok, "anything": ok})
        assert availability.check_one("uv", "3.14", "p", Path("c.txt")) is None

    def test_a_locked_version_without_a_wheel_fails(self, monkeypatch: pytest.MonkeyPatch) -> None:
        bad = (False, "no wheel for pillow==13.0")
        ok = (True, "pillow==13.0\n")
        self._scripted(monkeypatch, {"locked": bad, "binary": ok, "anything": ok})
        problem = availability.check_one("uv", "3.14", "p", Path("c.txt"))
        assert problem is not None
        assert "locked versions" in problem

    def test_a_newest_release_that_is_sdist_only_is_not_hidden_by_only_binary(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        ok = (True, "dep==1.0\n")
        newer = (True, "dep==2.0\n")  # without --only-binary the resolver picks the sdist-only 2.0
        self._scripted(monkeypatch, {"locked": ok, "binary": ok, "anything": newer})
        problem = availability.check_one("uv", "3.14", "p", Path("c.txt"))
        assert problem is not None
        assert "no wheel" in problem
        assert "dep==2.0" in problem

    def test_a_failed_resolution_is_reported_and_fails_the_run(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setattr(availability, "export_constraints", lambda uv, target: None)

        def fake(
            uv: str, version: str, platform: str, constraints: Path | None = None
        ) -> str | None:
            return "no wheel for pillow" if platform == "x86_64-apple-darwin" else None

        monkeypatch.setattr(availability, "check_one", fake)
        assert availability.main(["--python-version", "3.14"]) == 1
        assert "NO WHEEL: no wheel for pillow" in capsys.readouterr().out
        monkeypatch.setattr(availability, "check_one", lambda *_: None)
        assert availability.main(["--next"]) == 0
        assert "21 interpreter/platform pairs" in capsys.readouterr().out

    def test_no_network_is_not_reported_as_a_missing_wheel(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setattr(availability, "export_constraints", lambda uv, target: None)

        def offline(*_: object) -> str | None:
            raise availability.Offline("dns error: failed to lookup address")

        monkeypatch.setattr(availability, "check_one", offline)
        assert availability.main(["--python-version", "3.14", "--platform", "p"]) == 2
        err = capsys.readouterr().err
        assert "could not reach the package index" in err
