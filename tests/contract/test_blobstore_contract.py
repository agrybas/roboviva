# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The in-memory and filesystem blob stores against the blob store contract."""

import threading
from pathlib import Path

import pytest
from roboviva_testing.contracts import BlobStoreContract

from roboviva.ports import BlobStore
from roboviva.stores.filesystem import FileSystemBlobStore
from roboviva.stores.memory import InMemoryBlobStore


class TestInMemoryBlobStore(BlobStoreContract):
    def make_store(self) -> BlobStore:
        return InMemoryBlobStore()

    def test_url_for_uses_the_base_url(self) -> None:
        store = InMemoryBlobStore(base_url="https://cdn.test/")
        assert store.url_for("fake/1.pdf") == "https://cdn.test/fake/1.pdf"
        assert InMemoryBlobStore().url_for("fake/1.pdf") is None

    def test_stored_at_defaults_to_zero_without_metadata(self) -> None:
        info = InMemoryBlobStore().put("a/1.txt", b"x", content_type="text/plain")
        assert info.stored_at == 0.0
        bad = InMemoryBlobStore().put(
            "a/1.txt", b"x", content_type="text/plain", metadata={"stored-at": "soon"}
        )
        assert bad.stored_at == 0.0

    def test_concurrent_writers_leave_a_whole_blob(self) -> None:
        store = InMemoryBlobStore()
        payloads = [bytes([n]) * 100_000 for n in range(8)]
        threads = [
            threading.Thread(
                target=store.put, args=("a/1.bin", payload), kwargs={"content_type": "x/y"}
            )
            for payload in payloads
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert store.get("a/1.bin") in payloads


class TestFileSystemBlobStore(BlobStoreContract):
    @pytest.fixture(autouse=True)
    def _root(self, tmp_path: Path) -> None:
        self.root = tmp_path / "store"

    def make_store(self) -> BlobStore:
        return FileSystemBlobStore(self.root)

    def test_url_for_uses_the_base_url(self) -> None:
        store = FileSystemBlobStore(self.root, base_url="https://cdn.test/")
        assert store.url_for("fake/1.pdf") == "https://cdn.test/fake/1.pdf"
        assert FileSystemBlobStore(self.root).url_for("fake/1.pdf") is None
