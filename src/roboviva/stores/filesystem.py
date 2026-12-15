# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The filesystem cache and blob store: one root shared by the CLI ``--cache`` and the HTTP service.

Layout (02 section 3.2)::

    <root>/blobs/<key>          the rendered artifact
    <root>/meta/<key>.json      the sidecar: blob description and cache entry (the commit marker)

Rules:

* Every write goes through ``_fsutil.atomic_write``, so a reader sees the old file or the new one.
* ``FileSystemBlobStore.put`` removes the old sidecar, writes the blob, then writes the sidecar. A
  crash in between leaves a blob without a sidecar, which ``Cache.get`` reports as a miss.
* The root and its folders are created lazily, with mode 0700, on the first write.
* Every path is built from a validated key and checked to stay under the root after symlinks are
  resolved. Windows reserved device names are refused on every platform, so a store folder is
  portable.
* Writes raise ``OSError`` (D30), scrubbed of paths: only the errno and its standard text remain.
  Read errors are a miss. ``generate`` turns the first into ``StorageFailed`` or a warning.
* There is no lock and no eviction. Two writers of one key finish in some order and the blob is
  always one whole payload; the sidecar belongs to whichever blob write finished last.

The module needs nothing beyond the standard library and ``roboviva.ports``.
"""

import errno
import hashlib
import json
import os
import sys
import time
from collections.abc import Iterable, Mapping
from typing import Any

from roboviva._fsutil import atomic_write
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
_CONTENT_TYPES = {".pdf": "application/pdf", ".json": "application/json", ".txt": "text/plain"}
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
        if part.endswith(".") or part.split(".", 1)[0] in _WINDOWS_RESERVED:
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
                except PermissionError:
                    if _platform() != "win32" or attempt == _REPLACE_RETRIES - 1:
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


def _entry_from(doc: Mapping[str, Any]) -> CacheEntry | None:
    """The cache entry in a sidecar, or the one the blob's ``META_*`` metadata spells out."""
    try:
        raw = doc.get("entry")
        if isinstance(raw, dict):
            return CacheEntry.model_validate(raw)
        blob = _doc_blob(doc)
        meta = None if blob is None else blob.get("metadata")
        if (
            isinstance(meta, dict)
            and {META_VALIDATOR, META_FINGERPRINT, META_STORED_AT} <= meta.keys()
        ):
            return CacheEntry(
                validator=meta[META_VALIDATOR],
                stored_at=float(meta[META_STORED_AT]),
                fingerprint=meta[META_FINGERPRINT],
            )
    except (ValueError, TypeError):
        return None
    return None


def _dump(doc: Mapping[str, Any]) -> bytes:
    return json.dumps(doc, sort_keys=True, separators=(",", ":")).encode("utf-8")


class FileSystemCache:
    """A ``ListableCache`` over the sidecars of a store root."""

    def __init__(self, root: str | os.PathLike[str]) -> None:
        self._fs = _Root(root)

    def get(self, key: str) -> CacheEntry | None:
        """The entry if its sidecar parses and its blob exists; otherwise None (a miss)."""
        try:
            meta = self._fs.path(_META, key, suffix=_SIDECAR_SUFFIX)
            blob = self._fs.path(_BLOBS, key)
        except _Escape:
            return None
        doc = self._fs.read_doc(meta)
        if doc is None or not os.path.isfile(blob):
            return None
        return _entry_from(doc)

    def put(self, key: str, entry: CacheEntry) -> None:
        """Record ``entry`` in the sidecar, keeping the blob description already there.

        Raises:
            ValueError: ``key`` is not a safe artifact key.
            OSError: The root is unwritable (the message carries no path).
        """
        try:
            meta = self._fs.path(_META, key, suffix=_SIDECAR_SUFFIX)
        except _Escape as exc:
            raise _scrub(exc) from None
        doc = self._fs.read_doc(meta) or {}
        doc["entry"] = entry.model_dump(mode="json")
        self._fs.write(meta, _dump(doc))

    def delete(self, key: str) -> bool:
        """Remove the sidecar (the blob stays); whether one existed."""
        try:
            meta = self._fs.path(_META, key, suffix=_SIDECAR_SUFFIX)
        except _Escape as exc:
            raise _scrub(exc) from None
        return self._fs.remove(meta)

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
        """Write the blob, then its sidecar. Raises ``OSError`` (no path) when unwritable.

        The old sidecar goes first, so a crash before the new one lands is a cache miss, never a
        stale validator over new bytes.
        """
        try:
            blob = self._fs.path(_BLOBS, key)
            meta = self._fs.path(_META, key, suffix=_SIDECAR_SUFFIX)
        except _Escape as exc:
            raise _scrub(exc) from None
        meta_map = dict(metadata or {})
        self._fs.remove(meta)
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
            sha256=hashlib.sha256(data).hexdigest(),
            metadata=meta_map,
        )
        self._fs.write(meta, _dump({"blob": info.model_dump(mode="json", exclude={"key"})}))
        return info

    def get(self, key: str) -> bytes | None:
        """The bytes, or None."""
        try:
            return self._fs.read(self._fs.path(_BLOBS, key))
        except _Escape:
            return None

    def stat(self, key: str) -> BlobInfo | None:
        """Describe the blob without reading it when its sidecar is there.

        Without a sidecar (an interrupted write, or a deleted cache entry) the size and the
        modification time come from the file, the type from the extension, and the digest from
        reading the file.
        """
        try:
            blob = self._fs.path(_BLOBS, key)
            meta = self._fs.path(_META, key, suffix=_SIDECAR_SUFFIX)
            status = os.stat(blob)
        except (_Escape, OSError):
            return None
        if not os.path.isfile(blob):
            return None
        doc = self._fs.read_doc(meta)
        described = None if doc is None else _doc_blob(doc)
        if described is not None:
            info = _info_from(key, status, described)
            if info is not None:
                return info
        data = self._fs.read(blob)
        if data is None:
            return None
        extension = os.path.splitext(key)[1]
        return BlobInfo(
            key=key,
            size=len(data),
            content_type=_CONTENT_TYPES.get(extension, "application/octet-stream"),
            stored_at=status.st_mtime,
            sha256=hashlib.sha256(data).hexdigest(),
            metadata={},
        )

    def delete(self, key: str) -> bool:
        """Remove the sidecar, then the blob; whether a blob was removed."""
        try:
            blob = self._fs.path(_BLOBS, key)
            meta = self._fs.path(_META, key, suffix=_SIDECAR_SUFFIX)
        except _Escape as exc:
            raise _scrub(exc) from None
        self._fs.remove(meta)
        return self._fs.remove(blob)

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


def _info_from(key: str, status: os.stat_result, described: Mapping[str, Any]) -> BlobInfo | None:
    """The ``BlobInfo`` a sidecar describes, or None when malformed or at odds with the file."""
    try:
        info = BlobInfo(key=key, **described)
    except (ValueError, TypeError):
        return None
    return info if info.size == status.st_size else None
