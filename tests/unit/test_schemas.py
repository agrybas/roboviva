# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""docs/schemas/*.json equal the generated schemas of the ten public models (02 section 2.5)."""

import importlib.util
import json
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[2]
PUBLIC = {
    "Request", "Result", "Artifact", "TemplateRef", "SourceRef", "Problem", "Entry", "Route",
    "CueSheet", "Template",
}  # fmt: skip


def _tool() -> ModuleType:
    spec = importlib.util.spec_from_file_location("gen_schemas", ROOT / "tools" / "gen_schemas.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_committed_schemas_are_current() -> None:
    assert _tool().main(["--check"]) == 0


def test_exactly_the_ten_public_models_are_snapshotted() -> None:
    assert {p.stem for p in (ROOT / "docs" / "schemas").glob("*.json")} == PUBLIC
    assert set(_tool().generate()) == {f"{name}.json" for name in PUBLIC}


def test_files_have_sorted_keys_and_a_trailing_newline() -> None:
    for path in (ROOT / "docs" / "schemas").glob("*.json"):
        text = path.read_text(encoding="utf-8")
        assert text.endswith("}\n")
        assert (
            text
            == json.dumps(json.loads(text), indent=2, sort_keys=True, ensure_ascii=False) + "\n"
        )


def test_result_schema_never_documents_data() -> None:
    schema = json.loads((ROOT / "docs" / "schemas" / "Result.json").read_text(encoding="utf-8"))
    assert "data" not in schema["properties"]


def test_the_request_schema_documents_the_optional_template_default() -> None:
    schema = json.loads((ROOT / "docs" / "schemas" / "Request.json").read_text(encoding="utf-8"))
    assert schema["properties"]["template"]["default"] == "classic"
    assert "template" not in schema.get("required", [])


def test_check_detects_a_stale_and_a_missing_schema(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    tool = _tool()
    monkeypatch.setattr(tool, "SCHEMAS", tmp_path)
    assert tool.main(["--check"]) == 1  # everything missing
    assert tool.main([]) == 0  # writes
    assert tool.main(["--check"]) == 0
    (tmp_path / "Request.json").write_text("{}\n", encoding="utf-8")
    assert tool.main(["--check"]) == 1
    assert "Request.json is stale" in capsys.readouterr().err
    (tmp_path / "Stray.json").write_text("{}\n", encoding="utf-8")
    assert (
        tool.main([]) == 0
    )  # rewriting fixes the stale one; a stray file is only reported by --check
    assert tool.main(["--check"]) == 1
    assert "Stray.json has no model" in capsys.readouterr().err
