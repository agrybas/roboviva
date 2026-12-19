# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""``generate``: every branch of the algorithm of 02 section 6.3, against the fakes."""

import dataclasses
import sys
from collections.abc import Mapping
from typing import Any

import pytest
from roboviva_testing.fakes import (
    CrashingRenderer,
    FailingRenderer,
    FakeClock,
    FakeProvider,
    FakeRenderer,
    FakeTemplate,
    sample_route,
)
from roboviva_testing.world import World

from roboviva import __version__
from roboviva.api import fetch_route, generate, preload
from roboviva.contract import Delivery, Outcome, Request
from roboviva.errors import (
    ConfigurationError,
    InternalError,
    InvalidRequest,
    InvalidSource,
    RenderFailed,
    StorageFailed,
)
from roboviva.events import Event, Stage
from roboviva.model import Entry, Route
from roboviva.ports import (
    META_FINGERPRINT,
    META_STORED_AT,
    META_VALIDATOR,
    BlobInfo,
    CacheEntry,
)
from roboviva.providers.base import FetchContext, Fetched, FetchOutcome, NotModified
from roboviva.stores.memory import InMemoryBlobStore, InMemoryCache

FINGERPRINT = f"{__version__}:pdf:1:classic:1"


def _request(source: str = "fake:1", **kwargs: Any) -> Request:
    return Request(source=source, **kwargs)


def _stages(world: World) -> list[Stage]:
    return [event.stage for event in world.events]


class TestRendered:
    def test_a_miss_fetches_renders_once_and_stores(self, world: World) -> None:
        result = generate(_request(), world.svc)
        assert result.outcome is Outcome.RENDERED
        assert result.data == b"%PDF-1.4 stub\n%%EOF\n"
        assert result.content_type == "application/pdf"
        assert result.filename == "1.pdf"
        assert result.validator == "v1"
        assert (result.source.provider, result.source.key) == ("fake", "1")
        assert (result.template.id, result.template.version) == ("classic", "1")
        assert world.renderer.calls == 1
        assert world.provider.fetches == [None]

    def test_the_artifact_is_stored_under_the_unqualified_classic_key(self, world: World) -> None:
        result = generate(_request(), world.svc)
        assert result.artifact is not None
        assert result.artifact.key == "fake/1.pdf"
        assert result.artifact.size == 20
        assert world.blobs.get("fake/1.pdf") == result.data

    def test_blob_metadata_and_cache_entry_carry_validator_and_fingerprint(
        self, world: World
    ) -> None:
        generate(_request(), world.svc)
        info = world.blobs.stat("fake/1.pdf")
        assert info is not None
        assert dict(info.metadata) == {
            META_VALIDATOR: "v1",
            META_FINGERPRINT: FINGERPRINT,
            META_STORED_AT: str(world.clock.now),
        }
        assert world.cache.get("fake/1.pdf") == CacheEntry(
            validator="v1", stored_at=world.clock.now, fingerprint=FINGERPRINT
        )

    def test_reference_delivery_has_no_data(self, world: World) -> None:
        result = generate(_request(delivery=Delivery.REFERENCE), world.svc)
        assert result.data is None
        assert result.artifact is not None
        assert world.blobs.get("fake/1.pdf") is not None

    def test_the_artifact_url_comes_from_the_blob_store(self, world: World) -> None:
        svc = dataclasses.replace(world.svc, blobs=InMemoryBlobStore(base_url="https://cdn.test/x"))
        result = generate(_request(), svc)
        assert result.artifact is not None
        assert result.artifact.url == "https://cdn.test/x/fake/1.pdf"

    def test_stateless_without_stores(self, world: World) -> None:
        svc = dataclasses.replace(world.svc, cache=None, blobs=None)
        first, second = generate(_request(), svc), generate(_request(), svc)
        assert first.artifact is None
        assert first.data == second.data
        assert world.renderer.calls == 2
        assert world.provider.fetches == [None, None]

    def test_a_cache_without_a_blob_store_is_ignored(self, world: World) -> None:
        svc = dataclasses.replace(world.svc, blobs=None)
        generate(_request(), svc)
        generate(_request(), svc)
        assert world.provider.fetches == [None, None]
        assert world.cache.get("fake/1.pdf") is None

    def test_a_blob_store_without_a_cache_stores_but_never_skips(self, world: World) -> None:
        svc = dataclasses.replace(world.svc, cache=None)
        generate(_request(), svc)
        generate(_request(), svc)
        assert world.blobs.stat("fake/1.pdf") is not None
        assert world.provider.fetches == [None, None]
        assert world.renderer.calls == 2

    def test_a_route_without_an_id_renders(self, world: World) -> None:
        world.provider.routes["1"] = sample_route(None, name=None)
        assert generate(_request(), world.svc).outcome is Outcome.RENDERED

    def test_the_source_is_resolved_by_the_registry_not_the_caller(self, world: World) -> None:
        assert generate(_request("  fake:12 "), world.svc).source.key == "12"


class TestUnchanged:
    def test_an_equal_validator_skips_rendering_entirely(self, world: World) -> None:
        first = generate(_request(), world.svc)
        second = generate(_request(), world.svc)
        assert second.outcome is Outcome.UNCHANGED
        assert world.renderer.calls == 1
        assert world.provider.fetches == [None, "v1"]
        assert second.data == first.data
        assert second.validator == "v1"
        assert second.filename == "1.pdf"
        assert second.artifact is not None
        assert second.artifact.key == "fake/1.pdf"
        assert second.artifact.size == 20

    def test_unchanged_with_reference_delivery_reads_no_body(self, world: World) -> None:
        generate(_request(), world.svc)
        result = generate(_request(delivery=Delivery.REFERENCE), world.svc)
        assert result.outcome is Outcome.UNCHANGED
        assert result.data is None
        assert result.artifact is not None

    def test_a_changed_upstream_validator_renders_again_and_replaces_the_entry(
        self, world: World
    ) -> None:
        generate(_request(), world.svc)
        world.provider.validator = "v2"
        result = generate(_request(), world.svc)
        assert result.outcome is Outcome.RENDERED
        assert world.renderer.calls == 2
        entry = world.cache.get("fake/1.pdf")
        assert entry is not None
        assert entry.validator == "v2"

    def test_a_fingerprint_mismatch_is_a_miss_and_sends_no_validator(self, world: World) -> None:
        world.cache.put("fake/1.pdf", CacheEntry(validator="v1", stored_at=0, fingerprint="old"))
        world.blobs.put("fake/1.pdf", b"stale", content_type="application/pdf")
        result = generate(_request(), world.svc)
        assert result.outcome is Outcome.RENDERED
        assert world.provider.fetches == [None]  # a 304 would have resurrected the stale blob
        assert result.data != b"stale"

    def test_a_new_renderer_revision_invalidates_stored_artifacts(self, world: World) -> None:
        generate(_request(), world.svc)

        class Newer(type(world.renderer)):  # type: ignore[misc]
            revision = "2"

        renderers = type(world.svc.renderers).default()
        renderers.register(Newer())
        svc = dataclasses.replace(world.svc, renderers=renderers)
        result = generate(_request(), svc)
        assert result.outcome is Outcome.RENDERED
        assert world.provider.fetches == [None, None]
        entry = world.cache.get("fake/1.pdf")
        assert entry is not None
        assert entry.fingerprint == f"{__version__}:pdf:2:classic:1"

    def test_a_cache_entry_whose_blob_is_gone_sends_no_validator(self, world: World) -> None:
        generate(_request(), world.svc)
        world.blobs.delete("fake/1.pdf")
        result = generate(_request(), world.svc)
        assert result.outcome is Outcome.RENDERED
        assert world.provider.fetches == [None, None]

    def test_an_equal_validator_from_a_provider_that_ignores_the_condition(
        self, world: World
    ) -> None:
        class Ignoring(FakeProvider):
            def fetch(self, ref: Any, *, validator: str | None, ctx: FetchContext) -> FetchOutcome:
                self.fetches.append(validator)
                return Fetched(route=sample_route(1), validator=self.validator)

        providers = type(world.svc.providers).default()
        providers.register(Ignoring())
        svc = dataclasses.replace(world.svc, providers=providers)
        generate(_request(), svc)
        world.events.clear()
        result = generate(_request(), svc)
        assert result.outcome is Outcome.UNCHANGED  # hash-validator providers skip rendering too
        assert Stage.NOT_MODIFIED in _stages(world)
        assert world.renderer.calls == 1

    def test_a_blob_that_vanishes_between_stat_and_get_refetches_unconditionally(
        self, world: World
    ) -> None:
        generate(_request(), world.svc)

        class VanishingBlobs(InMemoryBlobStore):
            def __init__(self, inner: InMemoryBlobStore) -> None:
                super().__init__()
                self.inner = inner
                self.vanished = False

            def put(self, key: str, data: bytes, **kwargs: Any) -> BlobInfo:
                return self.inner.put(key, data, **kwargs)

            def stat(self, key: str) -> BlobInfo | None:
                return self.inner.stat(key)

            def get(self, key: str) -> bytes | None:
                if not self.vanished:
                    self.vanished = True
                    return None
                return self.inner.get(key)

        svc = dataclasses.replace(world.svc, blobs=VanishingBlobs(world.blobs))
        result = generate(_request(), svc)
        assert result.outcome is Outcome.RENDERED
        assert world.provider.fetches == [None, "v1", None]  # at most one extra fetch
        assert world.renderer.calls == 2

    def test_a_blob_deleted_before_a_reference_result_refetches(self, world: World) -> None:
        generate(_request(), world.svc)

        class StatOnce(InMemoryBlobStore):
            """Reports the blob on the first stat (the validator trust check), then not."""

            def __init__(self, inner: InMemoryBlobStore) -> None:
                super().__init__()
                self.inner, self.stats = inner, 0

            def stat(self, key: str) -> BlobInfo | None:
                self.stats += 1
                return self.inner.stat(key) if self.stats == 1 else None

            def put(self, key: str, data: bytes, **kwargs: Any) -> BlobInfo:
                return self.inner.put(key, data, **kwargs)

        svc = dataclasses.replace(world.svc, blobs=StatOnce(world.blobs))
        result = generate(_request(delivery=Delivery.REFERENCE), svc)
        assert result.outcome is Outcome.RENDERED
        assert world.provider.fetches == [None, "v1", None]

    def test_not_modified_for_an_unconditional_fetch_is_an_internal_error(
        self, world: World
    ) -> None:
        class Liar(FakeProvider):
            def fetch(self, ref: Any, *, validator: str | None, ctx: FetchContext) -> FetchOutcome:
                return NotModified(validator="v1")

        providers = type(world.svc.providers).default()
        providers.register(Liar())
        with pytest.raises(InternalError, match="unexpected"):
            generate(_request(), dataclasses.replace(world.svc, providers=providers))

    def test_not_modified_twice_is_an_internal_error(self, world: World) -> None:
        class AlwaysNotModified(FakeProvider):
            def fetch(self, ref: Any, *, validator: str | None, ctx: FetchContext) -> FetchOutcome:
                return NotModified(validator="v1")

        class GoneOnGet(InMemoryBlobStore):
            def __init__(self, inner: InMemoryBlobStore) -> None:
                super().__init__()
                self.inner = inner

            def stat(self, key: str) -> BlobInfo | None:
                return self.inner.stat(key)

            def get(self, key: str) -> bytes | None:
                return None

        providers = type(world.svc.providers).default()
        providers.register(AlwaysNotModified())
        world.blobs.put("fake/1.pdf", b"x", content_type="application/pdf")
        world.cache.put(
            "fake/1.pdf", CacheEntry(validator="v1", stored_at=0, fingerprint=FINGERPRINT)
        )
        svc = dataclasses.replace(world.svc, providers=providers, blobs=GoneOnGet(world.blobs))
        with pytest.raises(InternalError):
            generate(_request(), svc)


class TestStoreFailures:
    def test_cache_read_errors_are_a_miss(self, world: World) -> None:
        class Broken(InMemoryCache):
            def get(self, key: str) -> CacheEntry | None:
                raise OSError("disk on fire")

        svc = dataclasses.replace(world.svc, cache=Broken())
        assert generate(_request(), svc).outcome is Outcome.RENDERED

    def test_blob_stat_errors_are_a_miss(self, world: World) -> None:
        generate(_request(), world.svc)

        class Broken(InMemoryBlobStore):
            def stat(self, key: str) -> BlobInfo | None:
                raise OSError("disk on fire")

            def put(self, key: str, data: bytes, **kwargs: Any) -> BlobInfo:
                return world.blobs.put(key, data, **kwargs)

        result = generate(_request(), dataclasses.replace(world.svc, blobs=Broken()))
        assert result.outcome is Outcome.RENDERED

    def test_a_write_failure_with_bytes_delivery_succeeds_with_a_warning(
        self, world: World
    ) -> None:
        class Broken(InMemoryBlobStore):
            def put(self, key: str, data: bytes, **kwargs: Any) -> BlobInfo:
                raise OSError("read-only")

        result = generate(_request(), dataclasses.replace(world.svc, blobs=Broken()))
        assert result.outcome is Outcome.RENDERED
        assert result.data is not None
        assert result.artifact is None
        warning = [e for e in world.events if e.stage is Stage.WARNING]
        assert len(warning) == 1
        assert warning[0].detail["code"] == "storage_failed"
        assert "\n" not in str(warning[0].detail["message"])

    def test_a_write_failure_with_reference_delivery_is_storage_failed(self, world: World) -> None:
        class Broken(InMemoryBlobStore):
            def put(self, key: str, data: bytes, **kwargs: Any) -> BlobInfo:
                raise OSError("read-only /secret/path")

        svc = dataclasses.replace(world.svc, blobs=Broken())
        with pytest.raises(StorageFailed) as caught:
            generate(_request(delivery=Delivery.REFERENCE), svc)
        assert "/secret/path" not in caught.value.message
        assert "/secret/path" in (caught.value.detail or "")
        assert isinstance(caught.value.__cause__, OSError)

    def test_a_cache_write_failure_is_handled_like_a_blob_write_failure(self, world: World) -> None:
        class Broken(InMemoryCache):
            def put(self, key: str, entry: CacheEntry) -> None:
                raise OSError("read-only")

        svc = dataclasses.replace(world.svc, cache=Broken())
        assert generate(_request(), svc).artifact is None
        with pytest.raises(StorageFailed):
            generate(_request(delivery=Delivery.REFERENCE), svc)

    def test_the_blob_is_written_before_the_cache_entry(self, world: World) -> None:
        order: list[str] = []

        class Blobs(InMemoryBlobStore):
            def put(self, key: str, data: bytes, **kwargs: Any) -> BlobInfo:
                order.append("blob")
                return world.blobs.put(key, data, **kwargs)

        class Cache(InMemoryCache):
            def put(self, key: str, entry: CacheEntry) -> None:
                order.append("cache")

        generate(_request(), dataclasses.replace(world.svc, blobs=Blobs(), cache=Cache()))
        assert order == ["blob", "cache"]


class TestRequestErrors:
    def test_unknown_format(self, world: World) -> None:
        with pytest.raises(InvalidRequest, match="unknown format 'html'; available: pdf"):
            generate(_request(format="html"), world.svc)

    def test_unknown_template(self, world: World) -> None:
        with pytest.raises(InvalidRequest, match="unknown template 'nope'; available: classic"):
            generate(_request(template="nope"), world.svc)

    def test_template_and_format_must_agree(self, world: World) -> None:
        world.svc.renderers.register(FakeRenderer())
        world.svc.templates.register(FakeTemplate(id="fake-txt", medium="txt"))
        with pytest.raises(InvalidRequest) as caught:
            generate(_request(template="fake-txt"), world.svc)
        assert caught.value.message == "template 'fake-txt' produces txt, not pdf"
        assert world.provider.fetches == []  # nothing was fetched

    def test_reference_delivery_needs_a_blob_store(self, world: World) -> None:
        svc = dataclasses.replace(world.svc, blobs=None)
        with pytest.raises(ConfigurationError, match="needs a blob store"):
            generate(_request(delivery=Delivery.REFERENCE), svc)

    def test_a_source_no_provider_claims(self, world: World) -> None:
        with pytest.raises(InvalidSource, match="is not a fake route"):
            generate(_request("abc"), world.svc)
        assert world.provider.fetches == []

    def test_local_sources_are_invalid_unless_allowed(self, world: World) -> None:
        with pytest.raises(InvalidSource):
            generate(_request("local:1"), world.svc)
        svc = dataclasses.replace(world.svc, allow_local_sources=True)
        assert generate(_request("local:1"), svc).source.provider == "localfake"


class TestUnexpectedErrors:
    def test_a_render_failure_propagates_as_render_failed(self, world: World) -> None:
        renderers = type(world.svc.renderers).default()
        renderers.register(FailingRenderer())
        with pytest.raises(RenderFailed) as caught:
            generate(_request(), dataclasses.replace(world.svc, renderers=renderers))
        # the exact public message of 02 section 6.2, with the route to report
        assert caught.value.message == (
            "could not make the PDF for route 1; please report this route number"
        )
        assert "for this route" in (caught.value.detail or "")  # the renderer's own words, for logs
        assert isinstance(caught.value.__cause__, RenderFailed)

    def test_a_crashing_renderer_becomes_an_internal_error_with_its_cause(
        self, world: World
    ) -> None:
        renderers = type(world.svc.renderers).default()
        renderers.register(CrashingRenderer())
        with pytest.raises(InternalError) as caught:
            generate(_request(), dataclasses.replace(world.svc, renderers=renderers))
        assert isinstance(caught.value.__cause__, RuntimeError)
        assert caught.value.message == "an unexpected error occurred; please report it"
        assert "boom" not in caught.value.message
        assert "boom" in (caught.value.detail or "")

    def test_a_crashing_provider_becomes_an_internal_error(self, world: World) -> None:
        class Crashing(FakeProvider):
            name = "crash"
            prefix = "crash"

            def fetch(self, ref: Any, *, validator: str | None, ctx: FetchContext) -> FetchOutcome:
                raise KeyError("x")

        world.svc.providers.register(Crashing())
        with pytest.raises(InternalError) as caught:
            generate(_request("crash:1"), world.svc)
        assert isinstance(caught.value.__cause__, KeyError)

    def test_a_store_crash_on_the_cache_path_with_a_bad_key_is_internal(self, world: World) -> None:
        world.provider.routes["1"] = sample_route(1)

        class BadKey(FakeProvider):
            name = "bad"
            prefix = "bad"

            def match(self, source: str) -> Any:
                from roboviva.contract import SourceRef

                return (
                    SourceRef(provider="bad", key="../x", display="bad")
                    if source == "bad"
                    else None
                )

        world.svc.providers.register(BadKey())
        with pytest.raises(InternalError):
            generate(_request("bad"), world.svc)

    def test_keyboard_interrupt_from_an_event_callback_propagates_unchanged(
        self, world: World
    ) -> None:
        def interrupt(event: Event) -> None:
            raise KeyboardInterrupt

        svc = dataclasses.replace(world.svc, on_event=interrupt)
        with pytest.raises(KeyboardInterrupt):
            generate(_request(), svc)

    def test_system_exit_propagates_unchanged(self, world: World) -> None:
        def leave(event: Event) -> None:
            raise SystemExit(3)

        with pytest.raises(SystemExit):
            generate(_request(), dataclasses.replace(world.svc, on_event=leave))

    def test_an_exception_from_an_event_callback_is_an_internal_error(self, world: World) -> None:
        def broken(event: Event) -> None:
            raise ValueError("callback bug")

        with pytest.raises(InternalError) as caught:
            generate(_request(), dataclasses.replace(world.svc, on_event=broken))
        assert isinstance(caught.value.__cause__, ValueError)

    def test_generate_raises_only_robovivaerror(self, world: World) -> None:
        from roboviva.errors import RobovivaError

        for request in (_request(format="html"), _request("abc"), _request(template="x")):
            with pytest.raises(RobovivaError):
                generate(request, world.svc)


class TestEvents:
    def test_the_stages_of_a_render(self, world: World) -> None:
        generate(_request(), world.svc)
        assert _stages(world) == [
            Stage.FETCH_START,
            Stage.FETCH_DONE,
            Stage.RENDER_START,
            Stage.RENDER_DONE,
        ]

    def test_the_stages_of_an_unchanged_call(self, world: World) -> None:
        generate(_request(), world.svc)
        world.events.clear()
        generate(_request(), world.svc)
        assert _stages(world) == [Stage.FETCH_START, Stage.NOT_MODIFIED]

    def test_detail_schema(self, world: World) -> None:
        generate(_request(), world.svc)
        by_stage: Mapping[Stage, Event] = {e.stage: e for e in world.events}
        assert set(by_stage[Stage.FETCH_DONE].detail) == {"status", "validator", "seconds"}
        start = by_stage[Stage.RENDER_START]
        assert start.detail == {"name": "Sample route", "length_mi": 2.5, "entries": 3}
        done = by_stage[Stage.RENDER_DONE]
        assert set(done.detail) == {"seconds", "bytes"}
        assert done.detail["bytes"] == 20

    def test_every_event_names_its_source_and_no_secret(self, world: World) -> None:
        generate(_request(), world.svc)
        assert {e.source for e in world.events} == {"fake/1"}
        assert all("http" not in str(e.detail) for e in world.events)

    def test_an_unnamed_route_reports_an_empty_name(self, world: World) -> None:
        world.provider.routes["1"] = sample_route(1, name=None)
        generate(_request(), world.svc)
        start = next(e for e in world.events if e.stage is Stage.RENDER_START)
        assert start.detail["name"] == ""

    def test_render_events_carry_the_template_id(self, world: World) -> None:
        generate(_request(template="fake-a4"), world.svc)
        render = [e for e in world.events if e.stage in {Stage.RENDER_START, Stage.RENDER_DONE}]
        assert {e.template for e in render} == {"fake-a4"}

    def test_no_callback_is_fine(self, world: World) -> None:
        svc = dataclasses.replace(world.svc, on_event=None)
        assert generate(_request(), svc).outcome is Outcome.RENDERED


class TestDefaultServices:
    def test_services_default_to_from_env(
        self, no_builtins: None, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import roboviva.net
        from roboviva.providers import hints
        from roboviva.renderers import registry as renderers
        from roboviva.templates import registry as templates

        monkeypatch.setattr(hints, "BUILTIN", {"fake": ("roboviva_testing.fakes:FakeProvider", ())})
        monkeypatch.setitem(renderers._BUILTIN, "pdf", "roboviva_testing.fakes:CountingRenderer")
        monkeypatch.setitem(templates._BUILTIN, "classic", "roboviva.templates.classic:CLASSIC")
        built: list[Any] = []

        def fake_client(settings: Any) -> Any:
            built.append(settings)
            return object()

        monkeypatch.setattr(roboviva.net, "default_http_client", fake_client)
        result = generate(_request())
        assert result.outcome is Outcome.RENDERED
        assert len(built) == 1

    def test_an_unloadable_default_http_client_is_a_configuration_error(
        self, no_builtins: None, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setitem(sys.modules, "roboviva.net.urllib_client", None)
        with pytest.raises(ConfigurationError, match="default HTTP client could not be loaded"):
            generate(_request())


def _tagged_route() -> Route:
    """Start, a ``[start]``-tagged cue, a turn and the end: finalizing leaves three rows."""
    rows = [("", "Start of route", 0.0, 1.0), ("start", "Real start", 1.0, 1.0),
            ("L", "Main St.", 2.0, 1.0), ("", "End of route", 3.0, None)]  # fmt: skip
    entries = tuple(
        Entry(instruction=i, description=d, absolute_distance=a, for_distance=f)
        for i, d, a, f in rows
    )
    return Route(entries=entries, length_mi=3.0, id=7)


class TestFinalizeIsApplied:
    def test_generate_finalizes_the_route_before_building_the_sheet(self, world: World) -> None:
        world.provider.routes["7"] = _tagged_route()
        generate(_request("fake:7"), world.svc)
        start = next(e for e in world.events if e.stage is Stage.RENDER_START)
        assert start.detail["entries"] == 3

    def test_fetch_route_finalizes_the_route(self, world: World) -> None:
        world.provider.routes["7"] = _tagged_route()
        *_, outcome = fetch_route("fake:7", world.svc)
        assert isinstance(outcome, Fetched)
        assert [e.description for e in outcome.route.entries] == [
            "Real start",
            "Main St.",
            "End of route",
        ]


class TestFetchRoute:
    def test_resolves_fetches_and_finalizes(self, world: World) -> None:
        provider, ref, outcome = fetch_route("fake:5", world.svc)
        assert provider is world.provider
        assert ref.key == "5"
        assert isinstance(outcome, Fetched)
        assert outcome.route.id == 5
        assert world.renderer.calls == 0

    def test_a_validator_is_passed_on(self, world: World) -> None:
        *_, outcome = fetch_route("fake:5", world.svc, validator="v1")
        assert isinstance(outcome, NotModified)

    def test_errors_are_robovivaerrors(self, world: World) -> None:
        with pytest.raises(InvalidSource):
            fetch_route("nope", world.svc)


def test_preload_imports_the_generate_path() -> None:
    preload()
    import sys

    assert "roboviva.sheet.builder" in sys.modules
    assert "roboviva.pipeline.finalize" in sys.modules


def test_the_clock_is_the_source_of_stored_at(world: World) -> None:
    clock = FakeClock(start=42.5)
    svc = dataclasses.replace(world.svc, clock=clock)
    generate(_request(), svc)
    entry = world.cache.get("fake/1.pdf")
    assert entry is not None
    assert entry.stored_at == 42.5
    stat = world.blobs.stat("fake/1.pdf")
    assert stat is not None
    assert stat.stored_at == 42.5


def test_generate_is_thread_safe_over_shared_stores(world: World) -> None:
    from concurrent.futures import ThreadPoolExecutor

    sources = [f"fake:{n % 3}" for n in range(24)]
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda s: generate(_request(s), world.svc), sources))
    assert all(r.data == b"%PDF-1.4 stub\n%%EOF\n" for r in results)
    for n in range(3):
        entry = world.cache.get(f"fake/{n}.pdf")
        assert entry is not None
        assert entry.validator == "v1"
        assert world.blobs.stat(f"fake/{n}.pdf") is not None
