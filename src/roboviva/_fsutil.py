# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Filesystem helpers shared by the CLI output writer and the filesystem store (stdlib only)."""

from __future__ import annotations

import contextlib
import os
import secrets
import stat
from pathlib import Path


def _create_temp(folder: Path, name: str) -> tuple[int, str]:
    """Create a fresh hidden temp file in ``folder`` and return its descriptor and path.

    The file is created with ``O_EXCL`` and mode 0o666 so the kernel applies the umask; the
    process-wide umask is never read or changed (that would race with other threads).
    """
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    flags |= getattr(os, "O_BINARY", 0) | getattr(os, "O_CLOEXEC", 0)
    while True:
        tmp = os.path.join(folder, f".{name}.roboviva-{secrets.token_hex(6)}.tmp")
        try:
            return os.open(tmp, flags, 0o666), tmp
        except FileExistsError:
            continue


def fsync_dir(folder: str | os.PathLike[str]) -> None:
    """Make a rename or unlink in ``folder`` durable (POSIX; a no-op on Windows).

    Best effort: a filesystem that cannot fsync a directory is not an error.
    """
    if os.name == "nt":
        return
    with contextlib.suppress(OSError):
        fd = os.open(folder, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def atomic_write(path: str | os.PathLike[str], data: bytes, *, mode: int | None = None) -> None:
    """Write ``data`` to ``path`` so a reader sees the old file or the new one, never a torn one.

    The data goes to a hidden temp file in the target's folder (same filesystem), is flushed and
    fsynced, gets its final mode, and is moved over the target with ``os.replace``; the folder is
    then fsynced (POSIX) so the rename is durable. The temp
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

    # None means "leave what the kernel gave a new file (0o666 & ~umask)".
    final_mode = mode
    if final_mode is None and existing is not None and stat.S_ISREG(existing.st_mode):
        # permission bits only: setuid/setgid/sticky are not carried onto new content
        final_mode = stat.S_IMODE(existing.st_mode) & 0o777

    fd, tmp_name = _create_temp(target.parent, target.name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if final_mode is not None:
            os.chmod(tmp_name, final_mode)
        os.replace(tmp_name, target)
        fsync_dir(target.parent)  # the rename itself must survive a power cut
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp_name)
        raise
