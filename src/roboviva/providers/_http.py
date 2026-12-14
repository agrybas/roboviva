# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The retry loop and the status table shared by HTTP-backed providers (02 section 4.3).

Providers own what a status means for them; this module owns the part that does not vary: retry
only on a timeout (no sleep, as in legacy), spend a wall-clock budget across the attempts, and
turn transport problems and statuses into ``RobovivaError`` subclasses. Messages are one line and
never contain a URL, a path or a ``repr``.
"""

from __future__ import annotations

import math
import time
from typing import TYPE_CHECKING, Literal

from roboviva.errors import (
    RouteNotFound,
    UpstreamInvalidResponse,
    UpstreamUnavailable,
    UpstreamUnreachable,
)
from roboviva.ports import (
    HttpBodyError,
    HttpConnectionError,
    HttpError,
    HttpHostNotAllowed,
    HttpResponseTooLarge,
    HttpTimeout,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from roboviva.ports import HttpClient, HttpRequest, HttpResponse

__all__ = ["Disposition", "classify", "get_with_retries", "retry_after"]

type Disposition = Literal["body", "not_modified"]

_PROBLEM = "had a problem"
# The message table of 02 section 6.2, verbatim ("reset" has no row: it reads as a connect failure).
_CONNECTION_MESSAGES = {
    "dns": "could not look up {host}; check your internet connection",
    "connect": "could not connect to {host}; check your internet connection",
    "tls": (
        "secure connection to {host} failed (certificate problem); "
        'see "Network errors" in the README'
    ),
    "reset": "could not connect to {host}; check your internet connection",
}
_UNREADABLE = "{label} sent a response Roboviva could not read; try again later"
_TIMED_OUT = "{host} did not respond in time ({attempts} tries); try again later"


def get_with_retries(
    http: HttpClient,
    request: HttpRequest,
    *,
    attempts: int,
    total_timeout: float,
    host: str,
    label: str,
    on_retry: Callable[[int, int], None],
    clock: Callable[[], float] = time.monotonic,
) -> HttpResponse:
    """GET ``request``, retrying only a timeout, at most ``attempts`` times within the budget.

    Each attempt gets ``total_timeout`` less what is already spent, so the whole call (not each
    try) is bounded. ``on_retry(attempt, attempts)`` is called before every retry. A spent
    budget is ``UpstreamUnreachable`` with ``reason="budget"``, exhausted tries ``reason="timeout"``
    (both with the table's timeout text); DNS, connect, TLS and reset failures are not retried.
    """
    started = clock()
    attempt = 1
    remaining = total_timeout
    while True:
        try:
            return http.get(request.model_copy(update={"total_timeout": remaining}))
        except HttpTimeout:
            if attempt >= attempts:
                raise UpstreamUnreachable(
                    _TIMED_OUT.format(host=host, attempts=attempts),
                    reason="timeout",
                ) from None
            remaining = total_timeout - (clock() - started)
            if remaining <= 0:
                raise UpstreamUnreachable(
                    _TIMED_OUT.format(host=host, attempts=attempts),
                    reason="budget",
                ) from None
            attempt += 1
            on_retry(attempt, attempts)
        except HttpConnectionError as exc:
            message = _CONNECTION_MESSAGES[exc.kind].format(host=host)
            raise UpstreamUnreachable(message, reason=exc.kind) from exc
        except HttpResponseTooLarge as exc:
            raise UpstreamInvalidResponse(
                _UNREADABLE.format(label=label), reason="too_large"
            ) from exc
        except HttpBodyError as exc:
            raise UpstreamInvalidResponse(
                _UNREADABLE.format(label=label), reason="encoding"
            ) from exc
        except HttpHostNotAllowed as exc:
            raise UpstreamUnavailable(
                f"{host} redirected the request somewhere unexpected; try again later",
                reason="redirect",
            ) from exc
        except HttpError as exc:
            raise UpstreamUnavailable(
                f"the response from {host} could not be read; try again later",
                reason="transport",
            ) from exc


def retry_after(response: HttpResponse) -> float | None:
    """The ``Retry-After`` header as seconds, or ``None`` (an HTTP date is not interpreted)."""
    value = response.header("retry-after")
    if value is None or not value.strip().isdecimal():
        return None
    seconds = float(value.strip())
    return seconds if math.isfinite(seconds) else None


def classify(
    response: HttpResponse,
    *,
    validator: str | None,
    label: str,
    not_found: str,
    private: str,
) -> Disposition:
    """Interpret a status: ``"body"`` (200), ``"not_modified"`` (304 to a conditional GET).

    404 and 410 are ``RouteNotFound(not_found)``, 401 and 403 are ``RouteNotFound(private)``
    with ``reason="private"``; every other status, including a 304 to an unconditional request,
    is ``UpstreamUnavailable`` (``retry_after`` carries the ``Retry-After`` seconds).
    """
    status = response.status
    if status == 200:
        return "body"
    if status == 304 and validator:
        return "not_modified"
    if status in (404, 410):
        raise RouteNotFound(not_found, reason="not_found")
    if status in (401, 403):
        raise RouteNotFound(private, reason="private")
    raise UpstreamUnavailable(
        f"{label} {_PROBLEM} (HTTP {status}); try again later",
        reason="http_status",
        retry_after=retry_after(response),
    )
