# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The in-memory and filesystem caches against the cache contract."""

from pathlib import Path

import pytest
from roboviva_testing.contracts import CacheContract

from roboviva.ports import META_FINGERPRINT, META_STORED_AT, META_VALIDATOR, Cache, CacheEntry
from roboviva.stores.filesystem import FileSystemBlobStore, FileSystemCache
from roboviva.stores.memory import InMemoryCache


class TestInMemoryCache(CacheContract):
    def make_cache(self) -> Cache:
        return InMemoryCache()

    def test_entries_lists_every_pair(self) -> None:
        cache = InMemoryCache()
        entry = CacheEntry(validator="v", stored_at=1.0, fingerprint="f")
        cache.put("a/1.pdf", entry)
        cache.put("a/2.pdf", entry)
        assert dict(cache.entries()) == {"a/1.pdf": entry, "a/2.pdf": entry}


class TestFileSystemCache(CacheContract):
    @pytest.fixture(autouse=True)
    def _root(self, tmp_path: Path) -> None:
        self.root = tmp_path / "store"

    def make_cache(self) -> Cache:
        return FileSystemCache(self.root)

    def seed(self, key: str, entry: CacheEntry) -> None:
        meta = {
            META_VALIDATOR: entry.validator,
            META_FINGERPRINT: entry.fingerprint,
            META_STORED_AT: str(entry.stored_at),
        }
        FileSystemBlobStore(self.root).put(key, b"x", content_type="application/pdf", metadata=meta)
