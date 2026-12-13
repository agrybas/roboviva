# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Thread-safe in-memory cache and blob store (02 section 3.2), real implementations for tests."""

import hashlib
import threading
from collections.abc import Iterable, Mapping

from roboviva.ports import META_STORED_AT, BlobInfo, CacheEntry
from roboviva.stores.keys import validate_key

__all__ = ["InMemoryBlobStore", "InMemoryCache"]


class InMemoryCache:
    """A ``ListableCache`` in a dict."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._entries: dict[str, CacheEntry] = {}

    def get(self, key: str) -> CacheEntry | None:
        """The entry, or None."""
        validate_key(key)
        with self._lock:
            return self._entries.get(key)

    def put(self, key: str, entry: CacheEntry) -> None:
        """Store or overwrite an entry."""
        validate_key(key)
        with self._lock:
            self._entries[key] = entry

    def delete(self, key: str) -> bool:
        """Remove an entry; whether one existed."""
        validate_key(key)
        with self._lock:
            return self._entries.pop(key, None) is not None

    def entries(self) -> Iterable[tuple[str, CacheEntry]]:
        """A snapshot of every (key, entry) pair."""
        with self._lock:
            return list(self._entries.items())


class InMemoryBlobStore:
    """A ``BlobStore`` in a dict. ``stored_at`` comes from the caller's ``stored-at`` metadata."""

    def __init__(self, *, base_url: str | None = None) -> None:
        self._lock = threading.Lock()
        self._blobs: dict[str, tuple[bytes, BlobInfo]] = {}
        self._base_url = base_url

    def put(
        self,
        key: str,
        data: bytes,
        *,
        content_type: str,
        metadata: Mapping[str, str] | None = None,
    ) -> BlobInfo:
        """Store a blob and describe it."""
        validate_key(key)
        meta = dict(metadata or {})
        info = BlobInfo(
            key=key,
            size=len(data),
            content_type=content_type,
            stored_at=_stored_at(meta),
            sha256=hashlib.sha256(data).hexdigest(),
            metadata=meta,
        )
        with self._lock:
            self._blobs[key] = (data, info)
        return info

    def get(self, key: str) -> bytes | None:
        """The bytes, or None."""
        validate_key(key)
        with self._lock:
            stored = self._blobs.get(key)
        return None if stored is None else stored[0]

    def stat(self, key: str) -> BlobInfo | None:
        """The blob's description, or None."""
        validate_key(key)
        with self._lock:
            stored = self._blobs.get(key)
        return None if stored is None else stored[1]

    def delete(self, key: str) -> bool:
        """Remove a blob; whether one existed."""
        validate_key(key)
        with self._lock:
            return self._blobs.pop(key, None) is not None

    def url_for(self, key: str) -> str | None:
        """``<base_url>/<key>`` when a base URL was given, else None."""
        validate_key(key)
        return None if self._base_url is None else f"{self._base_url.rstrip('/')}/{key}"


def _stored_at(metadata: Mapping[str, str]) -> float:
    try:
        return float(metadata.get(META_STORED_AT, 0.0))
    except ValueError:
        return 0.0
