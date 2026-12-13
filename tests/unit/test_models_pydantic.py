# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Validation tests for the M2 models: ports, events, template data (06 section 6.2)."""

import pytest
from pydantic import ValidationError

from roboviva.contract import Artifact, SourceRef, TemplateRef
from roboviva.ports import BlobInfo, CacheEntry, HttpRequest, HttpResponse


@pytest.mark.parametrize(
    "instance",
    [
        SourceRef(provider="p", key="1", display="d"),
        TemplateRef(id="classic", version="1"),
        Artifact(key="p/1.pdf", content_type="application/pdf", size=None, url=None),
        CacheEntry(validator="v", stored_at=1.0, fingerprint="f"),
        HttpRequest(url="http://x.test/", headers={"A": "b"}, allowed_hosts=frozenset({"x.test"})),
        HttpResponse(status=200, headers={"A": "b"}, body=b"x"),
        BlobInfo(key="a/1", size=1, content_type="x/y", stored_at=0.0, sha256="0", metadata={}),
    ],
)
def test_models_are_frozen_and_reject_unknown_keys(instance: object) -> None:
    cls = type(instance)
    first_field = next(iter(cls.model_fields))  # type: ignore[attr-defined]
    with pytest.raises(ValidationError):
        setattr(instance, first_field, getattr(instance, first_field))
    with pytest.raises(ValidationError):
        cls.model_validate({**instance.model_dump(), "surprise": 1})  # type: ignore[attr-defined]


def test_cache_entry_round_trips_through_json() -> None:
    entry = CacheEntry(validator='W/"x"', stored_at=1700000000.5, fingerprint="0.1:pdf:1:classic:1")
    assert CacheEntry.model_validate_json(entry.model_dump_json()) == entry


@pytest.mark.parametrize("sidecar", ["", "not json", "{}", '{"validator": "v"}', "[]", "null"])
def test_a_corrupt_sidecar_fails_validation(sidecar: str) -> None:
    with pytest.raises(ValidationError):
        CacheEntry.model_validate_json(sidecar)


def test_http_request_defaults_match_the_spec() -> None:
    request = HttpRequest(url="http://x.test/")
    assert request.headers == {}  # no default headers: the goldens record headers == {}
    assert request.timeout == 5.0
    assert request.total_timeout == 20.0
    assert request.max_bytes == 32 * 1024 * 1024
    assert request.allowed_hosts == frozenset()


def test_http_response_header_lookup_is_case_insensitive() -> None:
    response = HttpResponse(status=200, headers={"Content-Type": "text/x", "ETAG": "e"}, body=b"")
    assert response.header("content-type") == "text/x"
    assert response.header("Etag") == "e"
    assert response.header("missing") is None
    assert set(response.headers) == {"content-type", "etag"}


def test_numbers_coerce_laxly() -> None:
    assert CacheEntry(validator="v", stored_at=3, fingerprint="f").stored_at == 3.0
    assert HttpRequest(url="http://x.test/", timeout="2.5").timeout == 2.5  # type: ignore[arg-type]
