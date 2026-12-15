# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The extension points, proven by doubles that touch no core module (06 section 5).

A provider, a template and a renderer plug in through the public registries only. The checks
that need the real sheet builder and the real PDF renderer arrive with M7 and M8.
"""

import dataclasses
import io

import pytest
from pypdf import PdfReader
from roboviva_testing.fakes import FakeProvider, FakeRenderer, FakeTemplate, sample_route
from roboviva_testing.world import World

from roboviva import __version__
from roboviva.api import generate
from roboviva.contract import Outcome, Request
from roboviva.errors import InvalidRequest, InvalidSource
from roboviva.renderers.pdf import PdfRenderer
from roboviva.stores.memory import InMemoryBlobStore


def test_a_registered_provider_runs_generate_end_to_end(world: World) -> None:
    first = generate(Request(source="fake:9"), world.svc)
    again = generate(Request(source="fake:9"), world.svc)
    assert (first.outcome, again.outcome) == (Outcome.RENDERED, Outcome.UNCHANGED)
    assert world.provider.fetches == [None, "v1"]  # the conditional skip on an equal validator
    assert first.artifact is not None
    assert first.artifact.key == "fake/9.pdf"
    assert first.source.display == "Fake route 9"


def test_a_fingerprint_mismatch_ignores_the_stored_validator(world: World) -> None:
    generate(Request(source="fake:9"), world.svc)
    entry = world.cache.get("fake/9.pdf")
    assert entry is not None
    world.cache.put("fake/9.pdf", entry.model_copy(update={"fingerprint": "0.0.0:other"}))
    assert generate(Request(source="fake:9"), world.svc).outcome is Outcome.RENDERED
    assert world.provider.fetches == [None, None]


def test_a_route_without_an_id_renders(world: World) -> None:
    world.provider.routes["3"] = sample_route(None, name=None)
    result = generate(Request(source="fake:3", format="pdf"), world.svc)
    assert result.outcome is Outcome.RENDERED


def test_a_local_provider_is_invisible_unless_allowed(world: World) -> None:
    with pytest.raises(InvalidSource):
        generate(Request(source="local:1"), world.svc)
    allowed = dataclasses.replace(world.svc, allow_local_sources=True)
    assert generate(Request(source="local:1"), allowed).source.provider == "localfake"


def test_a_registered_renderer_serves_its_medium(world: World) -> None:
    world.svc.renderers.register(FakeRenderer())
    world.svc.templates.register(FakeTemplate(id="fake-txt", medium="txt"))
    result = generate(Request(source="fake:1", format="txt", template="fake-txt"), world.svc)
    assert result.artifact is not None
    assert result.artifact.key == "fake/1.fake-txt.txt"
    assert result.filename == "1.fake-txt.txt"
    assert result.content_type == "text/plain; charset=utf-8"
    assert result.data is not None
    assert result.data.decode().splitlines()[0] == "Sample route (2.5 km)"  # the fake's labels


def test_renderer_registry_errors_name_the_available_formats(world: World) -> None:
    world.svc.renderers.register(FakeRenderer())
    with pytest.raises(InvalidRequest, match="available: pdf, txt"):
        generate(Request(source="fake:1", format="html"), world.svc)


def test_the_medium_must_match_the_template(world: World) -> None:
    world.svc.renderers.register(FakeRenderer())
    world.svc.templates.register(FakeTemplate(id="fake-txt", medium="txt"))
    with pytest.raises(InvalidRequest, match="template 'fake-txt' produces txt, not pdf"):
        generate(Request(source="fake:1", format="pdf", template="fake-txt"), world.svc)


class TestFakeTemplateEndToEnd:
    def test_the_real_pdf_renderer_makes_an_a4_sheet_of_the_fake_template(
        self, world: World
    ) -> None:
        renderers = type(world.svc.renderers).default()
        renderers.register(PdfRenderer())
        svc = dataclasses.replace(world.svc, renderers=renderers)
        result = generate(Request(source="fake:1", template="fake-a4"), svc)
        assert result.data is not None
        page = PdfReader(io.BytesIO(result.data)).pages[0]
        assert (round(float(page.mediabox.width)), round(float(page.mediabox.height))) == (595, 842)
        assert "Seite 1 von 1" in page.extract_text()

    def test_the_key_is_qualified_and_classic_stays_unqualified(self, world: World) -> None:
        classic = generate(Request(source="fake:1"), world.svc)
        fake = generate(Request(source="fake:1", template="fake-a4"), world.svc)
        assert classic.artifact is not None
        assert fake.artifact is not None
        assert (classic.artifact.key, fake.artifact.key) == ("fake/1.pdf", "fake/1.fake-a4.pdf")
        assert (classic.filename, fake.filename) == ("1.pdf", "1.fake-a4.pdf")
        assert world.blobs.stat("fake/1.pdf") is not None
        assert world.blobs.stat("fake/1.fake-a4.pdf") is not None  # two artifacts, no collision

    def test_the_result_names_the_template(self, world: World) -> None:
        result = generate(Request(source="fake:1", template="fake-a4"), world.svc)
        assert (result.template.id, result.template.version) == ("fake-a4", "1")

    def test_the_stored_fingerprint_names_the_template(self, world: World) -> None:
        generate(Request(source="fake:1", template="fake-a4"), world.svc)
        entry = world.cache.get("fake/1.fake-a4.pdf")
        assert entry is not None
        assert entry.fingerprint == f"{__version__}:pdf:1:fake-a4:1"
        info = world.blobs.stat("fake/1.fake-a4.pdf")
        assert info is not None
        assert info.metadata["fingerprint"] == entry.fingerprint

    def test_bumping_the_template_version_is_a_miss_that_sends_no_validator(
        self, world: World
    ) -> None:
        generate(Request(source="fake:1", template="fake-a4"), world.svc)
        templates = type(world.svc.templates).default()
        templates.register(FakeTemplate(version="2"))
        svc = dataclasses.replace(world.svc, templates=templates)
        result = generate(Request(source="fake:1", template="fake-a4"), svc)
        assert result.outcome is Outcome.RENDERED
        assert result.template.version == "2"
        assert world.provider.fetches == [None, None]
        assert world.renderer.calls == 2
        entry = world.cache.get("fake/1.fake-a4.pdf")
        assert entry is not None
        assert entry.fingerprint.endswith(":fake-a4:2")

    def test_each_template_has_its_own_unchanged_state(self, world: World) -> None:
        generate(Request(source="fake:1"), world.svc)
        other = generate(Request(source="fake:1", template="fake-a4"), world.svc)
        assert other.outcome is Outcome.RENDERED  # classic's entry does not answer for fake-a4
        assert generate(Request(source="fake:1", template="fake-a4"), world.svc).outcome is (
            Outcome.UNCHANGED
        )

    def test_transports_cannot_select_a_template(self) -> None:
        with pytest.raises(InvalidRequest, match="unknown parameter 'template'"):
            Request.from_params({"source": ["1"], "template": ["fake-a4"]})


def test_a_second_provider_changes_no_core_module(world: World) -> None:
    class Other(FakeProvider):
        name = "other"
        label = "Other"
        hint = "another route"
        prefix = "other"

    world.svc.providers.register(Other())
    result = generate(
        Request(source="other:5"), dataclasses.replace(world.svc, blobs=InMemoryBlobStore())
    )
    assert result.artifact is not None
    assert result.artifact.key == "other/5.pdf"
