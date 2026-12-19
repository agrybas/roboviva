# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The documents whose ``classic`` PDF output is pinned, and the pin of one PDF.

A stored artifact keeps being served while the renderer's ``revision`` stays the same, so a change
that moves anything on a ``classic`` page must come with a new revision. These pins make that
visible. A pin is the SHA-256 of the *decompressed* page content streams (every glyph position),
not of the file: the file bytes depend on the zlib build, the content does not.

``tools/gen_classic_pdf_pins.py`` writes ``classic_pdf_pins.json`` from these functions; nothing in
the file is typed by hand.
"""

from __future__ import annotations

import hashlib
import io
import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pypdf import PdfReader

from roboviva.model import Entry, Route
from roboviva.renderers.pdf import PdfRenderer
from roboviva.sheet.builder import build_sheet

if TYPE_CHECKING:
    from collections.abc import Iterator

__all__ = ["PINS_FILE", "compute_pins", "content_pin", "documents"]

ROOT = Path(__file__).resolve().parents[3]
HARNESS = ROOT / "harness"
PINS_FILE = Path(__file__).resolve().parent / "classic_pdf_pins.json"


def content_pin(pdf: bytes) -> dict[str, Any]:
    """Page count and the SHA-256 of the decompressed content streams of every page."""
    reader = PdfReader(io.BytesIO(pdf))
    digest = hashlib.sha256()
    for page in reader.pages:
        contents = page.get_contents()
        digest.update(b"" if contents is None else contents.get_data())
        digest.update(b"\x0c")
    return {"pages": len(reader.pages), "content_sha256": digest.hexdigest()}


def _stress_route() -> Route:
    """A route whose rows overflow the page and the frame widths (long words, long notes)."""
    entries = tuple(
        Entry(
            instruction="R" if n % 2 else "L",
            description=f"Extraordinarily-long-street-name-{n} " + "word " * (n % 9),
            absolute_distance=n * 0.7,
            note="a long italic note that wraps over several lines " * (n % 3),
            for_distance=0.7,
        )
        for n in range(120)
    )
    return Route(entries=entries, length_mi=84.0, id=7, name="Stress " + "long " * 12,
                 elevation_gain_ft=3456.0)  # fmt: skip


def documents() -> Iterator[tuple[str, Route]]:
    """Every pinned document: the approval routes, the markup-corpus documents, one stress route."""
    sys.path.insert(0, str(HARNESS / "tests"))
    sys.path.insert(0, str(ROOT / "tests" / "support"))
    sys.modules.pop("new_backend", None)
    try:
        import new_backend

        ops = new_backend.Ops()
        index = json.loads((HARNESS / "golden/approval/index.json").read_text(encoding="utf-8"))
        for golden in index:
            recorded = HARNESS / "corpus/approval" / f"{golden['name']}-{golden['route_id']}.json"
            response = json.loads(recorded.read_text(encoding="utf-8"))["response"]
            script = [
                {"status": 200, "headers": {"ETag": response["etag"]}, "body": response["body"]}
            ]
            fetched = ops.fetch_json(golden["route_id"], None, script)
            if fetched["ok"]:
                yield f"approval/{golden['name']}", Route.model_validate(fetched["route"])
    finally:
        sys.path.remove(str(HARNESS / "tests"))
        sys.path.remove(str(ROOT / "tests" / "support"))
        sys.modules.pop("new_backend", None)
    corpus = json.loads((HARNESS / "corpus/markup/documents.json").read_text(encoding="utf-8"))
    for document in corpus:
        try:
            route = Route.model_validate(document["route"])
        except (TypeError, ValueError):  # the string route id cannot be built (pending divergence)
            continue
        yield f"markup/{document['name']}", route
    yield "stress/long-rows", _stress_route()


def compute_pins() -> dict[str, dict[str, Any]]:
    """The pin of every document, rendered with ``classic`` by the current tree."""
    renderer = PdfRenderer()
    return {name: content_pin(renderer.render(build_sheet(route))) for name, route in documents()}
