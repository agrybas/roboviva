# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The filesystem stores: robustness beyond the contracts (06 section 6.1, M9)."""

import dataclasses
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from roboviva_testing.world import World

from roboviva import __version__
from roboviva._fsutil import atomic_write
from roboviva.api import generate
from roboviva.contract import Delivery, Outcome, Request
from roboviva.errors import StorageFailed
from roboviva.events import Stage
from roboviva.ports import META_FINGERPRINT, META_STORED_AT, META_VALIDATOR, CacheEntry
from roboviva.services import Services
from roboviva.stores import filesystem
from roboviva.stores.filesystem import FileSystemBlobStore, FileSystemCache

_ENTRY = CacheEntry(validator="v1", stored_at=5.0, fingerprint="fp")
_PDF = "application/pdf"


@pytest.fixture
def root(tmp_path: Path) -> Path:
    return tmp_path / "store"


def _commit(root: Path, key: str = "fake/1.pdf", data: bytes = b"data") -> None:
    FileSystemBlobStore(root).put(key, data, content_type=_PDF)
    FileSystemCache(root).put(key, _ENTRY)


class TestLayout:
    def test_the_root_is_created_lazily_with_mode_0700(self, root: Path) -> None:
        cache, blobs = FileSystemCache(root), FileSystemBlobStore(root)
        assert cache.get("fake/1.pdf") is None
        assert blobs.get("fake/1.pdf") is None
        assert not root.exists()  # reads create nothing
        blobs.put("fake/1.pdf", b"x", content_type=_PDF)
        assert (root / "blobs" / "fake" / "1.pdf").read_bytes() == b"x"
        assert (root / "meta" / "fake" / "1.pdf.json").is_file()
        if sys.platform != "win32":
            for folder in (root, root / "blobs", root / "meta", root / "blobs" / "fake"):
                assert folder.stat().st_mode & 0o777 == 0o700
            assert (root / "blobs" / "fake" / "1.pdf").stat().st_mode & 0o777 == 0o600

    def test_a_relative_root_is_pinned_at_construction(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.chdir(tmp_path)
        store = FileSystemBlobStore("rel")
        (tmp_path / "other").mkdir()
        monkeypatch.chdir(tmp_path / "other")
        store.put("a/1.bin", b"x", content_type="x/y")
        assert (tmp_path / "rel" / "blobs" / "a" / "1.bin").is_file()

    def test_sidecar_is_json_with_the_blob_description(self, root: Path) -> None:
        blobs = FileSystemBlobStore(root)
        blobs.put("fake/é.pdf".replace("é", "e"), b"x", content_type=_PDF, metadata={"n": "é"})
        doc = json.loads((root / "meta" / "fake" / "e.pdf.json").read_bytes())
        assert doc["blob"]["sha256"] == hashlib.sha256(b"x").hexdigest()
        assert doc["blob"]["metadata"] == {"n": "é"}

    def test_stat_without_a_sidecar_falls_back_to_the_file(self, root: Path) -> None:
        blobs = FileSystemBlobStore(root)
        blobs.put("fake/1.pdf", b"abc", content_type="text/plain")
        (root / "meta" / "fake" / "1.pdf.json").unlink()
        info = blobs.stat("fake/1.pdf")
        assert info is not None
        assert (info.size, info.content_type) == (3, _PDF)
        assert info.sha256 == hashlib.sha256(b"abc").hexdigest()
        assert info.stored_at == (root / "blobs" / "fake" / "1.pdf").stat().st_mtime

    def test_stored_at_without_metadata_is_the_file_time(self, root: Path) -> None:
        blobs = FileSystemBlobStore(root)
        info = blobs.put("fake/1.pdf", b"abc", content_type=_PDF)
        assert info.stored_at == (root / "blobs" / "fake" / "1.pdf").stat().st_mtime
        assert blobs.stat("fake/1.pdf") == info

    def test_a_sidecar_that_contradicts_the_file_is_ignored(self, root: Path) -> None:
        blobs = FileSystemBlobStore(root)
        blobs.put("fake/1.pdf", b"abc", content_type="text/plain")
        (root / "blobs" / "fake" / "1.pdf").write_bytes(b"abcdef")
        info = blobs.stat("fake/1.pdf")
        assert info is not None
        assert info.size == 6
        assert info.content_type == _PDF  # recovered from the extension

    def test_cache_entry_comes_from_blob_metadata_when_none_was_put(self, root: Path) -> None:
        meta = {META_VALIDATOR: "v9", META_FINGERPRINT: "fp9", META_STORED_AT: "42.5"}
        FileSystemBlobStore(root).put("fake/1.pdf", b"x", content_type=_PDF, metadata=meta)
        assert FileSystemCache(root).get("fake/1.pdf") == CacheEntry(
            validator="v9", stored_at=42.5, fingerprint="fp9"
        )

    def test_cache_put_keeps_the_blob_description(self, root: Path) -> None:
        blobs = FileSystemBlobStore(root)
        info = blobs.put("fake/1.pdf", b"x", content_type=_PDF, metadata={"a": "b"})
        FileSystemCache(root).put("fake/1.pdf", _ENTRY)
        assert blobs.stat("fake/1.pdf") == info

    def test_a_new_blob_drops_the_old_cache_entry(self, root: Path) -> None:
        _commit(root)
        FileSystemBlobStore(root).put("fake/1.pdf", b"new", content_type=_PDF)
        assert FileSystemCache(root).get("fake/1.pdf") is None

    def test_cache_delete_keeps_the_blob(self, root: Path) -> None:
        _commit(root)
        assert FileSystemCache(root).delete("fake/1.pdf") is True
        assert FileSystemBlobStore(root).get("fake/1.pdf") == b"data"

    def test_blob_delete_removes_the_blob_and_its_entry(self, root: Path) -> None:
        _commit(root)
        assert FileSystemBlobStore(root).delete("fake/1.pdf") is True
        assert FileSystemCache(root).get("fake/1.pdf") is None
        assert not (root / "meta" / "fake" / "1.pdf.json").exists()

    def test_entries_lists_committed_pairs_only(self, root: Path) -> None:
        _commit(root, "fake/1.pdf")
        _commit(root, "other/2.classic.pdf")
        FileSystemBlobStore(root).put("fake/3.pdf", b"x", content_type=_PDF)  # no entry
        FileSystemCache(root).put("fake/4.pdf", _ENTRY)  # no blob
        (root / "meta" / "fake" / ".1.pdf.json.roboviva-ab.tmp").write_bytes(b"{")
        (root / "meta" / "fake" / "junk.json").write_bytes(b"not json")
        (root / "meta" / "fake" / "UP.pdf.json").write_bytes(b"{}")
        assert dict(FileSystemCache(root).entries()) == {
            "fake/1.pdf": _ENTRY,
            "other/2.classic.pdf": _ENTRY,
        }

    def test_entries_of_a_missing_root_is_empty(self, root: Path) -> None:
        assert list(FileSystemCache(root).entries()) == []

    @pytest.mark.parametrize(
        "content",
        [b"", b"{", b"[]", b"null", b'{"entry": 3}', b'{"entry": {"validator": 1}}', b"\xff\xfe",
         b"[" * 100_000, b" " * (2 << 20)],
    )  # fmt: skip
    def test_an_unparsable_sidecar_is_a_miss(self, root: Path, content: bytes) -> None:
        _commit(root)
        (root / "meta" / "fake" / "1.pdf.json").write_bytes(content)
        assert FileSystemCache(root).get("fake/1.pdf") is None
        info = FileSystemBlobStore(root).stat("fake/1.pdf")
        assert info is not None
        assert info.size == 4

    def test_a_vanished_blob_is_a_miss(self, root: Path) -> None:
        _commit(root)
        (root / "blobs" / "fake" / "1.pdf").unlink()
        assert FileSystemCache(root).get("fake/1.pdf") is None
        assert FileSystemBlobStore(root).stat("fake/1.pdf") is None

    def test_non_ascii_metadata_survives(self, root: Path) -> None:
        blobs = FileSystemBlobStore(root)
        info = blobs.put("fake/1.pdf", b"x", content_type=_PDF, metadata={"name": "Žiema ☃"})
        assert blobs.stat("fake/1.pdf") == info


class TestTraversal:
    @pytest.mark.parametrize(
        "key",
        ["../x", "a/../../x", "/abs", "a\\b", "a\x00b", "C:/x", "c:x", "a//b", "", ".hidden/x",
         "a/.x", "./a", "a/", "A/b", "con/x.pdf", "a/nul.pdf", "a/aux", "a/com1.txt", "a/lpt9.pdf",
         "a/x.", "a/CON", "a/b ", "a/ b", "\u2026/x", "a/b:stream", "a/b*", "a/b?"],
    )  # fmt: skip
    def test_unsafe_keys_never_touch_the_disk(self, root: Path, key: str) -> None:
        blobs, cache = FileSystemBlobStore(root), FileSystemCache(root)
        for call in (
            lambda: blobs.put(key, b"x", content_type="a/b"),
            lambda: blobs.get(key),
            lambda: blobs.stat(key),
            lambda: blobs.delete(key),
            lambda: blobs.url_for(key),
            lambda: cache.get(key),
            lambda: cache.put(key, _ENTRY),
            lambda: cache.delete(key),
        ):
            with pytest.raises(ValueError, match="invalid artifact key"):
                call()
        assert not root.exists()

    @pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges on Windows")
    def test_a_symlinked_folder_cannot_lead_out_of_the_root(
        self, root: Path, tmp_path: Path
    ) -> None:
        outside = tmp_path / "outside"
        outside.mkdir()
        (outside / "1.pdf").write_bytes(b"secret")
        FileSystemBlobStore(root).put("seed/1.pdf", b"x", content_type=_PDF)
        (root / "blobs" / "evil").symlink_to(outside, target_is_directory=True)
        blobs = FileSystemBlobStore(root)
        assert blobs.get("evil/1.pdf") is None
        assert blobs.stat("evil/1.pdf") is None
        assert FileSystemCache(root).get("evil/1.pdf") is None
        with pytest.raises(PermissionError) as caught:
            blobs.put("evil/2.pdf", b"x", content_type=_PDF)
        assert str(outside) not in str(caught.value)
        assert not (outside / "2.pdf").exists()
        with pytest.raises(PermissionError):
            blobs.delete("evil/1.pdf")
        assert (outside / "1.pdf").read_bytes() == b"secret"

    @pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges on Windows")
    def test_a_symlinked_final_component_is_replaced_not_followed(
        self, root: Path, tmp_path: Path
    ) -> None:
        victim = tmp_path / "victim.txt"
        victim.write_bytes(b"keep")
        FileSystemBlobStore(root).put("fake/1.pdf", b"x", content_type=_PDF)
        link = root / "blobs" / "fake" / "2.pdf"
        link.symlink_to(victim)
        # a link to a place outside the root is an escape and is refused
        with pytest.raises(PermissionError):
            FileSystemBlobStore(root).put("fake/2.pdf", b"new", content_type=_PDF)
        assert victim.read_bytes() == b"keep"

    @pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges on Windows")
    def test_a_root_that_is_a_symlink_works(self, root: Path, tmp_path: Path) -> None:
        real = tmp_path / "real"
        real.mkdir()
        root.symlink_to(real, target_is_directory=True)
        _commit(root)
        assert FileSystemCache(root).get("fake/1.pdf") == _ENTRY
        assert (real / "blobs" / "fake" / "1.pdf").is_file()


class TestUnwritable:
    @pytest.fixture
    def blocked(self, tmp_path: Path) -> Path:
        """A root whose parent is a regular file (the harness's ``no_cache_dir``)."""
        parent = tmp_path / "secretname-parent"
        parent.write_bytes(b"")
        return parent / "store"

    def test_reads_are_misses(self, blocked: Path) -> None:
        assert FileSystemCache(blocked).get("fake/1.pdf") is None
        assert FileSystemBlobStore(blocked).get("fake/1.pdf") is None
        assert FileSystemBlobStore(blocked).stat("fake/1.pdf") is None
        assert list(FileSystemCache(blocked).entries()) == []
        assert FileSystemBlobStore(blocked).delete("fake/1.pdf") is False
        assert FileSystemCache(blocked).delete("fake/1.pdf") is False

    def test_writes_raise_an_oserror_without_a_path(self, blocked: Path) -> None:
        with pytest.raises(OSError) as caught:  # noqa: PT011
            FileSystemBlobStore(blocked).put("fake/1.pdf", b"x", content_type=_PDF)
        assert caught.value.errno is not None
        assert caught.value.filename is None
        assert caught.value.__cause__ is None
        assert caught.value.__suppress_context__
        assert "secretname" not in str(caught.value)
        with pytest.raises(OSError) as cached:  # noqa: PT011
            FileSystemCache(blocked).put("fake/1.pdf", _ENTRY)
        assert "secretname" not in str(cached.value)
        assert cached.value.filename is None

    @pytest.mark.skipif(
        sys.platform == "win32" or (hasattr(os, "geteuid") and os.geteuid() == 0),
        reason="needs POSIX permissions and a non-root user",
    )
    def test_a_read_only_root_is_a_permission_error(self, root: Path) -> None:
        _commit(root)
        root.chmod(0o500)
        for folder in (root / "blobs", root / "blobs" / "fake"):
            folder.chmod(0o500)
        try:
            with pytest.raises(PermissionError) as caught:
                FileSystemBlobStore(root).put("fake/2.pdf", b"x", content_type=_PDF)
            assert str(root) not in str(caught.value)
            assert FileSystemBlobStore(root).get("fake/1.pdf") == b"data"  # reads still work
        finally:
            for folder in (root / "blobs" / "fake", root / "blobs", root):
                folder.chmod(0o700)

    def test_a_directory_in_the_way_is_an_oserror(self, root: Path) -> None:
        (root / "blobs" / "fake" / "1.pdf").mkdir(parents=True)
        with pytest.raises(OSError) as caught:  # noqa: PT011
            FileSystemBlobStore(root).put("fake/1.pdf", b"x", content_type=_PDF)
        assert str(root) not in str(caught.value)
        assert FileSystemBlobStore(root).get("fake/1.pdf") is None
        assert FileSystemBlobStore(root).stat("fake/1.pdf") is None

    def test_an_oserror_without_an_errno_is_scrubbed_to_eio(self) -> None:
        scrubbed = filesystem._scrub(OSError("/home/someone/x"))
        assert "someone" not in str(scrubbed)
        assert scrubbed.errno is not None

    def test_windows_retries_a_sharing_violation(
        self, root: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        real = atomic_write
        calls: list[str] = []

        def flaky(path: str | os.PathLike[str], data: bytes, *, mode: int | None = None) -> None:
            calls.append(os.fspath(path))
            if len(calls) < 3:
                raise PermissionError(13, "Permission denied")
            real(path, data, mode=mode)

        monkeypatch.setattr("roboviva.stores.filesystem.atomic_write", flaky)
        monkeypatch.setattr(filesystem, "_platform", lambda: "win32")
        monkeypatch.setattr("time.sleep", lambda _s: None)
        FileSystemBlobStore(root).put("fake/1.pdf", b"x", content_type=_PDF)
        assert len(calls) == 4  # two refused blob writes, the blob, the sidecar

    def test_elsewhere_a_permission_error_is_not_retried(
        self, root: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        calls: list[int] = []

        def refuse(path: str | os.PathLike[str], data: bytes, *, mode: int | None = None) -> None:
            calls.append(1)
            raise PermissionError(13, "Permission denied")

        monkeypatch.setattr("roboviva.stores.filesystem.atomic_write", refuse)
        monkeypatch.setattr(filesystem, "_platform", lambda: "linux")
        with pytest.raises(PermissionError):
            FileSystemBlobStore(root).put("fake/1.pdf", b"x", content_type=_PDF)
        assert calls == [1]


_CHILD_KILLED_BETWEEN = """
import os, sys
from roboviva.stores import filesystem
real = filesystem.atomic_write
def write(path, data, *, mode=None):
    if str(path).endswith('.json'):
        os._exit(9)          # the process dies after the blob, before the sidecar
    real(path, data, mode=mode)
filesystem.atomic_write = write
store = filesystem.FileSystemBlobStore(sys.argv[1])
store.put('fake/1.pdf', b'new bytes', content_type='application/pdf')
"""

_CHILD_WRITER = """
import sys
from roboviva.stores.filesystem import FileSystemBlobStore, FileSystemCache
from roboviva.ports import CacheEntry
root, n = sys.argv[1], int(sys.argv[2])
payload = bytes([n]) * 200_000
blobs, cache = FileSystemBlobStore(root), FileSystemCache(root)
for i in range(30):
    blobs.put('fake/1.pdf', payload, content_type='application/pdf')
    cache.put('fake/1.pdf', CacheEntry(validator=f'v{n}', stored_at=float(i), fingerprint='fp'))
"""


def _run_child(code: str, *args: str | Path) -> subprocess.Popen[bytes]:
    return subprocess.Popen([sys.executable, "-I", "-c", code, *map(str, args)])


class TestCrashAndConcurrency:
    def test_a_kill_between_the_blob_and_the_sidecar_is_a_miss(self, root: Path) -> None:
        _commit(root, data=b"old")
        child = _run_child(_CHILD_KILLED_BETWEEN, root)
        assert child.wait(60) == 9
        blobs = FileSystemBlobStore(root)
        assert FileSystemCache(root).get("fake/1.pdf") is None  # never the stale validator
        assert dict(FileSystemCache(root).entries()) == {}
        assert blobs.get("fake/1.pdf") == b"new bytes"  # the blob itself is whole
        info = blobs.stat("fake/1.pdf")
        assert info is not None
        assert info.size == len(b"new bytes")
        blobs.put("fake/1.pdf", b"again", content_type=_PDF)  # and the store heals
        assert blobs.get("fake/1.pdf") == b"again"

    def test_an_interrupt_between_the_two_writes_is_a_miss(
        self, root: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _commit(root, data=b"old")
        real = atomic_write

        def write(path: str | os.PathLike[str], data: bytes, *, mode: int | None = None) -> None:
            if os.fspath(path).endswith(".json"):
                raise KeyboardInterrupt
            real(path, data, mode=mode)

        monkeypatch.setattr("roboviva.stores.filesystem.atomic_write", write)
        with pytest.raises(KeyboardInterrupt):
            FileSystemBlobStore(root).put("fake/1.pdf", b"new", content_type=_PDF)
        assert FileSystemCache(root).get("fake/1.pdf") is None

    def test_orphan_temp_files_are_ignored(self, root: Path) -> None:
        _commit(root)
        (root / "blobs" / "fake" / ".1.pdf.roboviva-0123456789ab.tmp").write_bytes(b"torn")
        (root / "meta" / "fake" / ".1.pdf.json.roboviva-0123456789ab.tmp").write_bytes(b"{")
        assert FileSystemBlobStore(root).get("fake/1.pdf") == b"data"
        assert dict(FileSystemCache(root).entries()) == {"fake/1.pdf": _ENTRY}

    def test_processes_writing_one_key_never_tear_a_blob(self, root: Path) -> None:
        payloads = {bytes([n]) * 200_000 for n in range(4)}
        children = [_run_child(_CHILD_WRITER, root, str(n)) for n in range(4)]
        blobs, cache = FileSystemBlobStore(root), FileSystemCache(root)
        try:
            while any(child.poll() is None for child in children):
                data = blobs.get("fake/1.pdf")
                assert data is None or data in payloads
                entry = cache.get("fake/1.pdf")
                assert entry is None or entry.validator in {f"v{n}" for n in range(4)}
        finally:
            codes = [child.wait(120) for child in children]
        assert codes == [0, 0, 0, 0]
        assert blobs.get("fake/1.pdf") in payloads
        info = blobs.stat("fake/1.pdf")
        assert info is not None
        assert info.size == 200_000
        leftovers = [p for p in root.rglob("*") if p.name.endswith(".tmp")]
        assert leftovers == []

    def test_threads_writing_one_key_never_tear_a_blob(self, root: Path) -> None:
        import threading

        payloads = [bytes([n]) * 100_000 for n in range(8)]
        blobs = FileSystemBlobStore(root)
        threads = [
            threading.Thread(
                target=lambda p=p: [
                    blobs.put("fake/1.pdf", p, content_type=_PDF) for _ in range(10)
                ]
            )
            for p in payloads
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert blobs.get("fake/1.pdf") in payloads


class TestGenerateWithFilesystemStores:
    """An unchanged validator skips rendering, with the state on disk (the M9 exit)."""

    def _svc(self, world: World, root: Path) -> Services:
        return dataclasses.replace(
            world.svc, cache=FileSystemCache(root), blobs=FileSystemBlobStore(root)
        )

    def test_the_second_call_is_unchanged_and_does_not_render(
        self, world: World, root: Path
    ) -> None:
        svc = self._svc(world, root)
        first = generate(Request(source="fake:1", delivery=Delivery.REFERENCE), svc)
        assert first.outcome is Outcome.RENDERED
        assert world.renderer.calls == 1
        second = generate(Request(source="fake:1", delivery=Delivery.REFERENCE), svc)
        assert second.outcome is Outcome.UNCHANGED
        assert second.artifact is not None
        assert second.artifact.key == "fake/1.pdf"
        assert world.renderer.calls == 1
        assert world.provider.fetches == [None, "v1"]  # the conditional fetch carried the ETag
        # a fresh pair of stores on the same root (another process) sees the same state
        fresh = self._svc(world, root)
        third = generate(Request(source="fake:1", delivery=Delivery.BYTES), fresh)
        assert third.outcome is Outcome.UNCHANGED
        assert third.data == b"%PDF-1.4 stub\n%%EOF\n"
        assert world.renderer.calls == 1

    def test_a_changed_validator_renders_again(self, world: World, root: Path) -> None:
        svc = self._svc(world, root)
        generate(Request(source="fake:1"), svc)
        world.provider.validator = "v2"
        result = generate(Request(source="fake:1"), svc)
        assert result.outcome is Outcome.RENDERED
        assert world.renderer.calls == 2
        assert FileSystemCache(root).get("fake/1.pdf") == CacheEntry(
            validator="v2", stored_at=world.clock(), fingerprint=f"{__version__}:pdf:1:classic:1"
        )

    def test_a_deleted_blob_is_rendered_again(self, world: World, root: Path) -> None:
        svc = self._svc(world, root)
        generate(Request(source="fake:1"), svc)
        assert FileSystemBlobStore(root).delete("fake/1.pdf")
        assert generate(Request(source="fake:1"), svc).outcome is Outcome.RENDERED
        assert world.renderer.calls == 2

    def test_an_unwritable_root_is_storage_failed_by_reference(
        self, world: World, tmp_path: Path
    ) -> None:
        (tmp_path / "private-user-dir").write_bytes(b"")
        svc = self._svc(world, tmp_path / "private-user-dir" / "store")
        with pytest.raises(StorageFailed) as caught:
            generate(Request(source="fake:1", delivery=Delivery.REFERENCE), svc)
        assert "private-user-dir" not in str(caught.value)
        assert "private-user-dir" not in str(caught.value.detail)
        assert "private-user-dir" not in repr(caught.value.__cause__)

    def test_an_unwritable_root_only_warns_for_bytes(self, world: World, tmp_path: Path) -> None:
        (tmp_path / "private-user-dir").write_bytes(b"")
        svc = self._svc(world, tmp_path / "private-user-dir" / "store")
        result = generate(Request(source="fake:1", delivery=Delivery.BYTES), svc)
        assert result.outcome is Outcome.RENDERED
        assert result.data == b"%PDF-1.4 stub\n%%EOF\n"
        warnings = [e for e in world.events if e.stage is Stage.WARNING]
        assert [w.detail["code"] for w in warnings] == ["storage_failed"]
