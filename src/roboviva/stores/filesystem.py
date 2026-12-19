# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The filesystem cache and blob store: one root shared by the CLI ``--cache`` and the HTTP service.

Layout (a deviation from 02 section 3.2, which has one file per blob; see the M9 log)::

    <root>/blobs/<key>/<sha256>    the rendered artifact, named by its own digest (immutable)
    <root>/meta/<key>.json         the sidecar: names the blob it describes, plus the cache entry

Design:

* **The sidecar is the commit marker and names its blob.** A blob file is never overwritten with
  different bytes (its name is its digest), and the sidecar is replaced atomically, last. A reader
  therefore always gets a blob and a validator that were written together; two writers of one
  key leave the pair of whichever sidecar landed last. No lock is needed.
* ``Cache.put`` merges the entry into the sidecar it reads, but only when that sidecar's blob was
  stored with the same ``META_VALIDATOR`` and ``META_FINGERPRINT`` (a newer blob owns the sidecar
  otherwise), and ``Cache.get`` repeats the check, so an entry never decorates a different blob.
* A crash between the blob and the sidecar leaves an unreferenced blob: the old sidecar (or none)
  still describes the old pair (or a miss). Unreferenced blobs and temp files older than
  ``_GRACE`` seconds are removed by the next ``put`` of the same key; ``delete`` removes them all.
* Every write goes through ``_fsutil.atomic_write`` (data and directory fsynced). The root and its
  folders are created lazily with mode 0700. Every path is built from a validated key and checked
  to stay under the root after symlinks are resolved; Windows reserved device names are refused
  on every platform.
* Writes raise ``OSError`` (D30), scrubbed of paths: only the errno and its standard text remain.
  Read errors are a miss. ``generate`` turns the first into ``StorageFailed`` or a warning.
* A read-modify-write of the sidecar (``Cache.put``, ``Cache.delete``) re-reads it just before
  writing and gives up if the blob changed meanwhile, so a blob that commits during the call is not
  rolled back; the remaining window is the few microseconds between that read and the rename.
* The sweep compares ``time.time()`` with file mtimes: on a network filesystem whose clock is off
  by more than ``_GRACE``, a fresh unreferenced blob may be swept early, which is only a miss.
  ``fsync`` is the platform's (on macOS it does not flush the drive's cache; ``F_FULLFSYNC`` is not
  used).
* No lock, no eviction thread. On Windows a write may fail with a sharing violation while a reader
  holds the target open (Python opens without ``FILE_SHARE_DELETE``); sidecars are tiny and
  blobs are never replaced, so the window is a few microseconds and a short retry covers it.

The module needs nothing beyond the standard library and ``roboviva.ports``.
"""

import contextlib
import errno
import hashlib
import json
import os
import re
import sys
import time
from collections.abc import Iterable, Mapping
from typing import Any

from roboviva._fsutil import atomic_write, fsync_dir
from roboviva.ports import (
    META_FINGERPRINT,
    META_STORED_AT,
    META_VALIDATOR,
    BlobInfo,
    CacheEntry,
)
from roboviva.stores.keys import validate_key

__all__ = ["FileSystemBlobStore", "FileSystemCache"]

_BLOBS = "blobs"
_META = "meta"
_SIDECAR_SUFFIX = ".json"
_MAX_SIDECAR = 1 << 20  # a sidecar is a few hundred bytes; anything bigger is not ours
_FILE_MODE = 0o600
_DIR_MODE = 0o700
_WINDOWS_RESERVED = frozenset(
    {"con", "prn", "aux", "nul", "conin$", "conout$"}
    | {f"{name}{n}" for name in ("com", "lpt") for n in "0123456789¹²³"}
)
_SHA256 = re.compile(r"[0-9a-f]{64}")
_GRACE = 300.0  # seconds before an unreferenced blob or a stray temp file may be removed
_WINDOWS_BUSY = (5, 32)  # ERROR_ACCESS_DENIED and ERROR_SHARING_VIOLATION on os.replace
_REPLACE_RETRIES = 5  # Windows only: a reader holding the target open makes os.replace fail


def _platform() -> str:
    """``sys.platform``, wrapped so tests can pick a platform and mypy does not narrow it."""
    return sys.platform


class _Escape(PermissionError):
    """A resolved path left the store root."""


def _scrub(exc: OSError) -> OSError:
    """An ``OSError`` carrying the errno and its standard text, never a path or a name."""
    code = exc.errno
    if code is None:
        return OSError(errno.EIO, os.strerror(errno.EIO))
    return OSError(code, os.strerror(code))


def _checked_key(key: str) -> list[str]:
    """The path components of a valid key; ValueError for anything a filesystem could misread."""
    validate_key(key)
    parts = key.split("/")
    for part in parts:
        reserved = part.split(".", 1)[0] in _WINDOWS_RESERVED
        # a component shaped like a digest could nest under another key's blob file
        if part.endswith(".") or reserved or _SHA256.fullmatch(part):
            raise ValueError("invalid artifact key")
    return parts


def _under(path: str, base: str) -> bool:
    path, base = os.path.normcase(path), os.path.normcase(base)
    return path == base or path.startswith(base.rstrip(os.sep) + os.sep)


class _Root:
    """Path arithmetic and low-level reads and writes shared by both stores."""

    def __init__(self, root: str | os.PathLike[str]) -> None:
        self.root = os.path.abspath(os.fspath(root))

    def path(self, kind: str, key: str, *, suffix: str = "") -> str:
        """The file for ``key`` under ``<root>/<kind>``, verified to stay inside it."""
        parts = _checked_key(key)
        parts[-1] += suffix
        path = os.path.join(self.root, kind, *parts)
        base = os.path.join(os.path.realpath(self.root), kind)
        if not _under(os.path.realpath(path), base):
            raise _Escape(errno.EACCES, os.strerror(errno.EACCES))
        return path

    def read(self, path: str) -> bytes | None:
        """The file's bytes, or None when it cannot be read for any reason."""
        try:
            with open(path, "rb") as handle:
                return handle.read()
        except OSError:
            return None

    def read_doc(self, path: str) -> dict[str, Any] | None:
        """The sidecar as a dict, or None when missing, unreadable or not a JSON object."""
        try:
            with open(path, "rb") as handle:
                raw = handle.read(_MAX_SIDECAR + 1)
            doc = json.loads(raw) if len(raw) <= _MAX_SIDECAR else None
        except (OSError, ValueError, RecursionError):
            return None
        return doc if isinstance(doc, dict) else None

    def write(self, path: str, data: bytes) -> None:
        """Create the folders (mode 0700), then write ``path`` atomically; a scrubbed OSError."""
        try:
            self._make_dirs(os.path.dirname(path))
            for attempt in range(_REPLACE_RETRIES):
                try:
                    atomic_write(path, data, mode=_FILE_MODE)
                    return
                except PermissionError as exc:
                    sharing = getattr(exc, "winerror", None) in _WINDOWS_BUSY
                    if _platform() != "win32" or not sharing or attempt == _REPLACE_RETRIES - 1:
                        raise
                    time.sleep(0.02 * (attempt + 1))
        except OSError as exc:
            raise _scrub(exc) from None

    def remove(self, path: str) -> bool:
        """Unlink ``path``; whether a file was removed. Raises a scrubbed OSError on failure."""
        try:
            os.unlink(path)
        except (FileNotFoundError, NotADirectoryError):
            return False
        except OSError as exc:
            raise _scrub(exc) from None
        fsync_dir(os.path.dirname(path))
        return True

    def _make_dirs(self, folder: str) -> None:
        """Create ``folder`` and its missing parents; the root and what is below it get 0700."""
        missing: list[str] = []
        current = folder
        while not os.path.isdir(current):
            missing.append(current)
            parent = os.path.dirname(current)
            if parent == current:
                break
            current = parent
        for item in reversed(missing):
            mode = _DIR_MODE if _under(item, self.root) else 0o777
            try:
                os.mkdir(item, mode)
            except FileExistsError:
                if not os.path.isdir(item):
                    raise


def _doc_blob(doc: Mapping[str, Any]) -> Mapping[str, Any] | None:
    blob = doc.get("blob")
    return blob if isinstance(blob, dict) else None


def _agrees(entry: CacheEntry, metadata: Mapping[str, Any]) -> bool:
    """Whether the blob's own validator and fingerprint (if it has them) are the entry's."""
    validator = metadata.get(META_VALIDATOR, entry.validator)
    fingerprint = metadata.get(META_FINGERPRINT, entry.fingerprint)
    return bool(validator == entry.validator and fingerprint == entry.fingerprint)


def _entry_from(doc: Mapping[str, Any], metadata: Mapping[str, Any]) -> CacheEntry | None:
    """The entry of a sidecar: the one put, or the one the blob's ``META_*`` metadata spells out.

    ``"entry": null`` is a deletion. An entry that contradicts its blob's metadata is a miss.
    """
    try:
        raw = doc.get("entry", ...)
        if isinstance(raw, dict):
            entry = CacheEntry.model_validate(raw)
            return entry if _agrees(entry, metadata) else None
        if raw is None or not {META_VALIDATOR, META_FINGERPRINT, META_STORED_AT} <= metadata.keys():
            return None
        return CacheEntry(
            validator=metadata[META_VALIDATOR],
            stored_at=float(metadata[META_STORED_AT]),
            fingerprint=metadata[META_FINGERPRINT],
        )
    except (ValueError, TypeError):
        return None


def _blob_of(doc: Mapping[str, Any] | None) -> object:
    """The blob description a sidecar holds (None for no sidecar or no blob), to compare two reads.

    The whole description, not just the digest: a writer that stores the same bytes again with new
    ``META_*`` metadata (a new upstream validator, an identical PDF) is a different blob commit.
    """
    return None if doc is None else _doc_blob(doc)


def _dump(doc: Mapping[str, Any]) -> bytes:
    return json.dumps(doc, sort_keys=True, separators=(",", ":")).encode("utf-8")


class _Committed:
    """A sidecar and the blob it names, both present and agreeing on size."""

    def __init__(self, doc: dict[str, Any], info: BlobInfo, blob_path: str) -> None:
        self.doc = doc
        self.info = info
        self.blob_path = blob_path


def _info_of(key: str, doc: Mapping[str, Any] | None) -> BlobInfo | None:
    """The blob a sidecar describes, or None when it is missing, malformed or has a bad digest."""
    described = None if doc is None else _doc_blob(doc)
    if described is None:
        return None
    try:
        info = BlobInfo(key=key, **described)
    except (ValueError, TypeError):
        return None
    return info if _SHA256.fullmatch(info.sha256) else None  # the digest becomes a file name


def _committed(fs: _Root, key: str) -> _Committed | None:
    """The committed state of ``key``, or None (a miss). ``ValueError`` for an unsafe key."""
    try:
        meta = fs.path(_META, key, suffix=_SIDECAR_SUFFIX)
        folder = fs.path(_BLOBS, key)
    except _Escape:
        return None
    doc = fs.read_doc(meta)
    info = _info_of(key, doc)
    if doc is None or info is None:
        return None
    blob = os.path.join(folder, info.sha256)
    try:
        sized = os.stat(blob).st_size == info.size
    except OSError:
        return None
    return _Committed(doc, info, blob) if sized else None


def _sweep(folder: str, keep: str, *, prefix: str = "") -> None:
    """Remove stray temp files and unreferenced blobs in ``folder`` older than the grace period."""
    now = time.time()
    try:
        names = os.listdir(folder)
    except OSError:
        return
    for name in names:
        if name == keep:
            continue
        stray = name.startswith(f".{prefix}") and name.endswith(".tmp")
        if not (stray or (not prefix and _SHA256.fullmatch(name))):
            continue
        path = os.path.join(folder, name)
        try:
            if now - os.stat(path).st_mtime > _GRACE:
                os.unlink(path)
        except OSError:
            continue


class FileSystemCache:
    """A ``ListableCache`` over the sidecars of a store root."""

    def __init__(self, root: str | os.PathLike[str]) -> None:
        self._fs = _Root(root)

    def get(self, key: str) -> CacheEntry | None:
        """The entry if its sidecar parses and the blob it names exists; otherwise None."""
        state = _committed(self._fs, key)
        return None if state is None else _entry_from(state.doc, state.info.metadata)

    def put(self, key: str, entry: CacheEntry) -> None:
        """Record ``entry`` in the sidecar, keeping the blob description already there.

        Does nothing when the sidecar's blob was stored with a different validator or
        fingerprint: a newer blob owns the key and ``entry`` belongs to the superseded one.

        Raises:
            ValueError: ``key`` is not a safe artifact key.
            OSError: The root is unwritable (the message carries no path).
        """
        try:
            meta = self._fs.path(_META, key, suffix=_SIDECAR_SUFFIX)
        except _Escape as exc:
            raise _scrub(exc) from None
        doc = self._fs.read_doc(meta) or {}
        described = _doc_blob(doc)
        metadata = None if described is None else described.get("metadata")
        if isinstance(metadata, dict) and not _agrees(entry, metadata):
            return
        seen = _blob_of(doc)
        doc["entry"] = entry.model_dump(mode="json")
        self._write_unless_superseded(meta, doc, seen)

    def delete(self, key: str) -> bool:
        """Forget the entry (the blob stays); whether one existed."""
        try:
            meta = self._fs.path(_META, key, suffix=_SIDECAR_SUFFIX)
        except _Escape as exc:
            raise _scrub(exc) from None
        doc = self._fs.read_doc(meta)
        if doc is None:
            return False
        described = _doc_blob(doc)
        metadata = None if described is None else described.get("metadata")
        existed = _entry_from(doc, metadata if isinstance(metadata, dict) else {}) is not None
        if existed:
            seen = _blob_of(doc)
            if described is None:
                if _blob_of(self._fs.read_doc(meta)) is None:  # still no blob: nothing to lose
                    self._fs.remove(meta)
            else:
                doc["entry"] = None
                self._write_unless_superseded(meta, doc, seen)
        return existed

    def _write_unless_superseded(self, meta: str, doc: dict[str, Any], seen: object) -> None:
        """Write ``doc`` unless a blob writer moved the sidecar to another blob since it was read.

        ``put`` and ``delete`` read the sidecar, change its entry and write it back. A blob writer
        that commits in between would be rolled back to the blob this call read. Reading the
        sidecar again just before the write leaves a window of microseconds instead of the whole
        operation (a lock-free store cannot close it): the call is then ordered before the newer
        blob, whose own ``META_*`` metadata supplies the entry.
        """
        if _blob_of(self._fs.read_doc(meta)) != seen:
            return
        self._fs.write(meta, _dump(doc))

    def entries(self) -> Iterable[tuple[str, CacheEntry]]:
        """A snapshot of every committed (key, entry) pair; stray and corrupt files are skipped."""
        base = os.path.join(self._fs.root, _META)
        found: list[tuple[str, CacheEntry]] = []
        for folder, dirs, files in os.walk(base):
            dirs[:] = sorted(d for d in dirs if not d.startswith("."))
            for name in sorted(files):
                if name.startswith(".") or not name.endswith(_SIDECAR_SUFFIX):
                    continue  # temp files of an interrupted write start with a dot
                relative = os.path.relpath(os.path.join(folder, name), base)
                key = relative[: -len(_SIDECAR_SUFFIX)].replace(os.sep, "/")
                try:
                    entry = self.get(key)
                except ValueError:
                    continue
                if entry is not None:
                    found.append((key, entry))
        return found


class FileSystemBlobStore:
    """A ``BlobStore`` over ``<root>/blobs``, with its description in ``<root>/meta``."""

    def __init__(self, root: str | os.PathLike[str], *, base_url: str | None = None) -> None:
        self._fs = _Root(root)
        self._base_url = base_url

    def put(
        self,
        key: str,
        data: bytes,
        *,
        content_type: str,
        metadata: Mapping[str, str] | None = None,
    ) -> BlobInfo:
        """Write the blob (named by its digest), then the sidecar that commits it.

        Raises ``OSError`` (no path in the message) when the root is unwritable. A new sidecar
        carries no cache entry of its own: the one in ``metadata`` (``META_*``) or a later
        ``Cache.put`` supplies it.
        """
        try:
            folder = self._fs.path(_BLOBS, key)
            meta = self._fs.path(_META, key, suffix=_SIDECAR_SUFFIX)
        except _Escape as exc:
            raise _scrub(exc) from None
        meta_map = dict(metadata or {})
        digest = hashlib.sha256(data).hexdigest()
        blob = os.path.join(folder, digest)
        self._fs.write(blob, data)
        stored_at = _parse_stored_at(meta_map)
        if stored_at is None:
            try:
                stored_at = os.stat(blob).st_mtime
            except OSError as exc:
                raise _scrub(exc) from None
        info = BlobInfo(
            key=key,
            size=len(data),
            content_type=content_type,
            stored_at=stored_at,
            sha256=digest,
            metadata=meta_map,
        )
        self._fs.write(meta, _dump({"blob": info.model_dump(mode="json", exclude={"key"})}))
        _sweep(folder, digest)
        _sweep(os.path.dirname(meta), "", prefix=f"{os.path.basename(meta)}.roboviva-")
        return info

    def get(self, key: str) -> bytes | None:
        """The bytes, or None."""
        state = _committed(self._fs, key)
        return None if state is None else self._fs.read(state.blob_path)

    def stat(self, key: str) -> BlobInfo | None:
        """The sidecar's description of the blob, after checking the blob is there. No body read."""
        state = _committed(self._fs, key)
        return None if state is None else state.info

    def delete(self, key: str) -> bool:
        """Remove the sidecar, then every blob of the key; whether the key was stored."""
        try:
            meta = self._fs.path(_META, key, suffix=_SIDECAR_SUFFIX)
            folder = self._fs.path(_BLOBS, key)
        except _Escape as exc:
            raise _scrub(exc) from None
        existed = self._fs.remove(meta)
        try:
            names = os.listdir(folder)
        except OSError:
            return existed
        for name in names:
            if _SHA256.fullmatch(name) or (name.startswith(".") and name.endswith(".tmp")):
                self._fs.remove(os.path.join(folder, name))
        with contextlib.suppress(OSError):
            os.rmdir(folder)
        return existed

    def url_for(self, key: str) -> str | None:
        """``<base_url>/<key>`` when a base URL was given, else None."""
        _checked_key(key)
        return None if self._base_url is None else f"{self._base_url.rstrip('/')}/{key}"


def _parse_stored_at(metadata: Mapping[str, str]) -> float | None:
    try:
        value = float(metadata[META_STORED_AT])
    except (KeyError, ValueError):
        return None
    return value if value == value and abs(value) != float("inf") else None
