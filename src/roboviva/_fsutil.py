# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Filesystem helpers shared by the CLI output writer and the filesystem store (stdlib only)."""

from __future__ import annotations

import contextlib
import os
import stat
import tempfile
from pathlib import Path


def _current_umask() -> int:
    """Return the process umask (the only portable way to read it is to set it)."""
    mask = os.umask(0)
    os.umask(mask)
    return mask


def atomic_write(path: str | os.PathLike[str], data: bytes, *, mode: int | None = None) -> None:
    """Write ``data`` to ``path`` so a reader sees the old file or the new one, never a torn one.

    The data goes to a hidden temp file in the target's folder (same filesystem), is flushed and
    fsynced, gets its final mode, and is moved over the target with ``os.replace``. The temp
    file is removed on any ``BaseException``, including ``KeyboardInterrupt``, so a failed or
    interrupted write leaves a previous file untouched.

    Args:
        path: The target file. A final-component symlink is replaced, never followed.
        data: The bytes to write.
        mode: Permission bits for the new file. When None, a replaced regular file keeps its
            mode and a new file gets ``0o666 & ~umask``.

    Raises:
        IsADirectoryError: ``path`` is a directory.
        OSError: The folder is missing or read-only, the disk is full, or the target is open
            elsewhere (Windows).
    """
    target = Path(path)
    try:
        existing: os.stat_result | None = os.lstat(target)
    except FileNotFoundError:
        existing = None
    if existing is not None and stat.S_ISDIR(existing.st_mode):
        raise IsADirectoryError(f"{target} is a directory")

    if mode is not None:
        final_mode = mode
    elif existing is not None and stat.S_ISREG(existing.st_mode):
        final_mode = stat.S_IMODE(existing.st_mode)
    else:
        final_mode = 0o666 & ~_current_umask()

    fd, tmp_name = tempfile.mkstemp(
        dir=target.parent, prefix=f".{target.name}.roboviva-", suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_name, final_mode)
        os.replace(tmp_name, target)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp_name)
        raise
