# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Artifact keys: the one key shared by the cache and the blob store (02 section 3.2)."""

import re

from roboviva.contract import DEFAULT_TEMPLATE_ID

__all__ = ["artifact_key", "validate_key"]

_KEY = re.compile(r"[a-z0-9][a-z0-9._-]*(?:/[a-z0-9][a-z0-9._-]*)*")


def validate_key(key: str) -> str:
    """Return ``key`` if it is a safe artifact key, else raise ``ValueError``.

    Every store calls this, because the HTTP adapter maps URL paths to keys, so traversal defence
    lives in the store: no ``..``, no absolute path, backslash, NUL or drive letter.
    """
    if _KEY.fullmatch(key) is None or ".." in key:
        raise ValueError("invalid artifact key")
    return key


def artifact_key(provider: str, key: str, ext: str, *, template: str = DEFAULT_TEMPLATE_ID) -> str:
    """``<provider>/<key>.<ext>`` for the default template, ``<provider>/<key>.<template>.<ext>``.

    The unqualified key belongs to ``classic`` permanently, so legacy ``/pdfs/<id>.pdf`` URLs and
    stored blobs stay valid.
    """
    if "." in key or "." in ext:
        raise ValueError("invalid artifact key")  # a dot would let two keys collide
    stem = key if template == DEFAULT_TEMPLATE_ID else f"{key}.{template}"
    return validate_key(f"{provider}/{stem}.{ext}")
