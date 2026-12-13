# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The harness loader (NewBackend), its ping, and the divergences hook (06 sections 2.2 and 3.3)."""

import importlib
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

import roboviva

HARNESS_TESTS = Path(__file__).resolve().parents[2] / "harness" / "tests"
HARNESS_MODULES = ("sut", "conftest", "divergences", "new_backend", "cuesheet", "tex2markup")


@pytest.fixture
def harness() -> Iterator[SimpleNamespace]:
    """Import the harness modules from harness/tests, then forget them again."""
    saved = {name: sys.modules.pop(name, None) for name in HARNESS_MODULES}
    sys.path.insert(0, str(HARNESS_TESTS))
    try:
        yield SimpleNamespace(
            sut=importlib.import_module("sut"),
            conftest=importlib.import_module("conftest"),
            divergences=importlib.import_module("divergences"),
        )
    finally:
        sys.path.remove(str(HARNESS_TESTS))
        for name in HARNESS_MODULES:
            sys.modules.pop(name, None)
            if saved[name] is not None:
                sys.modules[name] = saved[name]  # type: ignore[assignment]


def test_ping_reports_python_and_version(harness: SimpleNamespace) -> None:
    sut = harness.sut.Sut(harness.sut.make_backend("new"))
    try:
        result = sut.ping()
    finally:
        sut.close()
    assert result == {"python": sys.version, "roboviva": roboviva.__version__}


def test_unimplemented_operation_is_not_implemented_error(harness: SimpleNamespace) -> None:
    sut = harness.sut.Sut(harness.sut.make_backend("new"))
    with pytest.raises(NotImplementedError, match="'paragraph_markup'"):
        sut.paragraph_markup("x")


def test_private_names_are_not_operations(harness: SimpleNamespace) -> None:
    backend = harness.sut.make_backend("new")
    with pytest.raises(NotImplementedError):
        backend.call("_ops")


def test_divergence_map_lists_the_string_id_entry(harness: SimpleNamespace) -> None:
    assert harness.divergences.DIVERGENCES == {
        "test_cue_model.py::test_route_repr[string_id]": harness.divergences.STRING_ROUTE_ID
    }


class _Item:
    def __init__(self, filename: str, name: str) -> None:
        self.path = Path(filename)
        self.name = name
        self.markers: list[Any] = []

    def add_marker(self, marker: Any) -> None:
        self.markers.append(marker)


class _Config:
    def __init__(
        self, sut: str, *, k: str = "", m: str = "", args: tuple[str, ...] = ("tests",)
    ) -> None:
        self._options = {"--sut": sut, "-k": k, "-m": m}
        self.args = list(args)
        # A plain `pytest` run takes its arguments from testpaths in pytest.ini.
        self.args_source = (
            pytest.Config.ArgsSource.TESTPATHS
            if args == ("tests",)
            else pytest.Config.ArgsSource.ARGS
        )

    def getoption(self, name: str) -> str:
        return self._options[name]


@pytest.fixture
def divergence_map(harness: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.setattr(harness.conftest, "DIVERGENCES", {"test_a.py::test_x[p]": "K.md#anchor"})
    return harness.conftest  # type: ignore[no-any-return]


def test_hook_marks_strict_xfail_under_new(divergence_map: ModuleType) -> None:
    hit, miss = _Item("test_a.py", "test_x[p]"), _Item("test_a.py", "test_y")
    divergence_map._apply_divergences(_Config("new"), [hit, miss])
    (marker,) = hit.markers
    assert marker.name == "xfail"
    assert marker.kwargs == {"strict": True, "reason": "see K.md#anchor"}
    assert miss.markers == []


def test_hook_is_inert_under_legacy(divergence_map: ModuleType) -> None:
    hit = _Item("test_a.py", "test_x[p]")
    divergence_map._apply_divergences(_Config("legacy"), [hit])
    assert hit.markers == []
    # not even the stale-entry check runs: the map names a test that was not collected
    divergence_map._apply_divergences(_Config("legacy"), [])


def test_stale_entry_is_a_usage_error_on_a_full_run(divergence_map: ModuleType) -> None:
    with pytest.raises(pytest.UsageError, match=r"test_a\.py::test_x\[p\]"):
        divergence_map._apply_divergences(_Config("new"), [_Item("test_a.py", "other")])


def test_stale_entry_for_an_uncollected_file_fails_a_full_run(
    harness: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(harness.conftest, "DIVERGENCES", {"test_no_such_file.py::test_x": "K.md#a"})
    with pytest.raises(pytest.UsageError, match="test_no_such_file"):
        harness.conftest._apply_divergences(_Config("new"), [_Item("test_a.py", "t")])


def test_directory_prefix_in_a_key_is_normalised(
    harness: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(harness.conftest, "DIVERGENCES", {"tests/test_a.py::t": "K.md#a"})
    item = _Item("test_a.py", "t")
    harness.conftest._apply_divergences(_Config("new"), [item])
    assert len(item.markers) == 1


def test_stale_check_skipped_for_narrowed_runs(divergence_map: ModuleType) -> None:
    divergence_map._apply_divergences(_Config("new", k="foo"), [])
    divergence_map._apply_divergences(_Config("new", m="live"), [])
    divergence_map._apply_divergences(
        _Config("new", args=("test_b.py",)), [_Item("test_b.py", "t")]
    )
