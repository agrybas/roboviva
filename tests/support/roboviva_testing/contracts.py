# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Contract mixins (06 section 5): one suite per port, run against every implementation.

Each implementation's test module subclasses a mixin as a ``Test...`` class and supplies the
factory methods. A mixin is not collected by itself: its name does not start with ``Test``.
"""

from __future__ import annotations

import hashlib
from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from urllib.parse import urlsplit

import pytest

from roboviva.contract import SourceRef
from roboviva.errors import InvalidSource
from roboviva.ports import (
    META_FINGERPRINT,
    META_STORED_AT,
    META_VALIDATOR,
    BlobStore,
    Cache,
    CacheEntry,
    HttpClient,
    HttpRequest,
)
from roboviva.providers.base import FetchContext, Fetched, NotModified, Provider
from roboviva.renderers.base import Renderer
from roboviva.renderers.registry import RendererRegistry
from roboviva.settings import Settings
from roboviva.sheet.builder import build_sheet
from roboviva.sheet.model import CueSheet
from roboviva.stores.keys import validate_key
from roboviva.templates.base import Template
from roboviva_testing.fakes import FakeTemplate, sample_route
from roboviva_testing.scripted_http import ScriptedHttpClient

__all__ = [
    "BlobStoreContract",
    "CacheContract",
    "HttpClientContract",
    "ProviderContract",
    "RendererContract",
    "TemplateContract",
]


def _host_of(url: str) -> frozenset[str]:
    """The allow-list that admits exactly the host of ``url``."""
    return frozenset({urlsplit(url).netloc})


_ENTRY = CacheEntry(validator='W/"abc"', stored_at=1.0, fingerprint="0.1:pdf:1:classic:1")


class CacheContract(ABC):
    """What every ``Cache`` does."""

    @abstractmethod
    def make_cache(self) -> Cache:
        """A fresh, empty cache."""

    def seed(self, key: str, entry: CacheEntry) -> None:
        """Make ``Cache.put(key, entry)`` observable (the blob side of a store that needs one).

        Called before every ``put`` in the contract. A filesystem cache needs the blob to exist;
        an S3 cache reads the entry from the object's ``META_*`` metadata and its ``put`` is a
        no-op, so the hook writes the object with ``entry``'s validator, fingerprint and
        ``stored_at`` under those names. The default does nothing (a cache that stores entries).
        """
        del key, entry

    def test_miss_is_none(self) -> None:
        assert self.make_cache().get("fake/1.pdf") is None

    def test_put_then_get_round_trips(self) -> None:
        cache = self.make_cache()
        self.seed("fake/1.pdf", _ENTRY)
        cache.put("fake/1.pdf", _ENTRY)
        assert cache.get("fake/1.pdf") == _ENTRY

    def test_put_overwrites(self) -> None:
        cache = self.make_cache()
        self.seed("fake/1.pdf", _ENTRY)
        cache.put("fake/1.pdf", _ENTRY)
        newer = _ENTRY.model_copy(update={"validator": "v2"})
        self.seed("fake/1.pdf", newer)
        cache.put("fake/1.pdf", newer)
        assert cache.get("fake/1.pdf") == newer

    def test_delete_reports_whether_something_was_deleted(self) -> None:
        cache = self.make_cache()
        self.seed("fake/1.pdf", _ENTRY)
        cache.put("fake/1.pdf", _ENTRY)
        assert cache.delete("fake/1.pdf") is True
        assert cache.delete("fake/1.pdf") is False
        assert cache.get("fake/1.pdf") is None

    @pytest.mark.parametrize("key", ["../x", "/abs", "a\\b", "a\x00b", "C:/x", "a//b", ""])
    def test_unsafe_keys_are_rejected(self, key: str) -> None:
        with pytest.raises(ValueError, match="invalid artifact key"):
            self.make_cache().get(key)


class BlobStoreContract(ABC):
    """What every ``BlobStore`` does."""

    @abstractmethod
    def make_store(self) -> BlobStore:
        """A fresh, empty blob store."""

    def test_miss(self) -> None:
        store = self.make_store()
        assert store.get("fake/1.pdf") is None
        assert store.stat("fake/1.pdf") is None
        assert store.delete("fake/1.pdf") is False

    def test_put_get_stat(self) -> None:
        store = self.make_store()
        meta = {META_VALIDATOR: "v1", META_FINGERPRINT: "fp", META_STORED_AT: "1700000000.5"}
        info = store.put("fake/1.pdf", b"data", content_type="application/pdf", metadata=meta)
        assert store.get("fake/1.pdf") == b"data"
        assert store.stat("fake/1.pdf") == info
        assert info.size == 4
        assert info.content_type == "application/pdf"
        assert info.sha256 == hashlib.sha256(b"data").hexdigest()
        assert info.stored_at == 1700000000.5
        assert dict(info.metadata) == meta

    def test_put_overwrites(self) -> None:
        store = self.make_store()
        store.put("fake/1.pdf", b"one", content_type="application/pdf")
        store.put("fake/1.pdf", b"two", content_type="application/pdf")
        assert store.get("fake/1.pdf") == b"two"

    def test_delete(self) -> None:
        store = self.make_store()
        store.put("fake/1.pdf", b"x", content_type="application/pdf")
        assert store.delete("fake/1.pdf") is True
        assert store.get("fake/1.pdf") is None

    def test_url_for_is_a_string_or_none(self) -> None:
        url = self.make_store().url_for("fake/1.pdf")
        assert url is None or isinstance(url, str)

    @pytest.mark.parametrize("key", ["../x", "/abs", "a\\b", "a\x00b", "C:/x", "a/../b"])
    def test_unsafe_keys_are_rejected(self, key: str) -> None:
        store = self.make_store()
        with pytest.raises(ValueError, match="invalid artifact key"):
            store.put(key, b"x", content_type="text/plain")
        with pytest.raises(ValueError, match="invalid artifact key"):
            store.get(key)


class HttpClientContract(ABC):
    """What every ``HttpClient`` does: any status is a response, header keys are lower-cased."""

    @abstractmethod
    def make_client(
        self, status: int, headers: Mapping[str, str], body: bytes
    ) -> tuple[HttpClient, str]:
        """A client that answers every GET of the returned URL with this response."""

    @pytest.mark.parametrize("status", [200, 304, 404, 500])
    def test_every_status_is_returned_not_raised(self, status: int) -> None:
        client, url = self.make_client(status, {"ETag": '"abc"'}, b"body")
        response = client.get(HttpRequest(url=url, allowed_hosts=_host_of(url)))
        assert response.status == status

    def test_header_keys_are_lower_cased(self) -> None:
        client, url = self.make_client(200, {"ETag": '"abc"', "X-Thing": "1"}, b"")
        response = client.get(HttpRequest(url=url, allowed_hosts=_host_of(url)))
        assert response.header("ETag") == '"abc"'
        assert all(key == key.lower() for key in response.headers)


class ProviderContract(ABC):
    """What every ``Provider`` does."""

    @abstractmethod
    def make_provider(self) -> Provider:
        """A provider whose fetch of ``valid_source`` succeeds without a network."""

    @property
    @abstractmethod
    def valid_source(self) -> str:
        """A source string the provider claims."""

    @property
    def invalid_sources(self) -> Sequence[str]:
        """Strings the provider claims but rejects with ``InvalidSource``."""
        return ()

    @property
    def foreign_source(self) -> str:
        """A string no provider claims."""
        return "https://example.test/not-a-route"

    def make_ctx(self) -> FetchContext:
        """A fetch context over a scripted client with no script."""
        return FetchContext(
            http=ScriptedHttpClient([]), settings=Settings.from_env({}), emit=lambda _event: None
        )

    def test_class_attributes(self) -> None:
        provider = self.make_provider()
        assert provider.name.isidentifier()
        assert provider.label
        assert provider.hint
        assert provider.access.value in {"remote", "local"}

    def test_match_returns_a_safe_ref(self) -> None:
        provider = self.make_provider()
        ref = provider.match(self.valid_source)
        assert isinstance(ref, SourceRef)
        assert ref.provider == provider.name
        assert validate_key(f"{ref.provider}/{ref.key}.pdf")
        assert "\n" not in ref.display

    def test_foreign_source_is_not_mine(self) -> None:
        assert self.make_provider().match(self.foreign_source) is None

    def test_looks_like_mine_but_invalid_raises_invalid_source(self) -> None:
        provider = self.make_provider()
        for source in self.invalid_sources:
            with pytest.raises(InvalidSource):
                provider.match(source)

    def test_fetch_then_conditional_fetch(self) -> None:
        provider = self.make_provider()
        ref = provider.match(self.valid_source)
        assert ref is not None
        first = provider.fetch(ref, validator=None, ctx=self.make_ctx())
        assert isinstance(first, Fetched)
        again = provider.fetch(ref, validator=first.validator, ctx=self.make_ctx())
        assert isinstance(again, NotModified | Fetched)
        assert again.validator == first.validator


class RendererContract(ABC):
    """What every ``Renderer`` does."""

    @abstractmethod
    def make_renderer(self) -> Renderer:
        """A fresh renderer."""

    def make_sheet(self, renderer: Renderer) -> CueSheet:
        """A sheet of the fixture route for a template aimed at this renderer."""
        return build_sheet(sample_route(), FakeTemplate(medium=renderer.name))

    def test_class_attributes(self) -> None:
        renderer = self.make_renderer()
        assert renderer.name.isidentifier()
        assert "/" in renderer.content_type
        assert renderer.extension.isalnum()
        assert renderer.revision

    def test_render_returns_bytes_and_is_deterministic(self) -> None:
        renderer = self.make_renderer()
        sheet = self.make_sheet(renderer)
        first = renderer.render(sheet)
        assert isinstance(first, bytes)
        assert first
        assert renderer.render(sheet) == first


class TemplateContract(ABC):
    """What every registered ``Template`` does."""

    @abstractmethod
    def templates(self) -> Sequence[Template]:
        """The templates under test."""

    @abstractmethod
    def renderers(self) -> RendererRegistry:
        """A registry that has a renderer for every template's medium."""

    def test_builder_yields_a_valid_sheet(self) -> None:
        for template in self.templates():
            for route in (sample_route(), sample_route(name=None)):  # named and unnamed
                sheet = build_sheet(route, template)
                # the template and the plain title are excluded from the dump (02 5.3, 11.5)
                attached = {"template": template, "title": sheet.title}
                assert CueSheet.model_validate(sheet.model_dump() | attached) == sheet

    def test_medium_names_a_registered_renderer(self) -> None:
        registry = self.renderers()
        for template in self.templates():
            assert registry.get(template.medium).name == template.medium

    def test_round_trips_through_json(self) -> None:
        for template in self.templates():
            assert Template.model_validate(template.model_dump(mode="json")) == template
