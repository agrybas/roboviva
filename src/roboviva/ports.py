# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The ports of the core: HTTP, cache and blob storage (02 section 3).

Protocols and data only; implementations live in ``roboviva.net`` and ``roboviva.stores`` (and in
the adapters). This module imports nothing from roboviva but the shared model base.
"""

from collections.abc import Iterable, Mapping
from typing import Literal, Protocol

from pydantic import field_validator

from roboviva._base import Model

__all__ = [
    "META_FINGERPRINT",
    "META_STORED_AT",
    "META_VALIDATOR",
    "BlobInfo",
    "BlobStore",
    "Cache",
    "CacheEntry",
    "HttpBodyError",
    "HttpClient",
    "HttpConnectionError",
    "HttpError",
    "HttpHostNotAllowed",
    "HttpRequest",
    "HttpResponse",
    "HttpResponseTooLarge",
    "HttpTimeout",
    "ListableCache",
]

META_VALIDATOR = "validator"
META_FINGERPRINT = "fingerprint"
META_STORED_AT = "stored-at"


class HttpRequest(Model):
    """One GET, fully built by a provider."""

    url: str  # absolute http(s) URL, built from a validated id, never from user text
    headers: Mapping[str, str] = {}  # only semantic headers (If-None-Match); no defaults
    timeout: float = 5.0  # seconds per socket operation
    total_timeout: float = 20.0  # wall-clock budget for this call's body read
    max_bytes: int = 32 * 1024 * 1024  # response body cap, after decompression
    # "host" (default ports only) or "host:port"; the client refuses the URL and redirects outside
    allowed_hosts: frozenset[str] = frozenset()


class HttpResponse(Model):
    """Any HTTP status is a response, not an error."""

    status: int
    headers: Mapping[str, str]  # keys lower-cased
    body: bytes

    @field_validator("headers", mode="after")
    @classmethod
    def _lower_keys(cls, value: Mapping[str, str]) -> Mapping[str, str]:
        return {key.lower(): item for key, item in value.items()}

    def header(self, name: str) -> str | None:
        """The value of a header, looked up case-insensitively."""
        return self.headers.get(name.lower())


class HttpError(Exception):
    """A transport problem (as opposed to a status)."""


class HttpTimeout(HttpError):
    """Connect or read timeout, or the total budget was exceeded."""


class HttpConnectionError(HttpError):
    """DNS, refused, TLS or reset."""

    def __init__(self, kind: Literal["dns", "connect", "tls", "reset"], message: str = "") -> None:
        super().__init__(message or kind)
        self.kind = kind


class HttpResponseTooLarge(HttpError):
    """The body exceeded ``max_bytes``."""


class HttpBodyError(HttpError):
    """The body could not be decoded (corrupt or unsupported compression, trailing garbage)."""


class HttpHostNotAllowed(HttpError):
    """The URL or a redirect target is outside ``allowed_hosts``, or it downgrades https."""


class HttpClient(Protocol):
    """Fetches one URL. Never retries; never raises for a status."""

    def get(self, request: HttpRequest) -> HttpResponse:
        """Perform the GET, or raise an ``HttpError``."""
        ...


class CacheEntry(Model):
    """What the cache remembers about a stored artifact."""

    validator: str  # opaque upstream validator: an ETag, or "sha256:<hex>"
    stored_at: float  # epoch seconds from Services.clock
    fingerprint: str  # "<version>:<renderer>:<revision>:<template>:<template-version>"


class Cache(Protocol):
    """Route validators by artifact key."""

    def get(self, key: str) -> CacheEntry | None:
        """The entry, or None on a miss."""
        ...

    def put(self, key: str, entry: CacheEntry) -> None:
        """Store an entry; idempotent overwrite."""
        ...

    def delete(self, key: str) -> bool:
        """Remove an entry; whether one existed."""
        ...


class ListableCache(Cache, Protocol):
    """A cache that can be enumerated (the HTTP admin endpoints only)."""

    def entries(self) -> Iterable[tuple[str, CacheEntry]]:
        """Every (key, entry) pair."""
        ...


class BlobInfo(Model):
    """What a blob store knows about a stored blob."""

    key: str
    size: int
    content_type: str
    stored_at: float
    sha256: str
    metadata: Mapping[str, str]


class BlobStore(Protocol):
    """Rendered artifacts by artifact key."""

    def put(
        self,
        key: str,
        data: bytes,
        *,
        content_type: str,
        metadata: Mapping[str, str] | None = None,
    ) -> BlobInfo:
        """Store atomically: readers never see a partial blob."""
        ...

    def get(self, key: str) -> bytes | None:
        """The bytes, or None."""
        ...

    def stat(self, key: str) -> BlobInfo | None:
        """Existence and size without reading the body."""
        ...

    def delete(self, key: str) -> bool:
        """Remove a blob; whether one existed."""
        ...

    def url_for(self, key: str) -> str | None:
        """A public (CloudFront or presigned) URL, or None."""
        ...
