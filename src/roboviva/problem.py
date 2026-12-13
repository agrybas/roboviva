# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The RFC 9457 problem body, built by the core so HTTP and Lambda bodies are byte-equal."""

from roboviva._base import Model
from roboviva.errors import ERROR_TABLE, RobovivaError

__all__ = ["Problem", "problem", "problem_from", "problem_json"]


class Problem(Model):
    """A ``application/problem+json`` body.

    Fields are declared in alphabetical order so that ``model_dump_json()`` equals
    ``json.dumps(..., sort_keys=True, separators=(",", ":"))`` for ASCII content.
    """

    code: str  # an ErrorCode value, or a transport-only code (not_found, method_not_allowed, ...)
    detail: str  # RobovivaError.message, never RobovivaError.detail
    retryable: bool = False
    status: int
    title: str
    type: str  # "urn:roboviva:error:<code>"


def problem(code: str, status: int, title: str, detail: str) -> Problem:
    """Build a body for a transport-only error (never retryable)."""
    return Problem(
        code=code,
        detail=detail,
        retryable=False,
        status=status,
        title=title,
        type=f"urn:roboviva:error:{code}",
    )


def problem_from(exc: RobovivaError) -> Problem:
    """Build the body of a core error from ``ERROR_TABLE`` and the public message."""
    info = ERROR_TABLE[exc.code]
    return Problem(
        code=info.code.value,
        detail=exc.message,
        retryable=info.retryable,
        status=info.http_status,
        title=info.title,
        type=f"urn:roboviva:error:{info.code.value}",
    )


def problem_json(body: Problem) -> bytes:
    """The one serialisation of a problem body."""
    return body.model_dump_json().encode("utf-8")
