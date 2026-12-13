# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Every model is pydantic-complete on every leg (the 3.12/3.13 forward-reference check)."""

import importlib
import pkgutil

import pytest
from pydantic import BaseModel
from pydantic_settings import BaseSettings

import roboviva
from roboviva._base import Model


def _import_everything() -> None:
    for info in pkgutil.walk_packages(roboviva.__path__, "roboviva."):
        if info.name.startswith("roboviva.adapters") or info.name == "roboviva.__main__":
            continue
        try:
            importlib.import_module(info.name)
        except ModuleNotFoundError as exc:  # pragma: no cover - modules of later milestones
            pytest.fail(f"{info.name} does not import: {exc}")


def _subclasses(base: type) -> set[type]:
    found: set[type] = set()
    for sub in base.__subclasses__():  # type: ignore[var-annotated]
        found.add(sub)
        found |= _subclasses(sub)
    return found


def _models() -> list[type[BaseModel]]:
    _import_everything()
    models = {m for m in _subclasses(BaseModel) if m.__module__.startswith("roboviva.")}
    return sorted(models, key=lambda m: f"{m.__module__}.{m.__qualname__}")


def test_the_model_census_is_not_empty() -> None:
    names = {m.__name__ for m in _models()}
    assert {"Entry", "Route", "Request", "Result", "Template", "Problem", "Event"} <= names
    assert {"Settings", "SettingsBase", "CacheEntry", "HttpRequest", "CueSheet"} <= names


@pytest.mark.parametrize("model", _models(), ids=lambda m: m.__qualname__)
def test_every_model_is_pydantic_complete(model: type[BaseModel]) -> None:
    assert model.__pydantic_complete__, f"{model.__qualname__} is incomplete: model_rebuild()"


def test_the_shared_base_is_what_the_models_use() -> None:
    for model in _models():
        assert issubclass(model, Model | BaseSettings), model


def test_no_module_imports_a_model_annotation_under_type_checking() -> None:
    """A TYPE_CHECKING import of a name used in a field annotation leaves the model incomplete."""
    import ast
    from pathlib import Path

    offenders: list[str] = []
    for path in Path(roboviva.__path__[0]).rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        guarded = {
            alias.asname or alias.name
            for node in ast.walk(tree)
            if isinstance(node, ast.If) and "TYPE_CHECKING" in ast.unparse(node.test)
            for stmt in node.body
            if isinstance(stmt, ast.ImportFrom)
            for alias in stmt.names
        }
        for cls in (n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)):
            if not any(
                "Model" in ast.unparse(b) or "Settings" in ast.unparse(b) for b in cls.bases
            ):
                continue
            for stmt in cls.body:
                if isinstance(stmt, ast.AnnAssign) and guarded & {
                    n.id for n in ast.walk(stmt.annotation) if isinstance(n, ast.Name)
                }:
                    offenders.append(f"{path.name}:{cls.name}")
    assert not offenders
