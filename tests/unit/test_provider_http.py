# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The shared retry loop and status table of ``providers/_http.py``."""

from collections.abc import Callable
from typing import Any

import pytest
from roboviva_testing.scripted_http import ScriptedHttpClient

from roboviva.errors import (
    RobovivaError,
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
    HttpRequest,
    HttpResponse,
    HttpResponseTooLarge,
    HttpTimeout,
)
from roboviva.providers._http import classify, get_with_retries, retry_after

REQUEST = HttpRequest(url="http://example.test/x", allowed_hosts=frozenset({"example.test"}))
OK = {"status": 200, "body": "ok"}
TIMEOUT = {"raise": "timeout"}


class Clock:
    """A clock that advances by ``step`` on every reading."""

    def __init__(self, step: float = 0.0) -> None:
        self.now = 0.0
        self.step = step

    def __call__(self) -> float:
        value = self.now
        self.now += self.step
        return value


def fetch(
    script: list[dict[str, Any]],
    *,
    attempts: int = 3,
    total: float = 20.0,
    clock: Callable[[], float] | None = None,
) -> tuple[HttpResponse | None, ScriptedHttpClient, list[tuple[int, int]]]:
    http = ScriptedHttpClient(script)
    retries: list[tuple[int, int]] = []
    kwargs: dict[str, Any] = {} if clock is None else {"clock": clock}
    response = get_with_retries(
        http,
        REQUEST,
        attempts=attempts,
        total_timeout=total,
        host="example.test",
        label="Lab",
        on_retry=lambda attempt, attempts: retries.append((attempt, attempts)),
        **kwargs,
    )
    return response, http, retries


def test_success_makes_one_request_and_no_retry() -> None:
    response, http, retries = fetch([OK])
    assert response is not None
    assert response.body == b"ok"
    assert len(http.requests) == 1
    assert retries == []


def test_only_a_timeout_is_retried_and_each_retry_is_reported() -> None:
    response, http, retries = fetch([TIMEOUT, TIMEOUT, OK])
    assert response is not None
    assert len(http.requests) == 3
    assert retries == [(2, 3), (3, 3)]


def test_exhausted_tries_are_unreachable_timeout() -> None:
    http = ScriptedHttpClient([TIMEOUT] * 3)
    with pytest.raises(UpstreamUnreachable) as info:
        get_with_retries(
            http,
            REQUEST,
            attempts=3,
            total_timeout=20,
            host="example.test",
            label="Lab",
            on_retry=lambda *_: None,
        )
    assert info.value.reason == "timeout"
    assert info.value.message == "example.test did not respond in time (3 tries); try again later"
    assert len(http.requests) == 3


def test_a_spent_budget_stops_the_retries() -> None:
    http = ScriptedHttpClient([TIMEOUT, TIMEOUT, OK])
    with pytest.raises(UpstreamUnreachable) as info:
        get_with_retries(
            http,
            REQUEST,
            attempts=3,
            total_timeout=1.0,
            host="example.test",
            label="Lab",
            on_retry=lambda *_: None,
            clock=Clock(step=0.6),
        )
    assert info.value.reason == "budget"
    assert len(http.requests) == 2  # the second timeout found the budget gone


def test_each_attempt_gets_only_the_remaining_budget() -> None:
    seen: list[float] = []

    class Spy:
        def __init__(self) -> None:
            self.calls = 0

        def get(self, request: HttpRequest) -> HttpResponse:
            seen.append(request.total_timeout)
            self.calls += 1
            if self.calls == 1:
                raise_timeout()
            return HttpResponse(status=200, headers={}, body=b"x")

    def raise_timeout() -> None:
        from roboviva.ports import HttpTimeout

        raise HttpTimeout("t")

    ticks = iter([0.0, 7.0])
    get_with_retries(
        Spy(),
        REQUEST,
        attempts=3,
        total_timeout=20.0,
        host="example.test",
        label="Lab",
        on_retry=lambda *_: None,
        clock=lambda: next(ticks),
    )
    assert seen == [20.0, 13.0]


@pytest.mark.parametrize("kind", ["dns", "connect", "tls"])
def test_connection_failures_are_not_retried(kind: str) -> None:
    http = ScriptedHttpClient([{"raise": kind}, OK])
    with pytest.raises(UpstreamUnreachable) as info:
        get_with_retries(
            http,
            REQUEST,
            attempts=3,
            total_timeout=20,
            host="example.test",
            label="Lab",
            on_retry=lambda *_: None,
        )
    assert info.value.reason == kind
    assert len(http.requests) == 1
    assert "example.test" in info.value.message
    assert "http" not in info.value.message


@pytest.mark.parametrize(
    ("error", "code", "reason"),
    [
        (HttpResponseTooLarge("x"), UpstreamInvalidResponse, "too_large"),
        (HttpHostNotAllowed("x"), UpstreamUnavailable, "redirect"),
        (HttpError("x"), UpstreamUnavailable, "transport"),
    ],
)
def test_other_transport_errors_are_mapped(error: HttpError, code: type, reason: str) -> None:
    class Failing:
        def get(self, request: HttpRequest) -> HttpResponse:
            raise error

    with pytest.raises(code) as info:
        get_with_retries(
            Failing(),
            REQUEST,
            attempts=3,
            total_timeout=20,
            host="example.test",
            label="Lab",
            on_retry=lambda *_: None,
        )
    assert info.value.reason == reason  # type: ignore[attr-defined]
    assert info.value.__cause__ is error


def response(status: int, **headers: str) -> HttpResponse:
    return HttpResponse(status=status, headers=headers, body=b"")


def run_classify(status: int, validator: str | None = None, **headers: str) -> str:
    return classify(
        response(status, **headers),
        validator=validator,
        label="Lab",
        not_found="no such route",
        private="route is private",
    )


def test_200_is_a_body_and_304_to_a_conditional_get_is_not_modified() -> None:
    assert run_classify(200) == "body"
    assert run_classify(304, '"v"') == "not_modified"


@pytest.mark.parametrize("status", [404, 410])
def test_missing_is_route_not_found(status: int) -> None:
    with pytest.raises(RouteNotFound) as info:
        run_classify(status)
    assert (info.value.message, info.value.reason) == ("no such route", "not_found")


@pytest.mark.parametrize("status", [401, 403])
def test_private_is_route_not_found_private(status: int) -> None:
    with pytest.raises(RouteNotFound) as info:
        run_classify(status)
    assert (info.value.message, info.value.reason) == ("route is private", "private")


@pytest.mark.parametrize("status", [500, 502, 503, 429, 400, 204, 300, 301])
def test_every_other_status_is_upstream_unavailable(status: int) -> None:
    with pytest.raises(UpstreamUnavailable) as info:
        run_classify(status)
    assert info.value.message == f"Lab had a problem (HTTP {status}); try again later"
    assert info.value.reason == "http_status"


@pytest.mark.parametrize("validator", [None, ""])
def test_a_304_to_an_unconditional_get_is_unexpected(validator: str | None) -> None:
    with pytest.raises(UpstreamUnavailable):
        run_classify(304, validator)


def test_retry_after_seconds_are_carried() -> None:
    with pytest.raises(UpstreamUnavailable) as info:
        run_classify(503, **{"Retry-After": "120"})
    assert info.value.retry_after == 120.0


@pytest.mark.parametrize("value", ["Wed, 21 Oct 2026 07:28:00 GMT", "", "-5", "1e400", "abc"])
def test_retry_after_that_is_not_plain_seconds_is_ignored(value: str) -> None:
    assert retry_after(response(503, **{"Retry-After": value})) is None


def test_retry_after_absent_is_none() -> None:
    assert retry_after(response(503)) is None


# The message table of 02 section 6.2, verbatim (pinned in core before the CLI tests need it).
TABLE = {
    "dns": "could not look up example.test; check your internet connection",
    "connect": "could not connect to example.test; check your internet connection",
    "reset": "could not connect to example.test; check your internet connection",
    "tls": (
        "secure connection to example.test failed (certificate problem); "
        'see "Network errors" in the README'
    ),
    "timeout": "example.test did not respond in time (3 tries); try again later",
    "budget": "example.test did not respond in time (3 tries); try again later",
    "too_large": "Lab sent a response Roboviva could not read; try again later",
    "encoding": "Lab sent a response Roboviva could not read; try again later",
}


def failing_with(error: Exception, *, attempts: int = 3, clock: Any = None) -> RobovivaError:
    class Failing:
        def get(self, request: HttpRequest) -> HttpResponse:
            raise error

    kwargs: dict[str, Any] = {} if clock is None else {"clock": clock}
    with pytest.raises(RobovivaError) as info:
        get_with_retries(
            Failing(),
            REQUEST,
            attempts=attempts,
            total_timeout=1.0,
            host="example.test",
            label="Lab",
            on_retry=lambda *_: None,
            **kwargs,
        )
    return info.value


@pytest.mark.parametrize("kind", ["dns", "connect", "tls", "reset"])
def test_connection_messages_are_the_table_rows(kind: str) -> None:
    error = failing_with(HttpConnectionError(kind))  # type: ignore[arg-type]
    assert error.message == TABLE[kind]
    assert error.reason == kind


def test_timeout_and_budget_messages_are_the_table_row() -> None:
    assert failing_with(HttpTimeout("t")).message == TABLE["timeout"]
    spent = failing_with(HttpTimeout("t"), clock=Clock(step=2.0))
    assert (spent.reason, spent.message) == ("budget", TABLE["budget"])


@pytest.mark.parametrize(
    ("error", "reason"),
    [(HttpResponseTooLarge("x"), "too_large"), (HttpBodyError("x"), "encoding")],
)
def test_unreadable_bodies_use_the_invalid_body_row(error: HttpError, reason: str) -> None:
    result = failing_with(error)
    assert isinstance(result, UpstreamInvalidResponse)
    assert (result.reason, result.message) == (reason, TABLE[reason])


@pytest.mark.parametrize(
    "error",
    [
        HttpError("x"),
        HttpTimeout("x"),
        HttpConnectionError("dns"),
        HttpResponseTooLarge("x"),
        HttpBodyError("x"),
        HttpHostNotAllowed("x"),
    ],
)
def test_every_http_error_comes_out_as_a_core_error_without_urls(error: HttpError) -> None:
    result = failing_with(error)
    assert "\n" not in result.message
    assert "http" not in result.message.lower().replace("(http ", "")
    assert result.__cause__ is error or isinstance(error, HttpTimeout)
