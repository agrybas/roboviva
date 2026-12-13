# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Error codes, the canonical error table and the exception classes (02 section 6.2).

This module is on the CLI ``--help`` path, so it never imports pydantic at module level. The
RFC 9457 helpers (``Problem``, ``problem``, ``problem_from``, ``problem_json``) live in
``roboviva.problem`` and are served from here by a module ``__getattr__``.
"""

from __future__ import annotations

import importlib
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, ClassVar

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from roboviva.problem import Problem, problem, problem_from, problem_json

__all__ = [
    "ERROR_TABLE",
    "ConfigurationError",
    "ErrorCode",
    "ErrorInfo",
    "InternalError",
    "InvalidRequest",
    "InvalidSource",
    "Problem",
    "RenderFailed",
    "RobovivaError",
    "RouteNotFound",
    "StorageFailed",
    "UpstreamInvalidResponse",
    "UpstreamUnavailable",
    "UpstreamUnreachable",
    "problem",
    "problem_from",
    "problem_json",
    "safe_echo",
]

_LAZY_PROBLEM_NAMES = frozenset({"Problem", "problem", "problem_from", "problem_json"})


def safe_echo(text: str, limit: int = 40) -> str:
    """``text`` shortened and made safe to put in a one-line message (``?`` if not printable)."""
    if not text or not text.isprintable():
        return "?"
    return text if len(text) <= limit else text[:limit] + "..."


class ErrorCode(StrEnum):
    """The closed set of error codes; there are no others."""

    INVALID_REQUEST = "invalid_request"
    INVALID_SOURCE = "invalid_source"
    ROUTE_NOT_FOUND = "route_not_found"
    UPSTREAM_UNAVAILABLE = "upstream_unavailable"
    UPSTREAM_INVALID_RESPONSE = "upstream_invalid_response"
    UPSTREAM_UNREACHABLE = "upstream_unreachable"
    RENDER_FAILED = "render_failed"
    STORAGE_FAILED = "storage_failed"
    INVALID_CONFIGURATION = "invalid_configuration"
    INTERNAL_ERROR = "internal_error"


@dataclass(frozen=True, slots=True)
class ErrorInfo:
    """One row of the canonical mapping from an error code to its transport behaviour."""

    code: ErrorCode
    http_status: int
    exit_code: int
    retryable: bool
    title: str


def _info(code: ErrorCode, http: int, exit_code: int, retryable: bool, title: str) -> ErrorInfo:
    return ErrorInfo(code, http, exit_code, retryable, title)


ERROR_TABLE: Mapping[ErrorCode, ErrorInfo] = MappingProxyType(
    {
        info.code: info
        for info in (
            _info(ErrorCode.INVALID_REQUEST, 400, 2, False, "Invalid request"),
            _info(ErrorCode.INVALID_SOURCE, 400, 2, False, "Invalid source"),
            _info(ErrorCode.ROUTE_NOT_FOUND, 404, 3, False, "Route not found"),
            _info(ErrorCode.UPSTREAM_UNAVAILABLE, 502, 4, True, "Upstream unavailable"),
            _info(
                ErrorCode.UPSTREAM_INVALID_RESPONSE, 502, 4, False, "Upstream response not readable"
            ),
            _info(ErrorCode.UPSTREAM_UNREACHABLE, 504, 5, True, "Upstream unreachable"),
            _info(ErrorCode.RENDER_FAILED, 500, 6, False, "Render failed"),
            _info(ErrorCode.STORAGE_FAILED, 503, 7, True, "Storage failed"),
            _info(ErrorCode.INVALID_CONFIGURATION, 500, 2, False, "Invalid configuration"),
            _info(ErrorCode.INTERNAL_ERROR, 500, 1, False, "Internal error"),
        )
    }
)


class RobovivaError(Exception):
    """Base of every error ``generate`` raises.

    ``message`` is public: one line, actionable, no URLs, paths or reprs. ``detail`` is for logs
    and is never put in a response.
    """

    code: ClassVar[ErrorCode]

    def __init__(
        self,
        message: str,
        *,
        detail: str | None = None,
        reason: str | None = None,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.detail = detail
        self.reason = reason
        self.retry_after = retry_after

    @property
    def info(self) -> ErrorInfo:
        """The table row of this error's code."""
        return ERROR_TABLE[self.code]


class InvalidRequest(RobovivaError):
    """Bad, unknown, duplicate or empty parameters; unknown format or template."""

    code = ErrorCode.INVALID_REQUEST


class InvalidSource(RobovivaError):
    """No provider claims the source, or a provider rejects it."""

    code = ErrorCode.INVALID_SOURCE


class RouteNotFound(RobovivaError):
    """The upstream does not have the route, or it is private (``reason == "private"``)."""

    code = ErrorCode.ROUTE_NOT_FOUND


class UpstreamUnavailable(RobovivaError):
    """The upstream answered 5xx, 429 or another unexpected status."""

    code = ErrorCode.UPSTREAM_UNAVAILABLE


class UpstreamInvalidResponse(RobovivaError):
    """The upstream body was empty, undecodable, of the wrong shape or too large."""

    code = ErrorCode.UPSTREAM_INVALID_RESPONSE

    def __init__(
        self,
        message: str,
        *,
        detail: str | None = None,
        reason: str | None = None,
        retry_after: float | None = None,
        missing_key: str | None = None,
    ) -> None:
        super().__init__(message, detail=detail, reason=reason, retry_after=retry_after)
        self.missing_key = missing_key  # structured: set when reason == "shape"


class UpstreamUnreachable(RobovivaError):
    """DNS, connect, TLS or timeout failures, or the total budget was spent."""

    code = ErrorCode.UPSTREAM_UNREACHABLE


class RenderFailed(RobovivaError):
    """A renderer raised."""

    code = ErrorCode.RENDER_FAILED


class StorageFailed(RobovivaError):
    """A store write failed with ``delivery == REFERENCE``."""

    code = ErrorCode.STORAGE_FAILED


class ConfigurationError(RobovivaError):
    """Bad configuration; aggregates every problem found so one run reports them all."""

    code = ErrorCode.INVALID_CONFIGURATION

    def __init__(
        self,
        message: str,
        *,
        problems: Sequence[str] = (),
        detail: str | None = None,
        reason: str | None = None,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(message, detail=detail, reason=reason, retry_after=retry_after)
        self.problems: tuple[str, ...] = tuple(problems) or (message,)


class InternalError(RobovivaError):
    """Anything unexpected, wrapped; the original exception stays on ``__cause__``."""

    code = ErrorCode.INTERNAL_ERROR


def __getattr__(name: str) -> Any:  # noqa: ANN401 - PEP 562 hook
    """Serve the pydantic-backed problem helpers without importing them at module level."""
    if name in _LAZY_PROBLEM_NAMES:
        value = getattr(importlib.import_module("roboviva.problem"), name)
        globals()[name] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
