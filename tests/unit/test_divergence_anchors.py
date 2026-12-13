# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Divergence-map anchors are headings of KNOWN_DIVERGENCES.md, and listed tests are mapped.

06-testing-and-parity.md section 3.3.
"""

import importlib
import re
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

HARNESS = Path(__file__).resolve().parents[2] / "harness"
DOC = HARNESS / "KNOWN_DIVERGENCES.md"
NODE_ID = re.compile(r"^[\w.-]+\.py::\w+(\[[^\]]+\])?$")


@pytest.fixture
def divergences() -> Iterator[dict[str, str]]:
    sys.path.insert(0, str(HARNESS / "tests"))
    sys.modules.pop("divergences", None)
    try:
        yield dict(importlib.import_module("divergences").DIVERGENCES)
    finally:
        sys.path.remove(str(HARNESS / "tests"))
        sys.modules.pop("divergences", None)


def _slug(heading: str) -> str:
    """The GitHub anchor of a heading: lower-case, punctuation dropped, spaces to hyphens."""
    return re.sub(r"[^\w\- ]", "", heading.strip().lower()).replace(" ", "-")


def _accepted_section() -> str:
    text = DOC.read_text(encoding="utf-8")
    return text[text.index("## Accepted divergences") :]


def test_every_anchor_is_a_heading(divergences: dict[str, str]) -> None:
    slugs = {_slug(m) for m in re.findall(r"^### (.+)$", _accepted_section(), re.MULTILINE)}
    for node, anchor in divergences.items():
        assert NODE_ID.match(node), node
        doc, _, slug = anchor.partition("#")
        assert doc == "KNOWN_DIVERGENCES.md", anchor
        assert slug in slugs, f"{node}: no heading for {anchor}"


def test_every_listed_test_is_in_the_map(divergences: dict[str, str]) -> None:
    listed: set[str] = set()
    for block in re.findall(r"^\*\*Tests:\*\*(.*?)(?:\n\n|\Z)", _accepted_section(), re.M | re.S):
        listed |= set(re.findall(r"[\w.-]+\.py::\w+(?:\[[^\]]+\])?", block))
    assert listed <= set(divergences), sorted(listed - set(divergences))


def test_slug() -> None:
    assert _slug("A caret (and other) no longer aborts!") == "a-caret-and-other-no-longer-aborts"
